"""Módulo orquestador del agente de noticias.

Coordina el pipeline completo: configuración → ingesta RSS → filtrado →
construcción de prompts → llamado a LLM → escritura del reporte.
"""

import logging
import sys
from pathlib import Path
from typing import Any

from .config import (
    PAUTA_MAX_TOKENS,
    PAUTA_REASONING_EFFORT,
    ConfigurationError,
    get_api_key,
    get_main_topics,
    load_rss_feeds,
)
from .content_enricher import enrich_items
from .intermediate_writer import save_intermediate
from .llm_client import LLMClient, LLMClientError
from .news_filter import filter_items, is_within_window
from .prompt_builder import build_system_prompt, build_user_prompt
from .report_writer import save_report
from .rss_fetcher import fetch_all
from .source_references import build_companion_data

# ---------------------------------------------------------------------------
# Logger del módulo
# ---------------------------------------------------------------------------
logger = logging.getLogger(__name__)


class OrchestratorError(Exception):
    """Excepción personalizada para errores fatales del orquestador."""


def setup_logging(verbose: bool = False) -> None:
    """Configura el logging del agente.

    Args:
        verbose: Si es True, establece nivel DEBUG. En caso contrario, INFO.
    """
    level = logging.DEBUG if verbose else logging.INFO
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"

    logging.basicConfig(level=level, format=fmt, datefmt=datefmt)


def _load_main_topics() -> list[str]:
    """Carga y valida los temas de interés prioritarios (MAIN_TOPICS).

    Returns:
        list[str]: Lista de temas priorizados. Vacía si no se configuraron.

    Raises:
        SystemExit: Si la configuración de MAIN_TOPICS es inválida.
    """
    try:
        main_topics = get_main_topics()
    except ConfigurationError as exc:
        logger.exception("Error de configuración de MAIN_TOPICS: %s", exc)
        sys.exit(1)

    if main_topics:
        logger.info(
            "Temas de interés prioritarios cargados (%d): %s.",
            len(main_topics),
            ", ".join(main_topics),
        )
    else:
        logger.info(
            "No se configuraron temas de interés prioritarios (MAIN_TOPICS): "
            "se aplicará el criterio de foco único y prioridad editorial."
        )

    return main_topics


