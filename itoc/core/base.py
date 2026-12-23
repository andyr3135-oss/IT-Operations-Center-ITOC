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


def is_off(t: datetime, holidays=frozenset()) -> bool:
    """Saturday, Sunday or a registered day off ('2026-12-25'), by the Korean date."""
    d = t.astimezone(KST).date()
    return d.weekday() >= 5 or d.isoformat() in holidays


def _midnight(t: datetime) -> datetime:
    """The next midnight in Korea."""
    return t.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)


def add_work_hours(start: datetime, hours: float, holidays=frozenset()) -> datetime:
    """start plus hours, with the clock stopped on weekends and days off."""
    t, left = start, timedelta(hours=hours)
    while True:
        end = _midnight(t)
        if not is_off(t, holidays):
            if left <= end - t:
                return t + left
            left -= end - t
        t = end


def work_time(start: datetime, end: datetime, holidays=frozenset()) -> timedelta:
    """Time between two moments without weekends and days off."""
    t, total = start, timedelta(0)
    while t < end:
        stop = min(_midnight(t), end)
        if not is_off(t, holidays):
            total += stop - t
        t = stop
    return total
