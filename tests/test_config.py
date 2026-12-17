"""Tests para el módulo de configuración."""

import json
import os
from pathlib import Path

import pytest

from news_agent.config import (
    NUM_PROPOSALS,
    PAUTA_MAX_TOKENS,
    PAUTA_REASONING_EFFORT,
    ConfigurationError,
    get_api_key,
    get_main_topics,
    load_rss_feeds,
)


def test_num_proposals_constant():
    """Debe definir 5 propuestas por pauta (3 nacionales + 2 internacionales)."""
    assert NUM_PROPOSALS == 5


def test_pauta_max_tokens_constant():
    """El presupuesto de la pauta debe cubrir razonamiento + cinco propuestas."""
    assert PAUTA_MAX_TOKENS == 65536


def test_pauta_reasoning_effort_constant():
    """La pauta mantiene razonamiento alto; el corte se evita con el presupuesto."""
    assert PAUTA_REASONING_EFFORT == "high"



class TestGetApiKey:
    """Pruebas para la función get_api_key."""

    def test_raises_when_env_var_not_set(self, monkeypatch):
        """Debe lanzar ConfigurationError si DEEPSEEK_API_KEY no existe."""
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        # Aseguramos que la variable no exista
        if "DEEPSEEK_API_KEY" in os.environ:
            del os.environ["DEEPSEEK_API_KEY"]

        with pytest.raises(ConfigurationError, match="DEEPSEEK_API_KEY"):
            get_api_key()

    def test_returns_key_when_env_var_is_set(self, monkeypatch):
        """Debe devolver la clave cuando la variable de entorno está definida."""
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-key-123")
        assert get_api_key() == "sk-test-key-123"

    def test_raises_when_key_is_empty_string(self, monkeypatch):
        """Debe lanzar ConfigurationError si la variable está vacía."""
        monkeypatch.setenv("DEEPSEEK_API_KEY", "")
        with pytest.raises(ConfigurationError, match="DEEPSEEK_API_KEY"):
            get_api_key()


