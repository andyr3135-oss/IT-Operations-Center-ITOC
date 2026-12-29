"""Chores nobody should have to remember: unanswered tickets and guide drafts."""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

from . import similar
from .base import KST, OPEN, WORKDAY, Invalid, add_work_hours, is_working, iso, parse, work_time
from .link import is_auto

LOOKBACK_DAYS = 90
DRAFT_EVERY = timedelta(days=7)
BATCH = 600          # newest solved tickets that are compared


class Upkeep:
    # -- waiting for the requester ------------------------------------------
    # The deadline is written when the wait starts, so changing the policy
    # never closes tickets that were promised more time. Only office
    # hours count: no nights, weekends or registered days off.
    def chase(self):
        s, off = self.settings(), self.days_off()
        now = self.now()
        for t in self.store.q("select * from tickets where status in ('resolved','on_hold')"):
            done = t["status"] == "resolved"
            # Nobody answers for PLAC: on hold waits for the technician, and a
            # solved ticket is not completed while the service still fails.
            if is_auto(t) and (not done or self.link and self.link.still_failing(t["id"])):
                continue
            col, days = ("confirm_due", s["confirm_days"]) if done else ("hold_due", s["hold_days"])
            due = parse(t[col])
            if due is None:   # waiting since before this rule existed: full time from now
                self.store.update("tickets", t["id"], **{col: iso(add_work_hours(now, days * WORKDAY, off))})
                continue
            if now >= due:
                self._auto_close(t, answered=done)
            elif not is_auto(t) and "reminded" not in (t["flags"] or []) and is_working(now, off) and work_time(now, due, off) <= timedelta(hours=days * WORKDAY) / 2:
                d = due.astimezone(KST)
                self.store.update("tickets", t["id"], flags=sorted({*(t["flags"] or []), "reminded"}))
                self.event(t["id"], None, "reminder", f"{'해결되었는지 확인해' if done else '담당자의 질문에 답해'} 주세요. "
                                                     f"{d.month}월 {d.day}일 {d:%H:%M}까지 답이 없으면 자동으로 완료됩니다.")

    def days_off(self):
        off = self._off   # asked for every ticket on screen, so kept in memory
        if off is None:
            with self.lock:
                off = self._off = frozenset(r["day"] for r in self.store.q("select day from holidays"))
        return off

    def office_hours_rule(self):
        """Once, for data from before office hours: open tickets get the new target
        time, and the old hour settings become working days."""
        with self.lock:
            if self.store.setting("office_hours"):
                return
            for old, new in (("confirm_hours", "confirm_days"), ("hold_hours", "hold_days")):
                hours = self.store.setting(old)
                if hours:
                    self.store.put_setting(new, max(1, round(hours / 24)))
                    self.store.x("delete from settings where key=?", (old,))
            for t in self.store.q(f"select * from tickets where status in {OPEN} and rank!='S'"):
                due = self.target(t["rank"], parse(t["sla_from"] or t["created"]))
                if t["due"] is None or parse(due) > parse(t["due"]):
                    s = self.sla({**t, "due": due})
                    drop = (("warn",) if s["used"] < 0.75 else ()) + (() if s["breached"] else ("breach",))
                    self.store.update("tickets", t["id"], due=due, flags=self._without(t, *drop))
            self.store.put_setting("office_hours", True)

    def answer_by(self, setting):
        return iso(add_work_hours(self.now(), self.settings()[setting] * WORKDAY, self.days_off()))

    def holidays(self, user):
        self.require(user, "tech", "admin")
        today = self.now().astimezone(KST).date().isoformat()
        return self.store.q("select day, name from holidays where day>=? order by day", (today,))

    def add_holidays(self, user, first, last, name):
        """One day or a run of days. Tickets already waiting get the days too."""
        self.require(user, "admin")
        name = name.strip() if isinstance(name, str) else ""
        if not 1 <= len(name) <= 40 or any(ord(c) < 32 for c in name):
            raise Invalid("휴무일 이름은 1~40자로 적어 주세요.")
        try:
            a, b = date.fromisoformat(first), date.fromisoformat(last or first)
        except (TypeError, ValueError):
            raise Invalid("날짜를 골라 주세요.") from None
        today = self.now().astimezone(KST).date()
        if a < today:
            raise Invalid("지난 날짜는 등록할 수 없습니다.")
        if not 0 <= (b - a).days <= 30:
            raise Invalid("끝나는 날은 시작하는 날부터 31일 안이어야 합니다.")
        if (b - today).days > 730:
            raise Invalid("2년 안의 날짜만 등록할 수 있습니다.")
        with self.lock:
            now, before = self.now(), self.days_off()
            for i in range((b - a).days + 1):
                self.store.x("insert into holidays(day, name, by_user, at) values(?,?,?,?) on conflict(day) do update set name=excluded.name",
                             ((a + timedelta(days=i)).isoformat(), name, user["id"], iso(now)))
            self._off = None
            after, moved = self.days_off(), 0
            for t in self.store.q(f"select * from tickets where status='resolved' or status in {OPEN}"):
                cols = ["confirm_due"] if t["status"] == "resolved" else ["hold_due"] if t["status"] == "on_hold" else []
                if t["status"] != "resolved" and t["rank"] != "S":
                    cols.append("due")
                later = {}
                for col in cols:
                    due = parse(t[col])
                    if due is None or due <= now:
                        continue
                    new = add_work_hours(now, work_time(now, due, before) / timedelta(hours=1), after)
                    if new > due:
                        later[col] = iso(new)
                if later:
                    self.store.update("tickets", t["id"], **later)
                    moved += 1
            self.audit(user, None, "holiday_added", f"{a}~{b} {name}, 기한 연장 {moved}건")
        return {"items": self.holidays(user), "moved": moved}

    def remove_holiday(self, user, day):
        """Deadlines people have already seen are not pulled forward."""
        self.require(user, "admin")
        with self.lock:
            if not self.store.one("select 1 from holidays where day=?", (day,)):
                raise Invalid("등록된 휴무일이 아닙니다.")
            self.store.x("delete from holidays where day=?", (day,))
            self._off = None
            self.audit(user, None, "holiday_removed", day)
        return {"items": self.holidays(user)}

    def _auto_close(self, t, answered):
        now = iso(self.now())
        flags = {*(t["flags"] or []), "auto_closed"} | (set() if answered else {"no_reply"})
        self.store.update("tickets", t["id"], flags=sorted(flags))
        if answered:
            text = "기한 안에 확인이 없어 자동으로 완료했습니다."
            if is_auto(t):   # nobody but PLAC can tell whether it works again
                last = self.link and self.link.last(t["id"])
                if not last or last["state"] != "recovered":
                    text += " 복구는 확인하지 못했습니다." + (f" PLAC의 마지막 상태: {last['state_label']}" if last else "")
            self.close(self.ticket(t["id"]), None, None, text)
        else:  # never solved: no credit, nothing learned from it
            self.store.update("tickets", t["id"], status="closed", resolved=now, closed=now, updated=now, hold_due=None)
            self.event(t["id"], None, "closed", "답이 없어 자동으로 완료했습니다. 필요하면 다시 열 수 있습니다.")

    # -- guide drafts from repeated problems --------------------------------
    @staticmethod
    def solution_steps(text):
        return [re.sub(r"[\x00-\x1f]", " ", s).strip()[:300] for s in text[:2000].splitlines() if s.strip()][:10]

    def weekly_drafts(self):
        if not self.settings()["draft_auto"]:
            return
        last = parse(self.store.setting("drafts_at"))
        if last is None or self.now() - last >= DRAFT_EVERY:
            self.make_drafts()

    def find_drafts(self, user):
        self.require(user, "admin")
        n = self.make_drafts()
        self.audit(user, None, "guide_drafts", str(n))
        return {"created": n}

    def make_drafts(self):
        """Repeated, solved problems without a guide become proposals to approve."""
        with self.lock:
            self.store.put_setting("drafts_at", iso(self.now()))
            need = self.settings()["draft_min"]
            guides = self.store.q("select * from guides")   # rejected and taken down count too: do not nag
            used = {i for g in guides for i in (g["sources"] or [])} | {g["ticket_id"] for g in guides if g["ticket_id"]}
            known = [similar.vector(x) for g in guides for x in (g["title"], g["title"] + " " + " ".join(g["steps"]))]
            since = iso(self.now() - timedelta(days=LOOKBACK_DAYS))
            rows, seen, made = [], set(), 0
            for t in self.store.q("select * from tickets where status in ('resolved','closed') and solution!='' "
                                  "and resolved>=? order by id desc limit ?", (since, BATCH)):
                if is_auto(t):
                    continue   # guides are for people; server notes stay with the team
                if t["incident_id"] and t["incident_id"] in seen:
                    continue   # one outage is one occurrence, however many reported it
                seen.add(t["incident_id"])
                rows.append({**t, "text": f"{t['title']} {t['body']}"})
            for g in similar.groups(rows, need):
                if used & {t["id"] for t in g}:
                    continue
                mine = [similar.vector(x) for t in g for x in (t["title"], t["text"])]
                if any(similar.score(a, b) >= similar.COVERED for a in mine for b in known):
                    continue
                steps = self._draft_steps(g)
                if not steps:
                    continue
                self.store.insert("guides", category=similar.common(t["category"] for t in g), title=g[0]["title"][:80], steps=steps,
                                  author_id=None, created=iso(self.now()), status="pending", sources=sorted(t["id"] for t in g))
                made += 1
            if made:
                self.chat_system(f"반복되는 문제로 해결 가이드 초안 {made}건을 만들었습니다. 관리자 확인이 필요합니다.")
            return made

    @staticmethod
    def _draft_steps(group):
        """Lines from the solutions, the most repeated first. Causes are left out."""
        lines, order = Counter(), {}
        for t in group:
            mine = set()
            for raw in Upkeep.solution_steps(t["solution"]):
                line = re.sub(r"^(조치|해결|방법)\s*[::]\s*|^[-*•]\s*|^\d+[.)]\s*", "", raw).strip()
                if len(line) < 4 or re.match(r"원인\s*[::]", line):
                    continue
                key = next((k for k in order if similar.score(similar.vector(k), similar.vector(line)) >= 0.75), line)
                if key not in mine:
                    mine.add(key)
                    lines[key] += 1
                    order.setdefault(key, len(order))
        keep = sorted(order, key=lambda k: (-lines[k], order[k]))[:6]
        return sorted(keep, key=order.get)
