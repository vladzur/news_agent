"""Tests para el módulo de ingesta RSS y scraping."""

import time
from unittest.mock import Mock, patch

import pytest

from news_agent.rss_fetcher import FeedFetchError, fetch_all, fetch_feed
from news_agent.scraper import ScrapingError


@pytest.fixture(autouse=True)
def _mock_feed_download(monkeypatch):
    """Evita descargas reales: los tests simulan el contenido con feedparser.

    Se devuelve la propia URL en bytes para que las pruebas que enrutan por
    dominio dentro de un mock de feedparser puedan diferenciar cada feed.
    """
    monkeypatch.setattr(
        "news_agent.rss_fetcher._download_feed",
        lambda url, *args, **kwargs: str(url).encode(),
    )


# ---------------------------------------------------------------------------
# Fixtures de datos simulados de feedparser
# ---------------------------------------------------------------------------

def _make_mock_entry(title, source, summary, published_parsed, link):
    """Helper para construir un dict de entrada simulada de feedparser."""
    return {
        "title": title,
        "summary": summary,
        "published_parsed": published_parsed,
        "link": link,
    }


def _make_mock_parsed(entries, bozo=0, bozo_exception=None):
    """Helper para construir un objeto simulado como el retorno de feedparser.parse."""
    parsed = Mock()
    parsed.bozo = bozo
    parsed.bozo_exception = bozo_exception
    parsed.get.return_value = entries
    return parsed


# ---------------------------------------------------------------------------
# Tests de fetch_feed
# ---------------------------------------------------------------------------

class TestFetchFeed:
    """Pruebas para fetch_feed (obtención de un único feed)."""

    def test_returns_entries_for_valid_feed(self, monkeypatch):
        """Debe devolver los artículos parseados de un feed válido."""
        now = time.gmtime()
        mock_parsed = _make_mock_parsed(
            entries=[
                _make_mock_entry("Título 1", "", "Resumen 1", now, "https://a.com/1"),
                _make_mock_entry("Título 2", "", "Resumen 2", now, "https://a.com/2"),
            ]
        )

        with patch("feedparser.parse", return_value=mock_parsed):
            result = fetch_feed("Test Feed", "https://example.com/rss")

        assert len(result) == 2
        assert result[0]["title"] == "Título 1"
        assert result[0]["source"] == "Test Feed"
        assert result[0]["summary"] == "Resumen 1"
        assert result[0]["link"] == "https://a.com/1"

    def test_returns_empty_list_when_no_entries(self, monkeypatch):
        """Debe devolver lista vacía cuando el feed no tiene entradas."""
        mock_parsed = _make_mock_parsed(entries=[])

        with patch("feedparser.parse", return_value=mock_parsed):
            result = fetch_feed("Empty Feed", "https://example.com/rss")

        assert result == []

    def test_handles_bozo_feed_with_entries(self, monkeypatch):
        """Debe intentar extraer entradas incluso si el feed tiene errores (bozo=1)."""
        now = time.gmtime()
        mock_parsed = _make_mock_parsed(
            entries=[
                _make_mock_entry("Título", "", "Resumen", now, "https://a.com/1"),
            ],
            bozo=1,
            bozo_exception=Exception("XML malformado"),
        )

        with patch("feedparser.parse", return_value=mock_parsed):
            result = fetch_feed("Bozo Feed", "https://example.com/rss")

        # Debe devolver las entradas a pesar del bozo
        assert len(result) == 1

    def test_network_error_raises_feed_fetch_error(self, monkeypatch):
        """Debe lanzar FeedFetchError cuando feedparser lanza una excepción de red."""
        with patch("feedparser.parse", side_effect=ConnectionError("Timeout")):
            with pytest.raises(FeedFetchError, match="Test Feed"):
                fetch_feed("Test Feed", "https://example.com/rss")

    def test_entry_with_missing_fields_uses_defaults(self, monkeypatch):
        """Las entradas con campos ausentes deben usar valores por defecto."""
        mock_parsed = _make_mock_parsed(
            entries=[{"title": "  Solo título  "}],
        )

        with patch("feedparser.parse", return_value=mock_parsed):
            result = fetch_feed("Min", "https://example.com/rss")

        assert result[0]["title"] == "Solo título"
        assert result[0]["summary"] is None
        assert result[0]["published_parsed"] is None
        assert result[0]["link"] is None


# ---------------------------------------------------------------------------
# Tests de fetch_all
# ---------------------------------------------------------------------------

