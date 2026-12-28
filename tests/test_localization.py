import json
import re
from datetime import date
from importlib import import_module

import pytest
from fastapi.testclient import TestClient

from biodynamic_calendar import BiodynamicConfig
from biodynamic_calendar.summary_messages import SummaryMessage, SummaryValue
from biodynamic_calendar_app.config_store import ConfigStore, DetectedLocation
from biodynamic_calendar_app.localization import CATALOG_PATH, CATALOGS, DisplayLocale, resolve_display_locale
from biodynamic_calendar_app.speech import _apple_voice, _espeak_language


app_module = import_module("biodynamic_calendar_app.app")


@pytest.mark.parametrize(("header", "language", "region"), [
    ("en;q=0.5, fr-FR;q=0.9", "fr-CA", "fr-FR"),
    ("es;q=0.8, fr-CA;q=0.8", "es-419", "es-419"),
    ("ES-mx", "es-419", "es-MX"),
    ("de-CH, fr-CA;q=0.8", "de-DE", "de-CH"),
    ("nl-BE", "nl-NL", "nl-BE"),
    ("ar-EG", "ar", "ar-EG"),
    ("pt-PT", "pt-BR", "pt-PT"),
    ("zh-Hans", "zh-Hans-CN", "zh-Hans"),
    ("zh-SG", "zh-Hans-CN", "zh-SG"),
    ("zh-TW", "en-US", "zh-TW"),
    ("zh-Hant", "en-US", "zh-Hant"),
    ("sv-SE, fr;q=0.9", "en-US", "sv-SE"),
    ("zh-Hant-TW", "en-US", "zh-Hant-TW"),
    ("*, fr;q=0, es-MX;q=1.5, fr--CA", "en-US", "en-US"),
    ("en-GB", "en-US", "en-GB"),
])
def test_system_resolves_language_and_region(header, language, region):
    assert resolve_display_locale("system", header) == DisplayLocale(language, region)
    assert resolve_display_locale("english", header) == DisplayLocale()


def test_catalogs_have_matching_messages_and_placeholders():
    placeholder = re.compile(r"\{\w+\}")
    messages = [
        json.loads((CATALOG_PATH / f"{locale}.json").read_text(encoding="utf-8"))
        for locale in CATALOGS.values()
    ]
    assert all(catalog.keys() == messages[0].keys() for catalog in messages)
    for catalog in messages:
        for source, translation in catalog.items():
            assert translation.strip()
            assert sorted(placeholder.findall(translation)) == sorted(placeholder.findall(source))
    assert DisplayLocale("es-419").translate("Uncatalogued message") == "Uncatalogued message"


def test_routes_render_per_viewer_and_persist_english_override(tmp_path):
    store = ConfigStore(tmp_path)
    config = BiodynamicConfig(latitude=39.74, longitude=-104.99, timezone_name="America/Denver")
    store.save(config)
    client = TestClient(app_module.create_app(store=store))
    french = client.get("/", headers={"Accept-Language": "fr-FR"})
    spanish = client.get("/", headers={"Accept-Language": "es-MX"})
    assert french.headers["Content-Language"] == "fr-CA"
    assert french.headers["Vary"] == "Accept-Language"
    assert '<html lang="fr-CA" dir="ltr">' in french.text
    assert '"region": "fr-FR"' in french.text
    assert "Langue d’affichage" in french.text
    assert "Idioma de la interfaz" in spanish.text
    assert spanish.headers["Content-Language"] == "es-419"
    assert client.get("/report", headers={"Accept-Language": "es-MX"}).headers["Content-Language"] == "es-419"

    assert client.post("/api/language", json={"language_mode": "fr"}).status_code == 422
    assert client.post("/api/language", json={"language_mode": "english"}).json() == {
        "ok": True, "language_mode": "english",
    }
    assert store.load() == config
    store.save(config)
    store.save_detected_location(DetectedLocation(config=None, source="none"), auto_ip=False)
    assert ConfigStore(tmp_path).load_language_mode() == "english"
    forced = client.get("/", headers={"Accept-Language": "es-MX"})
    assert forced.headers["Content-Language"] == "en-US"
    assert '"region": "en-US"' in forced.text
    assert "Display Language" in forced.text


