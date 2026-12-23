"""On-call duty: one technician per day takes P1 outside office hours.

The duty of a day runs from 08:00 to 08:00 the next morning, leaving out office
hours. So Monday 07:00 still belongs to Sunday's person, and a weekend or a
registered day off is covered around the clock.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta

from . import career
from .assign import URGENT
from .base import KST, WORK_START, Invalid, is_off, is_working, iso

DAYS = 28      # how far ahead the admin plans


class Duty:
    def duty_day(self) -> date:
        return (self.now().astimezone(KST) - timedelta(hours=WORK_START.hour, minutes=WORK_START.minute)).date()

    def duty_today(self):
        """Who is on the list for the running duty day, whatever the hour."""
        r = self.store.one("select user_id from duty where day=?", (self.duty_day().isoformat(),))
        return self.user(r["user_id"]) if r else None

    def on_duty(self):
        """Who takes P1 right now; nobody during office hours."""
        return None if is_working(self.now(), self.days_off()) else self.duty_today()

    def duty_plan(self, user):
        self.require(user, "admin")
        start, off = self.duty_day(), self.days_off()
        rows = {r["day"]: r["user_id"] for r in self.store.q("select day, user_id from duty where day>=?", (start.isoformat(),))}
        items = []
        for i in range(DAYS):
            d = start + timedelta(days=i)
            items.append({"day": d.isoformat(), "off": is_off(datetime.combine(d, WORK_START, KST), off), "user_id": rows.get(d.isoformat())})
        count = Counter(x["user_id"] for x in items)
        return {"items": items, "techs": [{**self.public(u), "count": count[u["id"]], "has_phone": bool(u["phone"]),
                                           "ready": career.stage(u["points"]) >= career.MIN_STAGE[URGENT]} for u in self.users("tech")]}

    def my_duty(self, user):
        """For a technician: is it me now, and when is it my turn next."""
        self.require(user, "tech")
        today = self.duty_day().isoformat()
        days = [r["day"] for r in self.store.q("select day from duty where user_id=? and day>=? order by day limit 2", (user["id"], today))]
        return {"today": today in days, "next": next((d for d in days if d > today), None)}

    def _duty_tech(self, uid):
        u = self.user(uid) if isinstance(uid, int) and not isinstance(uid, bool) else None
        if not u or u["role"] != "tech":
            raise Invalid("담당자를 골라 주세요.")
        return u

    def _put_duty(self, user, day, uid):
        self.store.x("insert into duty(day, user_id, by_user, at) values(?,?,?,?) on conflict(day) do update set "
                     "user_id=excluded.user_id, by_user=excluded.by_user, at=excluded.at", (day, uid, user["id"], iso(self.now())))

    def set_duty(self, user, day, uid):
        """Put one person on one day, or nobody."""
        self.require(user, "admin")
        try:
            d = date.fromisoformat(day)
        except (TypeError, ValueError):
            raise Invalid("날짜를 골라 주세요.") from None
        if not 0 <= (d - self.duty_day()).days < DAYS:
            raise Invalid(f"오늘부터 {DAYS}일 안의 날짜만 정할 수 있습니다.")
        u = None if uid is None else self._duty_tech(uid)
        with self.lock:
            if u:
                self._put_duty(user, d.isoformat(), u["id"])
            else:
                self.store.x("delete from duty where day=?", (d.isoformat(),))
            self.audit(user, None, "duty_set", f"{d} {u['name'] if u else '비움'}")
            self._duty_catch_up()
        return self.duty_plan(user)

    def fill_duty(self, user, uids):
        """Share the empty days fairly: nights and days off are counted apart,
        and nobody gets two days in a row unless there is no one else."""
        self.require(user, "admin")
        if not isinstance(uids, list) or not uids:
            raise Invalid("당직을 맡을 담당자를 골라 주세요.")
        ids = list(dict.fromkeys(self._duty_tech(x)["id"] for x in uids))
        with self.lock:
            plan = self.duty_plan(user)["items"]
            total, kind, filled = Counter(), Counter(), 0
            for x in plan:
                total[x["user_id"]] += 1
                kind[x["user_id"], x["off"]] += 1
            for i, x in enumerate(plan):
                if x["user_id"]:
                    continue
                near = {plan[j]["user_id"] for j in (i - 1, i + 1) if 0 <= j < len(plan)}
                uid = min(ids, key=lambda u: (u in near, kind[u, x["off"]], total[u], ids.index(u)))
                x["user_id"] = uid
                total[uid] += 1
                kind[uid, x["off"]] += 1
                self._put_duty(user, x["day"], uid)
                filled += 1
            self.audit(user, None, "duty_filled", f"{filled}일")
            self._duty_catch_up()
        return {**self.duty_plan(user), "filled": filled}

    def clear_duty(self, user):
        self.require(user, "admin")
        with self.lock:
            self.store.x("delete from duty where day>=?", (self.duty_day().isoformat(),))
            self.audit(user, None, "duty_cleared", "")
        return self.duty_plan(user)

    def _duty_catch_up(self):
        """P1 that found nobody goes to the person just put on duty."""
        if not self.on_duty():
            return
        for t in self.store.q("select id from tickets where status='new' and rank=? and assignee_id is null order by id", (URGENT,)):
            if self.dispatch(t["id"], "duty") == "auto":
                self.alert("urgent", t["id"])
