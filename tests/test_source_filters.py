"""Tests para la selección determinista de noticias por fuente."""

import time

from news_agent.config import DEFAULT_MAX_ITEMS_PER_FEED
from news_agent.source_filters import (
    cap_items,
    dedupe_items,
    normalize_text,
    prepare_feed_items,
    should_keep_item,
)


def _item(title, link, category=None, hours_ago=1, summary="Resumen"):
    """Construye un artículo de prueba con fecha reciente."""
    return {
        "title": title,
        "source": "Medio",
        "summary": summary,
        "link": link,
        "categories": [category] if category else [],
        "published_parsed": time.gmtime(time.time() - hours_ago * 3600),
    }


class TestNormalizeText:
    """Pruebas de normalización para comparar secciones y palabras clave."""

    def test_removes_accents_and_lowercases(self):
        assert normalize_text("  El Deportivo  ") == "el deportivo"
        assert normalize_text("Espectáculos") == "espectaculos"

    def test_handles_none(self):
        assert normalize_text(None) == ""


class TestSectionFilter:
    """Pruebas de exclusión por secciones declaradas en el feed."""

    def test_drops_default_sports_section(self):
        item = _item("Partido", "https://a.com/1", category="El Deportivo")
        assert should_keep_item(item, {}) is False

    def test_drops_accented_configured_section(self):
        item = _item("Obra", "https://a.com/1", category="Espectáculos")
        assert should_keep_item(item, {}) is False

    def test_keeps_editorial_section(self):
        item = _item("Noticia", "https://a.com/1", category="Política")
        assert should_keep_item(item, {}) is True

    def test_drops_source_specific_section(self):
        item = _item("Nota", "https://a.com/1", category="Paula")
        assert should_keep_item(item, {"exclude_sections": ["Paula"]}) is False

    def test_keeps_section_not_in_config(self):
        item = _item("Nota", "https://a.com/1", category="Cultura")
        assert should_keep_item(item, {"exclude_sections": ["Paula"]}) is True


class TestKeywordFilter:
    """Pruebas de exclusión por palabras clave del título o resumen."""

    def test_drops_item_matching_excluded_keyword(self):
        item = _item(
            "SQM busca trabajadores en Chile",
            "https://a.com/1",
            summary="Vacantes disponibles.",
        )
        feed = {"exclude_keywords": ["busca trabajadores"]}
        assert should_keep_item(item, feed) is False

    def test_matches_keyword_without_accents(self):
        item = _item("Pronostico del tiempo", "https://a.com/1")
        feed = {"exclude_keywords": ["pronóstico"]}
        assert should_keep_item(item, feed) is False

    def test_keeps_item_without_excluded_keyword(self):
        item = _item("Trabajadores marchan en Temuco", "https://a.com/1")
        feed = {"exclude_keywords": ["busca trabajadores"]}
        assert should_keep_item(item, feed) is True


class TestDedupeAndCap:
    """Pruebas de duplicados y cupo por medio."""

    def test_deduplicates_same_link_with_different_scheme_and_www(self):
        items = [
            _item("Nota", "https://www.medio.cl/nota/"),
            _item("Nota repetida", "http://medio.cl/nota"),
        ]
        result = dedupe_items(items)
        assert len(result) == 1
        assert result[0]["title"] == "Nota"

    def test_keeps_different_links(self):
        items = [
            _item("Una", "https://medio.cl/nota-1"),
            _item("Dos", "https://medio.cl/nota-2"),
        ]
        assert len(dedupe_items(items)) == 2

    def test_caps_to_most_recent_items(self):
        items = [
            _item("Vieja", "https://a.com/1", hours_ago=48),
            _item("Reciente", "https://a.com/2", hours_ago=1),
            _item("Media", "https://a.com/3", hours_ago=10),
        ]
        result = cap_items(items, max_items=2)
        assert [item["title"] for item in result] == ["Reciente", "Media"]

    def test_uses_default_cap_when_missing(self):
        items = [
            _item(f"Nota {index}", f"https://a.com/{index}", hours_ago=index)
            for index in range(DEFAULT_MAX_ITEMS_PER_FEED + 5)
        ]
        result = cap_items(items, max_items=None)
        assert len(result) == DEFAULT_MAX_ITEMS_PER_FEED

    def test_cap_does_not_mutate_original_list(self):
        items = [
            _item("Vieja", "https://a.com/1", hours_ago=48),
            _item("Reciente", "https://a.com/2", hours_ago=1),
        ]
        cap_items(items, max_items=1)
        assert len(items) == 2


class TestPrepareFeedItems:
    """Pruebas del flujo completo de selección de una fuente."""

    def test_filters_dedupes_and_caps_in_one_pass(self):
        items = [
            _item("Deporte", "https://a.com/1", category="Deportes"),
            _item("Nota", "https://a.com/2", hours_ago=48),
            _item("Nota repetida", "https://a.com/2", hours_ago=1),
            _item("Reciente", "https://a.com/3", hours_ago=1),
        ]
        feed = {"max_items": 1}

        result = prepare_feed_items(items, feed)

        assert len(result) == 1
        assert result[0]["title"] == "Reciente"

    def test_dedupe_before_cap_preserves_unique_item(self):
        items = [
            _item("Repetida", "https://a.com/1", hours_ago=1),
            _item("Repetida bis", "https://a.com/1", hours_ago=2),
            _item("Única", "https://a.com/2", hours_ago=3),
        ]
        result = prepare_feed_items(items, {"max_items": 2})
        assert [item["title"] for item in result] == ["Repetida", "Única"]