def run_pipeline(
    feeds_path: str | Path | None = None,
    output_dir: str | Path = ".",
    verbose: bool = False,
    save_intermediate_data: bool = False,
) -> dict[str, Any]:
    """Ejecuta el pipeline completo del agente de noticias.

    Args:
        feeds_path: Ruta al archivo JSON de feeds. None = usar default.
        output_dir: Directorio donde guardar el reporte generado.
        verbose: Si es True, activa logging DEBUG.
        save_intermediate_data: Si es True, guarda un archivo JSON intermedio
                                con los artículos procesados para depuración.

    Returns:
        dict con las claves:
            - report_path (Path): Ruta al archivo generado.
            - item_count (int): Cantidad de artículos analizados.
            - feed_count (int): Cantidad de feeds configurados.
            - debug_path (Path | None): Ruta al archivo de depuración,
                                        solo si save_intermediate_data=True.
            - companion_path (Path | None): Ruta al archivo JSON de fuentes
                                           acompañantes, o None si no se generó.

    Raises:
        OrchestratorError: En caso de error fatal que impida continuar.
        SystemExit: Si no hay noticias que procesar o falla la configuración.
    """
    setup_logging(verbose)

    logger.info("=== Iniciando Agente de Pauta Editorial - La Chispa Sur ===")

    # -----------------------------------------------------------------------
    # Paso 1: Validar API Key
    # -----------------------------------------------------------------------
    try:
        api_key = get_api_key()
    except ConfigurationError as exc:
        logger.error("Error de configuración: %s", exc)
        sys.exit(1)

    logger.info("API Key de DeepSeek validada correctamente.")

    # -----------------------------------------------------------------------
    # Paso 1b: Cargar temas de interés prioritarios (MAIN_TOPICS)
    # -----------------------------------------------------------------------
    main_topics = _load_main_topics()

    # -----------------------------------------------------------------------
    # Paso 2: Cargar feeds RSS
    # -----------------------------------------------------------------------
    try:
        feeds = load_rss_feeds(feeds_path)
    except ConfigurationError as exc:
        logger.error("Error al cargar feeds RSS: %s", exc)
        sys.exit(1)

    if not feeds:
        logger.warning(
            "No hay feeds RSS configurados. Agrega fuentes en rss_feeds.json."
        )
        sys.exit(0)

    logger.info("%d feed(s) RSS cargado(s) desde configuración.", len(feeds))

    # -----------------------------------------------------------------------
    # Paso 3: Obtener artículos de todos los feeds
    # -----------------------------------------------------------------------
    raw_items = fetch_all(feeds)
    logger.info("Total de artículos crudos recolectados: %d.", len(raw_items))

    # -----------------------------------------------------------------------
    # Paso 3a: Descartar antes de enriquecer lo que ya está fuera de ventana
    # -----------------------------------------------------------------------
    # Enriquecer una nota antigua consume una descarga y no llega a la pauta.
    # La ventana se vuelve a aplicar en filter_items por seguridad.
    in_window_items = [
        item
        for item in raw_items
        if is_within_window(item.get("published_parsed"))
    ]
    if len(in_window_items) != len(raw_items):
        logger.info(
            "Se descartan %d artículo(s) fuera de la ventana antes de enriquecer.",
            len(raw_items) - len(in_window_items),
        )
    raw_items = in_window_items

    # -----------------------------------------------------------------------
    # Paso 3b: Enriquecer contenido de artículos con resúmenes cortos
    # -----------------------------------------------------------------------
    enriched_items = enrich_items(raw_items, feeds)
    logger.info(
        "Enriquecimiento completado: %d artículos procesados.",
        len(enriched_items),
    )

    # -----------------------------------------------------------------------
    # Paso 4: Filtrar por ventana de 96h (4 días), limpiar HTML y truncar
    # -----------------------------------------------------------------------
    filtered_items = filter_items(enriched_items)

    # -----------------------------------------------------------------------
    # Paso 4b: Guardar archivo intermedio de depuración (opcional)
    # -----------------------------------------------------------------------
    debug_path: Path | None = None
    if save_intermediate_data:
        try:
            debug_path = save_intermediate(filtered_items, output_dir)
            logger.info("Archivo intermedio guardado: %s", debug_path)
        except IOError as exc:
            logger.warning(
                "No se pudo guardar el archivo intermedio: %s", exc
            )

    # -----------------------------------------------------------------------
    # Paso 5: Guardia — si no hay noticias, no llamar a la API
    # -----------------------------------------------------------------------
    if not filtered_items:
        logger.warning(
            "No se encontraron noticias dentro de la ventana de 4 días. "
            "Se omite la llamada a la API de DeepSeek para evitar consumo "
            "innecesario de tokens."
        )
        sys.exit(0)

    logger.info("%d artículo(s) después del filtrado.", len(filtered_items))

    # -----------------------------------------------------------------------
    # Paso 6: Construir prompts
    # -----------------------------------------------------------------------
    system_prompt = build_system_prompt(main_topics=main_topics)
    user_prompt = build_user_prompt(filtered_items, main_topics=main_topics)

    logger.info(
        "Prompts construidos: system_prompt=%d chars, user_prompt=%d chars.",
        len(system_prompt),
        len(user_prompt),
    )

    # -----------------------------------------------------------------------
    # Paso 7: Llamar a la API de DeepSeek
    # -----------------------------------------------------------------------
    # Se pasan explícitamente el presupuesto y el razonamiento de la pauta: el
    # razonamiento comparte presupuesto con el contenido, por lo que un esfuerzo
    # "high" sobre cientos de noticias podía truncar las cinco propuestas.
    client = LLMClient(
        api_key=api_key,
        max_tokens=PAUTA_MAX_TOKENS,
        reasoning_effort=PAUTA_REASONING_EFFORT,
    )

    try:
        llm_response = client.generate_report(system_prompt, user_prompt)
    except LLMClientError as exc:
        logger.error("Fallo al generar el reporte con DeepSeek: %s", exc)
        sys.exit(1)

    if not llm_response or not llm_response.strip():
        logger.error(
            "La API de DeepSeek devolvió una respuesta vacía. "
            "No se generará el reporte."
        )
        sys.exit(1)

    logger.info("Reporte generado por DeepSeek: %d caracteres.", len(llm_response))

    # -----------------------------------------------------------------------
    # Paso 8: Guardar reporte en archivo Markdown
    # -----------------------------------------------------------------------
    try:
        report_path = save_report(llm_response, len(filtered_items), output_dir)
    except IOError as exc:
        logger.error("Error al guardar el reporte: %s", exc)
        sys.exit(1)

    # -----------------------------------------------------------------------
    # Paso 9: Construir archivo companion con fuentes enriquecidas
    # -----------------------------------------------------------------------
    # El companion se construye a partir del texto de la pauta generada:
    # extrae las fuentes sugeridas de cada propuesta y las empareja
    # determinísticamente con los artículos del pipeline.
    companion_path: Path | None = None
    try:
        companion_path = build_companion_data(
            pauta_text=llm_response,
            pauta_path=report_path,
            filtered_items=filtered_items,
        )
        if companion_path:
            logger.info(
                "Archivo de fuentes acompañantes guardado: %s", companion_path
            )
    except Exception as exc:
        logger.warning(
            "No se pudo generar el archivo de fuentes acompañantes: %s. "
            "Los artículos se escribirán sin material de origen.",
            exc,
        )

    # -----------------------------------------------------------------------
    # Paso 10: Resumen final
    # -----------------------------------------------------------------------
    logger.info("=== Pipeline completado exitosamente ===")
    logger.info("Reporte generado: %s", report_path)
    logger.info(
        "Estadísticas: %d feeds configurados, %d artículos crudos, "
        "%d artículos analizados.",
        len(feeds),
        len(raw_items),
        len(filtered_items),
    )

    return {
        "report_path": report_path,
        "item_count": len(filtered_items),
        "feed_count": len(feeds),
        "debug_path": debug_path,
        "companion_path": companion_path,
    }
