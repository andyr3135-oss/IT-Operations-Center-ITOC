"""ITOC web API and the installable web app (PWA) it serves.

Loopback only. A one-time launch token printed by run.sh opens a session;
the session cookie is HttpOnly and SameSite=Strict, and every request that
changes something must carry the X-ITOC header (a cross-site form cannot set
it). Roles are enforced in itoc.core.desk, not in the browser.
"""
from __future__ import annotations

import hmac
import os
import secrets
import threading
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from itoc.core import seed as seeding
from itoc.core.desk import POLICIES, STATUSES, Denied, Desk, Invalid
from itoc.core.assign import DEFAULT_WEIGHTS, FACTOR_LABELS
from itoc.core.game import BADGES, MIN_LEVEL, QUEST_XP
from itoc.core.store import Store
from itoc.core.triage import CATEGORIES, RANKS, SLA_HOURS

WEB = Path(__file__).resolve().parents[2] / "web" / "dist"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def data_dir() -> Path:
    return Path(os.environ.get("ITOC_DATA_DIR") or Path.home() / ".local/state/itoc")


def create_app(data: Path | None = None, token: str | None = None, demo: bool = True, ticker: bool = True,
               clock=None) -> FastAPI:
    data = Path(data or data_dir())
    store = Store(data / "itoc.sqlite3")
    desk = Desk(store, clock)
    seeding.seed(desk)
    token = token or secrets.token_urlsafe(24)
    sessions: dict[str, dict] = {}
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.desk, app.state.token, app.state.sessions = desk, token, sessions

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
        res = await call_next(request)
        res.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                            "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                            "Permissions-Policy": "camera=(), microphone=(), geolocation=()"})
        if path.startswith("/api/"):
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
        if not u:
            raise Invalid("사람을 찾을 수 없습니다.")
        request.state.session["user_id"] = u["id"]
        return {"me": desk.public(u, full=True)}

    @app.get("/api/meta")
    def meta():
        return {"categories": CATEGORIES, "ranks": RANKS, "sla_hours": SLA_HOURS, "statuses": STATUSES,
                "policies": POLICIES, "factors": FACTOR_LABELS, "default_weights": DEFAULT_WEIGHTS,
                "quest_xp": QUEST_XP, "min_level": MIN_LEVEL,
                "badges": {k: {"name": v[0], "text": v[1]} for k, v in BADGES.items()}}

    # -- quests -------------------------------------------------------------
    @app.post("/api/triage/preview")
    async def preview(request: Request):
        me(request)
        b = await request.json()
        title, body = desk.check_text(b.get("title") or "제목", b.get("body", ""))
        return desk.preview(title, body, int(b.get("urgency", 1)), int(b.get("affected", 1)))

    @app.get("/api/tickets")
    def tickets(request: Request, scope: str = "mine", status: str | None = None):
        return {"items": desk.list(me(request), scope, status)}

    @app.post("/api/tickets")
    async def new_ticket(request: Request):
        b = await request.json()
        tid = desk.create(me(request), b.get("title"), b.get("body"), b.get("urgency", 1), b.get("affected", 1))
        return desk.view(desk.ticket(tid), me(request), detail=True)

    @app.get("/api/tickets/{tid}")
    def ticket(request: Request, tid: int):
        u, t = me(request), desk.ticket(tid)
        if not t or not desk.can_see(u, t):
            raise Invalid("퀘스트를 찾을 수 없습니다.")
        return desk.view(t, u, detail=True)

    @app.post("/api/tickets/{tid}/action")
    async def action(request: Request, tid: int):
        b = await request.json()
        return desk.act(me(request), tid, b.get("action", ""), b)

    @app.post("/api/tickets/{tid}/approve")
    def approve(request: Request, tid: int):
        u = me(request)
        desk.approve(u, tid)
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
    @app.get("/api/me/progress")
    def progress(request: Request):
        return desk.progress(me(request))

    @app.get("/api/leaderboard")
    def leaderboard(request: Request, role: str = "tech"):
        me(request)
        if role not in ("tech", "employee"):
            raise Invalid("순위 종류가 올바르지 않습니다.")
        return {"items": desk.leaderboard(role)}

    @app.get("/api/guides")
    def guides(request: Request, category: str | None = None, q: str = ""):
        me(request)
        if category and category not in CATEGORIES:
            raise Invalid("분야가 올바르지 않습니다.")
        return {"items": desk.guides(category, q[:200], 40)}

    @app.post("/api/guides/{gid}/solved")
    def solved(request: Request, gid: int):
        return desk.self_fixed(me(request), gid)

    @app.patch("/api/techs/{uid}")
    async def tech(request: Request, uid: int):
        return desk.update_tech(me(request), uid, await request.json())

    # -- admin --------------------------------------------------------------
    @app.get("/api/admin/overview")
    def overview(request: Request):
        return desk.overview(me(request))

    @app.patch("/api/admin/settings")
    async def settings(request: Request):
        return desk.update_settings(me(request), await request.json())

    @app.post("/api/admin/simulate")
    async def simulate(request: Request):
        u, b = me(request), await request.json()
        n = max(1, min(int(b.get("count", 3)), 6))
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
            return res
        index = WEB / "index.html"
        if not index.exists():
            return JSONResponse({"error": "화면 파일이 없습니다. ./run.sh 가 빌드합니다."}, status_code=503)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    if ticker:
        def loop():
            stop = threading.Event()
            app.state.stop = stop
            while not stop.wait(30):
                try:
                    desk.tick()
                except Exception:  # keep watching; the next tick retries
                    pass
        threading.Thread(target=loop, daemon=True).start()
    return app