class TestFetchAll:
    """Pruebas para fetch_all (consolidación de múltiples feeds)."""

    FEEDS = [
        {"name": "Feed A", "url": "https://a.com/rss"},
        {"name": "Feed B", "url": "https://b.com/rss"},
    ]

    def test_consolidates_items_from_all_feeds(self, monkeypatch):
        """Debe consolidar artículos de todos los feeds exitosos."""
        now = time.gmtime()

        def mock_parse(source):
            text = source.decode() if isinstance(source, bytes) else str(source)
            if "a.com" in text:
                return _make_mock_parsed(
                    entries=[_make_mock_entry("A1", "", "SA1", now, "https://a.com/1")],
                )
            return _make_mock_parsed(
                entries=[_make_mock_entry("B1", "", "SB1", now, "https://b.com/1")],
            )

        with patch("feedparser.parse", side_effect=mock_parse):
            result = fetch_all(self.FEEDS)

        assert len(result) == 2
        assert {r["source"] for r in result} == {"Feed A", "Feed B"}

    def test_skips_failing_feed_and_continues(self, monkeypatch):
        """Si un feed falla, debe registrarlo y continuar con el siguiente."""
        now = time.gmtime()

        def mock_parse(source):
            text = source.decode() if isinstance(source, bytes) else str(source)
            if "a.com" in text:
                raise ConnectionError("Servidor caído")
            return _make_mock_parsed(
                entries=[_make_mock_entry("B1", "", "SB1", now, "https://b.com/1")],
            )

        with patch("feedparser.parse", side_effect=mock_parse):
            result = fetch_all(self.FEEDS)

        # Solo debe tener los artículos del feed B
        assert len(result) == 1
        assert result[0]["source"] == "Feed B"

    def test_all_feeds_fail_returns_empty(self, monkeypatch):
        """Si todos los feeds fallan, debe devolver lista vacía sin lanzar excepción."""
        with patch("feedparser.parse", side_effect=ConnectionError("Timeout global")):
            result = fetch_all(self.FEEDS)

        assert result == []
        assert isinstance(result, list)

    def test_handles_empty_feeds_list(self):
        """Una lista de feeds vacía debe devolver lista vacía."""
        result = fetch_all([])
        assert result == []

    # -------------------------------------------------------------------
    # Tests de despacho por método (scraping vs RSS)
    # -------------------------------------------------------------------

    def test_dispatches_to_scrape_feed_when_method_scraping(self):
        """Un feed con method='scraping' debe delegar en scrape_feed."""
        feeds = [
            {"name": "Feed Scraping", "url": "https://x.com",
             "method": "scraping",
             "selectors": {"article": ".a", "title": "h2"}},
        ]

        mock_item = {
            "title": "Título scrapeado",
            "source": "Feed Scraping",
            "summary": None,
            "published_parsed": None,
            "link": "https://x.com/1",
        }

        with patch("news_agent.rss_fetcher.scrape_feed",
                   return_value=[mock_item]) as mock_scrape:
            result = fetch_all(feeds)

        assert len(result) == 1
        assert result[0]["title"] == "Título scrapeado"
        assert result[0]["source"] == "Feed Scraping"
        mock_scrape.assert_called_once_with(
            "Feed Scraping", "https://x.com", feeds[0]
        )

    def test_dispatches_to_fetch_feed_when_no_method(self):
        """Un feed sin 'method' debe usar RSS (comportamiento por defecto)."""
        now = time.gmtime()
        mock_parsed = _make_mock_parsed(
            entries=[
                _make_mock_entry("Título RSS", "", "Resumen", now, "https://a.com/1"),
            ],
        )

        feeds = [{"name": "Feed RSS", "url": "https://a.com/rss"}]

        with patch("feedparser.parse", return_value=mock_parsed):
            result = fetch_all(feeds)

        assert len(result) == 1
        assert result[0]["title"] == "Título RSS"

    def test_dispatches_to_fetch_feed_when_method_rss(self):
        """Un feed con method='rss' explícito debe usar feedparser."""
        now = time.gmtime()
        mock_parsed = _make_mock_parsed(
            entries=[
                _make_mock_entry("Título RSS", "", "Resumen", now, "https://a.com/1"),
            ],
        )

        feeds = [{"name": "Feed RSS", "url": "https://a.com/rss", "method": "rss"}]

        with patch("feedparser.parse", return_value=mock_parsed):
            result = fetch_all(feeds)

        assert len(result) == 1

    def test_handles_scrape_error_gracefully(self):
        """Si scrape_feed lanza ScrapingError, debe loguear y continuar."""
        feeds = [
            {"name": "Feed Scraping", "url": "https://x.com",
             "method": "scraping",
             "selectors": {"article": ".a", "title": "h2"}},
            {"name": "Feed RSS", "url": "https://b.com/rss"},
        ]

        now = time.gmtime()
        mock_parsed = _make_mock_parsed(
            entries=[
                _make_mock_entry("Título B", "", "Resumen B", now, "https://b.com/1"),
            ],
        )

        with patch("news_agent.rss_fetcher.scrape_feed",
                   side_effect=ScrapingError("Feed Scraping", "Timeout")):
            with patch("feedparser.parse", return_value=mock_parsed):
                result = fetch_all(feeds)

        # Debe continuar con el feed RSS después del fallo del scraping
        assert len(result) == 1
        assert result[0]["source"] == "Feed RSS"

    def test_combined_rss_and_scraping_feeds(self):
        """Debe consolidar artículos de feeds RSS y scraping en una sola lista."""
        now = time.gmtime()
        mock_parsed = _make_mock_parsed(
            entries=[
                _make_mock_entry("Título RSS", "", "R1", now, "https://a.com/1"),
            ],
        )

        mock_scraped = [
            {
                "title": "Título Scraping",
                "source": "Feed Scraping",
                "summary": "S1",
                "published_parsed": now,
                "link": "https://x.com/1",
            },
        ]

        feeds = [
            {"name": "Feed RSS", "url": "https://a.com/rss"},
            {"name": "Feed Scraping", "url": "https://x.com",
             "method": "scraping",
             "selectors": {"article": ".a", "title": "h2"}},
        ]

        with patch("feedparser.parse", return_value=mock_parsed):
            with patch("news_agent.rss_fetcher.scrape_feed",
                       return_value=mock_scraped) as mock_scrape:
                result = fetch_all(feeds)

        assert len(result) == 2
        sources = {r["source"] for r in result}
        assert sources == {"Feed RSS", "Feed Scraping"}


