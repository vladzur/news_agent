"""Selección determinista de noticias por fuente.

Aplica los filtros declarados en el catálogo de fuentes antes de que el
material llegue al modelo: descarta secciones y palabras clave ajenas al foco
editorial, elimina duplicados y limita el volumen por medio.

Las reglas son deliberadamente conservadoras: solo eliminan aquello que la
propia fuente etiqueta como deporte, espectáculo o aviso, y lo que el catálogo
declara explícitamente como ruido. La decisión editorial final sigue en manos
del modelo y de la revisión humana.
"""

from __future__ import annotations

import unicodedata
from typing import Any
from urllib.parse import urlsplit

from .config import DEFAULT_EXCLUDED_SECTIONS, DEFAULT_MAX_ITEMS_PER_FEED


def normalize_text(value: Any) -> str:
    """Normaliza un texto para comparaciones sin mayúsculas ni tildes.

    Args:
        value: Texto o valor convertible a texto.

    Returns:
        str: Texto en minúsculas, sin diacríticos y con espacios colapsados.
    """
    if value is None:
        return ""

    decomposed = unicodedata.normalize("NFKD", str(value))
    without_accents = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return " ".join(without_accents.lower().split())


def _excluded_sections(feed_config: dict[str, Any] | None) -> set[str]:
    """Construye el conjunto normalizado de secciones a excluir."""
    configured = (feed_config or {}).get("exclude_sections") or []
    return {
        normalized
        for section in (*DEFAULT_EXCLUDED_SECTIONS, *configured)
        if (normalized := normalize_text(section))
    }


def _excluded_keywords(feed_config: dict[str, Any] | None) -> list[str]:
    """Construye la lista normalizada de palabras clave a excluir."""
    configured = (feed_config or {}).get("exclude_keywords") or []
    return [
        normalized
        for keyword in configured
        if (normalized := normalize_text(keyword))
    ]


def _item_categories(item: dict[str, Any]) -> set[str]:
    """Devuelve las etiquetas normalizadas de un artículo."""
    categories = item.get("categories") or []
    return {
        normalized
        for category in categories
        if (normalized := normalize_text(category))
    }


def should_keep_item(
    item: dict[str, Any],
    feed_config: dict[str, Any] | None,
) -> bool:
    """Determina si un artículo pasa los filtros de su fuente.

    Args:
        item: Artículo extraído del feed.
        feed_config: Configuración de la fuente que lo produjo.

    Returns:
        bool: True si el artículo debe conservarse.
    """
    if _item_categories(item) & _excluded_sections(feed_config):
        return False

    haystack = normalize_text(
        f"{item.get('title', '')} {item.get('summary') or ''}"
    )
    keywords = _excluded_keywords(feed_config)
    return not any(keyword in haystack for keyword in keywords)


def filter_feed_items(
    items: list[dict[str, Any]],
    feed_config: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Filtra el ruido declarado por una fuente.

    Args:
        items: Artículos extraídos de la fuente.
        feed_config: Configuración de la fuente.

    Returns:
        list[dict]: Artículos que superan los filtros de sección y palabra clave.
    """
    return [item for item in items if should_keep_item(item, feed_config)]


def _canonical_link(link: str | None) -> str | None:
    """Construye una clave de URL que ignora esquema, www y barra final."""
    if not link:
        return None

    parsed = urlsplit(link.strip())
    if not parsed.netloc:
        return link.strip().lower().rstrip("/")

    netloc = parsed.netloc.lower().removeprefix("www.")

    return f"{netloc}{parsed.path.rstrip('/')}?{parsed.query}"


def _dedupe_key(item: dict[str, Any]) -> str:
    """Genera la clave de deduplicación de un artículo."""
    link_key = _canonical_link(item.get("link"))
    if link_key:
        return link_key
    return (
        f"{normalize_text(item.get('source', ''))}|"
        f"{normalize_text(item.get('title', ''))}"
    )


def dedupe_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Elimina artículos repetidos conservando la primera aparición.

    La repetición más común ocurre cuando dos ediciones del mismo medio
    publican el mismo feed o cuando una entrada se repite dentro del feed.

    Args:
        items: Artículos en el orden en que se quieren conservar.

    Returns:
        list[dict]: Artículos sin duplicados por URL canónica.
    """
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []

    for item in items:
        key = _dedupe_key(item)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)

    return unique


def _date_key(item: dict[str, Any]) -> tuple[int, tuple[int, ...]]:
    """Genera una clave de orden descendente por fecha de publicación."""
    published = item.get("published_parsed")
    if published is None:
        return (0, ())
    try:
        return (1, tuple(published))
    except TypeError:
        return (0, ())


def sort_items_by_date(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ordena los artículos del más reciente al más antiguo.

    Los artículos sin fecha quedan al final. Si el feed ya viene ordenado, el
    orden se conserva entre elementos con la misma fecha.
    """
    return sorted(items, key=_date_key, reverse=True)


def cap_items(
    items: list[dict[str, Any]],
    max_items: int | None = None,
) -> list[dict[str, Any]]:
    """Limita la cantidad de artículos de una fuente.

    Args:
        items: Artículos de la fuente.
        max_items: Cupo declarado en el catálogo. None usa el cupo por defecto.

    Returns:
        list[dict]: Los artículos más recientes, hasta el cupo.
    """
    limit = DEFAULT_MAX_ITEMS_PER_FEED if max_items is None else max_items
    if limit <= 0:
        return list(items)
    return sort_items_by_date(items)[:limit]


def prepare_feed_items(
    items: list[dict[str, Any]],
    feed_config: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Aplica filtros, deduplicación y cupo a los artículos de una fuente.

    La deduplicación se hace antes del cupo para que una entrada repetida no
    consuma un lugar reservado a una noticia distinta.

    Args:
        items: Artículos extraídos de la fuente.
        feed_config: Configuración de la fuente.

    Returns:
        list[dict]: Artículos listos para consolidar en el pipeline.
    """
    filtered = filter_feed_items(items, feed_config)
    unique = dedupe_items(filtered)
    return cap_items(unique, (feed_config or {}).get("max_items"))