class TestLoadRssFeeds:
    """Pruebas para la función load_rss_feeds."""

    def test_loads_valid_feeds_file(self, tmp_path):
        """Debe cargar correctamente un archivo JSON válido con feeds."""
        feeds = [
            {"name": "Medio Uno", "url": "https://example.com/rss"},
            {"name": "Medio Dos", "url": "https://other.com/feed.xml"},
        ]
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        result = load_rss_feeds(str(file_path))
        assert result == feeds
        assert len(result) == 2

    def test_raises_when_file_not_found(self, tmp_path):
        """Debe lanzar ConfigurationError si el archivo no existe."""
        missing = tmp_path / "no_existe.json"
        with pytest.raises(ConfigurationError, match="no encontrado"):
            load_rss_feeds(str(missing))

    def test_raises_when_file_not_valid_json(self, tmp_path):
        """Debe lanzar ConfigurationError si el archivo no es JSON válido."""
        file_path = tmp_path / "bad.json"
        file_path.write_text("esto no es json{{{", encoding="utf-8")

        with pytest.raises(ConfigurationError, match="JSON válido"):
            load_rss_feeds(str(file_path))

    def test_raises_when_not_a_list(self, tmp_path):
        """Debe lanzar ConfigurationError si el contenido no es una lista."""
        file_path = tmp_path / "obj.json"
        file_path.write_text('{"name": "no soy lista"}', encoding="utf-8")

        with pytest.raises(ConfigurationError, match="lista"):
            load_rss_feeds(str(file_path))

    def test_raises_when_entry_missing_name(self, tmp_path):
        """Debe lanzar ConfigurationError si una entrada no tiene 'name'."""
        feeds = [{"url": "https://example.com/rss"}]
        file_path = tmp_path / "nofield.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        with pytest.raises(ConfigurationError, match="'name'"):
            load_rss_feeds(str(file_path))

    def test_raises_when_entry_missing_url(self, tmp_path):
        """Debe lanzar ConfigurationError si una entrada no tiene 'url'."""
        feeds = [{"name": "Medio Uno"}]
        file_path = tmp_path / "nofield.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        with pytest.raises(ConfigurationError, match="'url'"):
            load_rss_feeds(str(file_path))

    def test_raises_when_entry_not_a_dict(self, tmp_path):
        """Debe lanzar ConfigurationError si una entrada no es un dict."""
        feeds = ["soy un string, no un dict"]
        file_path = tmp_path / "badentry.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        with pytest.raises(ConfigurationError, match="no es un diccionario"):
            load_rss_feeds(str(file_path))

    def test_empty_feeds_list_is_valid(self, tmp_path):
        """Una lista vacía de feeds debe ser válida."""
        file_path = tmp_path / "empty.json"
        file_path.write_text("[]", encoding="utf-8")

        result = load_rss_feeds(str(file_path))
        assert result == []

    # -------------------------------------------------------------------
    # Tests de validación de configuración de scraping
    # -------------------------------------------------------------------

    def test_scraping_method_requires_selectors(self, tmp_path):
        """Un feed con method='scraping' sin 'selectors' debe lanzar error."""
        feeds = [
            {"name": "Medio", "url": "https://x.com", "method": "scraping"},
        ]
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        with pytest.raises(ConfigurationError, match="selectors"):
            load_rss_feeds(str(file_path))

    def test_scraping_method_requires_selectors_article(self, tmp_path):
        """Un feed scraping sin 'article' en selectors debe lanzar error."""
        feeds = [
            {
                "name": "Medio",
                "url": "https://x.com",
                "method": "scraping",
                "selectors": {"title": "h2"},
            },
        ]
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        with pytest.raises(ConfigurationError, match="'article'"):
            load_rss_feeds(str(file_path))

    def test_scraping_method_requires_selectors_title(self, tmp_path):
        """Un feed scraping sin 'title' en selectors debe lanzar error."""
        feeds = [
            {
                "name": "Medio",
                "url": "https://x.com",
                "method": "scraping",
                "selectors": {"article": ".card"},
            },
        ]
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        with pytest.raises(ConfigurationError, match="'title'"):
            load_rss_feeds(str(file_path))

    def test_scraping_method_with_valid_selectors_passes(self, tmp_path):
        """Un feed scraping con selectors válidos debe cargar sin error."""
        feeds = [
            {
                "name": "Medio",
                "url": "https://x.com",
                "method": "scraping",
                "selectors": {"article": ".card", "title": "h2"},
            },
        ]
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        result = load_rss_feeds(str(file_path))
        assert len(result) == 1
        assert result[0]["method"] == "scraping"

    def test_selectors_must_be_dict_when_scraping(self, tmp_path):
        """Si 'selectors' no es un dict, debe lanzar ConfigurationError."""
        feeds = [
            {
                "name": "Medio",
                "url": "https://x.com",
                "method": "scraping",
                "selectors": "no soy un dict",
            },
        ]
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        with pytest.raises(ConfigurationError, match="diccionario"):
            load_rss_feeds(str(file_path))

    def test_unknown_method_does_not_raise(self, tmp_path):
        """Un método desconocido debe advertir pero no lanzar error."""
        feeds = [
            {
                "name": "Medio",
                "url": "https://x.com",
                "method": "metodo_futuro",
            },
        ]
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        # No debe lanzar error (compatibilidad hacia adelante)
        result = load_rss_feeds(str(file_path))
        assert len(result) == 1

    def test_feed_without_method_loads_normally(self, tmp_path):
        """Un feed sin 'method' debe cargar sin error (RSS por defecto)."""
        feeds = [
            {"name": "Medio", "url": "https://x.com/rss"},
        ]
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")

        result = load_rss_feeds(str(file_path))
        assert len(result) == 1
        # Compatibilidad hacia atrás: sin cambios en el dict retornado
        assert result[0]["name"] == "Medio"


