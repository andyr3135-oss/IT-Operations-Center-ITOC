"""The help desk: quests from report to close, AI dispatch and admin control.

Every route goes through this class. It checks who may do what, writes a
timeline event for each step and keeps the AI's reasons next to its
decision so a person can see why and change it.
"""
from __future__ import annotations

import re
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone

from . import assign, game, triage
from .store import Store
from .triage import CATEGORIES, RANKS, SLA_HOURS

STATUSES = {
    "new": "접수", "assigned": "배정", "in_progress": "진행 중", "on_hold": "보류",
    "resolved": "확인 대기", "closed": "완료",
}
OPEN = ("new", "assigned", "in_progress", "on_hold")
POLICIES = {"auto": "AI 자동 배정", "review": "AI 추천 · 관리자 승인", "manual": "관리자 직접 배정"}
DEFAULT_SETTINGS = {
    "ai_enabled": True,
    "threshold": 0.45,                       # below this the AI asks an admin
    "weights": dict(assign.DEFAULT_WEIGHTS),
    "policies": {c: "auto" for c in CATEGORIES},
    "review_ranks": [],                      # ranks an admin always approves, e.g. ["S"]
    "reassign_off_shift": True,
}


class Invalid(ValueError):
    """Bad input; message is shown to the user."""


class Denied(PermissionError):
    """The current role may not do this."""


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


