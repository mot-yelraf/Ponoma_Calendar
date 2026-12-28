from datetime import date
from importlib import import_module

import pytest
from fastapi.testclient import TestClient

from biodynamic_calendar import BiodynamicConfig, get_hint_lines_for_day
from biodynamic_calendar import core
from biodynamic_calendar.garden import garden_day
from biodynamic_calendar_app.announcements import compose_selected_date
from biodynamic_calendar_app.config_store import ConfigStore
from biodynamic_calendar_app.localization import DisplayLocale


def fruit_day(day):
    return {"date": day.isoformat(), "dominant_plant_part": "Fruit", "moon_direction": "descending"}


@pytest.mark.parametrize(("latitude", "minutes", "short"), [
    (33, 599, True), (-33, 599, True), (33, 600, False), (-33, None, False), (32.99, 599, False),
])
def test_short_days_require_latitude_and_measured_daylight(latitude, minutes, short):
    day = date(2026, 10, 28)
    context = garden_day(day, latitude, minutes)
    assert context.short_day is short
    hints = "\n".join(get_hint_lines_for_day(fruit_day(day), garden=context))
    assert ("Check stored fruit" in hints) is short
    if not short:
        assert "If your fruiting crops are producing" in hints


@pytest.mark.parametrize(("latitude", "day", "minutes"), [
    (30, date(2026, 12, 28), 610),
    (-34, date(2026, 6, 1), 602),
    (65, date(2026, 12, 28), None),
])
def test_winter_advice_applies_without_the_short_day_cue(latitude, day, minutes):
    context = garden_day(day, latitude, minutes)
    assert context.season == "Winter"
    assert not context.short_day

    hints = "\n".join(get_hint_lines_for_day(fruit_day(day), garden=context))
    assert "Check stored fruit or sort saved seed." in hints
    assert "Tend the pile if it is workable." in hints
    assert "If your fruiting crops are producing" not in hints
    assert "Transplant outdoors" not in hints
    assert "Short day" not in hints

    protected = "\n".join(get_hint_lines_for_day(
        fruit_day(day), garden=context, crop_stage="mature", plant_state={"protected": True},
    ))
    assert "suitable for fruit harvest" in protected
    assert "Transplant outdoors" not in protected

    ascending = "\n".join(get_hint_lines_for_day(
        {**fruit_day(day), "moon_direction": "ascending"}, garden=context,
    ))
    assert "Use this window to plan those jobs for suitable conditions." in ascending


def test_neutral_season_and_protected_crops_keep_specific_guidance():
    day = date(2026, 12, 28)
    context = garden_day(day, 53, 449, season_mode="neutral")
    assert context.season is None
    assert garden_day(day, -53, 923).season == "Summer"
    assert garden_day(day, 0, 730).season is None
    hints = "\n".join(get_hint_lines_for_day(
        fruit_day(day), crop_stage="mature", plant_state={"protected": True, "stress": True}, garden=context,
    ))
    assert "Short day" in hints
    assert "Local season" not in hints
    assert "stored fruit" not in hints
    assert "stress is reported" in hints
    assert "suitable for fruit harvest" in hints


@pytest.mark.parametrize(("month", "day", "expected"), [
    (9, 30, False), (10, 1, True), (1, 1, True), (4, 15, True), (4, 16, False),
])
def test_frost_season_includes_boundaries_and_wraps_new_year(month, day, expected):
    assert garden_day(date(2026, month, day), 50, 600, first_frost="10-01", last_frost="04-15").seasonal_frost is expected


def test_southern_frost_season_and_incomplete_input():
    day = date(2026, 7, 5)
    assert garden_day(day, -40, 600, first_frost="05-01", last_frost="09-01").seasonal_frost
    assert not garden_day(day, -40, 600, first_frost="05-01").seasonal_frost


def test_solar_fixtures_feed_summary_and_spoken_guidance(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "get_biodynamic_payload", lambda day, **_: {"ok": True, "calendar": [fruit_day(day)]})
    monkeypatch.setattr(core, "get_astro_payload", lambda **_: {"ok": False})
    store = ConfigStore(tmp_path)
    app = import_module("biodynamic_calendar_app.app")
    client = TestClient(app.create_app(store))
    examples = [
        (BiodynamicConfig(-43.5321, 172.6362, "Pacific/Auckland"), "2026-12-29", 923, "Summer", "If your fruiting crops"),
        (BiodynamicConfig(53.5511, 9.9937, "Europe/Berlin"), "2026-12-28", 449, "Winter", "Check stored fruit"),
    ]
    for config, day, minutes, season, activity in examples:
        store.save(config)
        data = client.get(f"/api/daily-summary?day={day}").json()
        assert data["sun"]["daylight_minutes"] == minutes
        assert f"Local season: {season}" in data["summary"]
        assert activity in data["summary"]
        assert "Overnight frost risk unknown" in data["summary"]
        assert activity in compose_selected_date(config, date.fromisoformat(day), DisplayLocale())


def test_location_frost_round_trip_and_summary_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(core, "get_biodynamic_payload", lambda day, **_: {"ok": True, "calendar": [fruit_day(day)]})
    monkeypatch.setattr(core, "get_astro_payload", lambda **_: {"ok": False})
    store = ConfigStore(tmp_path)
    store.save(BiodynamicConfig(53.5511, 9.9937, "Europe/Berlin"))
    app = import_module("biodynamic_calendar_app.app")
    client = TestClient(app.create_app(store))
    url = "/api/daily-summary?day=2026-12-28"
    assert "Overnight frost risk unknown" in client.get(url).json()["summary"]
    location = {"latitude": 53.5511, "longitude": 9.9937, "timezone_name": "Europe/Berlin"}
    garden = {"first_frost": "10-15", "last_frost": "04-10", "season_mode": "neutral"}
    settings = client.post("/api/config", json={**location, **garden})
    assert settings.status_code == 200
    assert {key: settings.json()["config"][key] for key in garden} == garden
    assert ConfigStore(tmp_path).load().first_frost == "10-15"
    summary = client.get(url).json()
    assert "Within your typical frost season" in summary["summary"]
    assert "Local season" not in summary["summary"]
    assert client.post("/api/config", json={**location, "last_frost": "02-30"}).status_code == 400
    assert client.post("/api/config", json=location).json()["config"]["first_frost"] == "10-15"
    assert client.post("/api/config", json={**location, "last_frost": ""}).status_code == 200
    assert "Overnight frost risk unknown" in client.get(url).json()["summary"]
