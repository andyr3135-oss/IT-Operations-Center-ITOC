"""Choosing a technician for a ticket, with the reasons shown to everyone.

Score = Σ weight × factor, each factor in 0..1:
  skill    – technician's skill in the quest's category (0–5 → 0–1)
  load     – free capacity: 1 − open quests / max load
  level    – may take this priority (P1 needs stage 5); above the minimum helps
  history  – share of this category among the quests they closed
  fairness – fewer quests handed out today than the busiest colleague
Technicians who are off shift are never chosen automatically. A full
technician is skipped too, except for P1: an urgent ticket never waits for room.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import career
from .triage import CATEGORIES, CODES

DEFAULT_WEIGHTS = {"skill": 0.40, "load": 0.25, "level": 0.15, "history": 0.10, "fairness": 0.10}
URGENT = "S"  # P1
FACTOR_LABELS = {"skill": "분야 숙련", "load": "여유 처리량", "level": "우선순위 적합", "history": "이 분야 처리 경험", "fairness": "오늘 배정 균형"}


@dataclass
class Candidate:
    user_id: int
    name: str
    score: float
    factors: dict
    reasons: list[str]
    eligible: bool

    def as_dict(self):
        return {"user_id": self.user_id, "name": self.name, "score": round(self.score, 3),
                "factors": {k: round(v, 3) for k, v in self.factors.items()}, "reasons": self.reasons,
                "eligible": self.eligible}


def score(techs: list[dict], category: str, rank: str, weights: dict | None = None) -> list[Candidate]:
    """techs: dicts with id, name, skills{cat: 0-5}, xp, on_shift, max_load,
    open (current open quests), closed_by_cat{cat: n}, closed_total,
    today (quests assigned today)."""
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    total_w = sum(w.values()) or 1
    busiest = max([t["today"] for t in techs] + [1])
    out = []
    for t in techs:
        lv = career.stage(t["xp"])
        need = career.MIN_STAGE[rank]
        skill = min(max(t["skills"].get(category, 0), 0), 5) / 5
        free = max(0.0, 1 - t["open"] / max(t["max_load"], 1))
        lvl = 0.0 if lv < need else min(1.0, 0.6 + 0.1 * (lv - need))
        hist = t["closed_by_cat"].get(category, 0) / t["closed_total"] if t["closed_total"] else 0.0
        fair = 1 - t["today"] / busiest
        f = {"skill": skill, "load": free, "level": lvl, "history": hist, "fairness": fair}
        s = sum(w[k] * f[k] for k in f) / total_w
        reasons = [f"{CATEGORIES[category]} 숙련 {t['skills'].get(category, 0)}/5",
                   f"진행 중 {t['open']}/{t['max_load']}건",
                   f"숙련 {lv}단계" + (f" · {CODES[rank]} 처리 가능" if lv >= need else f" · {CODES[rank]}는 {need}단계부터")]
        if t["closed_by_cat"].get(category):
            reasons.append(f"이 분야 해결 {t['closed_by_cat'][category]}건")
        full = t["open"] >= t["max_load"]
        eligible = bool(t["on_shift"]) and lv >= need and (not full or rank == URGENT) and t["skills"].get(category, 0) > 0
        if not t["on_shift"]:
            reasons.append("근무 외")
        elif full:
            reasons.append("처리량 가득")
        elif not t["skills"].get(category, 0):
            reasons.append("이 분야 담당 아님")
        out.append(Candidate(t["id"], t["name"], s, f, reasons, eligible))
    out.sort(key=lambda c: (not c.eligible, -c.score))
    return out
