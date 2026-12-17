"""Módulo de configuración del agente de noticias.

Carga la configuración desde variables de entorno y archivos JSON externos.
También carga automáticamente un archivo .env del directorio del proyecto.
"""

import json
import logging
import os
import re
import unicodedata
from pathlib import Path

# ---------------------------------------------------------------------------
# Logger del módulo
# ---------------------------------------------------------------------------
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constantes de configuración del modelo DeepSeek
# ---------------------------------------------------------------------------
DEEPSEEK_MODEL = "deepseek-flash"
DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
TEMPERATURE = 0.1
# Pauta semanal: las cinco propuestas extensas y el razonamiento sobre cientos
# de noticias comparten este presupuesto de salida. Se amplió a 64K (muy por
# debajo del tope de 384K de salida del modelo) porque con 16K el razonamiento
# agotaba el cupo y la pauta quedaba truncada.
PAUTA_MAX_TOKENS = 65536
# Artículo ~1000 palabras en español (~2500 tokens) + razonamiento. El
# presupuesto es COMPARTIDO entre el razonamiento y el contenido final, así que
# debe dejar margen para ambos: con 8192, el razonamiento de un artículo
# complejo podía agotarlo y la respuesta llegaba sin contenido visible.
ARTICLE_MAX_TOKENS = 16384
# Presupuesto del reintento cuando la respuesta llega sin contenido visible.
# El reintento desactiva el razonamiento, por lo que todos estos tokens se
# destinan al texto final.
CONTENT_RETRY_MAX_TOKENS = 8192
# Razonamiento de la pauta: se mantiene "high" para preservar la profundidad
# del análisis. El truncamiento se evita con el presupuesto ampliado de
# PAUTA_MAX_TOKENS y con la detección de finish_reason en LLMClient.
# Opciones: "high", "medium", "max", o None para deshabilitar thinking mode.
PAUTA_REASONING_EFFORT = "high"
ARTICLE_REASONING_EFFORT = "high"  # Razonamiento para redacción de artículos individuales

# ---------------------------------------------------------------------------
# Constantes del editor de portada (titulares y bajadas)
# ---------------------------------------------------------------------------
# Segunda llamada por artículo: devuelve tres pares titular+bajada (~250
# palabras), pero el razonamiento editorial consume la mayor parte del cupo.
PORTADA_MAX_TOKENS = 8192
PORTADA_REASONING_EFFORT = "high"
# Más alta que la pauta: la titulación es creativa, aunque debe ceñirse a los
# hechos del artículo ya escrito.
PORTADA_TEMPERATURE = 0.6
# Un reintento cuando la respuesta no es JSON válido o no respeta los largos.
PORTADA_JSON_MAX_RETRIES = 1
# Largos obligatorios de cada pieza, en palabras.
HEADLINE_MIN_WORDS = 12
HEADLINE_MAX_WORDS = 16
DECK_MIN_WORDS = 25
DECK_MAX_WORDS = 45

# ---------------------------------------------------------------------------
# Constantes del editor periodístico (revisión editorial posterior al borrador)
# ---------------------------------------------------------------------------
# Tercera llamada por artículo: devuelve el titular, la bajada y el cuerpo
# corregidos. El cuerpo completo (~1000 palabras) y el razonamiento comparten
# el presupuesto, igual que en la redacción del artículo.
EDITORIAL_REVIEW_MAX_TOKENS = 16384
EDITORIAL_REVIEW_REASONING_EFFORT = "high"
# Temperatura baja: la revisión corrige, no reescribe. Se busca el texto más
# predecible posible para no alterar datos ni el ángulo aprobado.
EDITORIAL_REVIEW_TEMPERATURE = 0.2
# Un reintento cuando la respuesta no es JSON válido o el cuerpo no cumple el
# contrato estructural y de extensión.
EDITORIAL_REVIEW_JSON_MAX_RETRIES = 1
# El cuerpo corregido debe conservar el volumen del original: por debajo del
# mínimo la revisión habría resumido; por encima del máximo, habría expandido.
EDITORIAL_REVIEW_MIN_BODY_RATIO = 0.7
EDITORIAL_REVIEW_MAX_BODY_RATIO = 1.3
# Tope del resumen de correcciones que se registra en el log y en el CLI.
EDITORIAL_REVIEW_MAX_CHANGES_CHARS = 400

# ---------------------------------------------------------------------------
# Constantes de la ventana de análisis y formato
# ---------------------------------------------------------------------------
TIME_WINDOW_HOURS = 96  # 4 días: noticias anteriores ya tienen desarrollos posteriores en la ventana
SUMMARY_MAX_CHARS = 500  # Suficiente para lead + cifras + atribuciones (reglas de precisión factual)

# ---------------------------------------------------------------------------
# Constantes de la pauta editorial
# ---------------------------------------------------------------------------
NUM_PROPOSALS = 5  # Propuestas por pauta: 3 nacionales + 2 internacionales

# ---------------------------------------------------------------------------
# Constantes de enriquecimiento de contenido
# ---------------------------------------------------------------------------
FULL_CONTENT_FETCH_ENABLED = True  # Control global de enriquecimiento
MIN_SUMMARY_LENGTH = 150  # Si el resumen RSS < esto, intentar extraer contenido completo
FULL_CONTENT_TIMEOUT = 15  # Timeout HTTP para cada extracción de artículo (segundos)
FULL_CONTENT_DELAY = 1.0  # Pausa entre peticiones al mismo dominio (segundos)
FULL_CONTENT_MAX_WORKERS = 4  # Hilos paralelos para extracción de contenido
FULL_CONTENT_CACHE_DIR = str(Path(__file__).resolve().parent.parent / "cache")  # Ruta absoluta al dir de caché

# ---------------------------------------------------------------------------
# Constantes de referencias a fuentes para escritura de artículos
# ---------------------------------------------------------------------------
# Máximo de caracteres de contenido fuente por artículo que se incluyen
# en el prompt del redactor, para no saturar la ventana de contexto del LLM.
SOURCE_ARTICLE_MAX_CHARS = 2000

# Máximo de artículos del mismo medio que se incluyen en el companion JSON
# de fuentes. Controla el volumen de material de origen que recibe el redactor.
COMPANION_MAX_ARTICLES_PER_SOURCE = 3

# ---------------------------------------------------------------------------
# Constantes del subsistema de repurposing para redes sociales (RRSS)
# ---------------------------------------------------------------------------
# Presupuesto y razonamiento del LLM para generar copys y prompts visuales.
# Se usan dos llamadas independientes: una para copys y otra para prompts.
SOCIAL_MAX_TOKENS = 8192
SOCIAL_REASONING_EFFORT = "high"
# Temperatura más alta que la pauta: el copy es creativo, pero debe seguir
# siendo fiel a los hechos del artículo de origen.
SOCIAL_TEMPERATURE = 0.4
# Presupuesto propio para la generación de prompts visuales en inglés.
SOCIAL_VISUAL_MAX_TOKENS = 4096
SOCIAL_VISUAL_REASONING_EFFORT = "high"
# Tratamientos visuales admitidos. La precedencia editorial no depende de
# este orden: las figuras públicas políticas exigen una composición
# representativa, el fotorrealismo es el camino por defecto cuando no las hay
# y la caricatura queda reservada para columnas abstractas.
SOCIAL_VISUAL_TREATMENTS = ("photorealistic", "representative", "caricature")
# Reintentos de la llamada al LLM cuando la respuesta no es JSON válido.
SOCIAL_JSON_MAX_RETRIES = 2

# Directorio de salida por defecto de los bundles de RRSS y archivo de
# configuración de marca/plantillas.
DEFAULT_SOCIAL_OUTPUT_DIR = "social"
SOCIAL_CONFIG_PATH = "social_config.json"

# Límites de plataforma. El límite de caracteres de X se verifica de forma
# determinista sobre el texto final (incluyendo hashtags y emojis).
SOCIAL_X_MAX_CHARS = 280
SOCIAL_X_THREAD_MIN_TWEETS = 5
SOCIAL_X_THREAD_MAX_TWEETS = 7
SOCIAL_X_MAX_HASHTAGS = 4
SOCIAL_FACEBOOK_POST_MAX_CHARS = 1200
SOCIAL_FACEBOOK_MAX_HASHTAGS = 5
SOCIAL_IG_CAPTION_MAX_CHARS = 2200
SOCIAL_IG_MAX_HASHTAGS = 25

