"""Browser check for engineer growth: register, start level, work, notice, badges.

    .venv/bin/python -m tests.check_growth
Temporary data, its own server. Screenshots go to docs/screens.
"""
from __future__ import annotations

import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from itoc.api.app import create_app
from tests.check_browser import SIZES, THEMES

OUT = Path(__file__).resolve().parents[1] / "docs/screens"


def main():
    app = create_app(Path(tempfile.mkdtemp(prefix="itoc-growth-")), token="check", ticker=False)
    desk = app.state.desk
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    base, problems = f"http://127.0.0.1:{port}", []

    def finish(name, category, n=1):
        """The rest of the app's flow is checked elsewhere; here only its result matters."""
        tech = desk.store.one("select * from users where name=?", (name,))
        emp = desk.store.one("select * from users where login='minjun'")
        for _ in range(n):
            tid = desk.create(emp, "VPN 연결이 안 됩니다", "재택에서 접속이 실패합니다.", 2, 1)
            desk.store.update("tickets", tid, category=category, rank="B", assignee_id=tech["id"], status="in_progress")
            desk.act(tech, tid, "resolve", {"solution": "설정을 고쳤습니다."})
            desk.act(emp, tid, "confirm", {"rating": 5})

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(w, h, theme):
            pg = b.new_context(viewport={"width": w, "height": h}, color_scheme=theme, reduced_motion="reduce").new_page()
            pg.on("console", lambda m: m.type == "error" and problems.append(f"{w}{theme} console: {m.text}"))
            pg.on("pageerror", lambda e: problems.append(f"{w}{theme} page error: {e}"))
            pg.goto(base + "/enter/check")
            return pg

        def become(pg, name):
            pg.goto(base + "/#/select")
            pg.get_by_role("button", name=name).click()
            expect(pg.locator(".hud-me")).to_contain_text(name)

        pg = page(1280, 800, "light")
        become(pg, "서민호")
        for name, picks, level in (("김새내", {}, "1"), ("박경력", {"네트워크·VPN": "전문", "보안 의심": "숙련"}, "5")):
            pg.goto(base + "/#/team")
            pg.get_by_role("button", name="담당자 등록").click()
            expect(pg.get_by_label("네트워크·VPN")).to_have_value("1")
            pg.get_by_label("이름").fill(name)
            for label, step in picks.items():
                pg.get_by_label(label).select_option(label=step)
            expect(pg.get_by_test_id("start-level")).to_have_text(level)
            pg.screenshot(path=str(OUT / f"growth-register-{level}.png"), full_page=True)
            pg.get_by_role("button", name="등록", exact=True).click()
            expect(pg.locator("tr", has_text=name).locator(".lv")).to_have_text(f"Lv.{level}")

        become(pg, "김새내")
        expect(pg.locator(".hud-me .lv")).to_have_text("Lv.1")
        pg.goto(base + "/#/stats")
        expect(pg.locator(".badges .earned")).to_have_count(0)
        pg.screenshot(path=str(OUT / "growth-new.png"), full_page=True)
        finish("김새내", "network", 3)
        pg.goto(base + "/#/board")
        pg.reload()
        toast = pg.locator(".toast")
        expect(toast).to_contain_text("레벨 3이 되었습니다.")
        expect(toast).to_contain_text("네트워크·VPN 역량이 ‘보조’ 단계로 올랐습니다.")
        expect(toast).to_contain_text("‘해결’ 배지 브론즈를 받았습니다.")
        expect(pg.locator(".hud-me .lv")).to_have_text("Lv.3")
        pg.screenshot(path=str(OUT / "growth-notice.png"))
        pg.reload()
        expect(pg.locator(".hud-me .lv")).to_have_text("Lv.3")
        pg.wait_for_timeout(300)
        expect(toast).to_have_count(0)   # said once
        pg.goto(base + "/#/stats")
        expect(pg.locator(".badges li").first).to_contain_text("실버까지 7건")
        # An admin corrects what the engineer brought; the work done stays.
        become(pg, "서민호")
        pg.goto(base + "/#/team")
        pg.get_by_role("button", name="김새내 시작 역량 수정").click()
        pg.get_by_label("보안 의심").select_option(label="전문")
        expect(pg.get_by_test_id("start-level")).to_have_text("5")
        pg.get_by_role("button", name="저장", exact=True).click()
        expect(pg.locator("tr", has_text="김새내").locator(".lv")).to_have_text("Lv.5")
        # Requesters see none of it.
        become(pg, "박민준")
        expect(pg.locator("[data-growth]")).to_have_count(0)

        # A hand-made mix, so that every tier is on the screen at once.
        real = desk.badges
        desk.badges = lambda uid: [{**x, "tier": n, "have": x["goals"][n - 1] if n else 0, "next": x["goals"][n] if n < 6 else None,
                                    "earned": "2026-12-28T03:00:00+00:00" if n else None} for x, n in zip(real(uid), (6, 5, 4, 3, 2, 1, 0, 6))]
        finish("강태호", "network", 6)
        for w, h in SIZES:
            for theme in THEMES:
                q = page(w, h, theme)
                for who, path in (("강태호", "stats"), ("서민호", "team")):
                    become(q, who)
                    q.goto(f"{base}/#/{path}")
                    if path == "team":
                        q.get_by_role("button", name="담당자 등록").click()
                    else:
                        q.locator(".tiers summary").click()
                        expect(q.locator(".badges .tier")).to_have_count(7)
                    q.evaluate("scrollTo(0, 0)")
                    q.wait_for_timeout(250)
                    q.screenshot(path=str(OUT / f"growth-{w}-{theme}-{path}.png"), full_page=True)
                    wide = q.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                    if wide > 1:
                        problems.append(f"{w}-{theme} {path}: 가로 넘침 {wide}px")
                q.context.close()
        b.close()
    server.should_exit = True
    if problems:
        raise SystemExit("\n".join(problems))
    print("OK · 성장 흐름 + 4개 크기 × 2개 테마")


if __name__ == "__main__":
    main()
