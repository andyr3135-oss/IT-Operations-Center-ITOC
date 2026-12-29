"""The help desk: quests from report to close, AI dispatch and admin control.

Every route goes through this class. It checks who may do what, writes a
timeline event for each step and keeps the AI's reasons next to its
decision so a person can see why and change it.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import assign, career, triage
from .base import OPEN, Denied, Invalid, add_work_hours, is_working, iso, next_working, parse, work_time
from .incidents import Incidents
from .link import is_auto
from .store import Store
from .triage import CATEGORIES, CODES, RANK_HINT, RANKS, SLA_HOURS
from .duty import Duty
from .growth import Growth
from .upkeep import Upkeep

STATUSES = {
    "new": "접수", "assigned": "배정", "in_progress": "진행 중", "on_hold": "보류",
    "resolved": "확인 대기", "closed": "완료",
}
GUIDE_STATUSES = {"pending": "승인 대기", "rejected": "반려", "approved": "공개", "archived": "내림"}
POLICIES = {"auto": "자동 배정", "review": "추천 후 관리자 승인", "manual": "관리자 직접 배정"}
DEFAULT_SETTINGS = {
    "ai_enabled": True,
    "threshold": 0.45,                       # below this the AI asks an admin
    "weights": dict(assign.DEFAULT_WEIGHTS),
    "policies": {c: "auto" for c in CATEGORIES},
    "review_ranks": [],                      # ranks an admin always approves, e.g. ["S"]
    "reassign_off_shift": True,
    "confirm_days": 1,                       # solved, no answer: complete by itself (working days)
    "hold_days": 3,                          # question to the requester, no answer (working days)
    "reopen_days": 7,                        # a completed ticket can be opened again
    "incident_min": 3,                       # similar reports that suggest one outage
    "incident_minutes": 60,                  # ... within this time
    "draft_auto": True,                      # weekly guide drafts from repeated problems
    "draft_min": 3,
    "sms_requester": True,                   # text the requester when an answer is needed
}
LIMITS = {"confirm_days": (1, 10, "해결 확인 기한"), "hold_days": (1, 20, "보류 답변 기한"), "reopen_days": (0, 90, "다시 열기 기간"),
          "incident_min": (2, 20, "장애 제안 건수"), "incident_minutes": (5, 1440, "장애 제안 시간"), "draft_min": (2, 20, "가이드 초안 건수")}


MAX_PHOTO = 8 * 1024 * 1024     # bytes per photo after the app shrinks it
MAX_PHOTOS = 8                   # per ticket
IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def sniff(data: bytes) -> str | None:
    """Trust the bytes, not the header the client sent."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


# Lists read only what a card shows. The full `ai` column (scores of every
# candidate) is large JSON; decoding it per row was half of the list time.
LIST_SQL = """select id, title, category, rank, status, urgency, affected, created, updated, started, resolved, closed,
  rating, assigned_by, reopen_count, flags, due, sla_from, confirm_due, hold_due, requester_id, assignee_id,
  incident_id, (select i.title from incidents i where i.id = tickets.incident_id) incident_title,
  (select i.status from incidents i where i.id = tickets.incident_id) incident_status,
  json_extract(ai, '$.decision') ai_decision, json_extract(ai, '$.classification.confidence') ai_conf,
  json_extract(ai, '$.classification.category') ai_cat, json_extract(ai, '$.summary') ai_summary,
  (select count(*) from attachments a where a.ticket_id = tickets.id) photos
  from tickets"""
SLA_SQL = "select id, rank, created, sla_from, due, resolved, flags from tickets"
REVIEW_SQL = LIST_SQL.replace("\n  from tickets", ", ai\n  from tickets")
PRIORITY_ORDER = "case rank when 'S' then 0 when 'A' then 1 when 'B' then 2 else 3 end"
# Own lists: everything unfinished, plus the newest completed ones the page shows.
MINE_SQL = LIST_SQL + """ where {who}=? and (status!='closed' or id in
  (select id from tickets where {who}=? and status='closed' order by id desc limit 5)) order by id desc"""
PERF_SQL = "select id, rank, status, created, sla_from, due, resolved, rating, reopen_count, flags from tickets"
SHOW_MAX = 50   # queue cards on the overview; the counts still cover everything


