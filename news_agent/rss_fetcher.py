"""Módulo de ingesta de noticias desde canales RSS y scraping web.

Utiliza requests para descargar el feed con un agente identificable y
feedparser para interpretarlo. La descarga previa evita que algunos medios
locales bloqueen o entreguen una versión incompleta al user agent por defecto
de feedparser. Tolerancia a fallos individuales por feed.
"""

import logging
from typing import Any

import feedparser
import requests

from .scraper import ScrapingError, scrape_feed
from .source_filters import dedupe_items, prepare_feed_items

# ---------------------------------------------------------------------------
# Logger del módulo
# ---------------------------------------------------------------------------
logger = logging.getLogger(__name__)

FEED_REQUEST_TIMEOUT = 30
FEED_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 "
        "LaChispaSur/1.0"
    ),
    "Accept": (
        "application/rss+xml, application/atom+xml, application/xml, "
        "text/xml;q=0.9, */*;q=0.8"
    ),
    "Accept-Language": "es-CL,es;q=0.9",
}


class FeedFetchError(Exception):
    """Excepción personalizada para errores en la obtención de un feed RSS."""

    def __init__(self, feed_name: str, detail: str) -> None:
        self.feed_name = feed_name
        self.detail = detail
        super().__init__(f"Error al obtener feed '{feed_name}': {detail}")


def _download_feed(
    url: str,
    timeout: int = FEED_REQUEST_TIMEOUT,
    extra_headers: dict[str, str] | None = None,
) -> bytes:
    """Descarga el contenido crudo de un feed.

    Args:
        url: URL del canal RSS.
        timeout: Tiempo máximo de espera en segundos.
        extra_headers: Cabeceras adicionales declaradas en la fuente.

    Returns:
        bytes: Contenido del feed tal como lo entregó el servidor.

    Raises:
        requests.RequestException: Si la descarga falla o responde con error.
    """
    headers = dict(FEED_HEADERS)
    if extra_headers:
        headers.update(extra_headers)

    response = requests.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()
    return response.content


def _entry_content(entry: Any) -> str | None:
    """Extrae el contenido completo que algunos feeds traen en sus entradas.

    WordPress y otros gestores publican el texto completo en ``content``, a
    veces con mejor cobertura que el resumen. Aprovecharlo evita descargar la
    nota y reduce el riesgo de perder datos locales por fallos de extracción.

    Args:
        entry: Entrada de feedparser.

    Returns:
        str | None: Contenido más largo disponible, o None si no existe.
    """
    best: str | None = None
    for block in entry.get("content", []) or []:
        value = block.get("value") if isinstance(block, dict) else str(block)
        if value and (best is None or len(value) > len(best)):
            best = value
    return best


def _entry_categories(entry: Any) -> list[str]:
    """Devuelve las etiquetas o secciones declaradas por la entrada."""
    categories: list[str] = []
    for tag in entry.get("tags", []) or []:
        term = tag.get("term") if isinstance(tag, dict) else None
        if term:
            categories.append(str(term))
    return categories


