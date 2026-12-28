"""How an engineer grows: one overall level and a skill step per category.

Points come from completed tickets (more for higher priority). They raise the
level, which decides who may take urgent work (P1 from level 5), and the skill
in that ticket's category, which feeds the assignment score. People who join
with experience start with higher skills, and those give a higher first level.
Levels are shown to the engineer and to admins, never ranked and never shown
to requesters.
"""
from __future__ import annotations

import math

POINTS = {"S": 400, "A": 200, "B": 100, "C": 50}
MIN_STAGE = {"S": 5, "A": 3, "B": 1, "C": 1}

# 0 means "does not take this category": an admin's choice that work never changes.
SKILLS = ["담당 아님", "기초", "보조", "실무", "숙련", "전문"]
SKILL_AT = [0, 0, 300, 800, 1600, 2800]      # points in one category for each step
START_POINTS = [0, 0, 50, 150, 300, 500]     # what a starting skill adds to the first level

TIERS = ["브론즈", "실버", "골드", "다이아", "마스터", "챌린저"]
BADGES = [   # id, name, what counts, unit, how many for each tier
    ("solve", "해결", "완료한 요청", "건", (1, 10, 50, 150, 400, 1000)),
    ("ontime", "시간 약속", "목표 시간 안에 완료", "건", (5, 25, 100, 250, 500, 1000)),
    ("urgent", "긴급 대응", "P1을 목표 시간 안에 완료", "건", (1, 5, 15, 40, 80, 150)),
    ("broad", "넓은 시야", "요청을 완료한 분야", "개", (2, 3, 4, 5, 6, 7)),
    ("expert", "한 분야 깊게", "가장 많이 완료한 분야", "건", (5, 20, 50, 120, 250, 500)),
    ("trusted", "높은 만족", "만족도 5점", "건", (3, 10, 30, 100, 250, 500)),
    ("outage", "장애 복구", "여러 명이 겪은 장애 해결", "건", (1, 3, 10, 20, 40, 80)),
    ("guide", "지식 공유", "공개된 해결 가이드", "건", (1, 3, 10, 20, 40, 80)),
]


def stage(points: int) -> int:
    return int(math.sqrt(max(points, 0) / 50)) + 1


def stage_from(n: int) -> int:
    """Points where level n begins."""
    return 50 * (n - 1) ** 2


def start_points(skills: dict) -> int:
    return sum(START_POINTS[v] for v in skills.values())


def skill(start: int, gained: int) -> dict:
    """Current step in one category, and the way to the next one."""
    if start <= 0:
        return {"step": 0, "start": 0, "have": 0, "need": 0}
    total = SKILL_AT[start] + gained
    step = max(i for i in range(1, 6) if SKILL_AT[i] <= total)
    if step == 5:
        return {"step": 5, "start": start, "have": 0, "need": 0}
    return {"step": step, "start": start, "have": total - SKILL_AT[step], "need": SKILL_AT[step + 1] - SKILL_AT[step]}
