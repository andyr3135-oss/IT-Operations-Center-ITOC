"""Safe use of AI tools: the manual, the list of approved skills and what the PCs report.

PIOC only shows and decides. Looking, blocking and the closed room happen on the PC in
guard/pioc_guard.py. PIOC never sends a command to another PC. Its buttons start that
program on the PC PIOC itself runs on, as the same person, for a fixed set of jobs: the
browser names a job and a fingerprint, never a path or a command. Messages use
the same signing as the other products (link.Partner), on /link/v1/guard, schema 1:

  {"schema": 1, "host": "...", "kind": "list"}                       -> {"skills": {fingerprint: status}}
  "kind": "request"  name, fingerprint, files, risks, room (optional)  -> {"status": "..."}
  "kind": "halt"                                                     -> {"halt": {"n", "on", "at"} or null}
  "kind": "block"    id, what, name, fingerprint, why, at
  "kind": "check"    at, dirs, items [[area, level, text], ...]        -> {"ticket": id or null}

A skill is approved by its fingerprint, never by its name.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import zlib
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

from .base import KST, Denied, Invalid, iso, parse
from .link import Partner, moment, text
from .triage import CATEGORIES, RANKS, tokens

LOGIN = "@guard"                      # the requester of these tickets; nobody can sign in as it
LEVELS = {"ok": "정상", "warn": "주의", "unknown": "확인 불가", "danger": "위험"}
STATES = {"pending": "승인 대기", "approved": "승인", "rejected": "거절", "revoked": "승인 철회"}
WHAT = {"skill": "스킬", "command": "명령", "self": "문지기", "halt": "중단"}
GRADES = ("high", "mid", "low")         # read one by one, look at it, nothing was found
HOT = ("미끼를 읽음", "지움", "바꿈", "연결하려 함", "인터넷 주소를 찾으려 함")      # what the closed room saw
LOG = {"ask": "요청", "decide": "승인", "block": "차단", "stop": "중단"}
ACTS = {"ai_skill_approved": ("decide", "승인"), "ai_skill_rejected": ("decide", "거절"), "ai_skill_revoked": ("decide", "승인 철회"),
        "ai_skill_replaced": ("ask", "요청 바뀜"), "ai_halt_on": ("stop", "모두 중단"), "ai_halt_off": ("stop", "다시 허용"),
        "ai_gate_on": ("stop", "문지기 켬"), "ai_gate_off": ("stop", "문지기 끔")}
LOG_SQL = """with log as (
  select 'ask' kind, 'asked' act, created at, null user_id, host, name, substr(fingerprint, 1, 12) fp, data why, 0 step, id seq,
         host || ' ' || name || ' ' || fingerprint find from ai_skills
  union all select 'block', what, at, null, host, name, substr(fingerprint, 1, 12), why, 2, rowid, host || ' ' || name || ' ' || fingerprint || ' ' || why from ai_blocks
  union all select case when action = 'ai_skill_replaced' then 'ask' when action like 'ai_skill_%' then 'decide' else 'stop' end,
         action, at, user_id, '', '', '', detail, 1, id, detail from audit where action in ({})),