# ---------------------------------------------------------------------------
# Tests de extracción ampliada de entradas RSS
# ---------------------------------------------------------------------------

class TestFetchFeedMetadata:
    """Pruebas de los metadatos extraídos de cada entrada del feed."""

    def test_uses_updated_parsed_when_published_is_missing(self):
        """Un feed sin published debe usar updated como fecha de publicación."""
        updated = time.gmtime(1_700_000_000)
        entry = {
            "title": "Nota actualizada",
            "summary": "Resumen",
            "updated_parsed": updated,
            "link": "https://a.com/1",
        }
        parsed = _make_mock_parsed(entries=[entry])

        with patch("feedparser.parse", return_value=parsed):
            result = fetch_feed("Medio", "https://a.com/rss")

        assert result[0]["published_parsed"] == updated

    def test_uses_long_feed_content_as_full_content(self):
        """Si el feed trae el texto completo, debe conservarlo para el pipeline."""
        entry = {
            "title": "Nota completa",
            "summary": "Resumen corto.",
            "content": [{"value": "<p>Texto completo mucho más largo.</p>"}],
            "published_parsed": time.gmtime(),
            "link": "https://a.com/1",
        }
        parsed = _make_mock_parsed(entries=[entry])

        with patch("feedparser.parse", return_value=parsed):
            result = fetch_feed("Medio", "https://a.com/rss")

        assert result[0]["full_content"] == "<p>Texto completo mucho más largo.</p>"
        assert result[0]["summary"] == "Resumen corto."

    def test_keeps_summary_when_feed_content_is_shorter(self):
        """Si el contenido del feed es más corto que el resumen, no lo reemplaza."""
        entry = {
            "title": "Nota",
            "summary": "Resumen amplio y detallado de la noticia.",
            "content": [{"value": "Corto"}],
            "published_parsed": time.gmtime(),
            "link": "https://a.com/1",
        }
        parsed = _make_mock_parsed(entries=[entry])

        with patch("feedparser.parse", return_value=parsed):
            result = fetch_feed("Medio", "https://a.com/rss")

        assert result[0]["full_content"] is None

    def test_extracts_categories_from_tags(self):
        """Las etiquetas del feed deben viajar al pipeline para filtrar secciones."""
        entry = {
            "title": "Nota de deporte",
            "summary": "Resumen",
            "published_parsed": time.gmtime(),
            "link": "https://a.com/1",
            "tags": [{"term": "Deportes"}, {"term": "Fútbol"}],
        }
        parsed = _make_mock_parsed(entries=[entry])

        with patch("feedparser.parse", return_value=parsed):
            result = fetch_feed("Medio", "https://a.com/rss")

        assert result[0]["categories"] == ["Deportes", "Fútbol"]

    def test_skips_entries_without_title(self):
        """Una entrada sin título no debe consumir un lugar de la pauta."""
        entries = [
            {"title": "   ", "summary": "Sin título", "link": "https://a.com/1"},
            {"title": "Con título", "summary": "Resumen", "link": "https://a.com/2"},
        ]
        parsed = _make_mock_parsed(entries=entries)

        with patch("feedparser.parse", return_value=parsed):
            result = fetch_feed("Medio", "https://a.com/rss")

        assert [item["title"] for item in result] == ["Con título"]

    def test_raises_feed_error_when_download_and_direct_parse_fail(self):
        """Si falla la descarga HTTP y la lectura directa, debe informarse el error."""
        import requests

        with (
            patch(
                "news_agent.rss_fetcher._download_feed",
                side_effect=requests.RequestException("sin red"),
            ),
            patch("feedparser.parse", side_effect=ConnectionError("caído")),
        ):
            with pytest.raises(FeedFetchError, match="Medio"):
                fetch_feed("Medio", "https://a.com/rss")


