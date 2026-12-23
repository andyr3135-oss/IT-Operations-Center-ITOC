"""Shared by the desk and its parts: errors, time helpers and status groups."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))   # weekends are Korean weekends, whatever the server clock
OPEN = ("new", "assigned", "in_progress", "on_hold")


class Invalid(ValueError):
    """Bad input; message is shown to the user."""


class Denied(PermissionError):
    """The current role may not do this."""


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def is_weekend(t: datetime) -> bool:
    return t.astimezone(KST).weekday() >= 5


def _midnight(t: datetime) -> datetime:
    """The next midnight in Korea."""
    return t.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)


def add_weekday_hours(start: datetime, hours: float) -> datetime:
    """start plus hours, with the clock stopped on Saturday and Sunday."""
    t, left = start, timedelta(hours=hours)
    while True:
        end = _midnight(t)
        if not is_weekend(t):
            if left <= end - t:
                return t + left
            left -= end - t
        t = end


def weekday_time(start: datetime, end: datetime) -> timedelta:
    """Time between two moments without Saturdays and Sundays."""
    t, total = start, timedelta(0)
    while t < end:
        stop = min(_midnight(t), end)
        if not is_weekend(t):
            total += stop - t
        t = stop
    return total
