"""Credits for completed tickets, and the level, skills and badges they add up to.

One credit per ticket. A completed ticket that is opened again gives its credit
back until it is completed again, and one outage counts once however many
people reported it.
"""
from __future__ import annotations

from . import career
from .base import Invalid, iso
from .triage import CATEGORIES

COLORS = ["#4fd1c5", "#9f7aea", "#ed8936", "#ed64a6", "#63b3ed", "#68d391", "#f6ad55"]


class Growth:
    def growth_ready(self):
        """Once per database: tickets completed before credits existed keep the
        points they gave and now also count for their category."""
        if self.store.setting("growth_ready"):
            return
        self.store.x("""insert or ignore into credits(ticket_id, user_id, category, points, at)
          select id, assignee_id, category, case rank when 'S' then ? when 'A' then ? when 'B' then ? else ? end, closed from tickets t
          where status='closed' and assignee_id is not null and exists
            (select 1 from events e where e.ticket_id=t.id and e.kind='closed' and json_extract(e.data,'$.counted')=1)""",
                     tuple(career.POINTS[r] for r in "SABC"))
        self.store.put_setting("growth_ready", True)

    def credit(self, t):
        if not t["assignee_id"] or self.store.one("select 1 from credits where ticket_id=?", (t["id"],)):
            return
        if t["incident_id"] and self.store.one(
                "select 1 from credits c join tickets t on t.id=c.ticket_id where t.incident_id=?", (t["incident_id"],)):
            return
        n = career.POINTS[t["rank"]]
        self.store.insert("credits", ticket_id=t["id"], user_id=t["assignee_id"], category=t["category"], points=n, at=iso(self.now()))
        self.store.x("update users set points=points+? where id=?", (n, t["assignee_id"]))

    def take_back(self, t):
        c = self.store.one("select * from credits where ticket_id=?", (t["id"],))
        if c:
            self.store.x("delete from credits where ticket_id=?", (t["id"],))
            self.store.x("update users set points=max(0, points-?) where id=?", (c["points"], c["user_id"]))

    def gained(self, uid=None):
        """{user: {category: points}} from completed tickets."""
        out = {}
        for r in self.store.q("select user_id, category, sum(points) n from credits where ? is null or user_id=? group by user_id, category", (uid, uid)):
            out.setdefault(r["user_id"], {})[r["category"]] = r["n"]
        return out

    @staticmethod
    def steps(u, gained):
        """Skill steps right now: where the person started plus what work added."""
        return {c: career.skill(u["skills"].get(c, 0), gained.get(c, 0))["step"] for c in CATEGORIES}

    def growth(self, user):
        self.require(user, "tech")
        u = self.user(user["id"])
        lv, mine = career.stage(u["points"]), self.gained(u["id"]).get(u["id"], {})
        low, high = career.stage_from(lv), career.stage_from(lv + 1)
        return {"level": lv, "points": u["points"], "have": u["points"] - low, "need": high - low,
                "urgent_left": max(0, career.stage_from(career.MIN_STAGE["S"]) - u["points"]),
                "skills": [{"category": c, "label": CATEGORIES[c], **career.skill(u["skills"].get(c, 0), mine.get(c, 0))} for c in CATEGORIES],
                "badges": self.badges(u["id"])}

    def badges(self, uid):
        rows = self.store.q("""select c.at, t.id, t.rank, t.category, t.created, t.sla_from, t.due, t.resolved, t.status, t.flags, t.rating, t.incident_id
          from credits c join tickets t on t.id=c.ticket_id where c.user_id=? order by c.at, t.id""", (uid,))
        ontime = [r for r in rows if not self.sla(r)["breached"]]

        def firsts(key):
            seen = {}
            for r in rows:
                if r[key]:
                    seen.setdefault(r[key], r["at"])
            return list(seen.values())
        by_cat = {}
        for r in rows:
            by_cat.setdefault(r["category"], []).append(r["at"])
        when = {
            "solve": [r["at"] for r in rows],
            "ontime": [r["at"] for r in ontime], "urgent": [r["at"] for r in ontime if r["rank"] == "S"],
            "broad": firsts("category"), "expert": max(by_cat.values(), key=len, default=[]),
            "trusted": [r["at"] for r in rows if r["rating"] == 5], "outage": firsts("incident_id"),
            "guide": [g["at"] for g in self.store.q(
                "select coalesce(reviewed, created) at from guides where author_id=? and status='approved' order by at", (uid,))],
        }
        out = []
        for i, name, what, unit, goals in career.BADGES:
            n = len(when[i])
            tier = sum(n >= g for g in goals)   # 0: none yet
            out.append({"id": i, "name": name, "what": what, "unit": unit, "goals": goals, "tier": tier, "have": n,
                        "next": goals[tier] if tier < len(goals) else None, "earned": when[i][goals[tier - 1] - 1] if tier else None})
        return out

    # -- people joining, and what they bring ---------------------------------
    @staticmethod
    def check_skills(skills, base=None):
        if not isinstance(skills, dict) or any(k not in CATEGORIES for k in skills):
            raise Invalid("분야가 올바르지 않습니다.")
        if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 5 for v in skills.values()):
            raise Invalid("역량은 0~5입니다.")
        out = {**(base or {}), **skills}
        if not any(out.values()):
            raise Invalid("맡을 분야를 하나 이상 고르세요.")
        return out

    def add_tech(self, user, name, title="", skills=None):
        """A new engineer: every category at the first step unless an admin says more."""
        self.require(user, "admin")
        name, title = (" ".join(x.split()) if isinstance(x, str) else "" for x in (name, title))
        if not 2 <= len(name) <= 20:
            raise Invalid("이름은 2~20자입니다.")
        if len(title) > 40:
            raise Invalid("직함은 40자까지입니다.")
        skills = self.check_skills({} if skills is None else skills, {c: 1 for c in CATEGORIES})
        with self.lock:
            if self.store.one("select 1 from users where name=? and role='tech'", (name,)):
                raise Invalid("같은 이름의 담당자가 있습니다.")
            n = self.store.one("select coalesce(max(id), 0) + 1 n from users")["n"]
            uid = self.store.insert("users", login=f"tech{n}", name=name, role="tech", dept="IT지원팀", title=title or "IT 엔지니어",
                                    color=COLORS[n % len(COLORS)], skills=skills, max_load=4, on_shift=1,
                                    points=career.start_points(skills), created=iso(self.now()))
            self.audit(user, None, "tech_added", f"{uid} {name}")
        return self.public(self.user(uid))