# ---------------------------------------------------------------------------
# Tests de selección de fuentes en fetch_all
# ---------------------------------------------------------------------------

class TestFetchAllSelection:
    """Pruebas de filtros, cupos, prioridad y deduplicación por fuente."""

    def test_skips_disabled_feeds(self):
        """Una fuente con enabled=false no debe consultarse."""
        feeds = [
            {"name": "Activa", "url": "https://a.com/rss", "enabled": True},
            {"name": "Apagada", "url": "https://b.com/rss", "enabled": False},
        ]
        item = {
            "title": "Nota activa",
            "source": "Activa",
            "summary": "Resumen",
            "published_parsed": time.gmtime(),
            "link": "https://a.com/1",
        }

        with patch(
            "news_agent.rss_fetcher.fetch_feed", return_value=[item]
        ) as mock_fetch:
            result = fetch_all(feeds)

        assert len(result) == 1
        mock_fetch.assert_called_once()

    def test_caps_items_per_feed_using_most_recent(self):
        """El cupo debe priorizar los artículos más recientes del medio."""
        now = time.gmtime()
        old = time.gmtime(1_600_000_000)
        items = [
            {
                "title": f"Nota {index}",
                "source": "Medio",
                "summary": "Resumen",
                "published_parsed": old if index < 2 else now,
                "link": f"https://a.com/{index}",
            }
            for index in range(4)
        ]
        feeds = [
            {"name": "Medio", "url": "https://a.com/rss", "max_items": 2}
        ]

        with patch("news_agent.rss_fetcher.fetch_feed", return_value=items):
            result = fetch_all(feeds)

        assert len(result) == 2
        assert {item["title"] for item in result} == {"Nota 2", "Nota 3"}

    def test_keeps_higher_priority_source_on_duplicate_link(self):
        """Si dos fuentes publican el mismo enlace, conserva la de mayor prioridad."""
        now = time.gmtime()
        duplicate = {
            "title": "Misma noticia",
            "summary": "Resumen",
            "published_parsed": now,
            "link": "https://noticias.cl/1",
        }
        feeds = [
            {"name": "Nacional", "url": "https://b.com/rss", "priority": 1},
            {"name": "Local", "url": "https://a.com/rss", "priority": 3},
        ]

        def fake_fetch(name, url, feed):
            return [dict(duplicate, source=name)]

        with patch("news_agent.rss_fetcher.fetch_feed", side_effect=fake_fetch):
            result = fetch_all(feeds)

        assert len(result) == 1
        assert result[0]["source"] == "Local"

    def test_filters_noise_sections_before_consolidating(self):
        """Las etiquetas de secciones excluidas deben descartarse por fuente."""
        now = time.gmtime()
        items = [
            {
                "title": "Partido de fútbol",
                "source": "Diario",
                "summary": "Resumen",
                "published_parsed": now,
                "link": "https://a.com/deporte",
                "categories": ["El Deportivo"],
            },
            {
                "title": "Noticia política",
                "source": "Diario",
                "summary": "Resumen",
                "published_parsed": now,
                "link": "https://a.com/politica",
                "categories": ["Política"],
            },
        ]
        feeds = [{"name": "Diario", "url": "https://a.com/rss"}]

        with patch("news_agent.rss_fetcher.fetch_feed", return_value=items):
            result = fetch_all(feeds)

        assert [item["title"] for item in result] == ["Noticia política"]

    def test_marks_scope_and_priority_in_items(self):
        """Los artículos deben conservar el ámbito y la prioridad de su fuente."""
        item = {
            "title": "Nota local",
            "source": "Local",
            "summary": "Resumen",
            "published_parsed": time.gmtime(),
            "link": "https://a.com/1",
        }
        feeds = [
            {
                "name": "Local",
                "url": "https://a.com/rss",
                "scope": "LOCAL",
                "priority": 3,
            }
        ]

        with patch("news_agent.rss_fetcher.fetch_feed", return_value=[item]):
            result = fetch_all(feeds)

        assert result[0]["scope"] == "local"
        assert result[0]["priority"] == 3