def fetch_feed(
    name: str,
    url: str,
    feed_config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Obtiene y parsea un único feed RSS.

    Args:
        name: Nombre descriptivo del medio.
        url: URL del canal RSS a consultar.
        feed_config: Configuración de la fuente (timeout y cabeceras).

    Returns:
        list[dict]: Lista de artículos extraídos. Cada dict contiene:
            - title (str)
            - source (str) — nombre del medio
            - summary (str | None)
            - full_content (str | None) — contenido completo del feed si viene
            - published_parsed (time.struct_time | None)
            - link (str | None)
            - categories (list[str]) — secciones o etiquetas del feed

    Raises:
        FeedFetchError: Si ocurre un error de red o de parseo del feed.
    """
    logger.info("Obteniendo feed '%s' desde %s", name, url)
    config = feed_config or {}
    timeout = int(config.get("timeout") or FEED_REQUEST_TIMEOUT)

    try:
        content = _download_feed(url, timeout, config.get("request_headers"))
    except requests.RequestException as exc:
        logger.warning(
            "Fallo la descarga HTTP de '%s' (%s). Se intenta la lectura directa.",
            name,
            exc,
        )
        try:
            parsed = feedparser.parse(url)
        except Exception as fallback_exc:
            raise FeedFetchError(
                name, f"Excepción de red o parseo: {fallback_exc}"
            ) from fallback_exc
    else:
        try:
            parsed = feedparser.parse(content)
        except Exception as exc:
            raise FeedFetchError(
                name, f"Excepción de red o parseo: {exc}"
            ) from exc

    # feedparser no lanza excepciones en XML malformado; usa el flag 'bozo'
    if parsed.bozo:
        bozo_msg = str(getattr(parsed, "bozo_exception", "Error desconocido"))
        logger.warning(
            "Feed '%s' tiene errores de formato (bozo=1): %s. "
            "Se intentará extraer las entradas disponibles.",
            name,
            bozo_msg,
        )

    entries = parsed.get("entries", [])
    if not entries:
        logger.info("Feed '%s' no contiene entradas en este momento.", name)
        return []

    items: list[dict[str, Any]] = []
    for entry in entries:
        title = str(entry.get("title", "") or "").strip()
        if not title:
            continue

        summary = entry.get("summary") or entry.get("description") or None
        content_value = _entry_content(entry)
        full_content = None
        if content_value and len(content_value) > len(summary or ""):
            full_content = content_value

        items.append(
            {
                "title": title,
                "source": name,
                "summary": summary,
                "full_content": full_content,
                "published_parsed": (
                    entry.get("published_parsed")
                    or entry.get("updated_parsed")
                ),
                "link": entry.get("link"),
                "categories": _entry_categories(entry),
            }
        )

    logger.info("Feed '%s': %d artículo(s) obtenido(s).", name, len(items))
    return items


def _feed_priority(feed: dict[str, Any]) -> float:
    """Obtiene la prioridad numérica de una fuente para ordenar la ingesta."""
    try:
        return float(feed.get("priority") or 0)
    except (TypeError, ValueError):
        return 0.0


def fetch_all(feeds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Obtiene artículos de todos los feeds configurados, con tolerancia a fallos.

    Si un feed falla (error de red, servidor caído, XML inválido),
    se registra el error y se continúa con el siguiente. Antes de consolidar
    se aplica el filtro de ruido, la deduplicación y el cupo de cada fuente.

    Args:
        feeds: Lista de dicts con claves 'name' y 'url'. Pueden incluir
            'enabled', 'priority', 'scope', 'max_items',
            'exclude_sections' y 'exclude_keywords'.

    Returns:
        list[dict]: Lista consolidada de todos los artículos extraídos
                    exitosamente desde los feeds.
    """
    all_items: list[dict[str, Any]] = []
    success_count = 0
    fail_count = 0

    enabled_feeds = [feed for feed in feeds if feed.get("enabled", True)]
    disabled_count = len(feeds) - len(enabled_feeds)
    if disabled_count:
        logger.info(
            "Se omiten %d fuente(s) deshabilitada(s) en la configuración.",
            disabled_count,
        )

    # Las fuentes con mayor prioridad se procesan primero. Así, si dos medios
    # publican el mismo enlace, se conserva la atribución de mayor prioridad.
    ordered_feeds = sorted(enabled_feeds, key=_feed_priority, reverse=True)

    for feed in ordered_feeds:
        name = feed["name"]
        url = feed["url"]
        method = feed.get("method", "rss")

        try:
            if method == "scraping":
                items = scrape_feed(name, url, feed)
            else:
                items = fetch_feed(name, url, feed)

            raw_count = len(items)
            items = prepare_feed_items(items, feed)
            if raw_count != len(items):
                logger.info(
                    "Fuente '%s': %d de %d artículo(s) descartados por filtros "
                    "de sección, palabra clave, duplicados o cupo.",
                    name,
                    raw_count - len(items),
                    raw_count,
                )

            scope = feed.get("scope")
            priority = feed.get("priority", 0)
            for item in items:
                item["scope"] = (
                    scope.lower() if isinstance(scope, str) else None
                )
                item["priority"] = priority

            all_items.extend(items)
            success_count += 1
        except (FeedFetchError, ScrapingError) as exc:
            logger.error(
                "Fallo al procesar feed '%s': %s. Continuando con el siguiente.",
                exc.feed_name,
                exc.detail,
            )
            fail_count += 1
        except Exception:
            logger.exception(
                "Error inesperado al procesar feed '%s'. Continuando con el siguiente.",
                name,
            )
            fail_count += 1

    before_dedupe = len(all_items)
    all_items = dedupe_items(all_items)
    duplicate_count = before_dedupe - len(all_items)

    logger.info(
        "Resumen de ingesta: %d feeds exitosos, %d feeds fallidos, "
        "%d feeds deshabilitados, %d duplicados globales, "
        "%d artículos totales recolectados.",
        success_count,
        fail_count,
        disabled_count,
        duplicate_count,
        len(all_items),
    )

    return all_items