# Carrusel vertical de Instagram: portada, tres slides de resumen y una firma
# de marca. El formato se declara en social_config.json para poder ajustar el
# tamaño sin tocar el código, pero debe ser siempre una pieza vertical de
# Instagram. El carrusel usa 4:5 vertical (1080×1350), el formato vertical del
# feed, no el 9:16 de un reel.
SOCIAL_IG_CAROUSEL_SLIDES = 3
SOCIAL_IG_CAROUSEL_FORMAT = "instagram_portrait"
SOCIAL_IG_SLIDE_TEXT_MAX_CHARS = 240
SOCIAL_IG_SLIDE_FIGURE_MAX_CHARS = 40

# Cantidad de hooks alternativos y de bullets de síntesis ejecutiva.
SOCIAL_MIN_HOOKS = 3
SOCIAL_MAX_HOOKS = 5
SOCIAL_MIN_SUMMARY_BULLETS = 3
SOCIAL_MAX_SUMMARY_BULLETS = 5

# Guardia de entrada: por debajo de este largo el artículo no tiene material
# suficiente para derivar copys y banners con sentido.
SOCIAL_MIN_ARTICLE_WORDS = 150

# Ancho de referencia del diseño de banners. Cada plantilla se dibuja sobre
# esta base y luego se escala proporcionalmente al tamaño pedido, de modo que
# una sola implementación sirve para los cuatro formatos de plataforma.
SOCIAL_BANNER_BASE_WIDTH = 1080

# Rutas candidatas para resolver las fuentes tipográficas de los banners.
# Se recorren en orden y se usa la primera que exista. Si ninguna existe, se
# cae a la fuente por defecto de Pillow (con advertencia en el log). El
# directorio se puede sobrescribir con la variable de entorno SOCIAL_FONT_DIR.
SOCIAL_FONT_BOLD_CANDIDATES = (
    # DejaVu (Debian/Ubuntu, Fedora)
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    # Liberation (RHEL/CentOS, algunas Debian)
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    # Noto
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    # Arch Linux y derivados
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    # macOS
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

SOCIAL_FONT_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)

# ---------------------------------------------------------------------------
# Constantes del subsistema de portadas editoriales
# ---------------------------------------------------------------------------
# Portadas para las notas que no tienen imagen de cabecera. El diseño es
# determinista (Pillow) y no consume LLM: la ausencia de fotografía se
# resuelve con jerarquía tipográfica, sección y un patrón de marca. Se generan
# dos piezas: una 16:9 para el sitio y otra 1200x630 para og:image.
DEFAULT_COVERS_OUTPUT_DIR = "portadas"
COVER_BASE_WIDTH = 1600

# Tratamientos disponibles y etiqueta que se muestra en el manifiesto.
COVER_TREATMENTS = ("text_first", "quote", "data")
COVER_DEFAULT_TREATMENT = "auto"
COVER_TREATMENT_LABELS = {
    "text_first": "Editorial tipográfica",
    "quote": "Cita de opinión",
    "data": "Dato duro",
}

# Taxonomía de secciones vigente en el sitio. El acento de cada sección tiñe
# el fondo y los elementos de jerarquía; 'Opinión' usa el acento cálido de la
# marca porque su tratamiento es la cita destacada.
COVER_DEFAULT_CATEGORY = "Actualidad"
COVER_CATEGORIES = {
    "Actualidad": {"label": "Actualidad", "accent": "#DF3224"},
    "Nacional": {"label": "Nacional", "accent": "#4C7FB8"},
    "Internacional": {"label": "Internacional", "accent": "#2C9C9C"},
    "Regional": {"label": "Regional", "accent": "#48A868"},
    "Política": {"label": "Política", "accent": "#C9873A"},
    "Cultura": {"label": "Cultura", "accent": "#9B7BD4"},
    "Opinión": {"label": "Opinión", "accent": "#F2C14E"},
}

# Formatos de salida. 'web' es la cabecera 16:9 del sitio; 'og' es la tarjeta
# 1200x630 que esperan WhatsApp, X y Facebook.
COVER_FORMATS = {
    "og": {"width": 1200, "height": 630, "filename": "portada_og.png"},
    "web": {"width": 1600, "height": 900, "filename": "portada_web.png"},
}

# Topes de texto de cada tratamiento, en líneas y caracteres.
COVER_LIMITS = {
    "title_max_lines": 4,
    "deck_max_lines": 3,
    "quote_max_lines": 4,
    "figure_max_chars": 24,
    "caption_max_chars": 220,
    "caption_max_lines": 4,
    "deck_max_chars": 260,
}

# Sección que corresponde a cada propuesta de la pauta: las tres primeras son
# nacionales y las dos últimas internacionales. Es un default editorial; el
# editor puede corregirlo con --category.
COVER_PROPOSAL_CATEGORIES = (
    "Nacional",
    "Nacional",
    "Nacional",
    "Internacional",
    "Internacional",
)

# Intensidad del patrón geométrico de fondo, como mezcla del acento sobre el
# fondo. Valores altos compiten con el texto y se rechazan al cargar.
COVER_TEXTURE_INTENSITY = 0.09

# Rutas candidatas para la tipografía serif de la cita de opinión. Se usa la
# primera que exista; si ninguna está disponible, la cita se dibuja con la
# sans en negrita y se advierte en el manifiesto. SOCIAL_FONT_DIR también
# puede aportar la fuente configurada en brand.fonts.quote.
COVER_FONT_SERIF_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSerif-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
)

# ---------------------------------------------------------------------------
# Constantes del subsistema de tríptico impreso
# ---------------------------------------------------------------------------
# El tríptico condensa la pauta completa (cinco propuestas) en una hoja oficio
# doblada en tres: cinco mini-notas, una por propuesta, más un panel de
# portada. Cada nota se mide contra el tope de una columna y media y, si se
# pasa, solo se advierte: el texto nunca se recorta de forma automática porque
# un recorte mutila la redacción.
TRIPTYCH_MAX_TOKENS = 8192
TRIPTYCH_REASONING_EFFORT = "high"
# Más baja que la del copy de RRSS: el texto impreso debe ser sobrio y fiel a
# la pauta, no ingenioso.
TRIPTYCH_TEMPERATURE = 0.3
# Reintentos cuando la respuesta del modelo no trae un objeto JSON válido.
TRIPTYCH_JSON_MAX_RETRIES = 2
# Bajo este largo la nota no tiene material suficiente para publicarse: es un
# error estructural y no una advertencia de estilo.
TRIPTYCH_NOTE_MIN_CHARS = 250

# Geometría por defecto: hoja oficio (21,59 x 33,02 cm) con margen de 15 mm.
TRIPTYCH_PAGE_WIDTH_MM = 215.9
TRIPTYCH_PAGE_HEIGHT_MM = 330.2
TRIPTYCH_MARGIN_MM = 15.0
TRIPTYCH_COLUMNS_PER_SIDE = 3
TRIPTYCH_SIDES = 2
TRIPTYCH_FOLD_TYPES = ("roll", "gate", "z")
TRIPTYCH_DEFAULT_FOLD = "roll"

# Tipografía: monospace de 12 pt. El avance de carácter se expresa en emes
# (DejaVu Sans Mono avanza 0,6025 em) porque es lo que convierte los puntos en
# ancho y permite derivar cuántos caracteres entran en cada columna.
TRIPTYCH_FONT_FAMILY = "monospace"
TRIPTYCH_FONT_SIZE_PT = 12.0
TRIPTYCH_CHAR_WIDTH_EM = 0.6025
TRIPTYCH_LINE_HEIGHT_RATIO = 1.2

# Tope de largo de cada nota y objetivo de redacción que se le pide al modelo.
TRIPTYCH_BLOCK_MAX_COLUMNS = 1.5
TRIPTYCH_BODY_TARGET_CHARS = 700
TRIPTYCH_KEY_DATA_ITEMS = 3
TRIPTYCH_MAX_WORDS_PER_SENTENCE = 15

# Directorio de salida y archivo de configuración del tríptico impreso.
DEFAULT_PRINT_OUTPUT_DIR = "impresos"
TRIPTYCH_CONFIG_PATH = "triptych_config.json"