class Desk:
    def __init__(self, store: Store, clock=None):
        self.store = store
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.lock = threading.RLock()
        self._model = None
        for k, v in DEFAULT_SETTINGS.items():
            if store.setting(k) is None:
                store.put_setting(k, v)

    def now(self) -> datetime:
        return self.clock()

    # -- settings & model ---------------------------------------------------
    def settings(self) -> dict:
        s = {k: self.store.setting(k, v) for k, v in DEFAULT_SETTINGS.items()}
        s["policies"] = {**DEFAULT_SETTINGS["policies"], **s["policies"]}
        s["weights"] = {**DEFAULT_SETTINGS["weights"], **s["weights"]}
        return s

    def model(self) -> triage.Model:
        with self.lock:
            if self._model is None:
                rows = self.store.q("select text, category, weight from training")
                self._model = triage.Model.trained([(r["text"], r["category"], r["weight"]) for r in rows])
            return self._model

    def learn(self, text, category, source, ticket_id=None, weight=1):
        self.store.insert("training", text=text, category=category, weight=weight, source=source,
                          ticket_id=ticket_id, at=iso(self.now()))
        with self.lock:
            self._model = None

    def model_info(self) -> dict:
        rows = self.store.q("select source, count(*) n from training group by source")
        seed = sum(len(v) for v in triage.SEED.values())
        return {"seed": seed, **{r["source"]: r["n"] for r in rows}}

    # -- people -------------------------------------------------------------
    def user(self, uid):
        return self.store.one("select * from users where id=?", (uid,))

    def users(self, role=None):
        if role:
            return self.store.q("select * from users where role=? order by name", (role,))
        return self.store.q("select * from users order by role, name")

    def public(self, u, full=False):
        if not u:
            return None
        p = {"id": u["id"], "name": u["name"], "role": u["role"], "dept": u["dept"], "title": u["title"],
             "color": u["color"]}
        g = game.progress(u["xp"], u["role"])
        p.update(xp=g["xp"], level=g["level"], into=g["into"], span=g["span"], level_title=g["title"])
        if full or u["role"] != "employee":
            p.update(skills=u["skills"], on_shift=bool(u["on_shift"]), max_load=u["max_load"])
        return p

    def tech_stats(self):
        """Inputs for assignment scoring, one dict per technician."""
        today = self.now().replace(hour=0, minute=0, second=0, microsecond=0)
        out = []
        for u in self.users("tech"):
            open_n = self.store.one(f"select count(*) n from tickets where assignee_id=? and status in {OPEN}", (u["id"],))["n"]
            closed = self.store.q("select category, count(*) n from tickets where assignee_id=? and status='closed' group by category", (u["id"],))
            today_n = self.store.one("select count(*) n from events where kind='assigned' and at>=? and json_extract(data,'$.to')=?",
                                     (iso(today), u["id"]))["n"]
            by_cat = {r["category"]: r["n"] for r in closed}
            out.append({"id": u["id"], "name": u["name"], "skills": u["skills"], "xp": u["xp"],
                        "on_shift": u["on_shift"], "max_load": u["max_load"], "open": open_n,
                        "closed_by_cat": by_cat, "closed_total": sum(by_cat.values()), "today": today_n})
        return out

    # -- reading ------------------------------------------------------------
    def ticket(self, tid):
        return self.store.one("select * from tickets where id=?", (tid,))

    def events(self, tid):
        return self.store.q("select * from events where ticket_id=? order by id", (tid,))

    def event(self, tid, actor, kind, text="", **data):
        self.store.insert("events", ticket_id=tid, at=iso(self.now()), actor_id=actor, kind=kind, text=text, data=data)

    def can_see(self, user, t):
        return user["role"] in ("tech", "admin") or t["requester_id"] == user["id"]

    def sla(self, t):
        """Remaining seconds and share of the promised time used."""
        due, created = parse(t["due"]), parse(t["created"])
        end = parse(t["resolved"]) or self.now()
        if not due:
            return None
        total = (due - created).total_seconds()
        used = (end - created).total_seconds()
        return {"due": t["due"], "left": round((due - end).total_seconds()), "used": round(min(used / total, 9), 3) if total else 1,
                "breached": end > due}

    def view(self, t, user, detail=False):
        req, tech = self.user(t["requester_id"]), self.user(t["assignee_id"]) if t["assignee_id"] else None
        v = {k: t[k] for k in ("id", "title", "category", "rank", "status", "urgency", "affected", "created", "updated",
                               "started", "resolved", "closed", "rating", "xp_awarded", "assigned_by", "reopen_count", "flags")}
        v.update(category_label=CATEGORIES[t["category"]], rank_label=RANKS[t["rank"]], status_label=STATUSES[t["status"]],
                 requester=self.public(req), assignee=self.public(tech), sla=self.sla(t))
        ai = t["ai"] or {}
        v["ai"] = {"decision": ai.get("decision"), "confidence": (ai.get("classification") or {}).get("confidence"),
                   "category": (ai.get("classification") or {}).get("category"), "summary": ai.get("summary")}
        if detail:
            v["body"], v["solution"] = t["body"], t["solution"]
            v["events"] = [{**e, "actor": (self.user(e["actor_id"]) or {}).get("name")} for e in self.events(t["id"])]
            if user["role"] in ("tech", "admin"):
                v["ai"] = ai
            else:
                # Employees see the outcome in plain words, not the score sheet.
                v["ai"] = {"decision": ai.get("decision"), "summary": ai.get("summary"),
                           "category": (ai.get("classification") or {}).get("category")}
            v["guides"] = self.guides(t["category"], t["title"] + " " + t["body"], 3)
        return v

    def list(self, user, scope="mine", status=None):
        if scope == "mine" and user["role"] == "employee":
            rows = self.store.q("select * from tickets where requester_id=? order by id desc", (user["id"],))
        elif scope == "mine":
            rows = self.store.q("select * from tickets where assignee_id=? order by id desc", (user["id"],))
        elif scope == "board":
            if user["role"] == "employee":
                raise Denied("담당자와 관리자만 볼 수 있습니다.")
            rows = self.store.q(f"select * from tickets where status in {OPEN} order by id desc")
        elif scope == "all":
            if user["role"] != "admin":
                raise Denied("관리자만 볼 수 있습니다.")
            rows = self.store.q("select * from tickets order by id desc limit 300")
        else:
            raise Invalid("목록 범위가 올바르지 않습니다.")
        if status:
            rows = [r for r in rows if r["status"] == status]
        return [self.view(r, user) for r in rows]

    # -- guides (공략집) ------------------------------------------------------
    def guides(self, category=None, text="", limit=20):
        rows = self.store.q("select * from guides" + (" where category=?" if category else "") + " order by uses desc, id",
                            (category,) if category else ())
        if text:
            want = set(triage.tokens(text))
            rows.sort(key=lambda g: -len(want & set(triage.tokens(g["title"] + " " + " ".join(g["steps"])))))
        return [{**g, "category_label": CATEGORIES[g["category"]]} for g in rows[:limit]]

    def self_fixed(self, user, guide_id):
        g = self.store.one("select * from guides where id=?", (guide_id,))
        if not g:
            raise Invalid("공략을 찾을 수 없습니다.")
        self.require(user, "employee")
        today = iso(self.now().replace(hour=0, minute=0, second=0, microsecond=0))
        if self.store.one("select 1 from xp_log where user_id=? and reason like '공략 %' and at>=?", (user["id"], today)):
            raise Invalid("직접 해결 보상은 하루 한 번입니다. 고마워요!")
        self.store.x("update guides set uses=uses+1 where id=?", (guide_id,))
        self.reward(user, None, game.SELF_FIX_XP, f"공략 ‘{g['title']}’으로 직접 해결")
        self.badge(user["id"], "self_fixer")
        return {"xp": game.SELF_FIX_XP}

    # -- preview & create ---------------------------------------------------
    def check_text(self, title, body):
        title, body = (title or "").strip(), (body or "").strip()
        if not 2 <= len(title) <= 120:
            raise Invalid("제목은 2~120자로 적어 주세요.")
        if len(body) > 4000:
            raise Invalid("설명은 4000자 이하로 적어 주세요.")
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", title + body):
            raise Invalid("제어 문자는 쓸 수 없습니다.")
        return title, body

    def preview(self, title, body, urgency=1, affected=1):
        text = f"{title} {body}"
        c = self.model().classify(text)
        r, why = triage.rank(text, c.category, int(urgency), int(affected))
        return {"classification": c.as_dict(), "rank": r, "rank_label": RANKS[r], "rank_reasons": why,
                "sla_hours": SLA_HOURS[r], "guides": self.guides(c.category, text, 3),
                "clear": c.confidence >= 0.6 and len(body) >= 15}

    def create(self, user, title, body, urgency=1, affected=1):
        if user["role"] != "employee":
            raise Denied("퀘스트는 사원 모드에서 올립니다.")
        title, body = self.check_text(title, body)
        try:
            urgency, affected = int(urgency), int(affected)
        except (TypeError, ValueError):
            raise Invalid("긴급도와 영향 인원은 숫자입니다.") from None
        if urgency not in (1, 2, 3) or not 1 <= affected <= 5000:
            raise Invalid("긴급도는 1~3, 영향 인원은 1~5000명입니다.")
        p = self.preview(title, body, urgency, affected)
        now = self.now()
        tid = self.store.insert(
            "tickets", title=title, body=body, category=p["classification"]["category"], rank=p["rank"], status="new",
            urgency=urgency, affected=affected, requester_id=user["id"], created=iso(now), updated=iso(now),
            due=iso(now + timedelta(hours=SLA_HOURS[p["rank"]])),
            ai={"classification": p["classification"], "rank_reasons": p["rank_reasons"]})
        self.event(tid, user["id"], "created", "퀘스트를 올렸습니다.")
        self.reward(user, tid, game.REPORT_XP, "퀘스트 의뢰")
        self.badge(user["id"], "first_report")
        if p["clear"]:
            self.badge(user["id"], "clear_report")
        self.dispatch(tid)
        return tid

    # -- AI dispatch --------------------------------------------------------
    def dispatch(self, tid, reason="new"):
        """Run the AI on one quest and act according to the admin's policy."""
        t = self.ticket(tid)
        s = self.settings()
        cls = (t["ai"] or {}).get("classification") or self.model().classify(t["title"] + " " + t["body"]).as_dict()
        cands = assign.score(self.tech_stats(), t["category"], t["rank"], s["weights"])
        top = next((c for c in cands if c.eligible), None)
        policy = s["policies"].get(t["category"], "auto")
        if not s["ai_enabled"]:
            decision, why = "paused", "관리자가 AI 자동 배정을 멈췄습니다."
        elif policy == "manual":
            decision, why = "manual", f"{CATEGORIES[t['category']]}는 관리자가 직접 배정하도록 정해져 있습니다."
        elif cls["confidence"] < s["threshold"] and t["category"] == cls["category"]:
            decision, why = "review", f"분야 판단 확신도 {cls['confidence']:.0%}가 기준 {s['threshold']:.0%}보다 낮습니다."
        elif top is None:
            decision, why = "review", "지금 배정할 수 있는 담당자가 없습니다(근무·슬롯·레벨·분야)."
        elif policy == "review" or t["rank"] in s["review_ranks"]:
            decision, why = "review", ("이 분야는 관리자 승인 후 배정합니다." if policy == "review" else f"{t['rank']}급은 관리자 승인 후 배정합니다.")
        else:
            decision, why = "auto", "정책에 따라 점수가 가장 높은 담당자에게 자동 배정했습니다."
        summary = (f"{top.name} · {', '.join(top.reasons[:2])}" if top else "추천 담당자 없음")
        ai = {**(t["ai"] or {}), "classification": cls, "candidates": [c.as_dict() for c in cands[:5]],
              "suggested": top.user_id if top else None, "decision": decision, "why": why, "policy": policy,
              "weights": s["weights"], "at": iso(self.now()), "trigger": reason,
              "summary": summary if decision == "auto" else why, "model": self.model_info()}
        self.store.update("tickets", tid, ai=ai, updated=iso(self.now()))
        self.event(tid, None, "ai", why, decision=decision, suggested=top.user_id if top else None,
                   confidence=cls["confidence"])
        if decision == "auto":
            self.assign(tid, top.user_id, "ai", f"AI 배정 · {', '.join(top.reasons[:3])}")
        return decision

    def assign(self, tid, tech_id, by, reason, actor=None):
        t = self.ticket(tid)
        tech = self.user(tech_id)
        if not tech or tech["role"] != "tech":
            raise Invalid("담당자를 찾을 수 없습니다.")
        if t["status"] in ("resolved", "closed"):
            raise Invalid("이미 해결된 퀘스트입니다.")
        status = "assigned" if t["status"] in ("new", "assigned") else t["status"]
        self.store.update("tickets", tid, assignee_id=tech_id, assigned_by=by, status=status, updated=iso(self.now()))
        self.event(tid, actor, "assigned", reason, to=tech_id, frm=t["assignee_id"], by=by)

    # -- admin control ------------------------------------------------------
    def require(self, user, *roles):
        if user["role"] not in roles:
            raise Denied("이 작업을 할 권한이 없습니다.")

    def approve(self, user, tid):
        self.require(user, "admin")
        t = self.ticket(tid)
        sug = (t["ai"] or {}).get("suggested")
        if not sug:
            raise Invalid("AI 추천 담당자가 없습니다. 직접 고르세요.")
        self.assign(tid, sug, "admin_approved", "관리자가 AI 추천을 승인했습니다.", user["id"])

    def override(self, user, tid, tech_id, reason):
        self.require(user, "admin")
        reason = (reason or "").strip()
        if len(reason) < 2:
            raise Invalid("배정을 바꾸는 이유를 적어 주세요. AI 점검에 쓰입니다.")
        t = self.ticket(tid)
        sug = (t["ai"] or {}).get("suggested")
        by = "admin" if sug != int(tech_id) else "admin_approved"
        self.assign(tid, int(tech_id), by, f"관리자 지정 · {reason[:200]}", user["id"])
        if sug and sug != int(tech_id):
            self.event(tid, user["id"], "override", reason[:200], ai=sug, chosen=int(tech_id))

    def reclassify(self, user, tid, category, rank, reason):
        self.require(user, "admin", "tech")
        if category not in CATEGORIES or rank not in RANKS:
            raise Invalid("분야 또는 등급이 올바르지 않습니다.")
        t = self.ticket(tid)
        if (category, rank) == (t["category"], t["rank"]):
            return
        due = parse(t["created"]) + timedelta(hours=SLA_HOURS[rank])
        self.store.update("tickets", tid, category=category, rank=rank, due=iso(due), updated=iso(self.now()))
        self.event(tid, user["id"], "reclassified", (reason or "").strip()[:200],
                   frm=[t["category"], t["rank"]], to=[category, rank])
        if category != t["category"]:
            # A human correction teaches the model more than a routine close.
            self.learn(t["title"] + " " + t["body"], category, "correction", tid, weight=3)
        if t["status"] == "new":
            self.dispatch(tid, "reclassified")

    def redispatch(self, user, tid):
        self.require(user, "admin")
        t = self.ticket(tid)
        if t["status"] not in OPEN:
            raise Invalid("진행 중인 퀘스트만 다시 배정할 수 있습니다.")
        return self.dispatch(tid, "admin")

    def update_settings(self, user, patch: dict):
        self.require(user, "admin")
        s = self.settings()
        changed = {}
        if "ai_enabled" in patch:
            changed["ai_enabled"] = bool(patch["ai_enabled"])
        if "threshold" in patch:
            th = float(patch["threshold"])
            if not 0 <= th <= 0.95:
                raise Invalid("확신도 기준은 0~95%입니다.")
            changed["threshold"] = th
        if "weights" in patch:
            w = {k: float(v) for k, v in patch["weights"].items() if k in assign.DEFAULT_WEIGHTS}
            if any(v < 0 or v > 1 for v in w.values()) or sum({**s["weights"], **w}.values()) <= 0:
                raise Invalid("가중치는 0~1이며 합이 0보다 커야 합니다.")
            changed["weights"] = {**s["weights"], **w}
        if "policies" in patch:
            p = {k: v for k, v in patch["policies"].items() if k in CATEGORIES}
            if any(v not in POLICIES for v in p.values()):
                raise Invalid("배정 정책이 올바르지 않습니다.")
            changed["policies"] = {**s["policies"], **p}
        if "review_ranks" in patch:
            r = [x for x in patch["review_ranks"] if x in RANKS]
            changed["review_ranks"] = r
        if "reassign_off_shift" in patch:
            changed["reassign_off_shift"] = bool(patch["reassign_off_shift"])
        for k, v in changed.items():
            self.store.put_setting(k, v)
        if changed:
            self.store.insert("xp_log", user_id=user["id"], amount=0, reason="설정 변경 " + ", ".join(changed), at=iso(self.now()))
        return self.settings()

    def update_tech(self, user, uid, patch):
        target = self.user(uid)
        if not target or target["role"] != "tech":
            raise Invalid("담당자를 찾을 수 없습니다.")
        if user["role"] != "admin" and not (user["id"] == uid and set(patch) <= {"on_shift"}):
            raise Denied("자기 근무 상태만 바꿀 수 있습니다.")
        f = {}
        if "on_shift" in patch:
            f["on_shift"] = 1 if patch["on_shift"] else 0
        if "max_load" in patch:
            n = int(patch["max_load"])
            if not 1 <= n <= 20:
                raise Invalid("동시 담당 수는 1~20건입니다.")
            f["max_load"] = n
        if "skills" in patch:
            sk = {k: int(v) for k, v in patch["skills"].items() if k in CATEGORIES}
            if any(not 0 <= v <= 5 for v in sk.values()):
                raise Invalid("숙련도는 0~5입니다.")
            f["skills"] = {**target["skills"], **sk}
        self.store.update("users", uid, **f)
        if f.get("on_shift") == 0 and self.settings()["reassign_off_shift"]:
            self.hand_off(uid)
        return self.public(self.user(uid))

    def hand_off(self, uid):
        """Quests not yet started by someone who went off shift go back to the AI."""
        for t in self.store.q("select * from tickets where assignee_id=? and status='assigned'", (uid,)):
            self.event(t["id"], None, "handoff", "담당자가 근무를 마쳐 다시 배정합니다.")
            self.store.update("tickets", t["id"], assignee_id=None, status="new", assigned_by="none")
            self.dispatch(t["id"], "off_shift")

    # -- quest actions ------------------------------------------------------
    def act(self, user, tid, action, data=None):
        data = data or {}
        t = self.ticket(tid)
        if not t or not self.can_see(user, t):
            raise Invalid("퀘스트를 찾을 수 없습니다.")
        mine = t["assignee_id"] == user["id"]
        now = iso(self.now())
        if action == "claim":
            self.require(user, "tech")
            if t["status"] != "new":
                raise Invalid("아직 배정되지 않은 퀘스트만 자원할 수 있습니다.")
            u = next(x for x in self.tech_stats() if x["id"] == user["id"])
            if game.level(u["xp"]) < game.MIN_LEVEL[t["rank"]]:
                raise Invalid(f"{t['rank']}급은 Lv.{game.MIN_LEVEL[t['rank']]}부터 자원할 수 있습니다.")
            self.assign(tid, user["id"], "self", "담당자가 자원했습니다.", user["id"])
        elif action == "start":
            if not mine or t["status"] not in ("assigned", "on_hold"):
                raise Invalid("배정된 담당자만 시작할 수 있습니다.")
            self.store.update("tickets", tid, status="in_progress", started=t["started"] or now, updated=now)
            self.event(tid, user["id"], "started", "작업을 시작했습니다.")
        elif action == "hold":
            if not mine or t["status"] != "in_progress":
                raise Invalid("진행 중인 담당자만 보류할 수 있습니다.")
            note = (data.get("note") or "").strip()
            if not note:
                raise Invalid("의뢰인에게 무엇이 필요한지 적어 주세요.")
            self.store.update("tickets", tid, status="on_hold", updated=now)
            self.event(tid, user["id"], "hold", note[:500])
        elif action == "resolve":
            if not mine or t["status"] not in ("in_progress", "on_hold"):
                raise Invalid("진행 중인 담당자만 해결할 수 있습니다.")
            sol = (data.get("solution") or "").strip()
            if len(sol) < 5:
                raise Invalid("어떻게 해결했는지 5자 이상 적어 주세요.")
            self.store.update("tickets", tid, status="resolved", resolved=now, solution=sol[:2000], updated=now)
            self.event(tid, user["id"], "resolved", sol[:2000])
            if data.get("guide"):
                steps = [s.strip() for s in re.split(r"\n+", sol) if s.strip()][:10]
                self.store.insert("guides", category=t["category"], title=t["title"][:80], steps=steps,
                                  author_id=user["id"], created=now, ticket_id=tid)
                self.reward(user, tid, game.GUIDE_XP, "공략집 작성")
                self.badge(user["id"], "guide_writer")
        elif action == "confirm":
            if t["requester_id"] != user["id"] or t["status"] != "resolved":
                raise Invalid("의뢰인이 해결을 확인할 수 있습니다.")
            rating = int(data.get("rating") or 0)
            if not 1 <= rating <= 5:
                raise Invalid("평점은 1~5입니다.")
            self.close(t, user, rating)
        elif action == "reopen":
            if t["requester_id"] != user["id"] or t["status"] != "resolved":
                raise Invalid("확인 대기 중인 퀘스트만 다시 열 수 있습니다.")
            why = (data.get("note") or "").strip()
            if not why:
                raise Invalid("무엇이 아직 안 되는지 적어 주세요.")
            self.store.update("tickets", tid, status="in_progress", resolved=None, reopen_count=t["reopen_count"] + 1, updated=now)
            self.event(tid, user["id"], "reopened", why[:500])
        elif action == "comment":
            text = (data.get("text") or "").strip()
            if not text or len(text) > 2000:
                raise Invalid("메시지는 1~2000자입니다.")
            self.event(tid, user["id"], "comment", text)
            if t["status"] == "on_hold" and t["requester_id"] == user["id"]:
                self.store.update("tickets", tid, status="in_progress", updated=now)
                self.event(tid, None, "resumed", "의뢰인이 답해 다시 진행합니다.")
        else:
            raise Invalid("알 수 없는 동작입니다.")
        return self.view(self.ticket(tid), user, detail=True)

    def close(self, t, requester, rating):
        now = self.now()
        sla = self.sla(t)
        within = sla is not None and not sla["breached"]
        xp, why = game.quest_xp(t["rank"], within, rating)
        self.store.update("tickets", t["id"], status="closed", closed=iso(now), rating=rating, xp_awarded=xp, updated=iso(now))
        self.event(t["id"], requester["id"], "closed", f"평점 {rating}", rating=rating)
        tech = self.user(t["assignee_id"])
        if tech:
            self.reward(tech, t["id"], xp, " · ".join(why))
            self.badge(tech["id"], "first_clear")
            if t["rank"] == "S":
                self.badge(tech["id"], "s_clear")
            if now.astimezone().hour >= 22:
                self.badge(tech["id"], "night_owl")
            last = self.store.q("select * from tickets where assignee_id=? and status='closed' order by closed desc limit 5", (tech["id"],))
            if len(last) == 5 and all(not self.sla(x)["breached"] for x in last):
                self.badge(tech["id"], "sla_streak_5")
            fives = self.store.one("select count(*) n from tickets where assignee_id=? and rating=5", (tech["id"],))["n"]
            if fives >= 3:
                self.badge(tech["id"], "five_star_3")
        self.reward(requester, t["id"], game.CONFIRM_XP, "해결 확인·평가")
        self.badge(requester["id"], "reviewer")
        self.learn(t["title"] + " " + t["body"], t["category"], "closed", t["id"])

    # -- rewards ------------------------------------------------------------
    def reward(self, user, tid, amount, reason):
        self.store.x("update users set xp=xp+? where id=?", (amount, user["id"]))
        self.store.insert("xp_log", user_id=user["id"], ticket_id=tid, amount=amount, reason=reason, at=iso(self.now()))

    def badge(self, uid, code):
        self.store.x("insert or ignore into badges(user_id,code,at) values(?,?,?)", (uid, code, iso(self.now())))

    def progress(self, user):
        u = self.user(user["id"])
        p = self.public(u, full=True)
        p["badges"] = [{"code": b["code"], "name": game.BADGES[b["code"]][0], "text": game.BADGES[b["code"]][1], "at": b["at"]}
                       for b in self.store.q("select * from badges where user_id=? order by at", (u["id"],))]
        p["log"] = self.store.q("select * from xp_log where user_id=? and amount>0 order by id desc limit 12", (u["id"],))
        if u["role"] == "tech":
            today = iso(self.now().replace(hour=0, minute=0, second=0, microsecond=0))
            stats = {
                "closed_today": self.store.one("select count(*) n from tickets where assignee_id=? and status='closed' and closed>=?", (u["id"], today))["n"],
                "late_open": sum(1 for t in self.store.q(f"select * from tickets where assignee_id=? and status in {OPEN}", (u["id"],)) if self.sla(t)["breached"]),
                "guides_today": self.store.one("select count(*) n from guides where author_id=? and created>=?", (u["id"], today))["n"],
            }
            p["missions"] = game.missions(stats)
        return p

    def leaderboard(self, role="tech"):
        start = iso(self.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0))
        rows = self.store.q("""select u.id, sum(l.amount) xp from xp_log l join users u on u.id=l.user_id
                               where u.role=? and l.at>=? group by u.id order by xp desc""", (role, start))
        out = []
        for i, r in enumerate(rows, 1):
            u = self.user(r["id"])
            closed = self.store.one("select count(*) n, avg(rating) r from tickets where assignee_id=? and closed>=?", (u["id"], start))
            out.append({"place": i, "season_xp": r["xp"], "closed": closed["n"], "rating": round(closed["r"] or 0, 2), **self.public(u)})
        return out

    # -- SLA watch ----------------------------------------------------------
    def tick(self):
        """Warn at 75 % of the promised time, flag a breach, once each."""
        for t in self.store.q(f"select * from tickets where status in {OPEN}"):
            s = self.sla(t)
            flags = set(t["flags"] or [])
            new = set()
            if s["used"] >= 0.75 and "warn" not in flags:
                new.add("warn")
                self.event(t["id"], None, "sla_warning", f"약속 시간의 {round(s['used'] * 100)}%가 지났습니다.")
            if s["breached"] and "breach" not in flags:
                new.add("breach")
                self.event(t["id"], None, "sla_breach", "약속 시간을 넘겼습니다. 관리자에게 알립니다.")
            if new:
                self.store.update("tickets", t["id"], flags=sorted(flags | new))

    # -- admin overview -----------------------------------------------------
    def overview(self, user):
        self.require(user, "admin")
        self.tick()
        open_rows = self.store.q(f"select * from tickets where status in {OPEN}")
        review = [self.view(t, user) | {"ai": t["ai"]} for t in open_rows if t["status"] == "new"]
        decisions = self.store.q("select e.*, t.title, t.rank, t.category from events e join tickets t on t.id=e.ticket_id where e.kind='ai' order by e.id desc limit 30")
        assigned_by = Counter(t["assigned_by"] for t in self.store.q("select assigned_by from tickets where assigned_by!='none'"))
        overrides = self.store.one("select count(*) n from events where kind='override'")["n"]
        corrections = self.store.one("select count(*) n from events where kind='reclassified' and json_extract(data,'$.frm[0]')!=json_extract(data,'$.to[0]')")["n"]
        ai_assigned = assigned_by.get("ai", 0) + assigned_by.get("admin_approved", 0)
        roster = []
        for s in self.tech_stats():
            u = self.user(s["id"])
            roster.append({**self.public(u), "open": s["open"], "today": s["today"]})
        return {
            "counts": {"open": len(open_rows), "review": len(review),
                       "risk": sum(1 for t in open_rows if self.sla(t)["used"] >= 0.75),
                       "breach": sum(1 for t in open_rows if self.sla(t)["breached"]),
                       "by_rank": Counter(t["rank"] for t in open_rows)},
            "review": review,
            "feed": [{"ticket_id": d["ticket_id"], "title": d["title"], "rank": d["rank"], "category": d["category"],
                      "at": d["at"], "text": d["text"], **d["data"]} for d in decisions],
            "accuracy": {"ai_assigned": ai_assigned, "overrides": overrides, "corrections": corrections,
                         "kept": round(1 - overrides / ai_assigned, 3) if ai_assigned else None,
                         "by": dict(assigned_by)},
            "roster": roster, "settings": self.settings(), "model": self.model_info(),
            "risk": [self.view(t, user) for t in open_rows if self.sla(t)["used"] >= 0.75],
        }
