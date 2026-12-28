"""One month of tickets, handed to PDAS for a report.

An admin picks a month in PIOC. The browser goes to PDAS with a one-time code
and PDAS redeems it with a signed message, the way PTAC opens a ticket.
One row per ticket: numbers, dates and categories. Names, titles and what
people wrote stay here.

Messages to /link/v1/report, schema 1, source "PDAS", signed like PLAC's:
  hello  port
  month  code   -> month, asof, example, cols, rows (all text)
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from .base import KST, Invalid, iso, parse
from .link import LOGIN, Partner
from .triage import CATEGORIES, CODES

CODE_LIFE = timedelta(minutes=10)
BACK = 5                  # months before the chosen one, for the trend
MAX_ROWS = 20000
COLS = ["번호", "접수일", "해결일", "분야", "우선순위", "상태", "접수 경로", "처리 시간(시간)", "목표 시간", "만족도", "다시 열림", "서버 접속"]


def day(at):
    return parse(at).astimezone(KST).date().isoformat() if at else ""


def shift(month: str, n: int) -> str:
    y, m = map(int, month.split("-"))
    k = y * 12 + m - 1 + n
    return f"{k // 12:04}-{k % 12 + 1:02}"


def begins(month: str) -> str:
    return iso(datetime(*map(int, month.split("-")), 1, tzinfo=KST))


class Report(Partner):
    name, seen_key = "PDAS", "report_seen"

    def __init__(self, desk, path):
        super().__init__(desk, path)
        self.codes = {}                 # code -> (until, month); used once

    def recent(self):
        return []

    def months(self, user):
        """Months that have tickets, newest first, with how many came in."""
        self.desk.require(user, "admin")
        count = {}
        for r in self.desk.store.q("select created from tickets"):
            m = day(r["created"])[:7]
            count[m] = count.get(m, 0) + 1
        return {"linked": self.key is not None, "online": self.online(),
                "months": [{"month": m, "count": count[m]} for m in sorted(count, reverse=True)[:12]]}

    def grant(self, user, month):
        d = self.desk
        d.require(user, "admin")
        if not isinstance(month, str) or month not in {m["month"] for m in self.months(user)["months"]}:
            raise Invalid("보고서를 만들 달을 고르세요.")
        if self.key is None:
            raise Invalid("PDAS가 연결되지 않았습니다. 설정의 ‘연결’에서 연결하세요.")
        if not self.online():
            raise Invalid("PDAS가 꺼져 있습니다. PDAS를 켠 뒤 다시 누르세요.")
        with d.lock:
            now = d.now()
            self.codes = {c: v for c, v in self.codes.items() if v[0] > now}
            code = secrets.token_urlsafe(24)
            self.codes[code] = (now + CODE_LIFE, month)
            d.audit(user, None, "report_opened", month)
        return {"url": f"http://127.0.0.1:{self.seen()['port']}/#pioc={code}"}

    def handle(self, e):
        if not isinstance(e, dict) or type(e.get("schema")) is not int or e["schema"] != 1 or e.get("source") != "PDAS":
            raise Invalid("지원하지 않는 형식입니다.")
        with self.desk.lock:
            if e.get("kind") == "hello":
                port = e.get("port")
                if type(port) is not int or not 1024 <= port <= 65535:
                    raise Invalid("port 값이 올바르지 않습니다.")
                self.desk.store.put_setting(self.seen_key, {"at": iso(self.desk.now()), "port": port})
                return {"ok": True}
            if e.get("kind") != "month":
                raise Invalid("지원하지 않는 사건입니다.")
            until, month = self.codes.pop(e["code"] if isinstance(e.get("code"), str) else "", (None, None))
            if not month or until <= self.desk.now():
                raise Invalid("보고서 요청이 만료되었습니다. PIOC에서 다시 누르세요.")
            return {"ok": True, **self.sheet(month)}

    def sheet(self, month):
        """Tickets that came in, were solved or were still open during these months."""
        d, start, end = self.desk, begins(shift(month, -BACK)), begins(shift(month, 1))
        auto = d.store.one("select id from users where login=?", (LOGIN,))
        visits = {r["ticket_id"]: r["n"] for r in d.store.q("select ticket_id, count(*) n from access_sessions group by ticket_id")}
        rows = []
        for t in d.store.q("select * from tickets where created<? and (created>=? or coalesce(resolved, closed) is null or coalesce(resolved, closed)>=?) "
                           "order by id", (end, start, start)):
            quiet = "no_reply" in (t["flags"] or [])          # ended because nobody answered: not solved
            done = bool(t["resolved"]) and not quiet
            late = bool(t["due"]) and d.sla(t)["breached"]
            rows.append([str(t["id"]), day(t["created"]), day(t["resolved"] or t["closed"]), CATEGORIES[t["category"]], CODES[t["rank"]],
                         "답변 없이 종료" if quiet else "해결" if done else "처리 중",
                         "PLAC 자동" if auto and t["requester_id"] == auto["id"] else "직원 접수",
                         str(round(d.span(t, parse(t["created"]), parse(t["resolved"])) / 3600, 2)) if done else "",
                         "" if quiet or not t["due"] else "넘김" if late else "지킴" if done else "",
                         str(t["rating"] or "") if done else "", str(t["reopen_count"] or 0), str(visits.get(t["id"], 0))])
        if len(rows) > MAX_ROWS:
            raise Invalid("요청이 너무 많아 한 번에 보낼 수 없습니다.")
        return {"month": month, "asof": d.now().astimezone(KST).strftime("%Y-%m-%d %H:%M"), "example": bool(d.store.setting("showcase")),
                "cols": COLS, "rows": rows}