@pytest.mark.parametrize("catalog", CATALOGS.values())
def test_catalog_is_served_for_dashboard_and_print_report(catalog, tmp_path):
    store = ConfigStore(tmp_path)
    store.save(BiodynamicConfig(latitude=39.74, longitude=-104.99, timezone_name="America/Denver"))
    client = TestClient(app_module.create_app(store=store))
    expected = DisplayLocale(catalog)
    for path, message in (("/", "Refresh dashboard"), ("/report", "Biodynamic Calendar Report")):
        heading = expected.translate(message)
        assert heading != message
        response = client.get(path, headers={"Accept-Language": catalog})
        assert response.headers["Content-Language"] == catalog
        assert f'<html lang="{catalog}" dir="{expected.direction}">' in response.text
        assert heading in response.text
        if path == "/":
            assert "<title>Ponoma</title>" in response.text
            assert ">Ponoma</span></h1>" in response.text
            myth_hint = "Pomona was the Roman goddess of fruit trees, orchards, and gardens."
            assert expected.translate(myth_hint) != myth_hint
            assert expected.translate(myth_hint) in response.text


def test_voice_engines_map_new_languages_and_regional_preferences(monkeypatch):
    assert {_espeak_language(DisplayLocale(tag)) for tag in CATALOGS.values()} == {
        "ar", "de", "es-419", "fr", "hi", "it", "ja", "nl", "pl", "pt-br", "uk", "cmn",
    }
    monkeypatch.setattr("biodynamic_calendar_app.speech._list_voices", lambda command: (
        "Luciana pt_BR # Teste\nJoana pt_PT # Teste\nMajed ar_001 # اختبار"
    ))
    assert _apple_voice(resolve_display_locale("system", "pt-Latn-PT"), "female") == "Joana"
    assert _apple_voice(resolve_display_locale("system", "ar-EG"), "male") == "Majed"
    with pytest.raises(RuntimeError, match="matching voice"):
        _apple_voice(resolve_display_locale("system", "ar-EG"), "female")


@pytest.mark.parametrize(("language", "voice"), [
    ("en-029", "en-029"),
    ("en-Latn-GB", "en-gb"),
    ("es-Latn-ES", "es"),
    ("es-MX", "es-419"),
    ("fr-Latn-BE", "fr-be"),
    ("fr-CH", "fr-ch"),
    ("fr-CA", "fr"),
    ("pt-PT", "pt-pt"),
    ("pt-Latn-PT", "pt-pt"),
    ("zh-Hant", "en-us"),
])
def test_espeak_prefers_a_supported_regional_voice(language, voice):
    assert _espeak_language(resolve_display_locale("system", language)) == voice


@pytest.mark.parametrize(("mode", "voice", "installed", "expected"), [
    ("system", "female", "Karen en_AU # Test", "Karen"),
    ("system", "male", "Lee en_AU # Test", "Lee"),
    ("system", "female", "", "Samantha"),
    ("english", "female", "Karen en_AU # Test", "Samantha"),
])
def test_apple_voice_prefers_installed_australian_voice(monkeypatch, mode, voice, installed, expected):
    monkeypatch.setattr("biodynamic_calendar_app.speech._list_voices", lambda command: (
        f"Samantha en_US # Test\nAlex en_US # Test\n{installed}"
    ))
    assert _apple_voice(resolve_display_locale(mode, "en-AU"), voice) == expected


@pytest.mark.parametrize(("language", "voice", "expected"), [
    ("en-IE", "female", "Moira"),
    ("en-Latn-IN", "male", "Rishi"),
    ("en-ZA", "female", "Tessa"),
    ("en-IE", "male", "Alex"),
])
def test_apple_voice_prefers_a_supported_english_region(monkeypatch, language, voice, expected):
    monkeypatch.setattr("biodynamic_calendar_app.speech._list_voices", lambda command: (
        "Samantha en_US # Test\nAlex en_US # Test\nMoira en_IE # Test\n"
        "Rishi en_IN # Test\nTessa en_ZA # Test"
    ))
    assert _apple_voice(resolve_display_locale("system", language), voice) == expected


def test_daily_summary_shares_locale_independent_data(monkeypatch, tmp_path):
    calls = []
    store = ConfigStore(tmp_path)
    store.save(BiodynamicConfig(latitude=39.74, longitude=-104.99, timezone_name="America/Denver"))

    def sections(day, **kwargs):
        calls.append(day)
        return [["Biodynamic Hints"], [
            "Selected Day", SummaryMessage("Sunrise: {time}", time=SummaryValue("clock", "06:47")),
        ]]

    monkeypatch.setattr(app_module, "_daily_summary_sections", sections)
    client = TestClient(app_module.create_app(store=store))
    url = "/api/daily-summary?day=2026-05-03"
    french = client.get(url, headers={"Accept-Language": "fr-FR"}).json()
    spanish = client.get(url, headers={"Accept-Language": "es-MX"}).json()
    assert french == spanish
    assert calls == [date(2026, 5, 3)]
    assert french["summary"] == "Biodynamic Hints\n\nSelected Day\nSunrise: 06:47"
    line = french["summary_sections"][1][1]
    assert line["text"] == "Sunrise: {time}"
    assert line["values"]["time"]["value"] == "06:47"
