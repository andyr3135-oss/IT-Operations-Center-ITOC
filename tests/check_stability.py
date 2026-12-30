"""What the screen does when the server fails: gone, back again, restarted, a broken answer, a changed suggestion.

Run: python -m tests.check_stability
"""
import json
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests import screens
from tests.check_browser import PERSONA, serve


def main():
    data = Path(tempfile.mkdtemp(prefix="itoc-stability-"))
    out = screens("stability")
    base, server = serve(data / "db")
    sessions = server.config.app.state.sessions
    gone = "서버에 연결할 수 없습니다. 다시 연결하고 있습니다."
    with sync_playwright() as p:
        b = p.chromium.launch()

        def person(role, w=1280, h=800, clock=False):
            pg = b.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce", service_workers="block").new_page()
            if clock:
                pg.clock.install()
            pg.goto(base + "/enter/check")
            pg.get_by_role("button", name=PERSONA[role]).click()
            expect(pg.locator(".hud-me")).to_contain_text(PERSONA[role])
            return pg

        # 1) the server goes away: the old content stays, marked as old; it recovers by itself
        pg = person("employee", 390, 844)
        expect(pg.locator(".quest").first).to_be_visible()
        pg.route("**/api/**", lambda r: r.abort())
        pg.goto(base + "/#/guides")
        expect(pg.get_by_text(gone)).to_be_visible()
        expect(pg.locator(".page .callout.bad")).to_have_count(1)   # said once
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "가로 넘침"
        pg.screenshot(path=str(out / "down.png"))
        pg.unroute("**/api/**")
        expect(pg.get_by_text(gone)).to_be_hidden(timeout=9000)
        expect(pg.locator(".pulse")).to_have_count(0)
        expect(pg.locator(".page .callout.bad")).to_have_count(0)

        # 2) a slow server is asked once at a time
        pg = person("admin", clock=True)
        expect(pg.locator(".stats")).to_be_visible()
        held = []
        pg.route("**/api/admin/overview", lambda r: held.append(r))
        for _ in range(3):
            pg.clock.run_for(5000)
        pg.clock.run_for(6000)
        pg.wait_for_timeout(200)
        first = len(held)
        pg.clock.run_for(15000)
        pg.wait_for_timeout(200)
        assert first == 1 and len(held) == 1, f"겹친 조회 {first}, {len(held)}"

        # 3) an answer the page cannot show: the menu stays and the page can be tried again
        pg = person("admin")
        pg.route("**/api/admin/team", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"items": [None]})))
        pg.goto(base + "/#/team")
        fault = pg.get_by_role("alert").filter(has_text="화면을 표시하지 못했습니다.")
        expect(fault).to_be_visible()
        expect(pg.locator(".tabs")).to_be_visible()
        pg.screenshot(path=str(out / "fault.png"))
        pg.goto(base + "/#/control")
        expect(pg.locator(".stats")).to_be_visible()

        # 4) the suggestion changes while an admin looks at it: the old button assigns nobody
        desk = server.config.app.state.desk
        emp, gm = desk.users("employee")[0], desk.users("admin")[0]
        tid = desk.create(emp, "뭔가 이상해요 승인 확인", "그냥 좀 이상합니다", 1, 1)
        old = desk.ticket(tid)["ai"]["suggested"]
        pg = person("admin")
        item = pg.locator(".review", has_text="승인 확인")
        expect(item.get_by_role("button", name=desk.user(old)["name"])).to_be_visible()
        desk.store.update("users", old, on_shift=0)
        desk.dispatch(tid, "admin")
        new = desk.ticket(tid)["ai"]["suggested"]
        item.get_by_role("button", name=desk.user(old)["name"]).click()
        expect(pg.locator(".toast.bad")).to_contain_text("추천이 바뀌었습니다")
        assert desk.ticket(tid)["assignee_id"] is None, "본 적 없는 담당자에게 배정됨"
        pg.screenshot(path=str(out / "approve.png"))
        item.get_by_role("button", name=desk.user(new)["name"]).click()
        expect(pg.locator(".toast", has_text=desk.user(new)["name"])).to_be_visible()
        assert desk.ticket(tid)["assignee_id"] == new

        # 5) the server was started again: the page says so instead of standing still
        pg = person("tech")
        sessions.clear()
        pg.goto(base + "/#/stats")
        expect(pg.get_by_role("heading", name="입장 토큰이 필요합니다")).to_be_visible()
        b.close()
    server.should_exit = True
    print(f"OK · 끊김, 복구, 느린 응답, 화면 오류, 바뀐 추천, 재시작 · 화면 {out}")


if __name__ == "__main__":
    main()