# ---------------------------------------------------------------------------
# Directorios de salida por defecto del CLI por subcomandos
# ---------------------------------------------------------------------------
# El CLI de subcomandos (report/article/social/all/clean) usa estos
# directorios cuando no se indica --output. Coinciden con la estructura
# versionada del repositorio para que una ejecución sin argumentos escriba
# siempre en el mismo lugar.
DEFAULT_REPORTS_DIR = "reportes"
DEFAULT_ARTICLES_DIR = "articulos"

# Antigüedad máxima por defecto (en días) de los artefactos que elimina el
# subcomando ``clean``. La caché de contenido y los assets de la marca nunca
# se eliminan: el comando solo considera los patrones declarados en
# ``news_agent.cleanup.CLEAN_PATTERNS``.
DEFAULT_CLEAN_MAX_AGE_DAYS = 30

# ---------------------------------------------------------------------------
# Archivo de configuración de feeds RSS (por defecto)
# ---------------------------------------------------------------------------
DEFAULT_FEEDS_PATH = "rss_feeds.json"

# ---------------------------------------------------------------------------
# Selección de fuentes de la pauta
# ---------------------------------------------------------------------------
# Cupo por medio antes de enviar el material al modelo. Sin tope, un diario
# nacional con 100 entradas desplaza a los medios locales y regionales.
DEFAULT_MAX_ITEMS_PER_FEED = 30

# Ámbitos admitidos para clasificar una fuente. El ámbito local/regional se
# etiqueta en el prompt para que el modelo identifique el material territorial.
VALID_SOURCE_SCOPES = ("local", "regional", "national", "international")

# Secciones que se descartan antes de construir el prompt. Se comparan contra
# las etiquetas del feed, sin distinguir mayúsculas ni tildes. Son secciones
# ajenas al foco editorial (deporte, espectáculos, horóscopo, avisos, etc.);
# el resto del ruido se controla por fuente en rss_feeds.json.
DEFAULT_EXCLUDED_SECTIONS = (
    "deportes",
    "el deportivo",
    "espectaculos",
    "farandula",
    "horoscopo",
    "loterias",
    "clasificados",
    "publirreportajes",
    "avisos legales",
)


