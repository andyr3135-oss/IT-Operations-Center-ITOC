"""Technician experience, used only to decide who may take urgent work.

Experience points come from closed tickets (more for higher priority) and
turn into a skill stage. Stages are an internal routing input: urgent (P1)
tickets go to someone at stage 5 or above. They are shown to admins in the
roster, never ranked or shown to requesters.
"""
from __future__ import annotations

import math

POINTS = {"S": 400, "A": 200, "B": 100, "C": 50}
MIN_STAGE = {"S": 5, "A": 3, "B": 1, "C": 1}


def stage(points: int) -> int:
    return int(math.sqrt(max(points, 0) / 50)) + 1
