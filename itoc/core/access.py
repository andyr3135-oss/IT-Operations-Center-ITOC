"""Server work done in PTAC, tied to a ticket.

A technician opens a ticket's server from PIOC. PIOC hands the browser a
one-time code; PTAC redeems it with a signed message and learns what the
ticket is about. The code opens nothing by itself: PTAC keeps its own sign-in.
Back come connection records (server, time, how it ended) and what the
technician wrote. Terminal contents never leave PTAC.

Messages to /link/v1/access, schema 1, source "PTAC", signed like PLAC's:
  hello    port
  open     code                              -> work, ticket, title, rank, server, service, person
  session  id, work, state opened|closed, server, at, [seconds, ending]
  result   id, work, note, done              -> status
"""
from __future__ import annotations

import re
import secrets
from datetime import timedelta

from .base import Denied, Invalid, iso, parse
from .link import Partner, moment, text
from .triage import CODES

CODE_LIFE = timedelta(minutes=10)
WORK_LIFE = timedelta(hours=24)      # how long a result may be sent for one opening


def ident(v):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{32}", v):
        raise Invalid("id 값이 올바르지 않습니다.")
    return v


def spent(seconds):
    m = round(seconds / 60)
    return f"{round(seconds)}초" if seconds < 60 else f"{m}분" if m < 60 else f"{m // 60}시간 {m % 60}분"