class ConfigurationError(Exception):
    """Excepción personalizada para errores de configuración del agente."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


def _find_dotenv() -> Path | None:
    """Busca el archivo .env en el directorio del proyecto.

    Recorre hacia arriba desde el directorio actual hasta encontrar un .env
    o llegar a la raíz del sistema de archivos.

    Returns:
        Path | None: Ruta al archivo .env, o None si no se encuentra.
    """
    current = Path.cwd()
    # También buscar en el directorio del paquete
    candidates = [
        current / ".env",
        Path(__file__).resolve().parent.parent / ".env",
    ]

    for candidate in candidates:
        if candidate.exists():
            return candidate

    return None


def _load_dotenv() -> None:
    """Carga variables de entorno desde un archivo .env si existe.

    Solo carga variables que aún no estén definidas en el entorno,
    respetando así cualquier valor ya establecido explícitamente.

    El formato esperado es KEY=VALUE por línea, con soporte para
    líneas en blanco y comentarios con #.
    """
    dotenv_path = _find_dotenv()
    if dotenv_path is None:
        return

    with open(dotenv_path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            # Ignorar líneas vacías y comentarios
            if not line or line.startswith("#"):
                continue
            # Parsear KEY=VALUE
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            # Eliminar comillas alrededor del valor si las tiene
            if (value.startswith('"') and value.endswith('"')) or \
               (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            # Solo establecer si la variable no existe ya en el entorno
            if key and key not in os.environ:
                os.environ[key] = value


# Cargar .env automáticamente al importar el módulo
_load_dotenv()


def get_api_key() -> str:
    """Obtiene la clave API de DeepSeek desde la variable de entorno.

    Busca en el entorno (incluyendo variables cargadas desde .env).

    Returns:
        str: La clave API.

    Raises:
        ConfigurationError: Si la variable DEEPSEEK_API_KEY no está definida.
    """
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise ConfigurationError(
            "Variable de entorno DEEPSEEK_API_KEY no encontrada. "
            "Define tu clave API en el archivo .env o expórtala "
            "como variable de entorno antes de ejecutar el agente."
        )
    return api_key


def load_rss_feeds(path: str | Path | None = None) -> list[dict]:
    """Carga la matriz de canales RSS desde un archivo JSON.

    Args:
        path: Ruta al archivo JSON de configuración de feeds.
              Si es None, se usa DEFAULT_FEEDS_PATH.

    Returns:
        list[dict]: Lista de diccionarios con las claves 'name' y 'url'.

    Raises:
        ConfigurationError: Si el archivo no existe, no es JSON válido,
                            o no contiene una lista.
    """
    file_path = Path(path) if path else Path(DEFAULT_FEEDS_PATH)

    if not file_path.exists():
        raise ConfigurationError(
            f"Archivo de configuración de feeds no encontrado: {file_path.resolve()}"
        )

    try:
        with open(file_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            f"El archivo {file_path.resolve()} no contiene JSON válido: {exc}"
        ) from exc

    if not isinstance(data, list):
        raise ConfigurationError(
            f"Se esperaba una lista de feeds en {file_path.resolve()}, "
            f"pero se encontró {type(data).__name__}."
        )

    # Validar que cada entrada tenga los campos requeridos
    _validate_feed_entries(data)

    return data


def _validate_scraping_feed(feed: dict) -> None:
    """Valida la configuración de un feed que usa scraping web.

    Args:
        feed: Entrada de feed con ``method`` igual a "scraping".

    Raises:
        ConfigurationError: Si faltan los selectores obligatorios.
    """
    name = feed["name"]

    if "selectors" not in feed:
        raise ConfigurationError(
            f"Feed '{name}' usa method='scraping' pero "
            "no tiene el campo obligatorio 'selectors'."
        )

    selectors = feed["selectors"]
    if not isinstance(selectors, dict):
        raise ConfigurationError(
            f"Feed '{name}': 'selectors' debe ser un diccionario."
        )

    for required in ("article", "title"):
        if required not in selectors:
            raise ConfigurationError(
                f"Feed '{name}' usa method='scraping': "
                f"selectors requiere al menos la clave '{required}'."
            )


def _validate_feed_metadata(feed: dict) -> None:
    """Valida los metadatos de selección de una fuente.

    Los campos son opcionales para mantener compatibilidad con los catálogos
    antiguos. Cuando se declaran, se exige el tipo correcto para que un error
    de tipeo no pase silenciosamente al filtrado de noticias.

    Args:
        feed: Entrada del catálogo de fuentes.

    Raises:
        ConfigurationError: Si un metadato tiene un valor o tipo inválido.
    """
    name = feed["name"]

    scope = feed.get("scope")
    if scope is not None and (
        not isinstance(scope, str) or scope.lower() not in VALID_SOURCE_SCOPES
    ):
        raise ConfigurationError(
            f"Feed '{name}': scope inválido '{scope}'. "
            f"Valores admitidos: {', '.join(VALID_SOURCE_SCOPES)}."
        )

    enabled = feed.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigurationError(
            f"Feed '{name}': 'enabled' debe ser booleano."
        )

    priority = feed.get("priority")
    if priority is not None and (
        isinstance(priority, bool)
        or not isinstance(priority, (int, float))
        or priority < 0
    ):
        raise ConfigurationError(
            f"Feed '{name}': 'priority' debe ser un número mayor o igual a 0."
        )

    max_items = feed.get("max_items")
    if max_items is not None and (
        isinstance(max_items, bool)
        or not isinstance(max_items, int)
        or max_items <= 0
    ):
        raise ConfigurationError(
            f"Feed '{name}': 'max_items' debe ser un entero positivo."
        )

    for key in ("exclude_sections", "exclude_keywords"):
        value = feed.get(key)
        if value is not None and (
            not isinstance(value, list)
            or any(not isinstance(element, str) for element in value)
        ):
            raise ConfigurationError(
                f"Feed '{name}': '{key}' debe ser una lista de textos."
            )


def _validate_feed_entries(data: list) -> None:
    """Valida cada entrada de la matriz de feeds.

    Args:
        data: Contenido del archivo de feeds.

    Raises:
        ConfigurationError: Si una entrada no es un diccionario, le faltan los
                            campos obligatorios, declara un scraping sin los
                            selectores necesarios o tiene metadatos inválidos.
    """
    for idx, feed in enumerate(data):
        if not isinstance(feed, dict):
            raise ConfigurationError(
                f"Entrada de feed #{idx} no es un diccionario: {feed}"
            )

        for required in ("name", "url"):
            if required not in feed:
                raise ConfigurationError(
                    f"Entrada de feed #{idx} no tiene el campo obligatorio "
                    f"'{required}'."
                )

        method = feed.get("method", "rss")
        if method == "scraping":
            _validate_scraping_feed(feed)
        elif method != "rss":
            # Método desconocido: advertir pero no fallar (compatibilidad futura)
            logger.warning(
                "Feed '%s' tiene method='%s' (desconocido). "
                "Se tratará como RSS por defecto.",
                feed["name"],
                method,
            )

        _validate_feed_metadata(feed)


def _read_social_config_file(file_path: Path) -> dict:
    """Lee el archivo JSON de configuración de RRSS.

    Args:
        file_path: Ruta al archivo JSON.

    Returns:
        dict: Contenido del archivo.

    Raises:
        ConfigurationError: Si el archivo no existe, no es JSON válido o no
                            contiene un objeto.
    """
    if not file_path.exists():
        raise ConfigurationError(
            f"Archivo de configuración de RRSS no encontrado: "
            f"{file_path.resolve()}"
        )

    try:
        with open(file_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            f"El archivo {file_path.resolve()} no contiene JSON válido: {exc}"
        ) from exc

    if not isinstance(data, dict):
        raise ConfigurationError(
            f"Se esperaba un objeto JSON en {file_path.resolve()}, "
            f"pero se encontró {type(data).__name__}."
        )

    return data


def _validate_social_sections(data: dict) -> None:
    """Valida que estén las secciones obligatorias de la configuración RRSS.

    Args:
        data: Contenido del archivo de configuración.

    Raises:
        ConfigurationError: Si falta una sección o no es un objeto JSON.
    """
    for section in ("brand", "banners", "visual_prompts"):
        if section not in data:
            raise ConfigurationError(
                f"La configuración de RRSS no tiene la sección obligatoria "
                f"'{section}'."
            )
        if not isinstance(data[section], dict):
            raise ConfigurationError(
                f"La sección '{section}' de la configuración de RRSS debe ser "
                f"un objeto JSON, pero es {type(data[section]).__name__}."
            )


_REQUIRED_BRAND_COLORS = (
    "background",
    "surface",
    "text",
    "muted",
    "accent",
    "accent_alt",
)
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_ASPECT_RATIO_RE = re.compile(r"^\d+:\d+$")

# Campos admitidos en la sección opcional ``platforms`` de la configuración
# RRSS. Cualquier otra clave se rechaza para detectar erratas al cargar.
_PLATFORM_SPEC_FIELDS: dict[str, frozenset[str]] = {
    "x": frozenset(
        {
            "label",
            "max_chars",
            "thread_min_tweets",
            "thread_max_tweets",
            "max_hashtags",
        }
    ),
    "facebook": frozenset({"label", "max_chars", "max_hashtags"}),
    "instagram": frozenset({"label", "caption_max_chars", "max_hashtags"}),
}


def _validate_brand_section(brand: dict) -> None:
    """Valida que la sección de marca tenga lo mínimo para dibujar banners.

    Args:
        brand: Sección 'brand' de la configuración.

    Raises:
        ConfigurationError: Si falta el nombre o la paleta de colores.
    """
    if "name" not in brand:
        raise ConfigurationError(
            "La sección 'brand' de la configuración de RRSS requiere 'name'."
        )

    colors = brand.get("colors")
    if not isinstance(colors, dict) or not colors:
        raise ConfigurationError(
            "La sección 'brand' de la configuración de RRSS requiere "
            "'colors' como objeto no vacío."
        )

    missing = [key for key in _REQUIRED_BRAND_COLORS if key not in colors]
    if missing:
        raise ConfigurationError(
            "La sección 'brand.colors' de la configuración de RRSS requiere "
            f"los colores: {', '.join(missing)}."
        )

    for key in _REQUIRED_BRAND_COLORS:
        value = colors[key]
        if not isinstance(value, str) or not _HEX_COLOR_RE.match(value.strip()):
            raise ConfigurationError(
                f"El color '{key}' de la sección 'brand.colors' debe ser un "
                f"valor hexadecimal #RRGGBB o #RGB, pero es {value!r}."
            )


def _validate_banner_sizes(sizes: dict) -> None:
    """Valida que cada formato declare un par [ancho, alto] válido.

    Args:
        sizes: Mapa formato → [ancho, alto].

    Raises:
        ConfigurationError: Si algún tamaño no son dos enteros positivos.
    """
    for name, size in sizes.items():
        if (
            not isinstance(size, (list, tuple))
            or len(size) != 2
            or not all(isinstance(value, int) and value > 0 for value in size)
        ):
            raise ConfigurationError(
                f"El tamaño '{name}' de la configuración de RRSS debe ser una "
                f"lista [ancho, alto] de enteros positivos, pero es {size!r}."
            )


def _validate_banner_templates(templates: dict, sizes: dict) -> None:
    """Valida que cada plantilla apunte a formatos declarados.

    Args:
        templates: Mapa plantilla → lista de formatos.
        sizes: Mapa formato → [ancho, alto].

    Raises:
        ConfigurationError: Si una plantilla no declara formatos o apunta a
                            un formato inexistente.
    """
    for template_name, targets in templates.items():
        if not isinstance(targets, (list, tuple)) or not targets:
            raise ConfigurationError(
                f"La plantilla '{template_name}' debe declarar una lista de "
                f"formatos de plataforma, pero es {targets!r}."
            )
        for target in targets:
            if target not in sizes:
                raise ConfigurationError(
                    f"La plantilla '{template_name}' apunta al formato "
                    f"'{target}', que no está declarado en 'sizes'."
                )


def _validate_banners_section(banners: dict) -> None:
    """Valida la sección de banners de la configuración RRSS.

    Args:
        banners: Sección 'banners' de la configuración.

    Raises:
        ConfigurationError: Si faltan las plantillas o los tamaños, o si la
                            matriz plantilla/formato es inconsistente.
    """
    templates = banners.get("templates")
    sizes = banners.get("sizes")

    if not isinstance(templates, dict) or not templates:
        raise ConfigurationError(
            "La sección 'banners' requiere 'templates' como objeto no vacío "
            "(nombre de plantilla → lista de formatos de plataforma)."
        )
    if not isinstance(sizes, dict) or not sizes:
        raise ConfigurationError(
            "La sección 'banners' requiere 'sizes' como objeto no vacío "
            "(formato de plataforma → [ancho, alto])."
        )

    _validate_banner_sizes(sizes)
    _validate_banner_templates(templates, sizes)


def _validate_visual_prompts_section(visual: dict) -> None:
    """Valida la sección ``visual_prompts`` de la configuración RRSS.

    El prompt visual necesita los tres tratamientos, las reglas que los eligen,
    el negativo de marca, el sufijo de versión y una proporción única. Sin
    estos campos el comando de Midjourney se genera incompleto, así que se
    rechazan al cargar en lugar de producir un prompt parcial.

    Args:
        visual: Sección 'visual_prompts' de la configuración.

    Raises:
        ConfigurationError: Si falta un campo o su valor no es utilizable.
    """
    treatments = visual.get("treatments")
    if not isinstance(treatments, dict) or not treatments:
        raise ConfigurationError(
            "La sección 'visual_prompts' requiere 'treatments' como objeto "
            "no vacío."
        )

    for name in SOCIAL_VISUAL_TREATMENTS:
        value = treatments.get(name)
        if not isinstance(value, str) or not value.strip():
            raise ConfigurationError(
                "La sección 'visual_prompts.treatments' requiere el "
                f"tratamiento '{name}' como texto no vacío."
            )

    treatment_negatives = visual.get("treatment_negatives")
    if treatment_negatives is not None:
        if not isinstance(treatment_negatives, dict):
            raise ConfigurationError(
                "La sección 'visual_prompts.treatment_negatives' debe ser un "
                "objeto que asocie tratamiento y términos negativos."
            )
        for name, terms in treatment_negatives.items():
            if name not in SOCIAL_VISUAL_TREATMENTS:
                raise ConfigurationError(
                    "La sección 'visual_prompts.treatment_negatives' tiene un "
                    f"tratamiento desconocido: {name!r}. Se esperaba uno de: "
                    f"{', '.join(SOCIAL_VISUAL_TREATMENTS)}."
                )
            if not isinstance(terms, str) or not terms.strip():
                raise ConfigurationError(
                    "Los términos negativos del tratamiento "
                    f"'{name}' deben ser texto no vacío."
                )

    for field in ("treatment_rules", "negative_prompt", "midjourney_suffix"):
        value = visual.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ConfigurationError(
                "La sección 'visual_prompts' requiere el campo "
                f"'{field}' como texto no vacío."
            )

    suffix = str(visual["midjourney_suffix"]).strip()
    if "--v" not in suffix.split():
        raise ConfigurationError(
            "El campo 'midjourney_suffix' de 'visual_prompts' debe incluir "
            "un flag de versión de Midjourney (por ejemplo, '--v 6.1')."
        )

    aspect_ratio = visual.get("aspect_ratio")
    if not isinstance(aspect_ratio, str) or not _ASPECT_RATIO_RE.match(
        aspect_ratio.strip()
    ):
        raise ConfigurationError(
            "El campo 'aspect_ratio' de 'visual_prompts' debe tener el "
            f"formato ancho:alto (por ejemplo, '16:9'), pero es {aspect_ratio!r}."
        )


def _validate_platforms_section(platforms: object) -> None:
    """Valida la sección opcional ``platforms`` de la configuración RRSS.

    Cada plataforma admite solo las claves conocidas por ``platform_specs``.
    Los límites deben ser enteros positivos y, en X, el mínimo del hilo no
    puede superar al máximo.

    Args:
        platforms: Valor crudo de la sección 'platforms', o None si no existe.

    Raises:
        ConfigurationError: Si la sección o alguno de sus límites no es válido.
    """
    if platforms is None:
        return
    if not isinstance(platforms, dict):
        raise ConfigurationError(
            "La sección 'platforms' de la configuración de RRSS debe ser un "
            f"objeto JSON, pero es {type(platforms).__name__}."
        )

    for name, spec in platforms.items():
        if name not in _PLATFORM_SPEC_FIELDS:
            raise ConfigurationError(
                f"La sección 'platforms' tiene una plataforma desconocida: "
                f"'{name}'. Opciones válidas: "
                f"{', '.join(sorted(_PLATFORM_SPEC_FIELDS))}."
            )
        if not isinstance(spec, dict):
            raise ConfigurationError(
                f"Los límites de la plataforma '{name}' deben ser un objeto "
                f"JSON, pero son {type(spec).__name__}."
            )

        unknown = set(spec) - _PLATFORM_SPEC_FIELDS[name]
        if unknown:
            raise ConfigurationError(
                f"La plataforma '{name}' tiene campos desconocidos: "
                f"{', '.join(sorted(unknown))}."
            )

        for field, value in spec.items():
            if field == "label":
                if not isinstance(value, str) or not value.strip():
                    raise ConfigurationError(
                        f"El campo 'label' de la plataforma '{name}' debe ser "
                        f"un texto no vacío, pero es {value!r}."
                    )
            elif (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value <= 0
            ):
                raise ConfigurationError(
                    f"El campo '{field}' de la plataforma '{name}' debe ser "
                    f"un entero mayor que cero, pero es {value!r}."
                )

    x_spec = platforms.get("x")
    if isinstance(x_spec, dict):
        minimum = x_spec.get("thread_min_tweets", SOCIAL_X_THREAD_MIN_TWEETS)
        maximum = x_spec.get("thread_max_tweets", SOCIAL_X_THREAD_MAX_TWEETS)
        if minimum > maximum:
            raise ConfigurationError(
                "El campo 'thread_min_tweets' de la plataforma 'x' no puede "
                f"superar a 'thread_max_tweets' ({minimum} > {maximum})."
            )


def _validate_instagram_carousel_section(
    carousel: object, banners: dict
) -> None:
    """Valida la sección opcional ``instagram_carousel``.

    El carrusel solo puede apuntar a un formato 4:5 vertical de Instagram ya
    declarado en ``banners.sizes``. Esta regla evita que una errata en el JSON
    produzca un carrusel horizontal, de otra plataforma o con una proporción
    distinta de la esperada, que Instagram recortaría o rechazaría.

    Args:
        carousel: Valor crudo de la sección 'instagram_carousel', o None.
        banners: Sección 'banners' ya validada.

    Raises:
        ConfigurationError: Si la sección o el formato no son utilizables.
    """
    if carousel is None:
        return
    if not isinstance(carousel, dict):
        raise ConfigurationError(
            "La sección 'instagram_carousel' de la configuración de RRSS debe "
            f"ser un objeto JSON, pero es {type(carousel).__name__}."
        )

    unknown = set(carousel) - {"format"}
    if unknown:
        raise ConfigurationError(
            "La sección 'instagram_carousel' tiene campos desconocidos: "
            f"{', '.join(sorted(unknown))}."
        )

    format_name = carousel.get("format", SOCIAL_IG_CAROUSEL_FORMAT)
    if not isinstance(format_name, str) or not format_name.strip():
        raise ConfigurationError(
            "El campo 'format' de la sección 'instagram_carousel' debe ser un "
            f"texto no vacío, pero es {format_name!r}."
        )

    format_name = format_name.strip()
    sizes = banners.get("sizes", {})
    size = sizes.get(format_name)
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        raise ConfigurationError(
            "El campo 'format' de la sección 'instagram_carousel' apunta al "
            f"formato '{format_name}', que no está declarado en 'banners.sizes'."
        )

    if not format_name.startswith("instagram_"):
        raise ConfigurationError(
            "El carrusel de Instagram debe usar un formato de Instagram, pero "
            f"apunta a '{format_name}'."
        )

    width, height = int(size[0]), int(size[1])
    if height <= width:
        raise ConfigurationError(
            "El formato del carrusel de Instagram debe ser vertical, pero "
            f"'{format_name}' mide {width}x{height}."
        )

    if width * 5 != height * 4:
        raise ConfigurationError(
            "El formato del carrusel de Instagram debe ser 4:5 vertical, pero "
            f"'{format_name}' mide {width}x{height}."
        )


# ---------------------------------------------------------------------------
# Validación de la configuración de portadas editoriales
# ---------------------------------------------------------------------------

# Campos admitidos en la sección opcional ``covers``. Cualquier otra clave se
# rechaza para detectar erratas al cargar.
_COVER_SECTION_FIELDS = frozenset(
    {
        "categories",
        "formats",
        "limits",
        "default_category",
        "proposal_categories",
        "texture",
    }
)
_COVER_CATEGORY_FIELDS = frozenset({"label", "accent"})
_COVER_FORMAT_FIELDS = frozenset({"width", "height", "filename"})
_COVER_FORMAT_NAMES = frozenset(COVER_FORMATS)
_COVER_TEXTURE_FIELDS = frozenset({"intensity"})


def _fold_cover_text(text: str) -> str:
    """Normaliza un texto para comparar categorías sin caja ni acentos.

    Args:
        text: Texto original.

    Returns:
        str: Texto en minúsculas, sin diacríticos y sin espacios extremos.
    """
    decomposed = unicodedata.normalize("NFKD", text or "")
    folded = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return folded.casefold().strip()


def _match_cover_category(
    name: object, categories: dict[str, dict]
) -> str | None:
    """Busca la clave oficial de una categoría, tolerando caja y acentos.

    Args:
        name: Nombre declarado por el usuario o por la configuración.
        categories: Categorías efectivas, indexadas por su clave oficial.

    Returns:
        str | None: Clave oficial, o None si no existe.
    """
    if not isinstance(name, str) or not name.strip():
        return None

    folded = _fold_cover_text(name)
    for key in categories:
        if _fold_cover_text(key) == folded:
            return key
    return None


def _validate_cover_categories(categories: object) -> dict[str, dict]:
    """Valida y fusiona las categorías de las portadas con los defaults.

    Args:
        categories: Sección ``covers.categories`` o None.

    Returns:
        dict[str, dict]: Categorías efectivas, con ``label`` y ``accent``.

    Raises:
        ConfigurationError: Si una categoría o su acento no son utilizables.
    """
    effective = {
        name: {"label": spec["label"], "accent": spec["accent"]}
        for name, spec in COVER_CATEGORIES.items()
    }
    if categories is None:
        return effective

    if not isinstance(categories, dict) or not categories:
        raise ConfigurationError(
            "La sección 'covers.categories' debe ser un objeto JSON no vacío "
            "(sección → {label, accent})."
        )

    for name, spec in categories.items():
        if not isinstance(name, str) or not name.strip():
            raise ConfigurationError(
                "Cada categoría de 'covers.categories' debe tener un nombre "
                f"de texto no vacío, pero se encontró {name!r}."
            )
        if not isinstance(spec, dict):
            raise ConfigurationError(
                f"La categoría '{name}' de 'covers.categories' debe ser un "
                f"objeto JSON, pero es {type(spec).__name__}."
            )

        unknown = set(spec) - _COVER_CATEGORY_FIELDS
        if unknown:
            raise ConfigurationError(
                f"La categoría '{name}' tiene campos desconocidos: "
                f"{', '.join(sorted(unknown))}."
            )

        accent = spec.get("accent")
        if not isinstance(accent, str) or not _HEX_COLOR_RE.match(
            accent.strip()
        ):
            raise ConfigurationError(
                f"El acento de la categoría '{name}' debe ser hexadecimal "
                f"#RRGGBB o #RGB, pero es {accent!r}."
            )

        label = spec.get("label", name)
        if not isinstance(label, str) or not label.strip():
            raise ConfigurationError(
                f"La etiqueta de la categoría '{name}' debe ser un texto no "
                f"vacío, pero es {label!r}."
            )

        effective[name.strip()] = {
            "label": label.strip(),
            "accent": accent.strip(),
        }

    return effective


def _validate_cover_formats(formats: object) -> dict[str, dict]:
    """Valida y fusiona los formatos de salida de las portadas.

    Args:
        formats: Sección ``covers.formats`` o None.

    Returns:
        dict[str, dict]: Formatos efectivos con ancho, alto y nombre de archivo.

    Raises:
        ConfigurationError: Si un formato no es utilizable o el archivo no es
                            un nombre plano.
    """
    effective = {
        name: {
            "width": int(spec["width"]),
            "height": int(spec["height"]),
            "filename": str(spec["filename"]),
        }
        for name, spec in COVER_FORMATS.items()
    }
    if formats is None:
        return effective

    if not isinstance(formats, dict) or not formats:
        raise ConfigurationError(
            "La sección 'covers.formats' debe ser un objeto JSON no vacío "
            "(formato → {width, height, filename})."
        )

    for name, spec in formats.items():
        if name not in _COVER_FORMAT_NAMES:
            raise ConfigurationError(
                f"El formato de portada '{name}' no está soportado. "
                f"Opciones válidas: {', '.join(sorted(_COVER_FORMAT_NAMES))}."
            )
        if not isinstance(spec, dict):
            raise ConfigurationError(
                f"El formato '{name}' debe ser un objeto JSON, pero es "
                f"{type(spec).__name__}."
            )

        unknown = set(spec) - _COVER_FORMAT_FIELDS
        if unknown:
            raise ConfigurationError(
                f"El formato '{name}' tiene campos desconocidos: "
                f"{', '.join(sorted(unknown))}."
            )

        width = spec.get("width", effective[name]["width"])
        height = spec.get("height", effective[name]["height"])
        filename = spec.get("filename", effective[name]["filename"])

        for field, value in (("width", width), ("height", height)):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ConfigurationError(
                    f"El campo '{field}' del formato '{name}' debe ser un "
                    f"entero mayor que cero, pero es {value!r}."
                )

        if not isinstance(filename, str) or not filename.strip():
            raise ConfigurationError(
                f"El campo 'filename' del formato '{name}' debe ser un texto "
                f"no vacío, pero es {filename!r}."
            )
        filename = filename.strip()
        if (
            "/" in filename
            or "\\" in filename
            or filename in {".", ".."}
            or filename.startswith(".")
        ):
            raise ConfigurationError(
                f"El campo 'filename' del formato '{name}' debe ser un nombre "
                f"de archivo plano, sin rutas, pero es {filename!r}."
            )

        effective[name] = {
            "width": int(width),
            "height": int(height),
            "filename": filename,
        }

    return effective


def _validate_cover_limits(limits: object) -> dict[str, int]:
    """Valida los topes de texto de las portadas.

    Args:
        limits: Sección ``covers.limits`` o None.

    Returns:
        dict[str, int]: Límites efectivos.

    Raises:
        ConfigurationError: Si una clave es desconocida o su valor no es un
                            entero positivo.
    """
    effective = {key: int(value) for key, value in COVER_LIMITS.items()}
    if limits is None:
        return effective

    if not isinstance(limits, dict):
        raise ConfigurationError(
            "La sección 'covers.limits' debe ser un objeto JSON."
        )

    unknown = set(limits) - set(COVER_LIMITS)
    if unknown:
        raise ConfigurationError(
            "La sección 'covers.limits' tiene campos desconocidos: "
            f"{', '.join(sorted(unknown))}."
        )

    for key, value in limits.items():
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ConfigurationError(
                f"El límite '{key}' de 'covers.limits' debe ser un entero "
                f"mayor que cero, pero es {value!r}."
            )
        effective[key] = value

    return effective


def _validate_cover_texture(texture: object) -> dict[str, float]:
    """Valida la intensidad del patrón de fondo de las portadas.

    Args:
        texture: Sección ``covers.texture`` o None.

    Returns:
        dict[str, float]: Textura efectiva.

    Raises:
        ConfigurationError: Si la intensidad no está entre 0 y 0.5.
    """
    effective = {"intensity": float(COVER_TEXTURE_INTENSITY)}
    if texture is None:
        return effective

    if not isinstance(texture, dict):
        raise ConfigurationError(
            "La sección 'covers.texture' debe ser un objeto JSON."
        )

    unknown = set(texture) - _COVER_TEXTURE_FIELDS
    if unknown:
        raise ConfigurationError(
            "La sección 'covers.texture' tiene campos desconocidos: "
            f"{', '.join(sorted(unknown))}."
        )

    intensity = texture.get("intensity", COVER_TEXTURE_INTENSITY)
    if (
        isinstance(intensity, bool)
        or not isinstance(intensity, (int, float))
        or not 0.0 <= float(intensity) <= 0.5
    ):
        raise ConfigurationError(
            "El campo 'intensity' de 'covers.texture' debe ser un número "
            f"entre 0 y 0.5, pero es {intensity!r}."
        )

    effective["intensity"] = float(intensity)
    return effective


def _validate_cover_proposal_categories(
    value: object, categories: dict[str, dict]
) -> list[str]:
    """Valida el mapa propuesta → categoría de las portadas.

    Args:
        value: Lista declarada en ``covers.proposal_categories`` o None.
        categories: Categorías efectivas.

    Returns:
        list[str]: Categorías efectivas, una por propuesta.

    Raises:
        ConfigurationError: Si el largo no coincide con las propuestas o
                            alguna categoría no existe.
    """
    if value is None:
        declared: list[object] | None = list(COVER_PROPOSAL_CATEGORIES)
    elif isinstance(value, (list, tuple)):
        declared = list(value)
    else:
        declared = None

    if declared is None:
        raise ConfigurationError(
            "La sección 'covers.proposal_categories' debe ser una lista de "
            f"{NUM_PROPOSALS} categorías."
        )
    if len(declared) != NUM_PROPOSALS:
        raise ConfigurationError(
            "La sección 'covers.proposal_categories' debe tener "
            f"{NUM_PROPOSALS} categorías, una por propuesta, pero tiene "
            f"{len(declared)}."
        )

    resolved: list[str] = []
    for index, name in enumerate(declared, start=1):
        key = _match_cover_category(name, categories)
        if key is None:
            raise ConfigurationError(
                f"La propuesta {index} apunta a la categoría {name!r}, que no "
                "existe en 'covers.categories'. Opciones válidas: "
                f"{', '.join(sorted(categories))}."
            )
        resolved.append(key)

    return resolved


def _validate_covers_section(covers: object) -> dict:
    """Valida y normaliza la sección opcional ``covers`` de la configuración.

    La sección es opcional: si no está, se usan los valores por defecto del
    módulo. Cuando existe, se fusiona con los defaults para que una
    configuración parcial no obligue a repetir la taxonomía o los formatos.

    Args:
        covers: Valor crudo de la sección ``covers``, o None.

    Returns:
        dict: Sección normalizada con categorías, formatos, límites, textura,
              categoría por defecto y mapa de propuestas.

    Raises:
        ConfigurationError: Si la sección o alguno de sus valores no es
                            utilizable.
    """
    if covers is None:
        covers = {}
    if not isinstance(covers, dict):
        raise ConfigurationError(
            "La sección 'covers' de la configuración visual debe ser un "
            f"objeto JSON, pero es {type(covers).__name__}."
        )

    unknown = set(covers) - _COVER_SECTION_FIELDS
    if unknown:
        raise ConfigurationError(
            "La sección 'covers' tiene campos desconocidos: "
            f"{', '.join(sorted(unknown))}."
        )

    categories = _validate_cover_categories(covers.get("categories"))
    formats = _validate_cover_formats(covers.get("formats"))
    limits = _validate_cover_limits(covers.get("limits"))
    texture = _validate_cover_texture(covers.get("texture"))

    declared_default = covers.get("default_category", COVER_DEFAULT_CATEGORY)
    default_category = _match_cover_category(declared_default, categories)
    if default_category is None:
        raise ConfigurationError(
            "El campo 'default_category' de 'covers' apunta a la categoría "
            f"{declared_default!r}, que no existe. Opciones válidas: "
            f"{', '.join(sorted(categories))}."
        )

    proposal_categories = _validate_cover_proposal_categories(
        covers.get("proposal_categories"), categories
    )

    return {
        "categories": categories,
        "formats": formats,
        "limits": limits,
        "texture": texture,
        "default_category": default_category,
        "proposal_categories": proposal_categories,
    }


def load_social_config(path: str | Path | None = None) -> dict:
    """Carga la configuración de marca y plantillas del subsistema RRSS.

    El archivo define la identidad visual (colores, tipografías, logo),
    los límites de cada plataforma y la matriz de plantillas de banner.
    Mantenerlo en JSON permite ajustar la marca sin tocar código, del mismo
    modo que ``rss_feeds.json`` desacopla las fuentes de noticias.

    Args:
        path: Ruta al archivo JSON. Si es None, se usa SOCIAL_CONFIG_PATH.

    Returns:
        dict: Configuración completa con las claves 'brand', 'platforms',
              'banners' y 'visual_prompts'.

    Raises:
        ConfigurationError: Si el archivo no existe, no es JSON válido, o no
                            tiene la estructura mínima requerida.
    """
    file_path = Path(path) if path else Path(SOCIAL_CONFIG_PATH)
    data = _read_social_config_file(file_path)

    _validate_social_sections(data)
    _validate_brand_section(data["brand"])
    _validate_banners_section(data["banners"])
    _validate_visual_prompts_section(data["visual_prompts"])
    _validate_platforms_section(data.get("platforms"))
    _validate_instagram_carousel_section(
        data.get("instagram_carousel"), data["banners"]
    )

    return data


def load_cover_config(path: str | Path | None = None) -> dict:
    """Carga la configuración de marca y portadas editoriales.

    Reutiliza ``social_config.json`` porque la identidad visual es única: la
    paleta, las tipografías y el logo de los banners son los mismos que los de
    las portadas. La sección ``covers`` es opcional y se normaliza aquí para
    que el resto del subsistema trabaje con categorías, formatos y límites ya
    resueltos.

    Args:
        path: Ruta al archivo JSON. Si es None, se usa SOCIAL_CONFIG_PATH.

    Returns:
        dict: Configuración con las claves 'brand' y 'covers' normalizada.

    Raises:
        ConfigurationError: Si el archivo no existe, no es JSON válido, no
                            tiene la sección 'brand' o 'covers' es inválida.
    """
    file_path = Path(path) if path else Path(SOCIAL_CONFIG_PATH)
    data = _read_social_config_file(file_path)

    brand = data.get("brand")
    if not isinstance(brand, dict):
        raise ConfigurationError(
            "La configuración de portadas requiere la sección 'brand' como "
            "objeto JSON con la identidad visual de la marca."
        )
    _validate_brand_section(brand)
    data["covers"] = _validate_covers_section(data.get("covers"))

    return data


def _read_triptych_config_file(file_path: Path) -> dict:
    """Lee el archivo JSON de configuración del tríptico impreso.

    Args:
        file_path: Ruta al archivo JSON.

    Returns:
        dict: Contenido del archivo.

    Raises:
        ConfigurationError: Si el archivo no existe, no es JSON válido o no
                            contiene un objeto.
    """
    if not file_path.exists():
        raise ConfigurationError(
            f"Archivo de configuración del tríptico no encontrado: "
            f"{file_path.resolve()}"
        )

    try:
        with open(file_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            f"El archivo {file_path.resolve()} no contiene JSON válido: {exc}"
        ) from exc

    if not isinstance(data, dict):
        raise ConfigurationError(
            f"Se esperaba un objeto JSON en {file_path.resolve()}, "
            f"pero se encontró {type(data).__name__}."
        )

    return data


def _is_number(value: object) -> bool:
    """Comprueba que el valor sea un número, excluyendo los booleanos.

    Args:
        value: Valor a comprobar.

    Returns:
        bool: True si es un entero o un decimal real.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_positive_number(section: str, field: str, value: object) -> None:
    """Exige que un campo de configuración sea un número mayor que cero.

    Args:
        section: Nombre de la sección, para el mensaje de error.
        field: Nombre del campo, para el mensaje de error.
        value: Valor declarado.

    Raises:
        ConfigurationError: Si el valor no es un número positivo.
    """
    if not _is_number(value) or value <= 0:
        raise ConfigurationError(
            f"El campo '{field}' de la sección '{section}' del tríptico debe "
            f"ser un número mayor que cero, pero es {value!r}."
        )


