"""ITOC web API and the installable web app (PWA) it serves.

Loopback only. A one-time launch token printed by run.sh opens a session;
the session cookie is HttpOnly and SameSite=Strict, and every request that
changes something must carry the X-ITOC header (a cross-site form cannot set
it). Roles are enforced in itoc.core.desk, not in the browser.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from itoc.core import seed as seeding
from itoc.core.desk import MAX_PHOTO, MAX_PHOTOS, POLICIES, STATUSES, Denied, Desk, Invalid
from itoc.core.assign import DEFAULT_WEIGHTS, FACTOR_LABELS
from itoc.core.career import BADGES, MIN_STAGE, POINTS, SKILLS, START_POINTS, TIERS
from itoc.core.access import Access
from itoc.core.aiguard import Guard
from itoc.core.link import MAX_BODY as LINK_MAX, Link
from itoc.core.notify import Notifier
from itoc.core.report import Report
from itoc.core.store import Store
from itoc.core.base import WORK_END, WORK_START
from itoc.core.triage import CATEGORIES, CODES, RANK_HINT, RANKS, SLA_HOURS

WEB = Path(__file__).resolve().parents[2] / "web" / "dist"
GUARD = WEB.parents[1] / "guard" / "pioc_guard.py"
LOCAL = {"127.0.0.1", "localhost", "[::1]", "testserver"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; font-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def data_dir() -> Path:
    return Path(os.environ.get("ITOC_DATA_DIR") or Path.home() / ".local/state/itoc")


def create_app(data: Path | None = None, token: str | None = None, demo: bool = True, ticker: bool = True,
               clock=None) -> FastAPI:
    data = Path(data or data_dir())
    store = Store(data / "itoc.sqlite3")
    desk = Desk(store, clock)
    seeding.seed(desk)
    notifier = desk.notifier = Notifier(desk, data / "notify.json")
    link = desk.link = Link(desk, data / "link.json")
    access = desk.access = Access(desk, data / "access.json")
    report = desk.report = Report(desk, data / "report.json")
    ai = desk.ai = Guard(desk, data / "guard.json")
    token = token or secrets.token_urlsafe(24)
    sessions: dict[str, dict] = {}
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.desk, app.state.token, app.state.sessions, app.state.notifier = desk, token, sessions, notifier

    # -- guard --------------------------------------------------------------
    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            sid = request.cookies.get("itoc_sid", "")
            s = sessions.get(sid)
            if not s:
                return JSONResponse({"error": "입장 토큰으로 다시 들어와 주세요.", "locked": True}, status_code=401)
            if request.method not in ("GET", "HEAD"):
                origin = request.headers.get("origin")
                if request.headers.get("x-itoc") != "1" or (origin and origin != f"{request.url.scheme}://{request.url.netloc}"):
                    return JSONResponse({"error": "요청을 확인할 수 없습니다(CSRF)."}, status_code=403)
            request.state.session = s
        elif path.startswith("/open/"):   # no session: only this PC's own page may ask
            origin = request.headers.get("origin")
            if request.url.hostname not in LOCAL or request.headers.get("x-itoc") != "1" or (origin and origin != f"{request.url.scheme}://{request.url.netloc}"):
                return JSONResponse({"error": "요청을 확인할 수 없습니다."}, status_code=403)
        res = await call_next(request)
        res.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                            "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                            "Permissions-Policy": "camera=(), microphone=(), geolocation=()"})
        if path.startswith(("/api/", "/open/")):
            res.headers["Cache-Control"] = "no-store"
        return res

    @app.exception_handler(Invalid)
    async def invalid(_, e):
        return JSONResponse({"error": str(e)}, status_code=400)

    @app.exception_handler(Denied)
    async def denied(_, e):
        return JSONResponse({"error": str(e)}, status_code=403)

    def me(request: Request):
        uid = request.state.session.get("user_id")
        u = desk.user(uid) if uid else None
        if not u:
            raise Denied("먼저 사용할 사람을 고르세요.")
        return u

    @app.get("/enter/{given}")
    def enter(given: str):
        if not hmac.compare_digest(given, token):
            return JSONResponse({"error": "입장 토큰이 맞지 않습니다."}, status_code=401)
        sid = secrets.token_urlsafe(32)
        sessions[sid] = {"user_id": None}
        res = RedirectResponse("/", status_code=303)
        res.set_cookie("itoc_sid", sid, httponly=True, samesite="strict", path="/")
        return res

    # -- session ------------------------------------------------------------
    @app.get("/api/session")
    def session(request: Request):
        uid = request.state.session.get("user_id")
        people = [desk.public(u) for u in desk.users()] if demo else []
        return {"me": desk.public(desk.user(uid), full=True) if uid else None, "demo": demo, "people": people}

    @app.post("/api/session/persona")
    async def persona(request: Request):
        if not demo:
            raise Denied("시연 모드에서만 사람을 바꿀 수 있습니다.")
        body = await request.json()
        u = desk.user(int(body.get("user_id", 0)))
        if not u or u["login"].startswith("@"):
            raise Invalid("사람을 찾을 수 없습니다.")
        request.state.session["user_id"] = u["id"]
        return {"me": desk.public(u, full=True)}

    @app.get("/api/meta")
    def meta():
        return {"categories": CATEGORIES, "ranks": RANKS, "codes": CODES, "hints": RANK_HINT, "sla_hours": SLA_HOURS,
                "statuses": STATUSES, "policies": POLICIES, "factors": FACTOR_LABELS, "default_weights": DEFAULT_WEIGHTS,
                "work_hours": f"{WORK_START:%H:%M}~{WORK_END:%H:%M}", "min_stage": MIN_STAGE, "points": POINTS, "skill_steps": SKILLS, "start_points": START_POINTS, "badges": {b[0]: b[1] for b in BADGES}, "tiers": TIERS, "max_photo": MAX_PHOTO, "max_photos": MAX_PHOTOS}

    # -- quests -------------------------------------------------------------
    @app.post("/api/triage/preview")
    async def preview(request: Request):
        me(request)
        b = await request.json()
        title, body = desk.check_text(b.get("title") or "제목", b.get("body", ""))
        return desk.report_preview(title, body, int(b.get("urgency", 1)), int(b.get("affected", 1)))

    @app.get("/api/tickets")
    def tickets(request: Request, scope: str = "mine", status: str | None = None):
        u = me(request)
        out = {"items": desk.list(u, scope, status)}
        if scope == "mine":
            out["closed"] = desk.closed_count(u)   # the list holds only the newest completed ones
        return out

    @app.post("/api/tickets")
    async def new_ticket(request: Request):
        b = await request.json()
        tid = desk.create(me(request), b.get("title"), b.get("body"), b.get("urgency", 1), b.get("affected", 1),
                          b.get("incident_id"))
        return desk.view(desk.ticket(tid), me(request), detail=True)

    @app.get("/api/tickets/{tid}")
    def ticket(request: Request, tid: int):
        u, t = me(request), desk.ticket(tid)
        if not t or not desk.can_see(u, t):
            raise Invalid("요청을 찾을 수 없습니다.")
        return desk.view(t, u, detail=True)

    @app.post("/api/tickets/{tid}/action")
    async def action(request: Request, tid: int):
        b = await request.json()
        return desk.act(me(request), tid, b.get("action", ""), b)

    @app.post("/api/tickets/{tid}/approve")
    async def approve(request: Request, tid: int):
        u, raw = me(request), await request.body()
        b = await request.json() if raw else {}   # a page from an older build sends nothing
        desk.approve(u, tid, b.get("user_id") if isinstance(b, dict) else None)
        return desk.view(desk.ticket(tid), u, detail=True)

    @app.post("/api/tickets/{tid}/assign")
    async def override(request: Request, tid: int):
        u, b = me(request), await request.json()
        desk.override(u, tid, int(b.get("user_id", 0)), b.get("reason", ""))
        return desk.view(desk.ticket(tid), u, detail=True)

    @app.post("/api/tickets/{tid}/classify")
    async def classify(request: Request, tid: int):
        u, b = me(request), await request.json()
        desk.reclassify(u, tid, b.get("category"), b.get("rank"), b.get("reason", ""))
        return desk.view(desk.ticket(tid), u, detail=True)

    @app.post("/api/tickets/{tid}/redispatch")
    def redispatch(request: Request, tid: int):
        u = me(request)
        desk.redispatch(u, tid)
        return desk.view(desk.ticket(tid), u, detail=True)

    # -- people, progress, guides ------------------------------------------
    @app.get("/api/me/stats")
    def my_stats(request: Request):
        return desk.my_stats(me(request))

    @app.get("/api/me/growth")
    def my_growth(request: Request):
        g = desk.growth(me(request))
        return {"level": g["level"], "skills": {s["category"]: s["step"] for s in g["skills"]},
                "badges": {b["id"]: b["tier"] for b in g["badges"]}}

    @app.get("/api/admin/team")
    def team(request: Request):
        return desk.team_stats(me(request))

    # -- photos -------------------------------------------------------------
    @app.post("/api/tickets/{tid}/attachments")
    async def upload(request: Request, tid: int):
        u = me(request)
        size = int(request.headers.get("content-length") or 0)
        if size > MAX_PHOTO:
            raise Invalid("사진은 한 장에 8MB 이하입니다.")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_PHOTO:
                raise Invalid("사진은 한 장에 8MB 이하입니다.")
        name = unquote(request.headers.get("x-filename", "photo"))
        aid = desk.attach(u, tid, name, bytes(data))
        return {"id": aid, "ticket": desk.view(desk.ticket(tid), u, detail=True)}

    @app.get("/api/attachments/{aid}")
    def photo(request: Request, aid: int):
        path, mime = desk.photo(me(request), aid)
        return FileResponse(path, media_type=mime, headers={"Content-Disposition": "inline", "Cache-Control": "private, no-store"})

    @app.get("/api/guides")
    def guides(request: Request, category: str | None = None, q: str = ""):
        me(request)
        if category and category not in CATEGORIES:
            raise Invalid("분야가 올바르지 않습니다.")
        return {"items": desk.guides(category, q[:200], 200)}

    @app.post("/api/guides")
    async def guide_new(request: Request):
        u, b = me(request), await request.json()
        return desk.propose_guide(u, b.get("category"), b.get("title"), b.get("steps"))

    @app.get("/api/guides/proposals")
    def guide_proposals(request: Request):
        return {"items": desk.guide_proposals(me(request))}

    @app.post("/api/guides/drafts")
    def guide_drafts(request: Request):
        return desk.find_drafts(me(request))

    @app.get("/api/guides/archived")
    def guide_archived(request: Request):
        return {"items": desk.archived_guides(me(request))}

    @app.post("/api/guides/{gid}/edit")
    async def guide_edit(request: Request, gid: int):
        u, b = me(request), await request.json()
        return desk.edit_guide(u, gid, b.get("category"), b.get("title"), b.get("steps"))

    @app.post("/api/guides/{gid}/archive")
    async def guide_archive(request: Request, gid: int):
        u, b = me(request), await request.json()
        return desk.archive_guide(u, gid, b.get("archived"))

    @app.patch("/api/guides/{gid}")
    async def guide_revise(request: Request, gid: int):
        u, b = me(request), await request.json()
        return desk.revise_guide(u, gid, b.get("category"), b.get("title"), b.get("steps"))

    @app.post("/api/guides/{gid}/withdraw")
    def guide_withdraw(request: Request, gid: int):
        return desk.withdraw_guide(me(request), gid)

    @app.post("/api/guides/{gid}/review")
    async def guide_review(request: Request, gid: int):
        u, b = me(request), await request.json()
        return desk.review_guide(u, gid, b.get("approve"), b.get("category"), b.get("title"), b.get("steps"), b.get("note", ""))

    @app.post("/api/guides/{gid}/solved")
    def solved(request: Request, gid: int):
        return desk.self_fixed(me(request), gid)

    @app.post("/api/techs")
    async def add_tech(request: Request):
        u, b = me(request), await request.json()
        return desk.add_tech(u, b.get("name"), b.get("title") or "", b.get("skills"))

    @app.patch("/api/techs/{uid}")
    async def tech(request: Request, uid: int):
        return desk.update_tech(me(request), uid, await request.json())

    # -- admin --------------------------------------------------------------
    # -- incidents ----------------------------------------------------------
    @app.get("/api/incidents")
    def incidents(request: Request):
        return {"items": desk.incidents(me(request))}

    @app.post("/api/incidents")
    async def incident_new(request: Request):
        u, b = me(request), await request.json()
        return desk.group(u, b.get("ticket_ids"), b.get("title"), b.get("lead_id"))

    @app.post("/api/incidents/rule-out")
    async def incident_rule_out(request: Request):
        u, b = me(request), await request.json()
        return desk.rule_out(u, b.get("ticket_ids"))

    @app.get("/api/incidents/{iid}")
    def incident(request: Request, iid: int):
        return desk.incident_view(me(request), iid)

    @app.post("/api/incidents/{iid}/action")
    async def incident_action(request: Request, iid: int):
        u, b = me(request), await request.json()
        return desk.incident_act(u, iid, b.get("action", ""), b)

    # -- team chat ----------------------------------------------------------
    @app.get("/api/chat")
    def chat(request: Request, after: int = 0, before: int | None = None):
        return desk.chat(me(request), after, before)

    @app.post("/api/chat")
    async def chat_send(request: Request):
        b = await request.json()
        return desk.chat_send(me(request), b.get("body"), b.get("ticket_id"))

    @app.post("/api/chat/read")
    async def chat_read(request: Request):
        b = await request.json()
        try:
            last = int(b.get("last_id", 0))
        except (TypeError, ValueError):
            raise Invalid("번호가 올바르지 않습니다.") from None
        desk.chat_mark(me(request), last)
        return {"ok": True}

    @app.get("/api/chat/unread")
    def chat_unread(request: Request):
        u = me(request)
        return {"n": desk.chat_unread(u), "guides": desk.guide_todo(u), "ai": ai.waiting() if u["role"] == "admin" else 0}

    @app.get("/api/admin/overview")
    def overview(request: Request):
        return desk.overview(me(request))

    @app.patch("/api/admin/settings")
    async def settings(request: Request):
        return desk.update_settings(me(request), await request.json())

    @app.get("/api/holidays")
    def holidays(request: Request):
        return {"items": desk.holidays(me(request))}

    @app.post("/api/holidays")
    async def holiday_add(request: Request):
        u, b = me(request), await request.json()
        return desk.add_holidays(u, b.get("first"), b.get("last"), b.get("name"))

    @app.post("/api/holidays/{day}/remove")
    def holiday_remove(request: Request, day: str):
        return desk.remove_holiday(me(request), day)

    # -- on-call duty --------------------------------------------------------
    @app.get("/api/duty")
    def duty(request: Request):
        return desk.duty_plan(me(request))

    @app.get("/api/duty/mine")
    def duty_mine(request: Request):
        return desk.my_duty(me(request))

    @app.post("/api/duty")
    async def duty_set(request: Request):
        u, b = me(request), await request.json()
        return desk.set_duty(u, b.get("day"), b.get("user_id"))

    @app.post("/api/duty/fill")
    async def duty_fill(request: Request):
        u, b = me(request), await request.json()
        return desk.fill_duty(u, b.get("user_ids"))

    @app.post("/api/duty/clear")
    def duty_clear(request: Request):
        return desk.clear_duty(me(request))

    # -- alerts outside the app (admin) -------------------------------------
    @app.get("/api/notify")
    def notify(request: Request):
        return notifier.view(me(request))

    @app.post("/api/notify/messenger")
    async def notify_messenger(request: Request):
        u, b = me(request), await request.json()
        return notifier.set_messenger(u, b.get("url"))

    @app.post("/api/notify/sms")
    async def notify_sms(request: Request):
        u, b = me(request), await request.json()
        return notifier.set_sms(u, b.get("key"), b.get("secret"), b.get("sender"))

    @app.post("/api/notify/phone")
    async def notify_phone(request: Request):
        u, b = me(request), await request.json()
        return notifier.set_phone(u, b.get("user_id"), b.get("phone"))

    @app.post("/api/notify/test")
    async def notify_test(request: Request):
        u, b = me(request), await request.json()
        return await run_in_threadpool(notifier.test, u, b.get("channel"), b.get("user_id"))

    # -- PLAC and PTAC on the same PC ------------------------------------------------
    @app.get("/api/link")
    def link_view(request: Request):
        return link.view(me(request))

    @app.post("/api/link/key")
    def link_key(request: Request):
        return link.new_key(me(request))

    @app.post("/api/link/remove")
    def link_remove(request: Request):
        return link.remove(me(request))

    @app.get("/api/access")
    def access_view(request: Request):
        return access.view(me(request))

    @app.post("/api/access/key")
    def access_key(request: Request):
        return access.new_key(me(request))

    @app.post("/api/access/remove")
    def access_remove(request: Request):
        return access.remove(me(request))

    @app.get("/api/report")
    def report_view(request: Request):
        return report.view(me(request))

    @app.post("/api/report/key")
    def report_key(request: Request):
        return report.new_key(me(request))

    @app.post("/api/report/remove")
    def report_remove(request: Request):
        return report.remove(me(request))

    @app.get("/api/report/months")
    def report_months(request: Request):
        return report.months(me(request))

    @app.post("/api/report/open")
    async def report_open(request: Request):
        u, b = me(request), await request.json()
        return report.grant(u, b.get("month"))

    @app.post("/api/tickets/{tid}/access")
    def ticket_access(request: Request, tid: int):
        return access.grant(me(request), tid)

    async def signed(request: Request, partner):
        # No browser session here: every message is signed with the shared key.
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > LINK_MAX:
                return JSONResponse({"error": "too large"}, status_code=413)
        status, body, seal = await run_in_threadpool(partner.receive, bytes(raw), request.headers.get("x-link-time", ""),
                                                     request.headers.get("x-link-sign", ""))
        return Response(body, status_code=status, media_type="application/json", headers={"X-Link-Sign": seal, "Cache-Control": "no-store"})

    @app.post("/link/v1/events")
    async def link_events(request: Request):
        return await signed(request, link)

    @app.post("/link/v1/access")
    async def link_access(request: Request):
        return await signed(request, access)

    @app.post("/link/v1/report")
    async def link_report(request: Request):
        return await signed(request, report)

    @app.post("/link/v1/guard")
    async def link_guard(request: Request):
        return await signed(request, ai)

    # -- safe use of AI -------------------------------------------------------------
    @app.get("/open/ai/manual")
    def ai_manual():
        return ai.manual()

    @app.get("/open/ai/ask")
    def ai_ask(q: str = ""):
        return ai.ask(q)

    @app.post("/open/ai/report")
    async def ai_report(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > LINK_MAX:
                return JSONResponse({"error": "내용이 너무 깁니다."}, status_code=413)
        try:
            b = json.loads(bytes(raw))
        except (ValueError, RecursionError):
            b = None
        if not isinstance(b, dict):
            raise Invalid("내용을 읽을 수 없습니다.")
        return await run_in_threadpool(ai.report, b)

    @app.get("/pioc_guard.py")
    def ai_program():
        return FileResponse(GUARD, media_type="text/x-python", filename="pioc_guard.py", headers={"Cache-Control": "no-cache"})

    @app.get("/api/ai")
    def ai_page(request: Request):
        return ai.page(me(request))

    @app.get("/api/ai/log")
    def ai_log(request: Request, kind: str = "", q: str = "", limit: int = 50):
        return ai.log(me(request), kind, q, limit)

    # Reading this PC needs the entry token, not a chosen person. These wait for a program, so no async.
    @app.post("/api/ai/look")
    def ai_look():
        return ai.look()

    @app.post("/api/ai/look/{given}/send")
    def ai_send(given: str):
        return ai.send_look(given)

    @app.post("/api/ai/look/{given}/request")
    async def ai_request(request: Request, given: str):
        b = await request.json()
        return await run_in_threadpool(ai.request_seen, given, b.get("fingerprints"))

    @app.get("/api/ai/skills/{sid}/content")
    def ai_content(request: Request, sid: int):
        return ai.content(me(request), sid)

    @app.post("/api/ai/approve")
    async def ai_approve(request: Request):
        u, b = me(request), await request.json()
        return await run_in_threadpool(ai.approve_many, u, b.get("ids"), b.get("reason", ""))

    @app.post("/api/ai/skills/{sid}/room")
    def ai_room(request: Request, sid: int):
        return ai.room(me(request), sid)

    @app.post("/api/ai/daily")
    async def ai_daily(request: Request):
        u, b = me(request), await request.json()
        return await run_in_threadpool(ai.set_daily, u, b.get("on"), b.get("hour"))

    @app.post("/api/ai/try")
    def ai_try(request: Request):
        return ai.separation(me(request))

    @app.get("/api/ai/halt")
    def ai_halt(request: Request):
        return ai.halt_view(me(request))

    @app.post("/api/ai/halt")
    async def ai_halt_set(request: Request):
        u, b = me(request), await request.json()
        if type(b.get("on")) is not bool:
            raise Invalid("on 값이 올바르지 않습니다.")
        if b["on"]:
            return await run_in_threadpool(ai.halt, u, b.get("reason"), request.url.port or 80)
        return await run_in_threadpool(ai.resume, u, b.get("reason", ""))

    @app.get("/api/ai/gate")
    def ai_gate(request: Request):
        return ai.gate(me(request))

    @app.post("/api/ai/gate")
    async def ai_gate_set(request: Request):
        u, b = me(request), await request.json()
        if type(b.get("on")) is not bool:
            raise Invalid("on 값이 올바르지 않습니다.")
        return await run_in_threadpool(ai.gate, u, b["on"], request.url.port or 80)

    @app.post("/api/ai/skills/{sid}")
    async def ai_decide(request: Request, sid: int):
        u, b = me(request), await request.json()
        return await run_in_threadpool(ai.decide, u, sid, b.get("status"), b.get("reason", ""))

    @app.post("/api/ai/manual")
    async def ai_save(request: Request):
        return ai.save_manual(me(request), await request.json())

    @app.get("/api/guard")
    def guard_view(request: Request):
        return ai.view(me(request))

    @app.post("/api/guard/key")
    def guard_key(request: Request):
        return ai.new_key(me(request))

    @app.post("/api/guard/remove")
    def guard_remove(request: Request):
        return ai.remove(me(request))

    @app.post("/api/admin/simulate")
    async def simulate(request: Request):
        u, b = me(request), await request.json()
        n = max(1, min(int(b.get("count", 3)), 6))
        if b.get("outage"):
            return {"created": seeding.simulate_outage(desk, u)}
        return {"created": seeding.simulate(desk, u, n)}

    # -- web app ------------------------------------------------------------
    @app.get("/{path:path}")
    def web(path: str):
        if path.startswith("api/"):
            return JSONResponse({"error": "없는 주소입니다."}, status_code=404)
        f = (WEB / path).resolve()
        if path and WEB.resolve() in f.parents and f.is_file():
            res = FileResponse(f)
            if path == "sw.js":
                res.headers["Cache-Control"] = "no-cache"
                res.headers["Service-Worker-Allowed"] = "/"
            elif path.startswith("assets/"):   # the name changes with the content
                res.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return res
        if path.startswith("assets/"):   # from an older build: never answer a script with the page
            return JSONResponse({"error": "없는 파일입니다."}, status_code=404)
        index = WEB / "index.html"
        if not index.exists():
            return JSONResponse({"error": "화면 파일이 없습니다. ./run.sh 가 빌드합니다."}, status_code=503)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    if ticker:
        notifier.start()

        stop = app.state.stop = threading.Event()

        def loop():
            while not stop.wait(30):
                try:
                    desk.tick()
                except Exception:  # keep watching; the next tick retries
                    pass
        threading.Thread(target=loop, daemon=True).start()

        def daily():      # apart from the watch above: a look at the PC takes seconds
            while not app.state.stop.wait(30):
                try:
                    ai.daily()
                except Exception:
                    pass
        threading.Thread(target=daily, daemon=True).start()
    return app
