"""Quest rules: experience, levels, titles, badges and daily missions.

Points reward what the help desk actually needs: clear reports, fast and
correct fixes, kept promises (SLA), knowledge shared, and problems people
solved themselves. Nobody loses points; a missed SLA only skips the bonus.
"""
from __future__ import annotations

import math

QUEST_XP = {"S": 400, "A": 200, "B": 100, "C": 50}
SLA_BONUS = 0.25          # closed inside the promised time
RATING_BONUS = 0.20       # requester gave 5 stars
GUIDE_XP = 40             # a fix written up as a guide
REPORT_XP = 10            # employee: a quest posted
CONFIRM_XP = 10           # employee: confirmed and rated the fix
SELF_FIX_XP = 30          # employee: solved it with a guide, no quest needed

TITLES = [(1, "견습"), (3, "정찰병"), (5, "기사"), (8, "수호자"), (12, "전설")]
EMPLOYEE_TITLES = [(1, "새내기 의뢰인"), (3, "꼼꼼한 제보자"), (5, "자가 수리공"), (8, "길드의 벗")]

# Who may take which rank: S quests need an experienced hand.
MIN_LEVEL = {"S": 5, "A": 3, "B": 1, "C": 1}


def level(xp: int) -> int:
    return int(math.sqrt(max(xp, 0) / 50)) + 1


def level_floor(lv: int) -> int:
    return 50 * (lv - 1) ** 2


def progress(xp: int, role: str = "tech") -> dict:
    lv = level(xp)
    low, high = level_floor(lv), level_floor(lv + 1)
    titles = TITLES if role != "employee" else EMPLOYEE_TITLES
    title = "길드 마스터" if role == "admin" else [t for need, t in titles if lv >= need][-1]
    return {"xp": xp, "level": lv, "title": title, "into": xp - low, "span": high - low}


def quest_xp(rank: str, within_sla: bool, rating: int | None) -> tuple[int, list[str]]:
    base = QUEST_XP[rank]
    total, why = base, [f"{rank}급 퀘스트 {base}"]
    if within_sla:
        b = round(base * SLA_BONUS)
        total += b
        why.append(f"약속 시간 안에 해결 +{b}")
    if rating == 5:
        b = round(base * RATING_BONUS)
        total += b
        why.append(f"의뢰인 평점 5 +{b}")
    return total, why


BADGES = {
    "first_clear": ("첫 토벌", "첫 퀘스트를 해결했습니다"),
    "s_clear": ("드래곤 슬레이어", "S급 퀘스트를 해결했습니다"),
    "sla_streak_5": ("약속의 기사", "약속 시간 안에 5회 연속 해결"),
    "five_star_3": ("명예 훈장", "평점 5를 3번 받았습니다"),
    "guide_writer": ("공략집 저자", "해결 방법을 공략집에 남겼습니다"),
    "night_owl": ("야간 출동", "밤 10시 이후에 퀘스트를 해결했습니다"),
    "first_report": ("첫 의뢰", "처음으로 퀘스트를 올렸습니다"),
    "clear_report": ("명확한 제보", "AI가 바로 분야를 알아볼 만큼 자세히 적었습니다"),
    "self_fixer": ("자가 수리공", "공략집으로 직접 해결했습니다"),
    "reviewer": ("성실한 평가자", "해결된 퀘스트를 확인하고 평가했습니다"),
}


def missions(stats: dict) -> list[dict]:
    """Today's missions for a technician from today's numbers."""
    return [
        {"code": "clear3", "label": "오늘 퀘스트 3건 해결", "have": stats.get("closed_today", 0), "need": 3, "xp": 60},
        {"code": "nosla", "label": "약속 시간 넘긴 진행 중 퀘스트 0건", "have": 1 if stats.get("late_open", 0) == 0 else 0, "need": 1, "xp": 30},
        {"code": "guide", "label": "공략집 1편 작성", "have": stats.get("guides_today", 0), "need": 1, "xp": 40},
    ]
