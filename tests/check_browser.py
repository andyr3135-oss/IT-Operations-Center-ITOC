"""Browser check: three modes, user flows, 4 sizes x 2 themes.

Runs a throwaway server on loopback with a temporary data directory, drives
it with Playwright and fails on console errors, horizontal overflow or a
broken flow. Screenshots go to docs/screens (or --out).

    .venv/bin/python -m tests.check_browser
"""
from __future__ import annotations

import argparse
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from itoc.api.app import create_app

SIZES = [(390, 844), (768, 1024), (1280, 800), (1600, 1000)]
THEMES = ["dark", "light"]
PAGES = {
    "employee": ["home", "new", "guides", "ranking"],
    "tech": ["board", "progress"],
    "admin": ["control", "policy", "all"],
}
PERSONA = {"employee": "박민준", "tech": "강태호", "admin": "서민호"}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def serve(data):
    port = free_port()
    app = create_app(data, token="check", ticker=False)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    return f"http://127.0.0.1:{port}", server


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=tempfile.mkdtemp(prefix="itoc-screens-"),
                    help="화면 저장 위치 (기본: 임시 디렉터리, docs/screens에는 고른 화면만 둔다)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    base, server = serve(tempfile.mkdtemp(prefix="itoc-browser-"))

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(w, h, theme):
            ctx = b.new_context(viewport={"width": w, "height": h}, color_scheme=theme, reduced_motion="reduce")
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and problems.append(f"{w}{theme} console: {m.text}"))
            pg.on("pageerror", lambda e: problems.append(f"{w}{theme} page error: {e}"))
            pg.goto(base + "/enter/check")
            expect(pg.get_by_text("어떤 역할로 들어갈까요?")).to_be_visible()
            return ctx, pg

        def become(pg, role):
            pg.goto(base + "/#/select")
            pg.get_by_role("button", name=PERSONA[role]).click()
            # the switch is done once the HUD shows the new person on their home page
            expect(pg.locator(".hud-me")).to_contain_text(PERSONA[role])
            pg.wait_for_function("!location.hash.includes('select')")

        def overflow(pg, tag):
            wide = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if wide > 1:
                problems.append(f"{tag}: 가로 넘침 {wide}px")

        # -- 1. flow at desktop size -------------------------------------------
        ctx, pg = page(1280, 800, "dark")
        try:
            become(pg, "employee")
            pg.goto(base + "/#/new")
            pg.get_by_label("한 줄 요약").fill("VPN 인증 단계에서 계속 실패해요")
            pg.get_by_label("자세히").fill("재택 중인데 OTP 입력 후 VPN 접속이 실패합니다.")
            pg.get_by_text("업무 중단").click()
            expect(pg.locator(".panel", has_text="AI 실시간 판정").get_by_text("네트워크·VPN")).to_be_visible()
            pg.get_by_role("button", name="퀘스트 올리기").click()
            expect(pg.locator(".toast", has_text="강태호 기사가 출동합니다")).to_be_visible()
            pg.wait_for_url("**/#/quest/*")  # the toast shows before the page moves
            qid = pg.url.rsplit("/", 1)[-1]
            pg.screenshot(path=str(out / "flow-employee-created.png"), full_page=True)

            become(pg, "tech")
            pg.goto(f"{base}/#/quest/{qid}")
            pg.get_by_role("button", name="작업 시작").click()
            expect(pg.locator(".toast", has_text="작업을 시작했습니다.")).to_be_visible()
            pg.get_by_label("무엇을 했나요").fill("원인: OTP 시간 어긋남\n조치: 시간 동기화 후 재접속")
            pg.get_by_role("button", name="해결 보고").click()
            expect(pg.locator(".toast", has_text="해결을 보고했습니다")).to_be_visible()

            become(pg, "employee")
            pg.goto(f"{base}/#/quest/{qid}")
            pg.get_by_role("radio", name="5점").click()
            pg.get_by_role("button", name="해결 확인").click()
            expect(pg.locator(".toast", has_text="퀘스트 완료! +10 XP")).to_be_visible()
            expect(pg.get_by_text("기사 보상 +")).to_be_visible()

            become(pg, "admin")
            sw = pg.get_by_label("AI 자동 배정")
            sw.click()
            expect(pg.get_by_text("AI 자동 배정 정지")).to_be_visible()
            pg.screenshot(path=str(out / "flow-admin-paused.png"), full_page=True)
            sw.click()
            expect(pg.get_by_text("AI가 퀘스트를 판정하고 기사를 배정하는 중")).to_be_visible()
            review = pg.locator(".review").first
            expect(review).to_be_visible()
            review.get_by_role("button", name="승인").click()
            expect(pg.locator(".toast", has_text="기사에게 배정했습니다.")).to_be_visible()
            pg.goto(base + "/#/policy")
            pg.locator(".matrix-row", has_text="보안 의심").get_by_text("승인").click()
            pg.get_by_role("button", name="저장").click()
            expect(pg.locator(".toast", has_text="배정 정책을 저장했습니다")).to_be_visible()
            pg.goto(base + "/#/control")
            pg.get_by_role("button", name="퀘스트 3건 시연").click()
            expect(pg.locator(".toast", has_text="시연용 퀘스트 3건이 들어왔습니다.")).to_be_visible()
            # a quest page with the score sheet and the override controls
            first = pg.locator(".feeditem").first
            first.click()
            expect(pg.get_by_text("AI 판단 근거")).to_be_visible()
            pg.screenshot(path=str(out / "flow-admin-quest.png"), full_page=True)
        except Exception:
            pg.screenshot(path=str(out / "fail.png"), full_page=True)
            print("흐름 실패 화면:", out / "fail.png")
            raise
        ctx.close()

        # -- 2. every page, size and theme ------------------------------------
        for w, h in SIZES:
            for theme in THEMES:
                ctx, pg = page(w, h, theme)
                tag = f"{w}-{theme}"
                pg.screenshot(path=str(out / f"{tag}-select.png"), full_page=True)
                overflow(pg, f"{tag} select")
                for role, names in PAGES.items():
                    become(pg, role)
                    for name in names:
                        pg.goto(f"{base}/#/{name}")
                        pg.wait_for_timeout(350)
                        overflow(pg, f"{tag} {role}/{name}")
                        if w in (390, 1600) or name in ("control", "board", "home"):
                            pg.screenshot(path=str(out / f"{tag}-{role}-{name}.png"), full_page=True)
                    if w < 900:
                        expect(pg.locator(".tabbar")).to_be_visible()
                    else:
                        expect(pg.locator(".rail")).to_be_visible()
                pg.goto(f"{base}/#/quest/{qid}")
                pg.wait_for_timeout(300)
                overflow(pg, f"{tag} quest")
                pg.screenshot(path=str(out / f"{tag}-quest.png"), full_page=True)
                ctx.close()
        b.close()
    server.should_exit = True
    if problems:
        print("\n".join(problems))
        sys.exit(1)
    print(f"OK · 흐름 1회 + {len(SIZES)}개 크기 × {len(THEMES)}개 테마 · 화면 {out}")


if __name__ == "__main__":
    main()
