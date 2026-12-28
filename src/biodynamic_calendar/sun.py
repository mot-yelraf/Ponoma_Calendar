"""Local sunrise and sunset for a calendar date."""

from datetime import date, datetime, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from .core import BiodynamicConfig


def local_sun_events(day: date, config: "BiodynamicConfig") -> dict[str, datetime | None]:
    try:
        from astral import Observer
        from astral.sun import sunrise, sunset
    except ImportError:
        return {"sunrise": None, "sunset": None}
    observer = Observer(latitude=config.latitude, longitude=config.longitude)
    tz = ZoneInfo(config.timezone_name)
    events = {}
    for name, calculate in (("sunrise", sunrise), ("sunset", sunset)):
        try:
            events[name] = calculate(observer, date=day, tzinfo=tz)
        except ValueError:
            # Some polar dates have no rise or set event.
            events[name] = None
    return events


def elapsed_daylight_minutes(rise: datetime, setting: datetime) -> int:
    return round((setting.astimezone(timezone.utc) - rise.astimezone(timezone.utc)).total_seconds() / 60)


def selected_day_sun(day: date, config: "BiodynamicConfig") -> dict[str, str | int | None]:
    events = local_sun_events(day, config)
    rise, setting = events["sunrise"], events["sunset"]
    minutes = None
    if rise is not None and setting is not None:
        minutes = elapsed_daylight_minutes(rise, setting)
        if minutes < 0:
            minutes = None
    return {
        "sunrise": rise.strftime("%H:%M") if rise is not None else "",
        "sunset": setting.strftime("%H:%M") if setting is not None else "",
        "daylight_minutes": minutes,
    }