class Access(Partner):
    name, seen_key = "PTAC", "access_seen"

    def __init__(self, desk, path):
        super().__init__(desk, path)
        self.codes = {}                 # code -> (until, ticket, user); used once

    def recent(self):
        rows = self.desk.store.q("select s.ticket_id, s.server, s.opened, s.closed, s.seconds, s.ending, u.name person from access_sessions s "
                                 "join users u on u.id=s.user_id order by s.opened desc limit 20")
        return [{**r, "spent": spent(r["seconds"]) if r["seconds"] is not None else None} for r in rows]

    # -- opening from a ticket -------------------------------------------------
    def allowed(self, user, t):
        return self.key is not None and t["status"] != "closed" and (
            user["role"] == "admin" or user["role"] == "tech" and t["assignee_id"] == user["id"])

    def grant(self, user, tid):
        d = self.desk
        with d.lock:
            t = d.ticket(tid)
            if not t or not d.can_see(user, t):
                raise Invalid("요청을 찾을 수 없습니다.")
            if self.key is None:
                raise Invalid("PTAC가 연결되지 않았습니다. 관리자 설정의 ‘연결’에서 연결하세요.")
            if not self.allowed(user, t):
                raise Denied("진행 중인 요청의 담당자와 관리자만 접속할 수 있습니다.")
            if not self.online():
                raise Invalid("PTAC가 꺼져 있습니다. PTAC를 켠 뒤 다시 누르세요.")
            now = d.now()
            self.codes = {c: v for c, v in self.codes.items() if v[0] > now}
            code = secrets.token_urlsafe(24)
            self.codes[code] = (now + CODE_LIFE, tid, user["id"])
            return {"url": f"http://127.0.0.1:{self.seen()['port']}/pioc/{code}"}

    # -- messages from PTAC ------------------------------------------------------
    def handle(self, e):
        if not isinstance(e, dict) or type(e.get("schema")) is not int or e["schema"] != 1 or e.get("source") != "PTAC":
            raise Invalid("지원하지 않는 형식입니다.")
        run = {"hello": self._hello, "open": self._open, "session": self._session, "result": self._result}.get(
            e["kind"] if isinstance(e.get("kind"), str) else "")
        if not run:
            raise Invalid("지원하지 않는 사건입니다.")
        with self.desk.lock:
            return {"ok": True, **run(e)}

    def _hello(self, e):
        port = e.get("port")
        if type(port) is not int or not 1024 <= port <= 65535:
            raise Invalid("port 값이 올바르지 않습니다.")
        self.desk.store.put_setting(self.seen_key, {"at": iso(self.desk.now()), "port": port})
        return {}

    def _open(self, e):
        d = self.desk
        until, tid, uid = self.codes.pop(e["code"] if isinstance(e.get("code"), str) else "", (None, None, None))
        t, user = d.ticket(tid) if tid else None, d.user(uid) if uid else None
        if not t or until <= d.now() or not self.allowed(user, t):
            raise Invalid("접속 요청이 만료되었습니다. PIOC에서 다시 누르세요.")
        work = secrets.token_hex(16)
        d.store.insert("access_works", id=work, ticket_id=tid, user_id=uid, created=iso(d.now()))
        plac = d.link.last(tid) if d.link else None
        return {"work": work, "ticket": tid, "title": t["title"], "rank": CODES[t["rank"]], "person": user["name"],
                "server": plac["host"] if plac else "", "service": plac["target"] if plac else ""}

    def _work(self, e):
        w = self.desk.store.one("select * from access_works where id=?", (ident(e.get("work")),))
        if not w:
            raise Invalid("PIOC에 없는 작업입니다. PIOC에서 다시 접속하세요.")
        return w, self.desk.ticket(w["ticket_id"]), self.desk.user(w["user_id"])

    def _session(self, e):
        d, (w, t, user) = self.desk, self._work(e)
        sid, server, at = ident(e.get("id")), text(e.get("server"), "server", 60), iso(moment(e.get("at")))
        old = d.store.one("select * from access_sessions where id=?", (sid,))
        if e.get("state") == "opened":
            if not old:
                d.store.insert("access_sessions", id=sid, work_id=w["id"], ticket_id=t["id"], user_id=user["id"], server=server, opened=at)
                d.event(t["id"], user["id"], "access", f"PTAC에서 {server} 접속을 열었습니다.")
                if t["status"] == "assigned" and t["assignee_id"] == user["id"] and not d.in_open_incident(t):
                    d.act(user, t["id"], "start")
        elif e.get("state") == "closed":
            sec, ending = e.get("seconds"), text(e.get("ending"), "ending", 60)
            if sec is not None and (type(sec) not in (int, float) or not 0 <= sec < 10 ** 8):
                raise Invalid("seconds 값이 올바르지 않습니다.")
            if not old:
                raise Invalid("시작 기록이 없는 접속입니다.")
            if not old["closed"]:
                d.store.update("access_sessions", sid, closed=at, seconds=sec, ending=ending)
                d.event(t["id"], user["id"], "access", " · ".join(filter(None, [
                    f"{server} 접속을 마쳤습니다" if sec is not None else f"{server} 접속이 끝난 시각을 모릅니다",
                    spent(sec) if sec is not None else "", ending])))
        else:
            raise Invalid("state 값이 올바르지 않습니다.")
        return {}

    def _result(self, e):
        d, (w, t, user) = self.desk, self._work(e)
        rid, done = ident(e.get("id")), e.get("done")
        note = e.get("note").strip() if isinstance(e.get("note"), str) else ""
        if type(done) is not bool:
            raise Invalid("done 값이 올바르지 않습니다.")
        if not 5 <= len(note) <= 2000:
            raise Invalid("처리 내용을 5~2000자로 적어 주세요.")
        if not d.store.one("select 1 from access_results where id=?", (rid,)):
            if d.now() - parse(w["created"]) > WORK_LIFE:
                raise Invalid("접속한 지 하루가 지났습니다. PIOC에서 다시 접속한 뒤 보내세요.")
            if done:
                if t["assignee_id"] != user["id"]:
                    raise Invalid("담당자만 해결로 보고할 수 있습니다. 메모로 남기세요.")
                if t["status"] == "assigned":
                    d.act(user, t["id"], "start")
                d.act(user, t["id"], "resolve", {"solution": note})
            elif not self.allowed(user, t):
                raise Invalid("진행 중인 요청의 담당자와 관리자만 메모를 남길 수 있습니다.")
            else:
                d.event(t["id"], user["id"], "access_note", note)
            d.store.insert("access_results", id=rid, work_id=w["id"], at=iso(d.now()))
        return {"status": d.status_label(d.ticket(t["id"])["status"])}
