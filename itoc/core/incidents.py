"""One outage, many reports: suggest a group, handle it once.

The desk only suggests. An admin decides to group, picks the technician and
may take a report out again or undo the whole group.
"""
from __future__ import annotations

from datetime import timedelta

from . import similar
from .base import OPEN, Invalid, iso
from .triage import CATEGORIES, CODES

STATES = {"open": "처리 중", "resolved": "해결", "undone": "묶음 해제"}


class Incidents:
    # -- finding ------------------------------------------------------------
    @staticmethod
    def _text(t):
        return f"{t['title']} {t['body']}"

    def _loose(self):
        """Recent open reports that are in no group and were not ruled out."""
        since = iso(self.now() - timedelta(minutes=self.settings()["incident_minutes"]))
        rows = self.store.q(f"select * from tickets where status in {OPEN} and incident_id is null and incident_skip=0 "
                            "and created>=? order by id desc limit 200", (since,))
        return [{**t, "text": self._text(t)} for t in rows]

    def incident_suggestions(self):
        need = self.settings()["incident_min"]
        out = []
        for g in similar.groups(self._loose(), need):
            if len({t["requester_id"] for t in g}) < 2:
                continue   # one person writing again is not an outage
            g.sort(key=lambda t: t["id"])
            techs = [t["assignee_id"] for t in g if t["assignee_id"]]
            started = [t["assignee_id"] for t in g if t["assignee_id"] and t["started"]]
            first = (started or techs or [None])[0]
            cat = similar.common(t["category"] for t in g)
            out.append({"category": cat, "category_label": CATEGORIES[cat], "title": f"{CATEGORIES[cat]} 장애", "lead_id": first, "first": g[0]["created"],
                        "tickets": [self._member(t) for t in g]})
        return out

    def _member(self, t):
        r, a = self.user(t["requester_id"]), self.user(t["assignee_id"]) if t["assignee_id"] else None
        return {"id": t["id"], "title": t["title"], "rank": t["rank"], "status": t["status"], "status_label": self.status_label(t["status"]),
                "requester": self.public(r), "assignee": self.public(a), "created": t["created"]}

    def _hint(self, tid):
        """Tell the team once, when a report completes a new group."""
        need = self.settings()["incident_min"]
        for g in self.incident_suggestions():
            ids = [t["id"] for t in g["tickets"]]
            if tid in ids and len(ids) == need:
                self.chat_system(f"비슷한 요청 {need}건이 몰렸습니다. 같은 장애인지 확인해 주세요.", tid)
                self.alert("outage", tid)

    def matching_incident(self, text):
        """The open incident a new report seems to belong to."""
        v = similar.vector(text)
        best, top = None, similar.SAME
        for i in self.store.q("select * from incidents where status='open'"):
            for t in self.store.q("select title, body from tickets where incident_id=? order by id limit 50", (i["id"],)):
                s = similar.score(v, similar.vector(self._text(t)))
                if s >= top:
                    best, top = i, s
        return best

    # -- reading ------------------------------------------------------------
    def incident(self, iid):
        i = self.store.one("select * from incidents where id=?", (iid,))
        if not i:
            raise Invalid("장애 묶음을 찾을 수 없습니다.")
        return i

    def _members(self, iid, open_only=False):
        return self.store.q("select * from tickets where incident_id=?" + (f" and status in {OPEN}" if open_only else "") + " order by id", (iid,))

    def _incident_card(self, i):
        m = self._members(i["id"])
        ranks = [t["rank"] for t in m]
        top = min(ranks, key="SABC".index) if ranks else "C"
        return {"id": i["id"], "title": i["title"], "category": i["category"], "category_label": CATEGORIES[i["category"]],
                "status": i["status"], "status_label": STATES[i["status"]], "created": i["created"], "started": i["started"],
                "resolved": i["resolved"], "lead": self.public(self.user(i["lead_id"])), "count": len(m),
                "people": len({t["requester_id"] for t in m}), "rank": top, "rank_code": CODES[top]}

    def incidents(self, user):
        self.require(user, "tech", "admin")
        return [self._incident_card(i) for i in self.store.q("select * from incidents where status='open' order by id desc")]

    def incident_view(self, user, iid):
        self.require(user, "tech", "admin")
        i = self.incident(iid)
        v = self._incident_card(i)
        v["solution"] = i["solution"]
        v["tickets"] = [self._member(t) for t in self._members(iid)]
        v["notes"] = [{**n, "user": (self.user(n["user_id"]) or {}).get("name")}
                      for n in self.store.q("select * from incident_notes where incident_id=? order by id", (iid,))]
        v["similar"] = []
        if i["status"] == "open":
            known = [similar.vector(self._text(t)) for t in self._members(iid)]
            v["similar"] = [self._member(t) for t in self._loose()
                            if any(similar.score(similar.vector(t["text"]), k) >= similar.SAME for k in known)]
        return v

    def _note(self, iid, user, kind, text=""):
        self.store.insert("incident_notes", incident_id=iid, user_id=user["id"] if user else None, kind=kind,
                          text=text, at=iso(self.now()))

    # -- grouping (admin) ---------------------------------------------------
    def _ids(self, raw, least=1):
        if not isinstance(raw, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in raw):
            raise Invalid("요청을 골라 주세요.")
        ids = sorted(set(raw))
        if not least <= len(ids) <= 200:
            raise Invalid(f"요청을 {least}건 이상 골라 주세요.")
        rows = [self.ticket(x) for x in ids]
        if any(t is None or t["status"] not in OPEN or t["incident_id"] for t in rows):
            raise Invalid("그 사이 해결되었거나 이미 묶인 요청이 있습니다. 새로 고쳐 주세요.")
        return rows

    def _lead(self, uid):
        u = self.user(uid) if isinstance(uid, int) else None
        if not u or u["role"] != "tech":
            raise Invalid("맡을 담당자를 골라 주세요.")
        return u

    def _join(self, i, t, actor=None, text=None):
        """Put one ticket under the incident: same technician, same progress."""
        now = iso(self.now())
        self.store.update("tickets", t["id"], incident_id=i["id"], assignee_id=i["lead_id"], assigned_by="incident", hold_due=None,
                          status="in_progress" if i["started"] else "assigned", started=t["started"] or i["started"], updated=now)
        self.event(t["id"], actor, "incident", text or f"‘{i['title']}’ 장애로 함께 처리합니다.", incident=i["id"])
        if t["assignee_id"] != i["lead_id"]:
            self.event(t["id"], actor if actor == i["created_by"] else None, "assigned", "같은 장애를 한 담당자가 맡습니다.", to=i["lead_id"], frm=t["assignee_id"], by="incident")

    def group(self, user, ticket_ids, title, lead_id):
        self.require(user, "admin")
        title = self._incident_title(title)
        lead = self._lead(lead_id)
        with self.lock:
            rows = self._ids(ticket_ids, 2)
            now = iso(self.now())
            going = any(t["assignee_id"] == lead["id"] and t["status"] == "in_progress" for t in rows)
            iid = self.store.insert("incidents", title=title, category=similar.common(t["category"] for t in rows), status="open", lead_id=lead["id"],
                                    created=now, created_by=user["id"], started=now if going else None)
            i = self.incident(iid)
            for t in rows:
                self._join(i, t, user["id"])
            self._note(iid, user, "grouped", f"요청 {len(rows)}건을 묶어 {lead['name']} 님에게 맡겼습니다.")
            self.audit(user, None, "incident_grouped", f"{iid} {title} {[t['id'] for t in rows]}")
            self.chat_system(f"장애 ‘{title}’: 요청 {len(rows)}건을 {lead['name']} 님이 함께 처리합니다.", rows[0]["id"])
        return self.incident_view(user, iid)

    def _incident_title(self, title):
        title = title.strip() if isinstance(title, str) else ""
        if not 2 <= len(title) <= 80 or any(ord(c) < 32 for c in title):
            raise Invalid("장애 이름은 2~80자로 적어 주세요.")
        return title

    def rule_out(self, user, ticket_ids):
        """'Not the same outage': do not suggest these reports again."""
        self.require(user, "admin")
        with self.lock:
            for t in self._ids(ticket_ids):
                self.store.update("tickets", t["id"], incident_skip=1)
            self.audit(user, None, "incident_ruled_out", str(ticket_ids))
        return {"ok": True}

    # -- handling once ------------------------------------------------------
    def incident_act(self, user, iid, action, data):
        self.require(user, "tech", "admin")
        with self.lock:
            i = self.incident(iid)
            if i["status"] != "open":
                raise Invalid("이미 끝난 장애 묶음입니다.")
            lead = i["lead_id"] == user["id"]
            admin = user["role"] == "admin"
            now = iso(self.now())
            if action in ("start", "resolve") and not lead:
                raise Invalid("이 장애의 담당자만 할 수 있습니다.")
            if action == "notice" and not (lead or admin):
                raise Invalid("담당자와 관리자만 안내를 보낼 수 있습니다.")
            if action in ("assign", "add", "detach", "undo"):
                self.require(user, "admin")
            members = self._members(iid, open_only=True)
            if action == "start":
                if i["started"]:
                    raise Invalid("이미 처리를 시작했습니다.")
                self.store.update("incidents", iid, started=now)
                for t in members:
                    self.store.update("tickets", t["id"], status="in_progress", started=t["started"] or now, updated=now)
                    self.event(t["id"], user["id"], "started", "장애 처리를 시작했습니다.")
                self._note(iid, user, "started")
            elif action == "notice":
                text = self._words(data.get("text"), 2, 1000, "안내는 2~1000자로 적어 주세요.")
                for t in members:
                    self.event(t["id"], user["id"], "notice", text)
                self._note(iid, user, "notice", text)
            elif action == "resolve":
                if not i["started"]:
                    raise Invalid("먼저 처리를 시작해 주세요.")
                sol = self._words(data.get("solution"), 5, 2000, "어떻게 해결했는지 5~2000자로 적어 주세요.")
                for t in members:
                    self.mark_resolved(t, user, sol)
                self.store.update("incidents", iid, status="resolved", resolved=now, solution=sol)
                self._note(iid, user, "resolved", sol)
                if data.get("guide") is True:
                    self.propose_guide(user, i["category"], i["title"], self.solution_steps(sol))
            elif action == "assign":
                new = self._lead(data.get("lead_id"))
                if new["id"] == i["lead_id"]:
                    raise Invalid("이미 맡고 있는 담당자입니다.")
                self.store.update("incidents", iid, lead_id=new["id"])
                for t in members:
                    self.store.update("tickets", t["id"], assignee_id=new["id"], assigned_by="incident", updated=now)
                    self.event(t["id"], user["id"], "assigned", "장애 담당자를 바꿨습니다.", to=new["id"], frm=t["assignee_id"], by="incident")
                self._note(iid, user, "assigned", f"{new['name']} 님에게 맡겼습니다.")
            elif action == "add":
                rows = self._ids(data.get("ticket_ids"))
                for t in rows:
                    self._join(i, t, user["id"])
                self._note(iid, user, "added", f"요청 {len(rows)}건을 더했습니다.")
            elif action == "detach":
                t = next((t for t in members if t["id"] == data.get("ticket_id")), None)
                if not t:
                    raise Invalid("이 묶음의 처리 중인 요청이 아닙니다.")
                if len(members) == 1:
                    raise Invalid("마지막 요청입니다. 묶음을 풀어 주세요.")
                self._leave(t, user)
                self._note(iid, user, "detached", f"#{t['id']:04d}을 뺐습니다.")
            elif action == "undo":
                for t in members:
                    self._leave(t, user)
                self.store.update("incidents", iid, status="undone")
                self._note(iid, user, "undone")
            else:
                raise Invalid("알 수 없는 동작입니다.")
            self.audit(user, None, f"incident_{action}", str(iid))
        return self.incident_view(user, iid)

    @staticmethod
    def _words(text, low, high, message):
        text = text.strip() if isinstance(text, str) else ""
        if not low <= len(text) <= high:
            raise Invalid(message)
        return text

    def _leave(self, t, user):
        # Stays with the technician who has it; it is just handled on its own again.
        self.store.update("tickets", t["id"], incident_id=None, incident_skip=1, updated=iso(self.now()))
        self.event(t["id"], user["id"], "incident", "장애 묶음에서 빼 따로 처리합니다.")

    def in_open_incident(self, t):
        return bool(t["incident_id"]) and self.incident(t["incident_id"])["status"] == "open"
