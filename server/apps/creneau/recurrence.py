"""Pure date arithmetic for recurring bookings.

Recurrences are computed in the place's local time: a weekly 10:00 activity
stays at 10:00 on both sides of a daylight-saving change, even though its UTC
time moves by an hour.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from server.core.errors import Invalid

from .models import Recurrence

MAX_OCCURRENCES = 52
MAX_RECURRENCE_DAYS = 366


def local_date(value: datetime, tz: ZoneInfo) -> date:
    return value.astimezone(tz).date()


def at_local_time(day: date, template: datetime, tz: ZoneInfo) -> datetime:
    """`day` at the local wall-clock time of `template`, returned in UTC."""
    return datetime.combine(day, template.astimezone(tz).time(), tzinfo=tz).astimezone(UTC)


def wall_clock_delta(before: datetime, after: datetime, tz: ZoneInfo) -> timedelta:
    return after.astimezone(tz).replace(tzinfo=None) - before.astimezone(tz).replace(tzinfo=None)


def shift_wall_clock(value: datetime, delta: timedelta, tz: ZoneInfo) -> datetime:
    local = value.astimezone(tz).replace(tzinfo=None) + delta
    return local.replace(tzinfo=tz).astimezone(UTC)


def weekdays_text(recurrence: Recurrence) -> str:
    """Storage form of the weekday list (only meaningful for custom rules)."""
    if recurrence.frequency != "custom":
        return ""
    return ",".join(str(day) for day in sorted(set(recurrence.weekdays)))


def occurrence_starts(start: datetime, recurrence: Recurrence | None, tz: ZoneInfo) -> list[datetime]:
    """Start times (UTC) of every occurrence generated from `start`."""
    if recurrence is None:
        return [start.astimezone(UTC)]
    first_day = local_date(start, tz)
    if recurrence.until_date < first_day:
        raise Invalid("La fin de la récurrence doit suivre son début.")
    if (recurrence.until_date - first_day).days > MAX_RECURRENCE_DAYS:
        raise Invalid("La récurrence ne peut pas dépasser un an.")
    if recurrence.frequency == "custom":
        if not recurrence.weekdays or any(not 0 <= day <= 6 for day in recurrence.weekdays):
            raise Invalid("Choisissez au moins un jour de la semaine.")
        selected_weekdays = set(recurrence.weekdays)

    starts: list[datetime] = []
    day = first_day
    while day <= recurrence.until_date:
        offset = (day - first_day).days
        match recurrence.frequency:
            case "weekly":
                matches = offset % 7 == 0
            case "biweekly":
                matches = offset % 14 == 0
            case "custom":
                matches = day.weekday() in selected_weekdays
        if matches:
            starts.append(at_local_time(day, start, tz))
            if len(starts) > MAX_OCCURRENCES:
                raise Invalid(f"La série est limitée à {MAX_OCCURRENCES} occurrences.")
        day += timedelta(days=1)
    return starts
