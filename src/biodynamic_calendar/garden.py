"""Recurring frost dates and selected-day gardening context."""

from dataclasses import dataclass
from datetime import date
import re


SHORT_DAY_LATITUDE = 33
SHORT_DAY_MINUTES = 600


def meteorological_season(month: int, latitude: float) -> str:
    seasons = ("Winter", "Spring", "Summer", "Autumn")
    north_index = (month % 12) // 3
    return seasons[(north_index + (2 if latitude < 0 else 0)) % 4]


def normalize_frost_date(value: object) -> str:
    """Normalize an optional, annually recurring MM-DD date."""
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    if not re.fullmatch(r"[0-9]{2}-[0-9]{2}", text):
        raise ValueError("Enter frost dates as valid month and day values (MM-DD).")
    try:
        date.fromisoformat(f"2000-{text}")
    except ValueError as exc:
        raise ValueError("Enter frost dates as valid month and day values (MM-DD).") from exc
    return text


@dataclass(frozen=True)
class GardenDay:
    season: str | None
    daylight_minutes: int | None
    short_day: bool
    seasonal_frost: bool


def garden_day(
    day: date,
    latitude: float,
    daylight_minutes: int | None,
    *,
    first_frost: str = "",
    last_frost: str = "",
    season_mode: str = "auto",
) -> GardenDay:
    season = None
    if season_mode == "auto" and abs(latitude) > 23.44:
        season = meteorological_season(day.month, latitude)
    short_day = abs(latitude) >= SHORT_DAY_LATITUDE and (
        daylight_minutes is not None and daylight_minutes < SHORT_DAY_MINUTES
    )
    seasonal_frost = False
    if first_frost and last_frost:
        month_day = f"{day.month:02}-{day.day:02}"
        if first_frost <= last_frost:
            seasonal_frost = first_frost <= month_day <= last_frost
        else:
            seasonal_frost = month_day >= first_frost or month_day <= last_frost
    return GardenDay(season, daylight_minutes, short_day, seasonal_frost)