def _require_positive_int(section: str, field: str, value: object) -> None:
    """Exige que un campo de configuración sea un entero mayor que cero.

    Args:
        section: Nombre de la sección, para el mensaje de error.
        field: Nombre del campo, para el mensaje de error.
        value: Valor declarado.

    Raises:
        ConfigurationError: Si el valor no es un entero positivo.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigurationError(
            f"El campo '{field}' de la sección '{section}' del tríptico debe "
            f"ser un entero mayor que cero, pero es {value!r}."
        )


def _validate_triptych_sections(data: dict) -> None:
    """Valida que estén las secciones obligatorias del tríptico.

    Args:
        data: Contenido del archivo de configuración.

    Raises:
        ConfigurationError: Si falta una sección o no es un objeto JSON.
    """
    for section in ("page", "typography", "limits", "style", "layout"):
        if section not in data:
            raise ConfigurationError(
                "La configuración del tríptico no tiene la sección "
                f"obligatoria '{section}'."
            )
        if not isinstance(data[section], dict):
            raise ConfigurationError(
                f"La sección '{section}' de la configuración del tríptico "
                f"debe ser un objeto JSON, pero es "
                f"{type(data[section]).__name__}."
            )


def _validate_triptych_page(page: dict) -> None:
    """Valida la sección 'page': geometría y pliegue de la hoja.

    Args:
        page: Sección 'page' de la configuración.

    Raises:
        ConfigurationError: Si falta una medida, el margen deja la hoja sin
                            área útil, o el pliegue es desconocido.
    """
    for field in ("width_mm", "height_mm", "margin_mm"):
        if field not in page:
            raise ConfigurationError(
                f"La sección 'page' del tríptico requiere el campo '{field}'."
            )
        _require_positive_number("page", field, page[field])

    if "columns_per_side" not in page:
        raise ConfigurationError(
            "La sección 'page' del tríptico requiere el campo "
            "'columns_per_side'."
        )
    _require_positive_int("page", "columns_per_side", page["columns_per_side"])

    sides = page.get("sides", TRIPTYCH_SIDES)
    if sides not in (1, 2):
        raise ConfigurationError(
            "El campo 'sides' de la sección 'page' del tríptico debe ser 1 o "
            f"2, pero es {sides!r}."
        )

    fold = page.get("fold", TRIPTYCH_DEFAULT_FOLD)
    if fold not in TRIPTYCH_FOLD_TYPES:
        raise ConfigurationError(
            "El campo 'fold' de la sección 'page' del tríptico debe ser uno "
            f"de {', '.join(TRIPTYCH_FOLD_TYPES)}, pero es {fold!r}."
        )

    # Un margen que se come la hoja haría imposible maquetar texto: se detecta
    # al cargar en lugar de producir un presupuesto de cero caracteres.
    usable_width = page["width_mm"] - 2 * page["margin_mm"]
    if usable_width <= 0:
        raise ConfigurationError(
            "El margen de la sección 'page' del tríptico es demasiado "
            f"grande: deja {usable_width:.1f} mm de ancho útil."
        )

    usable_height = page["height_mm"] - 2 * page["margin_mm"]
    if usable_height <= 0:
        raise ConfigurationError(
            "El margen de la sección 'page' del tríptico es demasiado "
            f"grande: deja {usable_height:.1f} mm de alto útil."
        )


def _validate_triptych_typography(typography: dict) -> None:
    """Valida la sección 'typography': familia y medidas del texto.

    Args:
        typography: Sección 'typography' de la configuración.

    Raises:
        ConfigurationError: Si falta un campo o su valor no es utilizable.
    """
    family = typography.get("family")
    if not isinstance(family, str) or not family.strip():
        raise ConfigurationError(
            "El campo 'family' de la sección 'typography' del tríptico debe "
            f"ser un texto no vacío, pero es {family!r}."
        )

    for field in ("size_pt", "char_width_em", "line_height_ratio"):
        if field not in typography:
            raise ConfigurationError(
                "La sección 'typography' del tríptico requiere el campo "
                f"'{field}'."
            )
        _require_positive_number("typography", field, typography[field])


def _validate_triptych_limits(limits: dict) -> None:
    """Valida la sección 'limits': topes de largo de cada nota.

    Args:
        limits: Sección 'limits' de la configuración.

    Raises:
        ConfigurationError: Si falta un campo o su valor no es utilizable.
    """
    if "block_max_columns" not in limits:
        raise ConfigurationError(
            "La sección 'limits' del tríptico requiere el campo "
            "'block_max_columns'."
        )
    if "body_target_chars" not in limits:
        raise ConfigurationError(
            "La sección 'limits' del tríptico requiere el campo "
            "'body_target_chars'."
        )

    _require_positive_number(
        "limits", "block_max_columns", limits["block_max_columns"]
    )
    _require_positive_int("limits", "body_target_chars", limits["body_target_chars"])


def _validate_triptych_style(style: dict) -> None:
    """Valida la sección 'style': reglas de lenguaje simple.

    Args:
        style: Sección 'style' de la configuración.

    Raises:
        ConfigurationError: Si falta un campo o su valor no es utilizable.
    """
    if "max_words_per_sentence" not in style:
        raise ConfigurationError(
            "La sección 'style' del tríptico requiere el campo "
            "'max_words_per_sentence'."
        )
    _require_positive_int(
        "style", "max_words_per_sentence", style["max_words_per_sentence"]
    )

    for field in ("acronym_allowlist", "forbidden_terms"):
        value = style.get(field, [])
        if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            raise ConfigurationError(
                f"El campo '{field}' de la sección 'style' del tríptico debe "
                f"ser una lista de textos, pero es {value!r}."
            )


def _validate_triptych_layout(layout: dict) -> None:
    """Valida la sección 'layout': paneles y bloques de cada nota.

    Args:
        layout: Sección 'layout' de la configuración.

    Raises:
        ConfigurationError: Si falta un campo o su valor no es utilizable.
    """
    for field in ("notes", "key_data_items"):
        if field not in layout:
            raise ConfigurationError(
                f"La sección 'layout' del tríptico requiere el campo '{field}'."
            )
        _require_positive_int("layout", field, layout[field])


def _validate_triptych_panel_capacity(data: dict) -> None:
    """Comprueba que las notas quepan en los paneles disponibles.

    La portada ocupa el panel 1, así que una hoja de ``sides`` caras por
    ``columns_per_side`` columnas deja ``sides * columns_per_side - 1``
    paneles para notas. Sin esta validación, una configuración podía declarar
    más notas que paneles y producir un tríptico imposible de maquetar.

    Args:
        data: Configuración completa ya validada por secciones.

    Raises:
        ConfigurationError: Si la cantidad de notas supera los paneles útiles.
    """
    page = data["page"]
    layout = data["layout"]
    sides = page.get("sides", TRIPTYCH_SIDES)
    columns = page["columns_per_side"]
    notes = layout["notes"]

    panels = sides * columns
    available = panels - 1
    if notes > available:
        raise ConfigurationError(
            f"La sección 'layout' declara {notes} notas, pero una hoja de "
            f"{panels} paneles solo deja {available} después de la portada. "
            "Ajusta 'layout.notes' o la geometría de la hoja."
        )


def load_triptych_config(path: str | Path | None = None) -> dict:
    """Carga la configuración del tríptico impreso.

    El archivo declara la geometría de la hoja (oficio), la tipografía
    monospace, los topes de largo y las reglas de lenguaje simple. Mantenerlo
    en JSON permite ajustar la medida del papel o el tope de columnas sin
    tocar código, del mismo modo que ``social_config.json`` desacopla la
    identidad visual del subsistema de RRSS.

    Args:
        path: Ruta al archivo JSON. Si es None, se usa TRIPTYCH_CONFIG_PATH.

    Returns:
        dict: Configuración completa con las claves 'page', 'typography',
              'limits', 'style', 'layout' y, opcionalmente, 'brand'.

    Raises:
        ConfigurationError: Si el archivo no existe, no es JSON válido, o no
                            tiene la estructura mínima requerida.
    """
    file_path = Path(path) if path else Path(TRIPTYCH_CONFIG_PATH)
    data = _read_triptych_config_file(file_path)

    _validate_triptych_sections(data)
    _validate_triptych_page(data["page"])
    _validate_triptych_typography(data["typography"])
    _validate_triptych_limits(data["limits"])
    _validate_triptych_style(data["style"])
    _validate_triptych_layout(data["layout"])
    _validate_triptych_panel_capacity(data)

    brand = data.get("brand")
    if brand is not None and not isinstance(brand, dict):
        raise ConfigurationError(
            "La sección 'brand' de la configuración del tríptico debe ser un "
            f"objeto JSON, pero es {type(brand).__name__}."
        )

    return data


def get_main_topics() -> list[str]:
    """Obtiene la lista de temas de interés prioritarios para la pauta.

    Lee la variable de entorno MAIN_TOPICS, que debe contener un array JSON
    de textos (con comillas dobles), por ejemplo:
        MAIN_TOPICS=["genocidio en Gaza", "Agenda de seguridad"]

    Returns:
        list[str]: Lista de temas normalizados (sin espacios sobrantes y sin
                   elementos vacíos). Vacía si la variable no está definida.

    Raises:
        ConfigurationError: Si el valor no es un array JSON válido de strings.
    """
    raw = os.environ.get("MAIN_TOPICS")
    if raw is None:
        return []

    raw = raw.strip()
    if not raw:
        return []

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(
            "La variable de entorno MAIN_TOPICS no contiene JSON válido. "
            "Debe ser un array de textos con comillas dobles, por ejemplo: "
            'MAIN_TOPICS=["genocidio en Gaza", "Agenda de seguridad"]'
        ) from exc

    if not isinstance(data, list):
        raise ConfigurationError(
            "La variable de entorno MAIN_TOPICS debe ser un array JSON de "
            f"textos, pero se encontró {type(data).__name__}."
        )

    topics: list[str] = []
    for idx, topic in enumerate(data):
        if not isinstance(topic, str):
            raise ConfigurationError(
                f"El elemento #{idx} de MAIN_TOPICS no es un texto: {topic!r}"
            )
        cleaned = topic.strip()
        if cleaned:
            topics.append(cleaned)

    return topics
