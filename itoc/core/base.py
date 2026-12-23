"""Shared by the desk and its parts: errors, time helpers and status groups."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

KST = timezone(timedelta(hours=9))   # office hours are Korean, whatever the server clock
WORK_START, WORK_END = time(8, 0), time(17, 30)
WORKDAY = 9.5   # hours in one working day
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


def is_working(t: datetime, holidays=frozenset()) -> bool:
    k = t.astimezone(KST)
    return not is_off(k, holidays) and WORK_START <= k.time() < WORK_END


def _office(t: datetime, holidays):
    """The office hours that are running at t, or the next ones, as (from, to)."""
    k = t.astimezone(KST)
    while is_off(k, holidays) or k.time() >= WORK_END:
        k = datetime.combine(k.date() + timedelta(days=1), time(0), KST)
    return max(k, datetime.combine(k.date(), WORK_START, KST)), datetime.combine(k.date(), WORK_END, KST)


def next_working(t: datetime, holidays=frozenset()) -> datetime:
    """t itself during office hours, otherwise the next opening."""
    return _office(t, holidays)[0]


def add_work_hours(start: datetime, hours: float, holidays=frozenset()) -> datetime:
    """start plus hours, counting office hours only."""
    t, left = start, timedelta(hours=hours)
    while True:
        a, b = _office(t, holidays)
        if left <= b - a:
            return a + left
        left -= b - a
        t = b


def work_time(start: datetime, end: datetime, holidays=frozenset()) -> timedelta:
    """Office hours between two moments."""
    t, total = start, timedelta(0)
    while t < end:
        a, b = _office(t, holidays)
        if a >= end:
            break
        total += min(b, end) - a
        t = b
    return total
