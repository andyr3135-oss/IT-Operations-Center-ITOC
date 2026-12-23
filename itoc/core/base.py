"""Shared by the desk and its parts: errors, time helpers and status groups."""
from __future__ import annotations

from datetime import datetime, timezone

OPEN = ("new", "assigned", "in_progress", "on_hold")


class Invalid(ValueError):
    """Bad input; message is shown to the user."""


class Denied(PermissionError):
    """The current role may not do this."""


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None