found as (select log.*, u.name person from log left join users u on u.id = log.user_id
  where ? = '' or instr(lower(find || ' ' || coalesce(u.name, '')), lower(?)))""".format(", ".join(f"'{a}'" for a in ACTS))
PROGRAM = Path(__file__).resolve().parents[2] / "guard" / "pioc_guard.py"
OLD = timedelta(days=30)              # a check older than this says nothing about today
KEEP_BLOCKS, MAX_PENDING, MAX_DIFF = 1000, 300, 600
RETRY = timedelta(minutes=10)         # after a daily check that failed
REPORTS, REPORT_TIME = 5, timedelta(minutes=10)

SECTIONS = {"ok": "그냥 해도 되는 것", "ask": "멈추고 물어볼 것", "never": "하면 안 되는 것", "done": "이미 했다면"}
MANUAL = {
    "phone": "",
    "ok": ["홈페이지에 공개된 회사 소개와 공지 글", "공개된 기술 문서와 일반적인 업무 질문", "개인정보와 회사 기밀이 없는 예제 데이터",
           "[개발] 승인 목록에 있고 내용이 바뀌지 않은 스킬"],
    "ask": ["거래처가 보낸 견적서와 계약서", "공개해도 되는지 분명하지 않은 문서와 회의록", "사내 소스코드와 내부 업무 자료",
            "[개발] 신규 스킬 설치와 승인된 스킬의 업데이트", "[개발] 외부 서버로 통신하거나 내용을 확인할 수 없는 실행 파일"],
    "never": ["고객 명단 같은 고객 개인정보와 직원 급여·인사 자료 입력", "비밀번호, API 키, 인증 토큰 입력", "개인 AI 계정으로 회사 업무 하기",
              "[개발] 승인하지 않은 스킬 실행과 문지기 끄기", "[개발] AI를 관리자 권한으로 켜기"],
    "done": ["회사 자료를 잘못 넣었다면 더 넣지 말고, 쓴 AI와 자료 종류, 시각을 적어 바로 신고합니다.",
             "[개발] 의심스러운 스킬을 실행했다면 인터넷부터 끊고 IT팀에 전화합니다.",
             "[개발] 설치만 했다면 실행하지도 지우지도 말고 신고합니다.", "비밀번호는 깨끗한 다른 기기에서 바꾸고 모든 기기에서 로그아웃합니다."],
}
KINDS = {"incident": ("AI 보안 사고 신고", "A"), "question": ("AI 사용 문의", "C")}


def pick(v, name, allowed):
    if not isinstance(v, str) or v not in allowed:
        raise Invalid(f"{name} 값이 올바르지 않습니다.")
    return v


def digest(v, empty=False):
    if not isinstance(v, str) or not (empty and v == "" or re.fullmatch(r"[0-9a-f]{64}", v)):
        raise Invalid("fingerprint 값이 올바르지 않습니다.")
    return v


def rows(v, name, limit):
    if not isinstance(v, list) or len(v) > limit:
        raise Invalid(f"{name} 값이 올바르지 않습니다.")
    return v


def count(v, name):
    if type(v) is not int or not 0 <= v <= 1_000_000:
        raise Invalid(f"{name} 값이 올바르지 않습니다.")
    return v


def pair(x, n, name):
    if not isinstance(x, list) or len(x) != n:
        raise Invalid(f"{name} 값이 올바르지 않습니다.")
    return x


def check_room(r):
    if r is None:
        return None
    if not isinstance(r, dict):
        raise Invalid("room 값이 올바르지 않습니다.")
    runs = []
    for x in rows(r.get("runs"), "runs", 10):
        if not isinstance(x, dict) or not (x.get("code") is None or type(x["code"]) is int):
            raise Invalid("runs 값이 올바르지 않습니다.")
        runs.append({"name": text(x.get("name"), "name", 200), "code": x.get("code"),
                     "seen": [text(s, "seen", 400) for s in rows(x.get("seen"), "seen", 50)]})
    return {"runs": runs, "unseen": [text(s, "unseen", 400) for s in rows(r.get("unseen"), "unseen", 30)]}


def grade(data):
    """How carefully a request has to be read, from its text, the closed room and what was approved before."""
    seen = [x for r in (data.get("room") or {}).get("runs", []) for x in r["seen"]]
    if any(lv == "danger" for lv, _ in data.get("risks") or []) or any(x.startswith(HOT) for x in seen):
        return "high"
    return "mid" if data.get("risks") or data.get("changed") else "low"


def changes(old, new):
    """[{name, state, lines}] between two versions; a line is [sign, old number, new number, text]."""
    a, b, out, room = {f["name"]: f for f in old}, {f["name"]: f for f in new}, [], MAX_DIFF
    for name in [*b, *(n for n in a if n not in b)]:
        x, y = a.get(name), b.get(name)
        if x and y and x["sha"] == y["sha"]:
            continue
        row = {"name": name, "state": "changed" if x and y else "added" if y else "removed", "lines": [], "cut": False}
        if any(f and f["text"] is None for f in (x, y)):
            row["why"] = "텍스트로 비교할 수 없음"
        else:
            p, q = (x["text"].splitlines() if x else []), (y["text"].splitlines() if y else [])
            for group in difflib.SequenceMatcher(None, p, q, autojunk=False).get_grouped_opcodes(2):
                for op, i1, i2, j1, j2 in group:
                    if op == "equal":
                        row["lines"] += [[" ", i1 + k + 1, j1 + k + 1, p[i1 + k]] for k in range(i2 - i1)]
                    else:
                        row["lines"] += [["-", i + 1, None, p[i]] for i in range(i1, i2)] + [["+", None, j + 1, q[j]] for j in range(j1, j2)]
            if not row["lines"]:
                row["why"] = "글은 같고 줄바꿈이나 안 보이는 부분만 다름"
            row["cut"], row["lines"] = len(row["lines"]) > room, row["lines"][:room]
            room -= len(row["lines"])
        out.append(row)
    return out


class Guard(Partner):
    name, seen_key = "PC 문지기", "guard_seen"

    def __init__(self, desk, path):
        super().__init__(desk, path)
        self._reports = deque()
        self.env = {}                     # tests put a home of their own here
        self._busy, self._last = threading.Lock(), None
        self._day = threading.Lock()
        self._pc = threading.Lock()        # stopping and going on again, one after the other

    def online(self):
        """It speaks only when there is something to ask, so silence is not a fault."""
        return bool(self.key and self.seen())

    def recent(self):
        return []

    # -- from the PC ----------------------------------------------------------
    def handle(self, m):
        if not isinstance(m, dict) or type(m.get("schema")) is not int or m["schema"] != 1:
            raise Invalid("지원하지 않는 형식입니다.")
        host, kind = text(m.get("host"), "host", 64), pick(m.get("kind"), "kind", ("list", "halt", "request", "block", "check"))
        if kind == "halt":              # before every action of the AI: no writing here
            s = self.desk.store.setting("ai_halt")
            return {"halt": s and {k: s[k] for k in ("n", "on", "at")}}
        with self.desk.lock:
            reply = getattr(self, f"_{kind}")(host, m)
            self.desk.store.put_setting(self.seen_key, {"at": iso(self.desk.now()), "host": host})
        return reply

    def _list(self, host, m):
        out = {}
        for r in self.desk.store.q("select name, fingerprint, status from ai_skills where status!='pending'"):
            out[r["fingerprint"]] = r["status"]
            if r["status"] == "approved":     # lets the gate say "changed since it was approved"
                out["name:" + r["name"].casefold()] = "approved"
        return {"skills": out}

    def _request(self, host, m):
        s, now = self.desk.store, iso(self.desk.now())
        name, fp, files = text(m.get("name"), "name", 100), digest(m.get("fingerprint")), count(m.get("files"), "files")
        risks = [[pick(pair(x, 2, "risks")[0], "risks", LEVELS), text(x[1], "risks", 200)] for x in rows(m.get("risks"), "risks", 20)]
        room, source = check_room(m.get("room")), text(m.get("source", ""), "source", 120, empty=True)
        old = s.one("select * from ai_skills where fingerprint=?", (fp,))
        if not old:
            if s.one("select count(*) n from ai_skills where status='pending'")["n"] >= MAX_PENDING:
                raise Invalid("승인을 기다리는 스킬이 너무 많습니다.")
            before = self._base(name, source)
            s.insert("ai_skills", name=name, fingerprint=fp, host=host, files=files, status="pending", created=now,
                     data={"risks": risks, "room": room, "source": source, "changed": bool(before)})
            return {"status": "pending"}
        if room and old["status"] == "pending":
            s.update("ai_skills", old["id"], data={**old["data"], "room": room})
        return {"status": old["status"]}

    def _base(self, name, source, but=0):
        """The version of this skill approved last, from the same place."""
        for r in self.desk.store.q("select * from ai_skills where name=? and status='approved' and id!=? order by decided desc, id desc", (name, but)):
            if r["data"].get("source", "") in ("", source) or not source:
                return r
        return None

    def _block(self, host, m):
        s = self.desk.store
        if not isinstance(m.get("id"), str) or not re.fullmatch(r"[0-9a-f]{32}", m["id"]):
            raise Invalid("id 값이 올바르지 않습니다.")
        row = {"id": m["id"], "host": host, "what": pick(m.get("what"), "what", WHAT), "name": text(m.get("name", ""), "name", 100, empty=True),
               "fingerprint": digest(m.get("fingerprint", ""), empty=True), "why": text(m.get("why"), "why", 200), "at": iso(moment(m.get("at")))}
        if not s.one("select 1 from ai_blocks where id=?", (row["id"],)):
            s.insert("ai_blocks", **row)
            s.x("delete from ai_blocks where rowid <= (select max(rowid) from ai_blocks) - ?", (KEEP_BLOCKS,))
        return {"ok": True}

    def _check(self, host, m, tell=True):
        d, s = self.desk, self.desk.store
        items = []
        for x in rows(m.get("items"), "items", 200):
            pair(x, 3, "items")
            items.append([text(x[0], "area", 20), pick(x[1], "level", LEVELS), text(x[2], "text", 400)])
        moment(m.get("at"))
        if not items:
            raise Invalid("점검한 항목이 없습니다.")
        level = next(v for v in ("danger", "unknown", "warn", "ok") if any(i[1] == v for i in items))
        old = s.one("select * from ai_checks where host=?", (host,))
        t = old and old["ticket_id"] and d.ticket(old["ticket_id"])
        tid = t["id"] if t and t["status"] not in ("resolved", "closed") else None
        if level == "danger" and not tid and tell:
            bad = [f"- {a}: {txt}" for a, lv, txt in items if lv == "danger"]
            tid = self._ticket(f"{host} · AI 점검에서 위험 발견", "\n".join([f"PC: {host}", "", *bad])[:4000], "A", "PC 점검에서 위험이 나옴")
        elif tid and level != "danger" and old["level"] == "danger":
            d.event(tid, None, "link", "다시 점검했습니다. 위험 항목이 나오지 않았습니다.")
        s.x("insert into ai_checks(host, at, level, dirs, data, ticket_id) values(?,?,?,?,?,?) on conflict(host) do update set "
            "at=excluded.at, level=excluded.level, dirs=excluded.dirs, data=excluded.data, ticket_id=excluded.ticket_id",
            (host, iso(d.now()), level, count(m.get("dirs"), "dirs"), json.dumps(items, ensure_ascii=False), tid))
        return {"ok": True, "ticket": tid if level == "danger" else None}

    def _ticket(self, title, body, rank, why):
        d, s = self.desk, self.desk.store
        u = s.one("select * from users where login=?", (LOGIN,))
        if u is None:
            s.insert("users", login=LOGIN, name="AI 보안", role="employee", dept="자동 접수", title="", color="#ff8a4c", skills={}, created=iso(d.now()))
            u = s.one("select * from users where login=?", (LOGIN,))
        cls = {"category": "security", "label": CATEGORIES["security"], "confidence": 1.0, "evidence": ["AI 보안"],
               "probs": [{"category": "security", "label": CATEGORIES["security"], "p": 1.0}]}
        tid = d._new_ticket(u, title, body, 3 if rank != "C" else 1, 1, {"classification": cls, "rank": rank, "rank_label": RANKS[rank], "rank_reasons": [why]},
                            d.now(), flags=("ai",), said="AI 보안에서 접수했습니다.")
        d.dispatch(tid)
        if rank == "S":
            d.chat_system("P1 긴급 요청이 접수되었습니다.", tid)
            d.alert("urgent", tid)
        return tid

    # -- the buttons: this PC only ------------------------------------------------------
    def _run(self, args, given="", seconds=60, urgent=False):
        alone = not urgent and args not in (["json", "status"], ["json", "halt"])     # reading the state never waits, and stopping never may
        if alone and not self._busy.acquire(timeout=5):
            raise Invalid("다른 작업이 돌고 있습니다. 잠시 뒤에 다시 눌러 주세요.")
        try:
            p = subprocess.Popen([sys.executable, "-I", str(PROGRAM), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, start_new_session=True, env={**os.environ, **self.env}, cwd=self.env.get("HOME") or Path.home())
            try:
                out, err = p.communicate(given, timeout=seconds)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
                raise Invalid(f"{seconds}초가 지나 멈췄습니다. 결과를 알 수 없습니다.") from None
        finally:
            if alone:
                self._busy.release()
        if p.returncode:
            line = (err.strip().splitlines() or ["알 수 없는 오류"])[-1]
            raise Invalid(line[:300] if re.search("[가-힣]", line) else "점검 프로그램이 멈췄습니다. 결과를 알 수 없습니다.")
        return out

    def _json(self, *args, seconds=60, given=None):
        return json.loads(self._run(["json", *args], json.dumps(self._list("", {})["skills"] if given is None else given), seconds))

    def _kept(self, sid):
        r = self.desk.store.one("select body from ai_texts where skill_id=?", (sid,))
        return r and json.loads(zlib.decompress(r["body"]))

    def _keep(self, sid, files):
        body = zlib.compress(json.dumps(files, ensure_ascii=False).encode())
        self.desk.store.x("insert into ai_texts(skill_id, body) values(?,?) on conflict(skill_id) do update set body=excluded.body", (sid, body))

    def content(self, user, sid):
        """What is in a skill, and what changed since the version approved before it."""
        self.desk.require(user, "admin")
        r = self.desk.store.one("select * from ai_skills where id=?", (sid,))
        if not r:
            raise Invalid("스킬을 찾을 수 없습니다.")
        files = self._kept(sid) or self._json("texts", given=[r["fingerprint"]])["texts"].get(r["fingerprint"])
        if not files:
            raise Invalid("이 PC에서 같은 내용의 스킬을 찾지 못했습니다. 지워졌거나 그 뒤에 또 바뀌었습니다.")
        base = self._base(r["name"], r["data"].get("source", ""), sid) if r["status"] == "pending" else None
        old = base and self._kept(base["id"])
        return {"files": files, "base": base and {"decided": base["decided"], "fingerprint": base["fingerprint"][:12], "kept": bool(old)}, "changes": changes(old, files) if old else None}

    def look(self):
        """Read this PC and show it. Nothing is kept until somebody sends it."""
        r = self._json("check")
        self._last = {"id": secrets.token_hex(8), "at": iso(self.desk.now()), **r}
        states = {x["fingerprint"]: x["status"] for x in self.desk.store.q("select fingerprint, status from ai_skills")}
        level = next(v for v in ("danger", "unknown", "warn", "ok") if any(i[1] == v for i in r["items"]))
        return {k: self._last[k] for k in ("id", "at", "host", "dirs", "items")} | {
            "level": level, "level_label": LEVELS[level], "skills": [{**s, "status": states.get(s["fingerprint"])} for s in r["skills"]]}

    # -- once a day -------------------------------------------------------------------
    def daily_state(self):
        return {"on": False, "hour": 9, "last": None, "tried": None, "error": "", "new": [], "changed": [], "danger": 0, "seen": [],
                **(self.desk.store.setting("ai_daily") or {})}

    def _due(self, now, hour):
        """The latest moment a check was planned for, so one missed while PIOC was off is made up for."""
        k = now.astimezone(KST)
        at = datetime(k.year, k.month, k.day, hour, tzinfo=KST)
        return at if at <= k else at - timedelta(days=1)

    def daily_view(self):
        d = self.daily_state()
        coming = self._due(self.desk.now(), d["hour"]) + timedelta(days=1)
        return {k: d[k] for k in ("on", "hour", "last", "tried", "error", "new", "changed", "danger")} | {"next": iso(coming) if d["on"] else None}

    def set_daily(self, user, on, hour):
        self.desk.require(user, "admin")
        if type(on) is not bool or type(hour) is not int or not 0 <= hour <= 23:
            raise Invalid("정기 점검 설정이 올바르지 않습니다.")
        with self.desk.lock:
            self.desk.store.put_setting("ai_daily", {**self.daily_state(), "on": on, "hour": hour, "tried": None})
            self.desk.audit(user, None, "ai_daily", f"매일 {hour}시" if on else "끔")
        self.daily()
        return self.page(user)

    def daily(self):
        """Called every half minute. Looks when the time has come and speaks only of what is new."""
        d, now = self.daily_state(), self.desk.now()
        if not d["on"] or d["last"] and parse(d["last"]) >= self._due(now, d["hour"]) or d["error"] and d["tried"] and now - parse(d["tried"]) < RETRY:
            return
        if not self._day.acquire(blocking=False):
            return
        try:
            try:
                r = {**self._json("check"), "at": iso(now)}
                with self.desk.lock:
                    done = {"last": iso(now), "error": "", **self._news(r)}
            except Exception as e:      # said on the page: a check that failed is not a good result
                done = {"error": str(e) if isinstance(e, Invalid) else "점검 프로그램의 답을 처리하지 못했습니다."}
            with self.desk.lock:        # it may have been switched off meanwhile
                self.desk.store.put_setting("ai_daily", {**self.daily_state(), "tried": iso(now), **done})
        finally:
            self._day.release()

    def _news(self, r):
        s, host = self.desk.store, r["host"]
        here = {x["fingerprint"] for x in r["skills"]}
        new, changed = [], []
        for x in r["skills"]:
            if not x["gated"] or s.one("select 1 from ai_skills where fingerprint=?", (x["fingerprint"],)):
                continue
            # an undecided request for contents that are gone would only pile up
            for old in s.q("select * from ai_skills where status='pending' and host=? and name=?", (host, x["name"])):
                if old["fingerprint"] not in here and old["data"].get("source", "") == x["source"]:
                    s.x("delete from ai_skills where id=?", (old["id"],))
                    self.desk.audit(None, None, "ai_skill_replaced", f"{old['name']} {old['fingerprint'][:12]} {parse(old['created']).astimezone(KST):%Y-%m-%d %H:%M}에 요청한 내용이 없어져 새 요청으로 바꿈")
            self._request(host, x)
            row = s.one("select data from ai_skills where fingerprint=?", (x["fingerprint"],))
            (changed if row["data"]["changed"] else new).append(x["name"])
        danger = [t for _, lv, t in r["items"] if lv == "danger"]
        self._check(host, r, tell=not set(danger) <= set(self.daily_state()["seen"]))
        said = [f"{label} {len(xs)}개({', '.join(xs[:3])}{' 등' if len(xs) > 3 else ''})" for label, xs in (("신규 스킬", new), ("변경된 스킬", changed)) if xs]
        if said:
            self.desk.chat_system(f"AI 정기 점검: {', '.join(said)}. 관리자의 승인을 기다립니다.")
        return {"new": new[:50], "changed": changed[:50], "danger": len(danger), "seen": danger}

    def _shown(self, given):
        if not self._last or self._last["id"] != given:
            raise Invalid("점검 결과가 바뀌었습니다. 다시 점검해 주세요.")
        return self._last

    def _remember(self, found):
        """Keep the text of approved skills, to compare the next version with."""
        try:
            got = self._json("texts", given=[r["fingerprint"] for r in found])["texts"]
        except (Invalid, ValueError):
            got = {}                      # approved all the same; the page says there is nothing to compare
        return {r["id"]: got[r["fingerprint"]] for r in found if r["fingerprint"] in got}

    def approve_many(self, user, ids, reason):
        """Several at once, only those without a finding and without an earlier version."""
        d, s = self.desk, self.desk.store
        d.require(user, "admin")
        reason = self._reason(reason)
        if any(type(i) is not int for i in rows(ids, "ids", 300)) or not ids:
            raise Invalid("승인할 스킬을 골라 주세요.")
        found = [r for i in dict.fromkeys(ids) if (r := s.one("select * from ai_skills where id=?", (i,)))]
        if len(found) != len(set(ids)) or any(r["status"] != "pending" for r in found):
            raise Invalid("이미 결정한 스킬이 섞여 있습니다. 화면을 새로 고쳐 주세요.")
        if any(grade(r["data"]) != "low" for r in found):
            raise Invalid("위험이 있거나 내용이 변경된 스킬은 하나씩 읽고 결정해 주세요.")
        kept = self._remember(found)
        with d.lock:
            if any(s.one("select status from ai_skills where id=?", (r["id"],))["status"] != "pending" for r in found):
                raise Invalid("그 사이에 결정한 스킬이 있습니다. 화면을 새로 고쳐 주세요.")
            for r in found:
                self._decided(user, r, "approved", reason, kept.get(r["id"]))
        return self.page(user)

    def send_look(self, given):
        r = self._shown(given)
        with self.desk.lock:
            return self._check(r["host"], r)

    def request_seen(self, given, fingerprints):
        r = self._shown(given)
        want = {digest(x) for x in rows(fingerprints, "fingerprints", 200)}
        with self.desk.lock:
            for s in r["skills"]:
                if s["fingerprint"] in want:
                    self._request(r["host"], s)
        return {"ok": True}

    def room(self, user, sid):
        self.desk.require(user, "admin")
        r = self.desk.store.one("select * from ai_skills where id=?", (sid,))
        if not r or r["status"] != "pending":
            raise Invalid("승인을 기다리는 스킬이 아닙니다.")
        found = check_room(self._json("room", r["fingerprint"], seconds=110)["room"])
        with self.desk.lock:
            now = self.desk.store.one("select * from ai_skills where id=?", (sid,))
            self.desk.store.update("ai_skills", sid, data={**now["data"], "room": found})
            self.desk.audit(user, None, "ai_room", r["name"])
        return self.page(user)

    def separation(self, user):
        self.desk.require(user, "admin")
        """Try to get out of the closed room and the AI's own home, and keep the last answer with who asked and when."""
        found = self._json("try")
        out = {"at": iso(self.desk.now()), "by": user["name"], **{k: found[k] for k in ("room", "home")}}
        self.desk.store.put_setting("ai_isolation", out)
        rows = out["room"] + out["home"]
        self.desk.audit(user, None, "ai_isolation", f"이상 {sum(r[3] == 'danger' for r in rows)} · 확인 불가 {sum(r[3] == 'unknown' for r in rows)} · 정상 {sum(r[3] == 'ok' for r in rows)}")
        return out

    def gate(self, user, on=None, port=8800, why="문지기 설정에서 직접 바꿈"):
        """Is the gate standing on this PC; put it up or take it down."""
        self.desk.require(user, "admin")
        if on is True:
            key = self.new_key(user)["key"]
            self._run(["install", f"http://127.0.0.1:{int(port)}"], key + "\n")
            self.desk.audit(user, None, "ai_gate_on", why)
        elif on is False:
            if self.halt_state()["on"]:
                raise Invalid("AI 실행을 중단한 동안에는 문지기를 끌 수 없습니다. 먼저 중단을 풀어 주세요.")
            self._run(["uninstall"])
            self.remove(user)
            self.desk.audit(user, None, "ai_gate_off", why)
        return self._json("status")

    # -- the switch: stop everything the AI would start -----------------------------------
    def halt_state(self):
        return {"n": 0, "on": False, "at": None, "by": None, "reason": "", "raised": False, **(self.desk.store.setting("ai_halt") or {})}

    def halt_view(self, user):
        """What was decided and what the PC really does. The two may differ, and then it is said."""
        self.desk.require(user, "tech", "admin")
        s = self.halt_state()
        try:
            up = self._json("status")["installed"]
        except (Invalid, ValueError, KeyError):
            up = None
        by = self.desk.people().get(s["by"])
        return {"on": s["on"], "at": s["at"], "by": by and by["name"], "reason": s["reason"], "installed": up}

    def _switch(self, user, on, reason, raised=False):
        s = self.halt_state()
        new = {"n": max(s["n"] + 1, int(time.time() * 1000)), "on": on, "at": iso(self.desk.now()), "by": user["id"], "reason": reason, "raised": raised}
        self.desk.store.put_setting("ai_halt", new)
        self.desk.audit(user, None, "ai_halt_on" if on else "ai_halt_off", reason)
        self.desk.chat_system(f"{user['name']}님이 AI 실행을 {'모두 중단했습니다' if on else '다시 허용했습니다'}. 사유: {reason}")
        return new

    def _tell_pc(self, s):
        return self._json("halt", given={k: s[k] for k in ("n", "on", "at")}, seconds=20)

    def halt(self, user, reason, port=8800):
        """Staff may stop. The decision is kept first, so it holds even when a later step fails."""
        d = self.desk
        d.require(user, "tech", "admin")
        reason = text(reason, "사유", 300)
        with d.lock:
            s = self.halt_state()
            if not s["on"]:
                s = self._switch(user, True, reason)
        try:
            with self._pc:
                if self.halt_state()["n"] != s["n"]:
                    raise Invalid("그 사이에 상태가 바뀌었습니다. 화면을 새로 고쳐 주세요.")
                real = self._tell_pc(s)
                if not real["installed"]:          # a switch without a gate stops nothing
                    d.store.put_setting("ai_halt", {**s, "raised": True})
                    self._raise(port)
                    real = self._tell_pc(s)
        except (Invalid, ValueError, KeyError) as e:
            why = str(e) if isinstance(e, Invalid) else "점검 프로그램의 답을 처리하지 못했습니다."
            raise Invalid(f"중단을 기록했지만 이 PC에서 차단 여부를 확인하지 못했습니다. AI 프로그램을 직접 닫아 주세요. {why}") from None
        if not (real["installed"] and real["halted"]):
            raise Invalid("중단을 기록했지만 이 PC에서 막히지 않습니다. AI 프로그램을 직접 닫아 주세요.")
        return self.halt_view(user)

    def _raise(self, port):
        """The gate, put up by the switch itself: whoever may stop may do this much."""
        key = secrets.token_hex(32)
        with self.desk.lock:
            self._save_key(key)
        self._run(["install", f"http://127.0.0.1:{int(port)}"], key + "\n", urgent=True)
        self.desk.audit(None, None, "ai_gate_on", "중단 단추가 함께 켬")

    def resume(self, user, reason):
        """Only an admin, with a reason. A gate the switch had put up goes away again."""
        d = self.desk
        d.require(user, "admin")
        reason = self._reason(reason)
        with self._pc:
            with d.lock:
                old = self.halt_state()
                if not old["on"]:
                    raise Invalid("중단한 상태가 아닙니다. 화면을 새로 고쳐 주세요.")
                s = self._switch(user, False, reason)
            self._restore(user, s, old["raised"])
        return self.halt_view(user)

    def _restore(self, user, s, raised):
        try:
            self._tell_pc(s)
            if raised:
                self.gate(user, False, why="중단할 때 함께 켠 것을 다시 끔")
        except (Invalid, ValueError, KeyError) as e:
            why = str(e) if isinstance(e, Invalid) else "점검 프로그램의 답을 처리하지 못했습니다."
            raise Invalid(f"중단을 풀었지만 이 PC를 되돌리지 못했습니다. ‘문지기 설정’을 확인해 주세요. {why}") from None

    # -- the manual: read and reported without signing in ------------------------------
    def manual(self):
        saved = self.desk.store.setting("ai_manual") or {}
        m = {**MANUAL, **saved}
        return {"phone": m["phone"], "at": saved.get("at"), "halted": self.halt_state()["on"],
                "sections": [{"key": k, "label": label, "lines": m[k]} for k, label in SECTIONS.items()]}

    def ask(self, question):
        """Lines of the manual about this, the strictest first. It quotes; it does not decide."""
        words = {w for w in tokens((question or "")[:200]) if len(w) > 1}
        words = words - {"회사", "자료", "내용", "사용"} or words
        hits = []
        for i, k in enumerate(("never", "ask", "done", "ok")):
            for line in (self.desk.store.setting("ai_manual") or MANUAL).get(k, MANUAL[k]):
                n = len(words & set(tokens(line)))
                if n:
                    hits.append((i, -n, {"key": k, "label": SECTIONS[k], "line": line}))
        return {"items": [h[2] for h in sorted(hits, key=lambda h: h[:2])[:6]]}

    def save_manual(self, user, b):
        self.desk.require(user, "admin")
        out = {"phone": text(b.get("phone", ""), "전화번호", 40, empty=True), "at": iso(self.desk.now())}
        for k, label in SECTIONS.items():
            lines = [text(x, label, 200, empty=True) for x in rows(b.get(k), label, 30)]
            out[k] = [x for x in lines if x]
            if not out[k]:
                raise Invalid(f"‘{label}’에 한 줄 이상 적어 주세요.")
        self.desk.store.put_setting("ai_manual", out)
        self.desk.audit(user, None, "ai_manual")
        return self.manual()

    def report(self, b):
        d = self.desk
        title, rank = KINDS[pick(b.get("kind"), "kind", KINDS)]
        who, where = text(b.get("who", ""), "이름", 40, empty=True), text(b.get("where", ""), "부서와 위치", 80, empty=True)
        ran = b.get("ran") is True and rank == "A"
        what = b.get("what")
        if not isinstance(what, str) or not 5 <= len(what.strip()) <= 2000:
            raise Invalid("무슨 일인지 5~2000자로 적어 주세요.")
        if rank == "A" and not who:
            raise Invalid("다시 연락할 수 있도록 이름을 적어 주세요.")
        _, what = d.check_text(title, what)
        with d.lock:
            now = d.now()
            while self._reports and now - self._reports[0] > REPORT_TIME:
                self._reports.popleft()
            if len(self._reports) >= REPORTS:
                raise Denied("짧은 시간에 신고가 많이 들어왔습니다. 급하면 IT팀에 전화해 주세요.")
            tid = self._ticket(title, "\n".join([f"이름: {who or '적지 않음'}", f"부서와 위치: {where or '적지 않음'}", *(["실행 여부: 실행했거나 모름"] if ran else []), "", what]),
                               "S" if ran else rank, "의심스러운 것을 실행했다고 신고함" if ran else title)
            self._reports.append(now)
        return {"ticket": tid, "phone": self.manual()["phone"]}

    # -- the admin's page --------------------------------------------------------------
    def waiting(self):
        return self.desk.store.one("select count(*) n from ai_skills where status='pending'")["n"]

    def page(self, user):
        d, s = self.desk, self.desk.store
        d.require(user, "admin")
        people, now = d.people(), d.now()
        skills = [{k: r[k] for k in ("id", "name", "host", "files", "status", "created", "decided", "reason")} | r["data"]
                  | {"fingerprint": r["fingerprint"][:12], "status_label": STATES[r["status"]], "grade": grade(r["data"]), "by": people[r["decided_by"]]["name"] if r["decided_by"] in people else None}
                  for r in s.q("select * from ai_skills order by status!='pending', coalesce(decided, created) desc limit 600")]
        # the riskiest request first, and among equals the one that waits longest
        skills.sort(key=lambda x: (0, GRADES.index(x["grade"]), x["created"], x["id"]) if x["status"] == "pending" else (1,))
        checks = [{**r, "items": r.pop("data"), "level_label": LEVELS[r["level"]], "old": r["at"] < iso(now - OLD)}
                  for r in s.q("select * from ai_checks order by case level when 'danger' then 0 when 'unknown' then 1 when 'warn' then 2 else 3 end, at desc")]
        week = iso(now - timedelta(days=7))
        return {"linked": self.key is not None, "daily": self.daily_view(), "isolation": s.setting("ai_isolation"), "skills": skills, "checks": checks,
                "blocks": [{**r, "fingerprint": r["fingerprint"][:12], "what_label": WHAT[r["what"]]} for r in s.q("select * from ai_blocks order by at desc, rowid desc limit 50")],
                "counts": {"pending": self.waiting(), "danger": sum(c["level"] == "danger" for c in checks), "unknown": sum(c["old"] or any(i[1] == "unknown" for i in c["items"]) for c in checks),
                           "blocked": s.one("select count(*) n from ai_blocks where at>=?", (week,))["n"]}}

    def log(self, user, kind="", q="", limit=50):
        """Requests, decisions, blocks and stops in one line of time: who, when, what and why."""
        s = self.desk.store
        self.desk.require(user, "admin")
        if kind:
            pick(kind, "kind", LOG)
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise Invalid("limit 값이 올바르지 않습니다.")
        q = text(q, "검색어", 100, empty=True)
        counts = {r["kind"]: r["n"] for r in s.q(LOG_SQL + " select kind, count(*) n from found group by kind", (q, q))}
        rows_ = s.q(LOG_SQL + " select * from found where ? = '' or kind = ? order by at desc, step desc, seq desc limit ?", (q, q, kind, kind, limit))
        kept = s.one("select count(*) n, min(at) at from ai_blocks")
        return {"kinds": [[k, label, counts.get(k, 0)] for k, label in LOG.items()], "items": [self._line(r) for r in rows_],
                "total": counts.get(kind, 0) if kind else sum(counts.values()), "since": kept["at"] if kept["n"] >= KEEP_BLOCKS else None}

    def _line(self, r):
        out = {"key": f"{r['step']}-{r['seq']}", "kind": r["kind"], "at": r["at"], "who": r["person"] or r["host"], "pc": bool(r["host"]),
               "what": r["name"], "fingerprint": r["fp"], "why": r["why"]}
        if r["kind"] == "block":
            return out | {"did": f"{WHAT[r['act']]} 차단"}
        if r["act"] == "asked":
            data = json.loads(r["why"])
            risks = data.get("risks") or []
            return out | {"did": "승인 요청", "why": " · ".join(["승인 후 내용이 변경된 스킬" if data.get("changed") else "신규 스킬", *([f"주의 항목 {len(risks)}개"] if risks else [])])}
        out["did"] = ACTS[r["act"]][1]
        if r["act"].startswith("ai_skill_"):
            m = re.fullmatch(r"(.*?) ([0-9a-f]{12})(?: (.*))?", r["why"], re.S)
            out |= {"what": m[1], "fingerprint": m[2], "why": m[3] or "요청한 내용이 없어져 새 요청으로 바꿈"} if m else {}
            out["who"] = out["who"] or "정기 점검"
        else:
            out |= {"what": "이 PC의 문지기" if "gate" in r["act"] else "AI 실행 전체", "who": out["who"] or "PIOC", "why": out["why"] or "사유 기록 없음"}
        return out

    def _reason(self, reason):
        reason = text(reason, "사유", 300, empty=True)
        if len(reason) < 5:
            raise Invalid("무엇을 확인했는지 사유를 5자 이상 적어 주세요.")
        return reason

    def _decided(self, user, r, status, reason, files=None):
        self.desk.store.update("ai_skills", r["id"], status=status, reason=reason, decided=iso(self.desk.now()), decided_by=user["id"])
        if files:
            self._keep(r["id"], files)
        self.desk.audit(user, None, f"ai_skill_{status}", f"{r['name']} {r['fingerprint'][:12]} {reason}")

    def decide(self, user, sid, status, reason):
        d, s = self.desk, self.desk.store
        d.require(user, "admin")
        pick(status, "status", ("approved", "rejected", "revoked"))
        reason = self._reason(reason)
        r = s.one("select * from ai_skills where id=?", (sid,))
        kept = self._remember([r]) if r and status == "approved" and not self._kept(sid) else {}
        with d.lock:
            r = s.one("select * from ai_skills where id=?", (sid,))
            if not r:
                raise Invalid("스킬을 찾을 수 없습니다.")
            if (r["status"] == "approved") != (status == "revoked"):
                raise Invalid("이미 결정한 스킬입니다. 화면을 새로 고쳐 주세요.")
            self._decided(user, r, status, reason, kept.get(sid))
        return self.page(user)