class Desk(Incidents, Upkeep, Duty, Growth):
    def __init__(self, store: Store, clock=None):
        self.store = store
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.lock = threading.RLock()
        self._model = None
        self._off = None
        self.notifier = None      # set by the web app once the demo data is in
        self.link = None          # tickets from PLAC, set by the web app
        self.access = None        # server work in PTAC, set by the web app
        for k, v in DEFAULT_SETTINGS.items():
            if store.setting(k) is None:
                store.put_setting(k, v)
        self.office_hours_rule()
        self.growth_ready()

    def now(self) -> datetime:
        return self.clock()

    def alert(self, kind, tid):
        """Tell people outside the app. Demo tickets stay inside, and a problem
        here must never stop the work on the ticket."""
        if self.notifier is None:
            return
        try:
            t = self.ticket(tid)
            if "demo" not in (t["flags"] or []):
                self.notifier.alert(kind, t)
        except Exception as e:
            print(f"ITOC: 알림 준비 오류 {type(e).__name__}", file=sys.stderr)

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

    def people(self):
        """Everyone by id, read once per request instead of once per row."""
        return {u["id"]: u for u in self.store.q("select * from users")}

    def users(self, role=None):
        if role:
            return self.store.q("select * from users where role=? and login not like '@%' order by name", (role,))
        return self.store.q("select * from users where login not like '@%' order by role, name")

    def public(self, u, full=False):
        if not u:
            return None
        p = {"id": u["id"], "name": u["name"], "role": u["role"], "dept": u["dept"], "title": u["title"],
             "color": u["color"]}
        if u["role"] == "tech":
            p.update(stage=career.stage(u["points"]), skills=self.steps(u, self.gained(u["id"]).get(u["id"], {})) if full else None, on_shift=bool(u["on_shift"]), max_load=u["max_load"])
        return p

    @staticmethod
    def status_label(status):
        return STATUSES[status]

    def tech_stats(self):
        """Inputs for assignment scoring, one dict per technician."""
        today = self.now().replace(hour=0, minute=0, second=0, microsecond=0)
        out, gained = [], self.gained()
        for u in self.users("tech"):
            open_n = self.store.one(f"select count(distinct coalesce('i' || incident_id, id)) n from tickets where assignee_id=? and status in {OPEN}", (u["id"],))["n"]
            closed = self.store.q("select category, count(*) n from tickets where assignee_id=? and status='closed' group by category", (u["id"],))
            today_n = self.store.one("select count(*) n from events where kind='assigned' and at>=? and json_extract(data,'$.to')=?",
                                     (iso(today), u["id"]))["n"]
            by_cat = {r["category"]: r["n"] for r in closed}
            out.append({"id": u["id"], "name": u["name"], "skills": self.steps(u, gained.get(u["id"], {})), "xp": u["points"],
                        "on_shift": u["on_shift"], "max_load": u["max_load"], "open": open_n,
                        "closed_by_cat": by_cat, "closed_total": sum(by_cat.values()), "today": today_n})
        return out

    # -- reading ------------------------------------------------------------
    def ticket(self, tid):
        return self.store.one("select * from tickets where id=?", (tid,))

    def events(self, tid):
        return self.store.q("select * from events where ticket_id=? order by id", (tid,))

    def public_events(self, tid):
        """The timeline for the requester: what happened, without the notes staff
        write for each other (why someone was picked) or the numbers behind it."""
        out = []
        for e in self.events(tid):
            if e["kind"] in ("override", "access", "access_note"):
                continue
            text = e["text"]
            if e["kind"] == "assigned" and e["data"].get("by") in ("admin", "admin_approved"):
                text = "관리자가 담당자를 정했습니다."
            elif e["kind"] == "reclassified":
                text = ""
            out.append({**e, "text": text, "data": {}})
        return out

    def event(self, tid, actor, kind, text="", **data):
        self.store.insert("events", ticket_id=tid, at=iso(self.now()), actor_id=actor, kind=kind, text=text, data=data)

    def can_see(self, user, t):
        return user["role"] in ("tech", "admin") or t["requester_id"] == user["id"]

    # P1 is counted around the clock, everything else in office hours only.
    def target(self, rank, start):
        hours = SLA_HOURS[rank]
        return iso(start + timedelta(hours=hours) if rank == "S" else add_work_hours(start, hours, self.days_off()))

    def span(self, t, start, end):
        """Seconds that count between two moments for this ticket."""
        return ((end - start) if t["rank"] == "S" else work_time(start, end, self.days_off())).total_seconds()

    def sla(self, t):
        """Remaining seconds and share of the promised time used."""
        due, created = parse(t["due"]), parse(t["sla_from"] or t["created"])
        end = parse(t["resolved"]) or self.now()
        if not due:
            return None
        late = end > due
        total = self.span(t, created, due)
        left = -self.span(t, due, end) if late else self.span(t, end, due)
        return {"due": t["due"], "left": round(left), "total": round(total),
                "used": round(min(max(1 - left / total, 0), 9), 3) if total > 0 else float(late),
                "breached": late, "running": t["rank"] == "S" or is_working(self.now(), self.days_off())}

    def view(self, t, user, detail=False, people=None):
        get = people.get if people is not None else self.user
        req, tech = get(t["requester_id"]), get(t["assignee_id"]) if t["assignee_id"] else None
        v = {k: t[k] for k in ("id", "title", "category", "rank", "status", "urgency", "affected", "created", "updated",
                               "started", "resolved", "closed", "rating", "assigned_by", "reopen_count", "flags")}
        v.update(category_label=CATEGORIES[t["category"]], rank_label=RANKS[t["rank"]], rank_code=CODES[t["rank"]],
                 status_label=STATUSES[t["status"]],
                 photos=t["photos"] if "photos" in t else self.store.one("select count(*) n from attachments where ticket_id=?", (t["id"],))["n"],
                 requester=self.public(req), assignee=self.public(tech), sla=self.sla(t), incident=None,
                 answer_due=t["confirm_due"] if t["status"] == "resolved" else t["hold_due"] if t["status"] == "on_hold" else None)
        if t["incident_id"]:
            i = {"title": t["incident_title"], "status": t["incident_status"]} if "incident_title" in t else self.incident(t["incident_id"])
            v["incident"] = {"id": t["incident_id"], "title": i["title"], "open": i["status"] == "open"}
        if "ai_decision" in t:
            v["ai"] = {"decision": t["ai_decision"], "confidence": t["ai_conf"], "category": t["ai_cat"], "summary": t["ai_summary"]}
            return v
        ai = t["ai"] or {}
        v["ai"] = {"decision": ai.get("decision"), "confidence": (ai.get("classification") or {}).get("confidence"),
                   "category": (ai.get("classification") or {}).get("category"), "summary": ai.get("summary")}
        if detail:
            v["body"], v["solution"] = t["body"], t["solution"]
            v["can_reopen"] = t["requester_id"] == user["id"] and self._reopenable(t)
            staff = user["role"] in ("tech", "admin")
            v["events"] = [{**e, "actor": (self.user(e["actor_id"]) or {}).get("name")}
                           for e in (self.events(t["id"]) if staff else self.public_events(t["id"]))]
            if staff:
                v["ai"] = ai
            else:
                # Employees see the outcome in plain words, not the score sheet.
                v["ai"] = {"decision": ai.get("decision"), "summary": ai.get("summary"),
                           "category": (ai.get("classification") or {}).get("category")}
            v["guides"] = self.guides(t["category"], t["title"] + " " + t["body"], 3)
            v["attachments"] = self.attachments(t["id"])
            v["can_access"] = bool(self.access and self.access.allowed(user, t))
            v["link"] = self.link.last(t["id"]) if self.link and is_auto(t) else None
        return v

    @staticmethod
    def _my_column(user):
        return "requester_id" if user["role"] == "employee" else "assignee_id"

    def closed_count(self, user):
        return self.store.one(f"select count(*) n from tickets where {self._my_column(user)}=? and status='closed'", (user["id"],))["n"]

    def list(self, user, scope="mine", status=None):
        if scope == "mine":
            rows = self.store.q(MINE_SQL.format(who=self._my_column(user)), (user["id"], user["id"]))
        elif scope == "board":
            if user["role"] == "employee":
                raise Denied("담당자와 관리자만 볼 수 있습니다.")
            rows = self.store.q(LIST_SQL + f" where status in {OPEN} order by id desc")
        elif scope == "all":
            if user["role"] != "admin":
                raise Denied("관리자만 볼 수 있습니다.")
            if status and status not in STATUSES:
                raise Invalid("상태가 올바르지 않습니다.")
            rows = self.store.q(LIST_SQL + (" where status=?" if status else "") + " order by id desc limit 300",
                                (status,) if status else ())
        else:
            raise Invalid("목록 범위가 올바르지 않습니다.")
        if status:
            rows = [r for r in rows if r["status"] == status]
        people = self.people()
        return [self.view(r, user, people=people) for r in rows]

    # -- photos -------------------------------------------------------------
    @property
    def photo_dir(self) -> Path:
        d = self.store.path.parent / "attachments"
        d.mkdir(mode=0o700, exist_ok=True)
        return d

    def attachments(self, tid):
        return [{k: a[k] for k in ("id", "name", "mime", "size", "created", "user_id")} | {"by": (self.user(a["user_id"]) or {}).get("name")}
                for a in self.store.q("select * from attachments where ticket_id=? order by id", (tid,))]

    def can_attach(self, user, t):
        return (t["requester_id"] == user["id"] or t["assignee_id"] == user["id"] or user["role"] == "admin")

    def attach(self, user, tid, name, data: bytes):
        t = self.ticket(tid)
        if not t or not self.can_see(user, t):
            raise Invalid("요청을 찾을 수 없습니다.")
        if not self.can_attach(user, t):
            raise Denied("요청자, 담당자, 관리자만 사진을 붙일 수 있습니다.")
        if t["status"] == "closed":
            raise Invalid("완료된 요청에는 사진을 붙일 수 없습니다.")
        if not data:
            raise Invalid("빈 파일입니다.")
        if len(data) > MAX_PHOTO:
            raise Invalid("사진은 한 장에 8MB 이하입니다.")
        mime = sniff(data)
        if not mime:
            raise Invalid("JPEG, PNG, WebP 사진만 올릴 수 있습니다.")
        if self.store.one("select count(*) n from attachments where ticket_id=?", (tid,))["n"] >= MAX_PHOTOS:
            raise Invalid(f"사진은 요청 하나에 {MAX_PHOTOS}장까지입니다.")
        digest = hashlib.sha256(data).hexdigest()
        name = re.sub(r"[\x00-\x1f/\\\\]", "_", (name or "photo").strip())[:80] or "photo"
        # Stored under a random name; the original name is only a label.
        file = f"{os.urandom(12).hex()}.{IMAGE_TYPES[mime]}"
        path = self.photo_dir / file
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        aid = self.store.insert("attachments", ticket_id=tid, user_id=user["id"], name=name, mime=mime, size=len(data),
                                sha256=digest, file=file, created=iso(self.now()))
        self.event(tid, user["id"], "photo", name, attachment=aid)
        return aid

    def photo(self, user, aid):
        a = self.store.one("select * from attachments where id=?", (aid,))
        t = self.ticket(a["ticket_id"]) if a else None
        if not a or not self.can_see(user, t):
            raise Invalid("사진을 찾을 수 없습니다.")
        return self.photo_dir / a["file"], a["mime"]

    # -- guides (해결 가이드) --------------------------------------------------
    # Technicians propose, an admin approves. Everyone reads approved guides only.
    def _guide_view(self, g, people=None):
        v = {k: g[k] for k in ("id", "category", "title", "steps", "uses", "created")}
        v["category_label"] = CATEGORIES[g["category"]]
        if people is not None:  # proposals: who, from which ticket, and the answer
            author = people.get(g["author_id"])
            v |= {"status": g["status"], "status_label": GUIDE_STATUSES[g["status"]], "ticket_id": g["ticket_id"],
                  "note": g["review_note"] or "", "sources": g["sources"] or [], "author": self.public(author) if author else None}
        return v

    def guides(self, category=None, text="", limit=20):
        rows = self.store.q("select * from guides where status='approved'" + (" and category=?" if category else "") +
                            " order by uses desc, id", (category,) if category else ())
        if text:
            want = set(triage.tokens(text))
            rows.sort(key=lambda g: -len(want & set(triage.tokens(g["title"] + " " + " ".join(g["steps"])))))
        return [self._guide_view(g) for g in rows[:limit]]

    def check_guide(self, category, title, steps):
        if not isinstance(category, str) or category not in CATEGORIES:
            raise Invalid("분야를 골라 주세요.")
        if not isinstance(title, str) or not 2 <= len(title.strip()) <= 80:
            raise Invalid("가이드 제목은 2~80자로 적어 주세요.")
        if not isinstance(steps, list) or not all(isinstance(x, str) for x in steps):
            raise Invalid("해결 순서를 한 줄에 하나씩 적어 주세요.")
        steps = [x.strip() for x in steps if x.strip()]
        if not 1 <= len(steps) <= 10 or any(len(x) > 300 for x in steps):
            raise Invalid("해결 순서는 1~10단계, 한 단계는 300자까지입니다.")
        if re.search(r"[\x00-\x1f]", title.strip() + "".join(steps)):
            raise Invalid("제어 문자는 쓸 수 없습니다.")
        return {"category": category, "title": title.strip(), "steps": steps}

    def propose_guide(self, user, category, title, steps, ticket_id=None):
        """A technician's guide waits for approval; an admin's is public at once."""
        self.require(user, "tech", "admin")
        f = self.check_guide(category, title, steps)
        now = iso(self.now())
        if user["role"] == "admin":
            gid = self.store.insert("guides", **f, author_id=user["id"], created=now, ticket_id=ticket_id,
                                    status="approved", reviewer_id=user["id"], reviewed=now)
            self.audit(user, ticket_id, "guide_added", f"{gid} {f['title']}")
        else:
            gid = self.store.insert("guides", **f, author_id=user["id"], created=now, ticket_id=ticket_id, status="pending")
            self.audit(user, ticket_id, "guide_proposed", f"{gid} {f['title']}")
            self.chat_system(f"{user['name']} 님이 해결 가이드 승인을 요청했습니다: {f['title']}", ticket_id)
        return self._guide_view(self.store.one("select * from guides where id=?", (gid,)), self.people())

    def _own_proposal(self, user, gid):
        self.require(user, "tech")
        g = self.store.one("select * from guides where id=? and author_id=?", (gid, user["id"]))
        if not g:
            raise Invalid("제안을 찾을 수 없습니다.")
        if g["status"] not in ("pending", "rejected"):
            raise Invalid("이미 승인된 가이드입니다.")
        return g

    def revise_guide(self, user, gid, category, title, steps):
        """Change an own proposal; a rejected one goes back to the queue."""
        with self.lock:
            g = self._own_proposal(user, gid)
            f = self.check_guide(category, title, steps)
            self.store.update("guides", gid, **f, status="pending", reviewer_id=None, reviewed=None, review_note="")
            self.audit(user, g["ticket_id"], "guide_revised", f"{gid} {f['title']}")
            if g["status"] == "rejected":
                self.chat_system(f"{user['name']} 님이 해결 가이드를 고쳐 다시 요청했습니다: {f['title']}", g["ticket_id"])
        return {"ok": True}

    def withdraw_guide(self, user, gid):
        with self.lock:
            g = self._own_proposal(user, gid)
            self.store.x("delete from guides where id=?", (gid,))
            self.audit(user, g["ticket_id"], "guide_withdrawn", f"{gid} {g['title']}")
        return {"ok": True}

    def review_guide(self, user, gid, approve, category=None, title=None, steps=None, note=""):
        """Approve the text the admin saw (or edited), or send it back with a reason."""
        self.require(user, "admin")
        if not isinstance(approve, bool):
            raise Invalid("승인 또는 반려를 골라 주세요.")
        with self.lock:
            g = self.store.one("select * from guides where id=?", (gid,))
            if not g:
                raise Invalid("제안을 찾을 수 없습니다.")
            if g["status"] != "pending":
                raise Invalid("이미 처리된 제안입니다.")
            done = {"reviewer_id": user["id"], "reviewed": iso(self.now())}
            if approve:
                f = self.check_guide(category, title, steps)
                self.store.update("guides", gid, **f, **done, status="approved", review_note="")
                edited = any(f[k] != g[k] for k in f)
                self.audit(user, g["ticket_id"], "guide_approved", f"{gid} {f['title']}" + (" (수정)" if edited else ""))
            else:
                note = note.strip() if isinstance(note, str) else ""
                if not 2 <= len(note) <= 300:
                    raise Invalid("반려 이유를 2~300자로 적어 주세요.")
                self.store.update("guides", gid, **done, status="rejected", review_note=note)
                self.audit(user, g["ticket_id"], "guide_rejected", f"{gid} {note}")
        return {"ok": True}

    def _published(self, user, gid, status):
        self.require(user, "admin")
        g = self.store.one("select * from guides where id=?", (gid,))
        if not g or g["status"] != status:
            raise Invalid("가이드를 찾을 수 없습니다. 그 사이 상태가 바뀌었을 수 있습니다.")
        return g

    def edit_guide(self, user, gid, category, title, steps):
        """Change a public guide in place; its helped count stays."""
        with self.lock:
            g = self._published(user, gid, "approved")
            f = self.check_guide(category, title, steps)
            self.store.update("guides", gid, **f)
            self.audit(user, g["ticket_id"], "guide_edited", f"{gid} {g['title']} → {f['title']}")
        return {"ok": True}

    def archive_guide(self, user, gid, archived):
        """Take a guide down, or put it back. Nothing is deleted."""
        if not isinstance(archived, bool):
            raise Invalid("내리기 또는 다시 공개를 골라 주세요.")
        with self.lock:
            g = self._published(user, gid, "approved" if archived else "archived")
            self.store.update("guides", gid, status="archived" if archived else "approved")
            self.audit(user, g["ticket_id"], "guide_archived" if archived else "guide_restored", f"{gid} {g['title']}")
        return {"ok": True}

    def archived_guides(self, user):
        self.require(user, "admin")
        return [self._guide_view(g) for g in self.store.q("select * from guides where status='archived' order by title, id")]

    def guide_proposals(self, user):
        """Admin: everything waiting. Technician: own proposals not yet public."""
        self.require(user, "tech", "admin")
        if user["role"] == "admin":
            rows = self.store.q("select * from guides where status='pending' order by id")
        else:
            rows = self.store.q("select * from guides where author_id=? and status in ('pending','rejected') order by status='pending', id desc", (user["id"],))
        people = self.people()
        return [self._guide_view(g, people) for g in rows]

    def guide_todo(self, user):
        """Menu badge: to review for an admin, to fix for a technician."""
        if user["role"] == "admin":
            return self.store.one("select count(*) n from guides where status='pending'")["n"]
        if user["role"] == "tech":
            return self.store.one("select count(*) n from guides where status='rejected' and author_id=?", (user["id"],))["n"]
        return 0

    def self_fixed(self, user, guide_id):
        g = self.store.one("select * from guides where id=? and status='approved'", (guide_id,))
        if not g:
            raise Invalid("가이드를 찾을 수 없습니다.")
        # One count per person and guide: the number means "people it helped".
        if not self.store.one("select 1 from audit where user_id=? and action='guide_solved' and detail=?", (user["id"], str(guide_id))):
            self.store.x("update guides set uses=uses+1 where id=?", (guide_id,))
            self.audit(user, None, "guide_solved", str(guide_id))
        return {"ok": True}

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

    def report_preview(self, title, body, urgency=1, affected=1):
        """What the writer sees: the triage plus an outage that is already handled."""
        p = self.preview(title, body, urgency, affected)
        i = self.matching_incident(f"{title} {body}")
        p["incident"] = {"id": i["id"], "title": i["title"], "since": i["created"]} if i else None
        return p

    def preview(self, title, body, urgency=1, affected=1):
        text = f"{title} {body}"
        c = self.model().classify(text)
        r, why = triage.rank(text, c.category, int(urgency), int(affected))
        off = self.days_off()
        return {"classification": c.as_dict(), "rank": r, "rank_label": RANKS[r], "rank_code": CODES[r],
                "rank_hint": RANK_HINT[r], "rank_reasons": why,
                "sla_hours": SLA_HOURS[r], "starts": None if r == "S" or is_working(self.now(), off) else iso(next_working(self.now(), off)),
                "guides": self.guides(c.category, text, 3),
                "clear": c.confidence >= 0.6 and len(body) >= 15}

    def create(self, user, title, body, urgency=1, affected=1, incident_id=None, demo=False):
        if user["role"] != "employee":
            raise Denied("요청은 사원 화면에서 접수합니다.")
        title, body = self.check_text(title, body)
        try:
            urgency, affected = int(urgency), int(affected)
        except (TypeError, ValueError):
            raise Invalid("긴급도와 영향 인원은 숫자입니다.") from None
        if urgency not in (1, 2, 3) or not 1 <= affected <= 5000:
            raise Invalid("긴급도는 1~3, 영향 인원은 1~5000명입니다.")
        p = self.preview(title, body, urgency, affected)
        now = self.now()
        with self.lock:
            joined = None
            if incident_id is not None:
                joined = self.matching_incident(f"{title} {body}")
                if not joined or joined["id"] != incident_id:
                    raise Invalid("그 장애는 끝났거나 내용이 다릅니다. ‘접수하기’로 접수해 주세요.")
            tid = self._new_ticket(user, title, body, urgency, affected, p, now, demo)
            if joined:
                ai = {**self.ticket(tid)["ai"], "decision": "incident", "summary": f"‘{joined['title']}’ 장애와 함께 처리합니다."}
                self.store.update("tickets", tid, ai=ai)
                self._join(joined, self.ticket(tid), user["id"], f"같은 문제라고 알려 ‘{joined['title']}’ 장애에 더했습니다.")
                return tid
        self.dispatch(tid)
        if p["rank"] == "S":
            self.chat_system("P1 긴급 요청이 접수되었습니다.", tid)
            self.alert("urgent", tid)
        self._hint(tid)
        return tid

    def _new_ticket(self, user, title, body, urgency, affected, p, now, demo=False, flags=(), said="요청을 접수했습니다."):
        tid = self.store.insert(
            "tickets", title=title, body=body, category=p["classification"]["category"], rank=p["rank"], status="new",
            urgency=urgency, affected=affected, requester_id=user["id"], created=iso(now), updated=iso(now),
            due=self.target(p["rank"], now), flags=["demo"] if demo else [*flags],
            ai={"classification": p["classification"], "rank_reasons": p["rank_reasons"]})
        self.event(tid, user["id"], "created", said)
        return tid

    # -- AI dispatch --------------------------------------------------------
    def dispatch(self, tid, reason="new"):
        """Run the classifier on one ticket and act according to the admin's policy."""
        t = self.ticket(tid)
        s = self.settings()
        cls = (t["ai"] or {}).get("classification") or self.model().classify(t["title"] + " " + t["body"]).as_dict()
        stats = self.tech_stats()
        cands = assign.score(stats, t["category"], t["rank"], s["weights"])
        top = next((c for c in cands if c.eligible), None)
        policy = s["policies"].get(t["category"], "auto")
        # P1 is not held back by capacity, confidence or a category that asks for
        # approval. "Always approve P1", "manual" and the off switch still hold.
        urgent = t["rank"] == assign.URGENT
        unsure = cls["confidence"] < s["threshold"] and t["category"] == cls["category"]
        duty = self.on_duty() if urgent else None
        full = {u["id"] for u in stats if u["open"] >= u["max_load"]}
        if not s["ai_enabled"]:
            decision, why = "paused", "관리자가 자동 배정을 중지했습니다."
        elif policy == "manual":
            decision, why = "manual", f"{CATEGORIES[t['category']]}는 관리자가 직접 배정하도록 정해져 있습니다."
        elif t["rank"] in s["review_ranks"]:
            decision, why = "review", f"{CODES[t['rank']]}은 관리자 승인 후 배정합니다."
        elif duty:
            decision, why = "auto", f"업무 시간 밖의 긴급 요청이라 당직자 {duty['name']}님에게 바로 배정했습니다."
        elif unsure and not urgent:
            decision, why = "review", f"분야 판단 확신도 {cls['confidence']:.0%}가 기준 {s['threshold']:.0%}보다 낮습니다."
        elif top is None:
            decision, why = "review", "지금 배정할 수 있는 담당자가 없습니다(근무·처리량·숙련·분야)."
        elif policy == "review" and not urgent:
            decision, why = "review", "이 분야는 관리자 승인 후 배정합니다."
        elif urgent and (unsure or policy == "review" or top.user_id in full):
            decision, why = "auto", "긴급 요청이라 기다리지 않고 바로 배정했습니다."
        else:
            decision, why = "auto", "정책에 따라 점수가 가장 높은 담당자에게 자동 배정했습니다."
        if duty and decision == "auto":
            pick, name, note = duty["id"], duty["name"], "당직 배정 · 업무 시간 밖 긴급 요청"
        elif top:
            pick, name, note = top.user_id, top.name, f"자동 배정 · {', '.join(top.reasons[:3])}"
        else:
            pick = None
        summary = ("추천 담당자 없음" if not pick else f"{name} · 당직" if duty and decision == "auto" else f"{top.name} · {', '.join(top.reasons[:2])}")
        ai = {**(t["ai"] or {}), "classification": cls, "candidates": [c.as_dict() for c in cands[:5]],
              "suggested": pick, "decision": decision, "why": why, "policy": policy,
              "weights": s["weights"], "at": iso(self.now()), "trigger": reason,
              "summary": summary if decision == "auto" else why, "model": self.model_info()}
        self.store.update("tickets", tid, ai=ai, updated=iso(self.now()))
        self.event(tid, None, "ai", why, decision=decision, suggested=pick,
                   confidence=cls["confidence"])
        if decision == "auto":
            self.assign(tid, pick, "ai", note)
        return decision

    def assign(self, tid, tech_id, by, reason, actor=None):
        t = self.ticket(tid)
        tech = self.user(tech_id)
        if not tech or tech["role"] != "tech":
            raise Invalid("담당자를 찾을 수 없습니다.")
        if t["status"] in ("resolved", "closed"):
            raise Invalid("이미 해결된 요청입니다.")
        status = "assigned" if t["status"] in ("new", "assigned") else t["status"]
        with self.lock:   # an approval checks and assigns in one step
            self.store.update("tickets", tid, assignee_id=tech_id, assigned_by=by, status=status, updated=iso(self.now()))
        self.event(tid, actor, "assigned", reason, to=tech_id, frm=t["assignee_id"], by=by)

    # -- admin control ------------------------------------------------------
    def require(self, user, *roles):
        if user["role"] not in roles:
            raise Denied("이 작업을 할 권한이 없습니다.")

    def _on_its_own(self, t):
        if t and self.in_open_incident(t):
            raise Invalid("장애로 묶인 요청입니다. 장애 화면에서 한 번에 처리해 주세요.")

    def approve(self, user, tid, seen):
        """Give the ticket to the person the admin saw on the button (seen), or to
        nobody: the suggestion may have changed since the page was loaded."""
        self.require(user, "admin")
        with self.lock:
            t = self.ticket(tid)
            if not t:
                raise Invalid("요청을 찾을 수 없습니다.")
            self._on_its_own(t)
            if t["status"] != "new":
                raise Invalid("이미 처리된 요청입니다. 지금 상태를 확인해 주세요.")
            sug = (t["ai"] or {}).get("suggested")
            if not sug:
                raise Invalid("추천 담당자가 없습니다. 직접 고르세요.")
            if type(seen) is not int or seen != sug:
                raise Invalid("그 사이 추천이 바뀌었습니다. 새 추천을 확인해 주세요.")
            if not self.user(sug)["on_shift"]:
                self.dispatch(tid, "off_shift")
                raise Invalid("추천 담당자가 근무를 마쳐 다시 추천했습니다. 확인해 주세요.")
            self.assign(tid, sug, "admin_approved", "관리자가 자동 추천을 승인했습니다.", user["id"])

    def override(self, user, tid, tech_id, reason):
        self.require(user, "admin")
        reason = (reason or "").strip()
        if len(reason) < 2:
            raise Invalid("배정을 바꾸는 이유를 적어 주세요. 자동 배정 점검에 쓰입니다.")
        t = self.ticket(tid)
        self._on_its_own(t)
        sug = (t["ai"] or {}).get("suggested")
        by = "admin" if sug != int(tech_id) else "admin_approved"
        self.assign(tid, int(tech_id), by, f"관리자 지정 · {reason[:200]}", user["id"])
        if sug and sug != int(tech_id):
            self.event(tid, user["id"], "override", reason[:200], ai=sug, chosen=int(tech_id))

    def reclassify(self, user, tid, category, rank, reason):
        self.require(user, "admin", "tech")
        if category not in CATEGORIES or rank not in RANKS:
            raise Invalid("분야 또는 우선순위가 올바르지 않습니다.")
        t = self.ticket(tid)
        if not t:
            raise Invalid("요청을 찾을 수 없습니다.")
        if t["status"] not in OPEN:   # the target time of finished work is part of the monthly numbers
            raise Invalid("처리 중인 요청만 분야와 우선순위를 바꿀 수 있습니다.")
        if (category, rank) == (t["category"], t["rank"]):
            return
        due = self.target(rank, parse(t["sla_from"] or t["created"]))
        self.store.update("tickets", tid, category=category, rank=rank, due=due, updated=iso(self.now()))
        self.event(tid, user["id"], "reclassified", (reason or "").strip()[:200],
                   frm=[t["category"], t["rank"]], to=[category, rank])
        if category != t["category"] and not is_auto(t):
            # A human correction teaches the model more than a routine close.
            self.learn(t["title"] + " " + t["body"], category, "correction", tid, weight=3)
        if t["status"] == "new":
            self.dispatch(tid, "reclassified")
        if rank == "S" and t["rank"] != "S" and t["status"] in OPEN:
            self.alert("urgent", tid)

    def redispatch(self, user, tid):
        self.require(user, "admin")
        t = self.ticket(tid)
        self._on_its_own(t)
        if t["status"] not in OPEN:
            raise Invalid("처리 중인 요청만 다시 배정할 수 있습니다.")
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
            if any(not 0 <= v <= 1 for v in w.values()) or sum({**s["weights"], **w}.values()) <= 0:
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
        for k, (low, high, label) in LIMITS.items():
            if k in patch:
                n = patch[k]
                if isinstance(n, bool) or not isinstance(n, int) or not low <= n <= high:
                    raise Invalid(f"{label}은(는) {low}~{high} 사이의 정수입니다.")
                changed[k] = n
        for k in ("draft_auto", "sms_requester"):
            if k in patch:
                changed[k] = bool(patch[k])
        if "reassign_off_shift" in patch:
            changed["reassign_off_shift"] = bool(patch["reassign_off_shift"])
        for k, v in changed.items():
            self.store.put_setting(k, v)
        if changed:
            self.audit(user, None, "settings", ", ".join(changed))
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
            # What the person brought along. Work already done stays on top of it.
            f["skills"] = self.check_skills(patch["skills"], target["skills"])
            more = career.start_points(f["skills"]) - career.start_points(target["skills"])
            self.store.x("update users set points=max(0, points+?) where id=?", (more, uid))
            self.audit(user, None, "tech_skills", f"{uid} {target['name']}")
        self.store.update("users", uid, **f)
        if f.get("on_shift") == 0 and self.settings()["reassign_off_shift"]:
            self.hand_off(uid)
        return self.public(self.user(uid))

    def hand_off(self, uid):
        """Tickets not yet started by someone who went off shift go back to the AI."""
        duty = self.on_duty()
        for i in self.store.q("select * from incidents where status='open' and lead_id=?", (uid,)):
            m = self._members(i["id"], open_only=True)
            self.chat_system(f"장애 ‘{i['title']}’의 담당자가 근무를 마쳤습니다. 관리자가 담당자를 바꿔 주세요.", m[0]["id"] if m else None)
        for t in self.store.q("select * from tickets where assignee_id=? and status='assigned'", (uid,)):
            if self.in_open_incident(t) or (t["rank"] == assign.URGENT and duty and duty["id"] == uid):
                continue
            self.event(t["id"], None, "handoff", "담당자가 근무를 마쳐 다시 배정합니다.")
            self.store.update("tickets", t["id"], assignee_id=None, status="new", assigned_by="none")
            if self.dispatch(t["id"], "off_shift") == "auto" and duty and t["rank"] == assign.URGENT:
                self.alert("urgent", t["id"])

    # -- quest actions ------------------------------------------------------
    def act(self, user, tid, action, data=None):
        with self.lock:   # the watcher may complete the same ticket
            return self._act(user, tid, action, data)

    def mark_resolved(self, t, user, sol):
        now = self.now()
        due = self.answer_by("confirm_days")
        self.store.update("tickets", t["id"], status="resolved", resolved=iso(now), solution=sol, updated=iso(now),
                          confirm_due=due, hold_due=None, flags=self._without(t, "reminded"))
        self.event(t["id"], user["id"], "resolved", sol)
        self.alert("solved", t["id"])

    @staticmethod
    def _without(t, *names):
        return [f for f in (t["flags"] or []) if f not in names]

    def _reopenable(self, t):
        if t["status"] == "resolved":
            return True
        days = self.settings()["reopen_days"]
        return t["status"] == "closed" and self.now() <= parse(t["closed"]) + timedelta(days=days)

    def _act(self, user, tid, action, data=None):
        data = data or {}
        t = self.ticket(tid)
        if not t or not self.can_see(user, t):
            raise Invalid("요청을 찾을 수 없습니다.")
        mine = t["assignee_id"] == user["id"]
        now = iso(self.now())
        if action in ("start", "hold", "resolve"):
            self._on_its_own(t)
        if action == "claim":
            self.require(user, "tech")
            if t["status"] != "new":
                raise Invalid("아직 배정되지 않은 요청만 직접 맡을 수 있습니다.")
            u = next(x for x in self.tech_stats() if x["id"] == user["id"])
            need = career.MIN_STAGE[t["rank"]]
            if career.stage(u["xp"]) < need:
                raise Invalid(f"{CODES[t['rank']]} 요청은 숙련 {need}단계부터 맡을 수 있습니다.")
            self.assign(tid, user["id"], "self", "담당자가 직접 맡았습니다.", user["id"])
        elif action == "start":
            if not mine or t["status"] not in ("assigned", "on_hold"):
                raise Invalid("배정된 담당자만 시작할 수 있습니다.")
            self.store.update("tickets", tid, status="in_progress", started=t["started"] or now, updated=now,
                              hold_due=None, flags=self._without(t, "reminded"))
            self.event(tid, user["id"], "started", "작업을 시작했습니다.")
        elif action == "hold":
            if not mine or t["status"] != "in_progress":
                raise Invalid("진행 중인 담당자만 보류할 수 있습니다.")
            note = (data.get("note") or "").strip()
            if not note:
                raise Invalid("요청자에게 무엇이 필요한지 적어 주세요.")
            self.store.update("tickets", tid, status="on_hold", updated=now, flags=self._without(t, "reminded"),
                              hold_due=None if is_auto(t) or "ai" in (t["flags"] or []) else self.answer_by("hold_days"))
            self.event(tid, user["id"], "hold", note[:500])
            self.alert("question", tid)
        elif action == "resolve":
            if not mine or t["status"] not in ("in_progress", "on_hold"):
                raise Invalid("진행 중인 담당자만 해결할 수 있습니다.")
            sol = (data.get("solution") or "").strip()
            if len(sol) < 5:
                raise Invalid("어떻게 해결했는지 5자 이상 적어 주세요.")
            self.mark_resolved(t, user, sol[:2000])
            if data.get("guide"):
                steps = self.solution_steps(sol)
                old = self.store.one("select id from guides where ticket_id=? and author_id=? and status in ('pending','rejected')", (tid, user["id"]))
                if old:  # resolved again after a reopen: one proposal per ticket
                    self.revise_guide(user, old["id"], t["category"], t["title"][:80], steps)
                else:
                    self.propose_guide(user, t["category"], t["title"][:80], steps, tid)
        elif action == "confirm":
            if t["requester_id"] != user["id"] or t["status"] != "resolved":
                raise Invalid("요청자만 해결을 확인할 수 있습니다.")
            rating = int(data.get("rating") or 0)
            if not 1 <= rating <= 5:
                raise Invalid("평점은 1~5입니다.")
            self.close(t, user, rating)
        elif action == "reopen":
            if t["requester_id"] != user["id"] or not self._reopenable(t):
                raise Invalid("확인 대기 중이거나 완료된 지 얼마 안 된 내 요청만 다시 열 수 있습니다.")
            why = (data.get("note") or "").strip()
            if not why:
                raise Invalid("무엇이 아직 안 되는지 적어 주세요.")
            again = {}
            self.take_back(t)
            if t["status"] == "closed":   # days later: a fresh target time, not an instant breach
                again = {"sla_from": now, "due": self.target(t["rank"], self.now()), "closed": None, "rating": None}
            drop = ("reminded", "auto_closed", "no_reply") + (("warn", "breach") if again else ())
            self.store.update("tickets", tid, status="in_progress", resolved=None, reopen_count=t["reopen_count"] + 1, updated=now,
                              confirm_due=None, flags=self._without(t, *drop), **again)
            self.event(tid, user["id"], "reopened", why[:500])
        elif action == "comment":
            text = (data.get("text") or "").strip()
            if not text or len(text) > 2000:
                raise Invalid("메시지는 1~2000자입니다.")
            self.event(tid, user["id"], "comment", text)
            if t["status"] == "on_hold" and t["requester_id"] == user["id"]:
                self.store.update("tickets", tid, status="in_progress", updated=now, hold_due=None, flags=self._without(t, "reminded"))
                self.event(tid, None, "resumed", "요청자가 답해 다시 진행합니다.")
        else:
            raise Invalid("알 수 없는 동작입니다.")
        return self.view(self.ticket(tid), user, detail=True)

    def close(self, t, requester, rating, text=None):
        """Complete a solved ticket: confirmed by its requester, or by the deadline."""
        now = self.now()
        counted = self.store.one("select 1 from events where ticket_id=? and kind='closed' and json_extract(data,'$.counted')=1", (t["id"],))
        self.store.update("tickets", t["id"], status="closed", closed=iso(now), rating=rating, updated=iso(now), confirm_due=None)
        self.event(t["id"], requester["id"] if requester else None, "closed", text or f"만족도 {rating}/5", rating=rating, counted=1)
        self.credit(t)
        if counted:
            return   # opened again and completed again: learned from once
        if not is_auto(t) and "ai" not in (t["flags"] or []):   # log lines are not how people describe a problem
            self.learn(t["title"] + " " + t["body"], t["category"], "closed", t["id"])

    def audit(self, user, tid, action, detail=""):
        self.store.insert("audit", user_id=user["id"] if user else None, ticket_id=tid, action=action,
                          detail=detail[:500], at=iso(self.now()))

    # -- performance --------------------------------------------------------
    def performance(self, uid, since):
        """Work numbers for one technician since a time: what a team lead reviews."""
        rows = self.store.q(PERF_SQL + " where assignee_id=? and resolved>=?", (uid, since))
        done = [t for t in rows if t["status"] in ("resolved", "closed") and "no_reply" not in (t["flags"] or [])]
        within = [t for t in done if not self.sla(t)["breached"]]
        rated = [t["rating"] for t in done if t["rating"]]
        hours = [self.span(t, parse(t["created"]), parse(t["resolved"])) / 3600 for t in done]
        open_rows = self.store.q(PERF_SQL + f" where assignee_id=? and status in {OPEN}", (uid,))
        return {
            "resolved": len(done),
            "sla_rate": round(len(within) / len(done), 3) if done else None,
            "rating": round(sum(rated) / len(rated), 2) if rated else None,
            "avg_hours": round(sum(hours) / len(hours), 1) if hours else None,
            "open": len(open_rows),
            "late_open": sum(1 for t in open_rows if self.sla(t)["breached"]),
            "reopened": sum(1 for t in rows if t["reopen_count"]),
            "guides": self.store.one("select count(*) n from guides where author_id=? and status='approved' and created>=?", (uid, since))["n"],
        }

    def month_start(self):
        return iso(self.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0))

    def my_stats(self, user):
        self.require(user, "tech")
        return {"me": self.public(self.user(user["id"])), "growth": self.growth(user), "month": self.performance(user["id"], self.month_start()),
                "recent": [self.view(t, user) for t in self.store.q(
                    LIST_SQL + " where assignee_id=? and status in ('resolved','closed') order by resolved desc limit 8",
                    (user["id"],))]}

    def team_stats(self, user):
        self.require(user, "admin")
        since = self.month_start()
        return {"since": since, "items": [{**self.public(u, full=True), "start": {c: u["skills"].get(c, 0) for c in CATEGORIES}, "points": u["points"],
                                          **self.performance(u["id"], since)} for u in self.users("tech")]}

    # -- team chat ----------------------------------------------------------
    # One room shared by IT staff and admins to coordinate. Employees have no
    # access. Bodies are plain text (the client never renders HTML).
    CHAT_MAX = 2000
    CHAT_PAGE = 60

    def _chat_view(self, m, people):
        u = people.get(m["user_id"]) if m["user_id"] else None
        v = {"id": m["id"], "at": m["at"], "body": m["body"], "user": self.public(u) if u else None, "ticket": None}
        if m["ticket_id"]:
            t = self.ticket(m["ticket_id"])
            if t:
                v["ticket"] = {"id": t["id"], "title": t["title"], "rank": t["rank"], "rank_code": CODES[t["rank"]],
                               "status": t["status"], "status_label": STATUSES[t["status"]],
                               "assignee": (people.get(t["assignee_id"]) or {}).get("name")}
        return v

    def chat(self, user, after=0, before=None):
        """Messages newer than `after`, or one page older than `before`."""
        self.require(user, "tech", "admin")
        if before:
            rows = self.store.q("select * from messages where id<? order by id desc limit ?", (int(before), self.CHAT_PAGE))[::-1]
        elif after:
            rows = self.store.q("select * from messages where id>? order by id limit 500", (int(after),))
        else:
            rows = self.store.q("select * from messages order by id desc limit ?", (self.CHAT_PAGE,))[::-1]
        people = self.people()
        first = self.store.one("select min(id) n from messages")["n"]
        return {"items": [self._chat_view(m, people) for m in rows],
                "more": bool(rows and first is not None and rows[0]["id"] > first),
                "read": self.chat_last_read(user)}

    def chat_send(self, user, body, ticket_id=None):
        self.require(user, "tech", "admin")
        body = (body or "").strip()
        if len(body) > self.CHAT_MAX:
            raise Invalid(f"메시지는 {self.CHAT_MAX}자까지입니다.")
        if ticket_id is not None:
            try:
                ticket_id = int(ticket_id)
            except (TypeError, ValueError):
                raise Invalid("요청 번호가 올바르지 않습니다.") from None
            if not self.ticket(ticket_id):
                raise Invalid("요청을 찾을 수 없습니다.")
        if not body and not ticket_id:
            raise Invalid("메시지를 입력하세요.")
        mid = self.store.insert("messages", user_id=user["id"], body=body, ticket_id=ticket_id, at=iso(self.now()))
        self.chat_mark(user, mid)
        return self._chat_view(self.store.one("select * from messages where id=?", (mid,)), self.people())

    def chat_system(self, text, ticket_id=None):
        self.store.insert("messages", user_id=None, body=text, ticket_id=ticket_id, at=iso(self.now()))

    def chat_last_read(self, user):
        r = self.store.one("select last_id from chat_reads where user_id=?", (user["id"],))
        return r["last_id"] if r else 0

    def chat_mark(self, user, last_id):
        self.require(user, "tech", "admin")
        top = self.store.one("select max(id) n from messages")["n"] or 0
        last_id = max(0, min(int(last_id), top))
        self.store.x("insert into chat_reads(user_id, last_id) values(?, ?) "
                     "on conflict(user_id) do update set last_id=max(last_id, excluded.last_id)", (user["id"], last_id))

    def chat_unread(self, user):
        if user["role"] not in ("tech", "admin"):
            return 0
        return self.store.one("select count(*) n from messages where id>? and (user_id is null or user_id!=?)",
                              (self.chat_last_read(user), user["id"]))["n"]

    # -- SLA watch ----------------------------------------------------------
    def tick(self):
        """The background watch: target times, unanswered tickets, weekly drafts."""
        with self.lock:
            self._watch_sla()
            self.chase()
            self.weekly_drafts()

    def _watch_sla(self):
        """Warn at 75 % of the promised time, flag a breach, once each."""
        self._ticked = self.now()
        for t in self.store.q(SLA_SQL + f" where status in {OPEN}"):
            s = self.sla(t)
            flags = set(t["flags"] or [])
            new = set()
            if s["used"] >= 0.75 and "warn" not in flags:
                new.add("warn")
                self.event(t["id"], None, "sla_warning", f"목표 시간의 {round(s['used'] * 100)}%가 지났습니다.")
            if s["breached"] and "breach" not in flags:
                new.add("breach")
                self.event(t["id"], None, "sla_breach", "목표 시간을 넘겼습니다. 관리자에게 알립니다.")
                self.chat_system("목표 시간을 넘긴 요청입니다.", t["id"])
                self.alert("breach", t["id"])
            if new:
                self.store.update("tickets", t["id"], flags=sorted(flags | new))

    # -- admin overview -----------------------------------------------------
    def overview(self, user):
        self.require(user, "admin")
        # The background watcher ticks every 30 s; here only if it has not lately.
        if (self.now() - getattr(self, "_ticked", datetime.min.replace(tzinfo=timezone.utc))).total_seconds() > 10:
            self.tick()
        people = self.people()
        open_rows = self.store.q(LIST_SQL + f" where status in {OPEN}")
        review = [self.view(t, user, people=people) | {"ai": t["ai"]}
                  for t in self.store.q(REVIEW_SQL + f" where status='new' order by {PRIORITY_ORDER}, due limit {SHOW_MAX}")]
        n_review = sum(1 for t in open_rows if t["status"] == "new")
        slas = {t["id"]: self.sla(t) for t in open_rows}
        risky = sorted((t for t in open_rows if slas[t["id"]]["used"] >= 0.75), key=lambda t: -slas[t["id"]]["used"])
        decisions = self.store.q("select e.*, t.title, t.rank, t.category from events e join tickets t on t.id=e.ticket_id where e.kind='ai' order by e.id desc limit 30")
        assigned_by = Counter(t["assigned_by"] for t in self.store.q("select assigned_by from tickets where assigned_by!='none'"))
        overrides = self.store.one("select count(*) n from events where kind='override'")["n"]
        corrections = self.store.one("select count(*) n from events where kind='reclassified' and json_extract(data,'$.frm[0]')!=json_extract(data,'$.to[0]')")["n"]
        ai_assigned = assigned_by.get("ai", 0) + assigned_by.get("admin_approved", 0)
        roster = []
        for s in self.tech_stats():
            roster.append({**self.public(people[s["id"]]), "open": s["open"], "today": s["today"]})
        return {
            "notify": self.notifier.health() if self.notifier else None,
            "incidents": self.incidents(user), "suggested": self.incident_suggestions(),
            "counts": {"open": len(open_rows), "review": n_review,
                       "risk": len(risky),
                       "breach": sum(1 for t in open_rows if slas[t["id"]]["breached"]),
                       "by_rank": Counter(t["rank"] for t in open_rows)},
            "review": review,
            "feed": [{"ticket_id": d["ticket_id"], "title": d["title"], "rank": d["rank"], "category": d["category"],
                      "at": d["at"], "text": d["text"], **d["data"]} for d in decisions],
            "accuracy": {"ai_assigned": ai_assigned, "overrides": overrides, "corrections": corrections,
                         "kept": round(1 - overrides / ai_assigned, 3) if ai_assigned else None,
                         "by": dict(assigned_by)},
            "duty": self.public(self.duty_today()), "roster": roster, "settings": self.settings(), "model": self.model_info(),
            "risk": [self.view(t, user, people=people) for t in risky[:SHOW_MAX]],
        }