class TestGetMainTopics:
    """Pruebas para la función get_main_topics."""

    def test_returns_empty_list_when_not_set(self, monkeypatch):
        """Debe devolver lista vacía si MAIN_TOPICS no está definida."""
        monkeypatch.delenv("MAIN_TOPICS", raising=False)
        assert get_main_topics() == []

    def test_returns_empty_list_when_blank(self, monkeypatch):
        """Debe devolver lista vacía si MAIN_TOPICS está vacía o en blanco."""
        monkeypatch.setenv("MAIN_TOPICS", "   ")
        assert get_main_topics() == []

    def test_parses_json_array(self, monkeypatch):
        """Debe parsear un array JSON válido de textos."""
        monkeypatch.setenv(
            "MAIN_TOPICS",
            '["genocidio en Gaza", "Agenda de seguridad", "Retrocesos laborales"]',
        )
        assert get_main_topics() == [
            "genocidio en Gaza",
            "Agenda de seguridad",
            "Retrocesos laborales",
        ]

    def test_strips_whitespace_and_drops_empty(self, monkeypatch):
        """Debe normalizar espacios y descartar elementos vacíos."""
        monkeypatch.setenv(
            "MAIN_TOPICS", '["  Tema uno  ", "", "   ", "Tema dos"]'
        )
        assert get_main_topics() == ["Tema uno", "Tema dos"]

    def test_raises_on_invalid_json(self, monkeypatch):
        """Debe lanzar ConfigurationError si el JSON es inválido."""
        monkeypatch.setenv("MAIN_TOPICS", "[genocidio en Gaza]")
        with pytest.raises(ConfigurationError, match="JSON válido"):
            get_main_topics()

    def test_raises_when_not_a_list(self, monkeypatch):
        """Debe lanzar ConfigurationError si el valor no es una lista."""
        monkeypatch.setenv("MAIN_TOPICS", '{"tema": "Gaza"}')
        with pytest.raises(ConfigurationError, match="array JSON"):
            get_main_topics()

    def test_raises_when_element_not_string(self, monkeypatch):
        """Debe lanzar ConfigurationError si algún elemento no es string."""
        monkeypatch.setenv("MAIN_TOPICS", '["Gaza", 123]')
        with pytest.raises(ConfigurationError, match="no es un texto"):
            get_main_topics()


class TestLoadRssFeedsMetadata:
    """Pruebas de validación de los metadatos de selección de fuentes."""

    def _load(self, tmp_path, feeds):
        file_path = tmp_path / "feeds.json"
        file_path.write_text(json.dumps(feeds), encoding="utf-8")
        return load_rss_feeds(str(file_path))

    def test_accepts_valid_metadata(self, tmp_path):
        """Una fuente con ámbito, prioridad, cupo y filtros debe cargar bien."""
        feeds = [
            {
                "name": "Local",
                "url": "https://local.cl/feed",
                "scope": "local",
                "priority": 3,
                "max_items": 20,
                "enabled": True,
                "exclude_sections": ["Deportes"],
                "exclude_keywords": ["pronóstico"],
            }
        ]
        result = self._load(tmp_path, feeds)
        assert result[0]["scope"] == "local"
        assert result[0]["max_items"] == 20

    def test_rejects_unknown_scope(self, tmp_path):
        """Un ámbito fuera del catálogo debe informarse al cargar."""
        feeds = [
            {"name": "Medio", "url": "https://x.com", "scope": "planetario"}
        ]
        with pytest.raises(ConfigurationError, match="scope inválido"):
            self._load(tmp_path, feeds)

    def test_rejects_non_boolean_enabled(self, tmp_path):
        """enabled debe ser booleano para evitar falsos activados."""
        feeds = [{"name": "Medio", "url": "https://x.com", "enabled": "no"}]
        with pytest.raises(ConfigurationError, match="enabled"):
            self._load(tmp_path, feeds)

    def test_rejects_negative_priority(self, tmp_path):
        """La prioridad no puede ser negativa."""
        feeds = [{"name": "Medio", "url": "https://x.com", "priority": -1}]
        with pytest.raises(ConfigurationError, match="priority"):
            self._load(tmp_path, feeds)

    def test_rejects_non_positive_max_items(self, tmp_path):
        """El cupo debe ser positivo; cero no tiene sentido como límite."""
        feeds = [{"name": "Medio", "url": "https://x.com", "max_items": 0}]
        with pytest.raises(ConfigurationError, match="max_items"):
            self._load(tmp_path, feeds)

    def test_rejects_non_list_exclude_sections(self, tmp_path):
        """exclude_sections debe ser una lista de textos."""
        feeds = [
            {
                "name": "Medio",
                "url": "https://x.com",
                "exclude_sections": "Deportes",
            }
        ]
        with pytest.raises(ConfigurationError, match="exclude_sections"):
            self._load(tmp_path, feeds)

    def test_rejects_non_string_exclude_keyword(self, tmp_path):
        """exclude_keywords no debe aceptar números dentro de la lista."""
        feeds = [
            {
                "name": "Medio",
                "url": "https://x.com",
                "exclude_keywords": ["pronóstico", 3],
            }
        ]
        with pytest.raises(ConfigurationError, match="exclude_keywords"):
            self._load(tmp_path, feeds)
