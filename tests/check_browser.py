"""Browser check: three modes, user flows, 4 sizes x 2 themes.

Runs a throwaway server on loopback with a temporary data directory, drives
it with Playwright and fails on console errors, horizontal overflow or a
broken flow. Screenshots go to docs/screens (or --out).

    .venv/bin/python -m tests.check_browser
"""
from __future__ import annotations

import argparse
import socket
import struct
import zlib
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from tests import screens
from itoc.api.app import create_app

SIZES = [(390, 844), (768, 1024), (1280, 800), (1600, 1000)]
THEMES = ["dark", "light"]
PAGES = {
    "employee": ["home", "new", "guides"],
    "tech": ["board", "stats", "guides"],
    "admin": ["control", "all", "team", "guides", "settings/assign", "settings/auto", "settings/holidays", "settings/duty", "settings/alerts", "settings/link"],
}
PERSONA = {"employee": "박민준", "tech": "강태호", "admin": "서민호"}


GAME_WORDS = ["퀘스트", "XP", "Lv.", "길드", "토벌", "공략", "의뢰인", "기사", "출동", "업적", "미션", "레벨", "시즌", "명예의 전당", "브론즈", "챌린저"]


def png(path: Path, w=640, h=480):
    """A real photo-sized PNG (a colour gradient) to stand in for a camera shot."""
    rows = b"".join(b"\x00" + bytes(v for x in range(w) for v in (x * 255 // w, y * 255 // h, 140)) for y in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
    path.write_bytes(data)
    return path


def until(pg, js, timeout=8.0):
    """Poll with evaluate: the app's CSP forbids the string eval wait_for_function uses."""
    end = time.time() + timeout
    while time.time() < end:
        if pg.evaluate(js):
            return
        pg.wait_for_timeout(100)
    raise AssertionError(f"기다린 조건이 이뤄지지 않음: {js}")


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


def app_of(server):
    return server.config.app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=screens("browser"),
                    help="화면 저장 위치 (기본: 임시 디렉터리, docs/screens에는 고른 화면만 둔다)")
    ap.add_argument("--theme", choices=THEMES, help="한 테마만 검사 (두 테마를 따로 동시에 돌릴 때)")
    ap.add_argument("--width", type=int, action="append", choices=[w for w, _ in SIZES], help="이 너비만 검사 (여러 번 지정 가능)")
    a = ap.parse_args()
    sizes = [x for x in SIZES if not a.width or x[0] in a.width]
    themes = [a.theme] if a.theme else THEMES
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    data = Path(tempfile.mkdtemp(prefix="itoc-browser-"))
    base, server = serve(data / "db")
    shot, shot2 = png(data / "monitor.png"), png(data / "cable.png", 480, 640)

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(w, h, theme):
            ctx = b.new_context(viewport={"width": w, "height": h}, color_scheme=theme, reduced_motion="reduce")
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and problems.append(f"{w}{theme} console: {m.text}"))
            pg.on("pageerror", lambda e: problems.append(f"{w}{theme} page error: {e}"))
            pg.goto(base + "/enter/check")
            expect(pg.get_by_role("heading", name="사용자 선택")).to_be_visible()
            return ctx, pg

        def become(pg, role):
            pg.goto(base + "/#/select")
            pg.get_by_role("button", name=PERSONA[role]).click()
            # the switch is done once the HUD shows the new person on their home page
            expect(pg.locator(".hud-me")).to_contain_text(PERSONA[role])
            until(pg, "() => !location.hash.includes('select')")

        def words(pg, tag):
            # Level and badge words belong to the marked growth areas only.
            text = pg.inner_text("body")
            for part in pg.locator("[data-growth]").all_inner_texts():
                text = text.replace(part, "", 1) if part else text
            hit = [w for w in GAME_WORDS if w in text]
            if hit:
                problems.append(f"{tag}: 게임 용어 {hit}")

        def overflow(pg, tag):
            wide = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if wide > 1:
                problems.append(f"{tag}: 가로 넘침 {wide}px")
            # a field may not stick out of its card's padding
            out_by = pg.evaluate("""() => Math.max(0, ...[...document.querySelectorAll('.panel .field input, .panel .field select')].map((i) => {
                const b = i.closest('.body'); if (!b || !i.offsetWidth) return 0;
                return i.getBoundingClientRect().right - (b.getBoundingClientRect().right - parseFloat(getComputedStyle(b).paddingRight)); }))""")
            if out_by > 1:
                problems.append(f"{tag}: 입력칸이 카드를 {out_by:.0f}px 넘음")

        def toast_clear(pg, tag, w):
            """A notice must not cover the open chat (on phones: its header and composer)."""
            expect(pg.locator(".chat-pop .composer")).to_be_visible()
            expect(pg.locator(".toast").first).to_be_visible()
            hit = pg.evaluate("""(sels) => {
                const r = (e) => e.getBoundingClientRect();
                const over = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
                const ts = [...document.querySelectorAll('.toast')].map(r);
                const out = ts.some((t) => t.left < 0 || t.top < 0 || t.right > innerWidth || t.bottom > innerHeight) ? ['화면 밖'] : [];
                return out.concat(sels.filter((s) => ts.some((t) => over(t, r(document.querySelector(s))))));
            }""", [".chat-head", ".composer"] if w <= 900 else [".chat-pop"])
            if hit:
                problems.append(f"{tag}: 알림이 가림 {hit}")

        # -- 1. flow at desktop size -------------------------------------------
        ctx, pg = page(1280, 800, "dark")
        try:
            become(pg, "employee")
            pg.goto(base + "/#/new")
            pg.get_by_label("제목").fill("VPN 인증 단계에서 계속 실패해요")
            pg.get_by_label("자세한 내용").fill("재택 중인데 OTP 입력 후 VPN 접속이 실패합니다.")
            pg.get_by_text("업무 중단").click()
            expect(pg.locator(".panel", has_text="자동 분류 미리보기").get_by_text("네트워크·VPN")).to_be_visible()
            # the camera button is a file input with capture=environment
            cam = pg.locator("input[capture]")
            assert cam.get_attribute("capture") == "environment" and cam.get_attribute("accept") == "image/*"
            # a slow first photo must still come first
            pg.evaluate("""() => { const real = window.createImageBitmap; let n = 0;
                window.createImageBitmap = async (...a) => { if (n++ === 0) await new Promise((r) => setTimeout(r, 600)); return real(...a); }; }""")
            cam.set_input_files(str(shot))
            pg.locator("input[type=file][multiple]").set_input_files(str(shot2))
            expect(pg.locator(".thumb")).to_have_count(2)
            order = pg.locator(".thumb img").evaluate_all("(xs) => xs.map((x) => x.alt)")
            if order != ["monitor.jpg", "cable.jpg"]:
                problems.append(f"사진 순서 {order}")
            pg.locator(".thumb-x").last.click()
            expect(pg.locator(".thumb")).to_have_count(1)
            pg.screenshot(path=str(out / "flow-new-photo.png"), full_page=True)
            pg.get_by_role("button", name="접수하기").click()
            expect(pg.locator(".toast", has_text="담당자: 강태호")).to_be_visible()
            pg.wait_for_url("**/#/ticket/*")  # the toast shows before the page moves
            qid = pg.url.rsplit("/", 1)[-1]
            thumb = pg.locator("button.thumb img").first
            expect(thumb).to_be_visible()
            until(pg, "() => document.querySelector('button.thumb img').naturalWidth > 0")
            pg.locator("button.thumb").first.click()
            expect(pg.locator(".lightbox img")).to_be_visible()
            size = pg.evaluate("[document.querySelector('.lightbox img').naturalWidth, document.querySelector('.lightbox img').naturalHeight]")
            if size != [640, 480]:
                problems.append(f"사진 크기 {size}")
            pg.keyboard.press("Escape")
            expect(pg.locator(".lightbox")).to_have_count(0)
            pg.screenshot(path=str(out / "flow-employee-created.png"), full_page=True)

            become(pg, "tech")
            pg.goto(f"{base}/#/ticket/{qid}")
            pg.get_by_role("button", name="처리 시작").click()
            expect(pg.locator(".toast", has_text="처리를 시작했습니다.")).to_be_visible()
            pg.locator("input[type=file][multiple]").set_input_files(str(shot2))
            pg.get_by_role("button", name="사진 1장 올리기").click()
            expect(pg.locator(".toast", has_text="사진 1장을 붙였습니다.")).to_be_visible()
            expect(pg.locator("button.thumb")).to_have_count(2)
            pg.get_by_label("조치 내용").fill("원인: OTP 시간 어긋남\n조치: 시간 동기화 후 재접속")
            pg.get_by_role("button", name="해결 보고").click()
            expect(pg.locator(".toast", has_text="해결을 보고했습니다")).to_be_visible()

            become(pg, "employee")
            pg.goto(f"{base}/#/ticket/{qid}")
            pg.get_by_role("radio", name="5점").click()
            pg.get_by_role("button", name="해결 확인").click()
            expect(pg.locator(".toast", has_text="완료했습니다.")).to_be_visible()
            expect(pg.get_by_role("heading", name="완료")).to_be_visible()

            become(pg, "admin")
            sw = pg.get_by_label("자동 배정", exact=True)
            sw.click()
            expect(pg.get_by_text("자동 배정 중지")).to_be_visible()
            pg.screenshot(path=str(out / "flow-admin-paused.png"), full_page=True)
            sw.click()
            expect(pg.get_by_text("자동 배정 켜짐")).to_be_visible()
            expect(pg.get_by_text("자동 배정 중지")).to_have_count(0)
            # an unclear request waits for the admin; a P1 goes to a full technician at once
            desk = app_of(server).state.desk
            asker = desk.users("employee")[0]
            desk.create(asker, "뭔가 이상해요", "그냥 좀 이상합니다", 1, 1)
            expert = next(u for u in desk.users("tech") if u["skills"].get("security") == 5)
            desk.store.update("users", expert["id"], max_load=0)
            hot = desk.ticket(desk.create(asker, "서버가 완전히 다운되고 외부 공격", "해킹 의심", 3, 1))
            desk.store.update("users", expert["id"], max_load=expert["max_load"])
            if hot["assignee_id"] != expert["id"]:
                problems.append("가득 찬 담당자에게 P1이 배정되지 않음")
            pg.reload()
            review = pg.locator(".review", has_text="뭔가 이상해요").first
            expect(review).to_be_visible()
            expect(review.locator(".t")).to_be_visible()
            review.get_by_role("button", name="승인").click()
            expect(pg.locator(".toast", has_text="님에게 배정했습니다.")).to_be_visible()
            pg.get_by_role("navigation", name="주 메뉴").first.get_by_role("link", name="설정").click()
            pg.locator(".matrix-row", has_text="보안 의심").get_by_text("승인").click()
            pg.get_by_role("button", name="저장").click()
            expect(pg.locator(".toast", has_text="설정을 저장했습니다")).to_be_visible()
            # anywhere on a table row opens the request
            pg.goto(base + "/#/all")
            pg.locator("tr", has_text="뭔가 이상해요").locator("td").nth(2).click(force=True)  # lands on the link over the row
            expect(pg.get_by_role("heading", name="뭔가 이상해요")).to_be_visible()
            pg.goto(base + "/#/control")
            pg.get_by_role("button", name="시연 요청 3건").click()
            expect(pg.locator(".toast", has_text="시연용 요청 3건이 접수되었습니다.")).to_be_visible()
            # a quest page with the score sheet and the override controls
            pg.goto(base + "/#/settings/assign")
            first = pg.locator(".feeditem").first
            first.click()
            expect(pg.get_by_text("자동 분류·배정 근거")).to_be_visible()
            pg.screenshot(path=str(out / "flow-admin-quest.png"), full_page=True)

            # team chat: share a request, talk, unread badge, #number links
            pg.goto(f"{base}/#/ticket/{qid}")
            pg.get_by_role("button", name="팀 대화에 공유").click()
            expect(pg.locator(".toast", has_text="팀 대화에 공유했습니다.")).to_be_visible()
            expect(pg.locator(".chat-pop")).to_be_visible()
            expect(pg.locator(".msg.mine .chat-ticket").last).to_contain_text(f"#{int(qid):04d}")
            box = pg.locator(".composer textarea")
            box.fill(f"#{qid} 같은 증상 더 들어오면 저한테 알려 주세요")
            box.press("Enter")
            expect(pg.locator(".msg.mine .bubble").last).to_contain_text("같은 증상 더 들어오면")
            expect(box).to_have_value("")
            pg.keyboard.press("Escape")
            expect(pg.locator(".chat-pop")).to_have_count(0)
            become(pg, "tech")
            expect(pg.locator(".chat-fab .count")).to_be_visible()
            pg.locator(".chat-fab").click()
            expect(pg.locator(".chat-pop")).to_be_visible()
            expect(pg.locator(".msg:not(.mine) .bubble", has_text="같은 증상 더 들어오면")).to_be_visible()
            expect(pg.locator(f".bubble p a[href='#/ticket/{qid}']").last).to_be_visible()
            box = pg.locator(".composer textarea")
            box.fill("네, 제가 볼게요")
            pg.get_by_role("button", name="보내기").click()
            expect(pg.locator(".msg.mine .bubble").last).to_contain_text("네, 제가 볼게요")
            pg.screenshot(path=str(out / "flow-chat.png"))
            pg.get_by_role("button", name="대화창 닫기").click()
            expect(pg.locator(".chat-fab .count")).to_have_count(0)
            expect(pg.locator(".chat-fab")).to_be_visible()

            # guides: propose -> reject with a reason -> fix -> edit and approve -> public
            name = "VPN 인증이 반복해서 실패할 때"
            mine = pg.locator(".proposal", has_text=name)
            pg.goto(base + "/#/guides")
            pg.get_by_role("button", name="가이드 제안").click()
            form = pg.locator("form")
            form.get_by_label("분야").select_option("network")
            form.get_by_label("가이드 제목").fill(name)
            form.get_by_label("해결 순서").fill("VPN 앱을 종료합니다\n\n다시 접속합니다")
            form.get_by_role("button", name="승인 요청").click()
            expect(mine.get_by_text("승인 대기")).to_be_visible()
            become(pg, "employee")
            pg.goto(base + "/#/guides")
            expect(pg.locator(".guide").first).to_be_visible()
            expect(pg.get_by_text(name)).to_have_count(0)
            expect(pg.get_by_role("button", name="가이드 제안")).to_have_count(0)
            become(pg, "admin")
            expect(pg.locator(".tabs .count")).to_have_text("1")
            pg.goto(base + "/#/guides")
            mine.get_by_role("button", name="반려").click()
            mine.get_by_label("반려 이유").fill("OTP 시간 확인을 넣어 주세요")
            pg.screenshot(path=str(out / "flow-guide-reject.png"), full_page=True)
            mine.get_by_role("button", name="반려").click()
            expect(mine).to_have_count(0)
            expect(pg.locator(".tabs .count")).to_have_count(0)
            become(pg, "tech")
            expect(pg.locator(".tabs .count")).to_have_text("1")
            pg.goto(base + "/#/guides")
            expect(mine.get_by_text("OTP 시간 확인을 넣어 주세요")).to_be_visible()
            pg.screenshot(path=str(out / "flow-guide-rejected.png"), full_page=True)
            mine.get_by_role("button", name="수정").click()
            pg.locator("form").get_by_label("해결 순서").fill("VPN 앱을 종료합니다\n휴대폰 시간을 자동으로 맞춥니다\n다시 접속합니다")
            pg.get_by_role("button", name="다시 요청").click()
            expect(mine.get_by_text("승인 대기")).to_be_visible()
            become(pg, "admin")
            pg.goto(base + "/#/guides")
            mine.get_by_role("button", name="수정").click()
            pg.locator("form").get_by_label("가이드 제목").fill(name + " (OTP)")
            pg.screenshot(path=str(out / "flow-guide-edit.png"), full_page=True)
            pg.get_by_role("button", name="수정 후 승인").click()
            expect(pg.locator(".proposal")).to_have_count(0)
            become(pg, "employee")
            pg.goto(base + "/#/guides")
            expect(pg.get_by_text(name + " (OTP)")).to_be_visible()
            expect(pg.get_by_role("button", name="내리기")).to_have_count(0)
            # a public guide: edit, take down, put back; one stays down for the size checks
            become(pg, "admin")
            pg.goto(base + "/#/guides")
            card = pg.get_by_role("article", name=name + " (OTP)")
            card.get_by_role("button", name="수정").click()
            pg.locator("form").get_by_label("가이드 제목").fill(name + " 확인")
            # an open form must not stretch the steps of its neighbours
            gap = pg.evaluate("Math.max(...[...document.querySelectorAll('.guide ol')].flatMap((o) => [...o.children].slice(1).map((li) => li.getBoundingClientRect().top - li.previousElementSibling.getBoundingClientRect().bottom)))")
            if gap > 6:
                problems.append(f"가이드 단계 간격 {gap}px")
            pg.screenshot(path=str(out / "flow-guide-public-edit.png"), full_page=True)
            pg.get_by_role("button", name="저장").click()
            card = pg.get_by_role("article", name=name + " 확인")
            card.get_by_role("button", name="내리기").click()
            down = pg.locator(".archived")
            expect(down.locator(".count")).to_have_text("1")
            expect(pg.locator(".page > .grid3")).not_to_contain_text(name)
            down.locator("summary").click()
            down.get_by_role("button", name="다시 공개").click()
            expect(down).to_have_count(0)
            expect(pg.locator(".page > .grid3")).to_contain_text(name)
            card.get_by_role("button", name="내리기").click()
            expect(down.locator(".count")).to_have_text("1")
            # outage: suggested, grouped, joined by a fourth person, handled once
            pg.goto(base + "/#/control")
            pg.get_by_role("button", name="시연 장애").click()
            box = pg.get_by_role("group", name="같은 장애로 보임")
            expect(box.locator(".member")).to_have_count(3)
            box.get_by_label("장애 이름").fill("메일 전송 장애")
            box.get_by_label("맡을 담당자").select_option(label=[o for o in box.locator("select option").all_inner_texts() if o.startswith("강태호")][0])
            pg.screenshot(path=str(out / "flow-incident-suggest.png"), full_page=True)
            box.get_by_role("button", name="3건 묶기").click()
            expect(box).to_have_count(0)
            pg.locator("a.quest", has_text="메일 전송 장애").click()
            expect(pg.locator(".member")).to_have_count(3)
            iid = pg.url.rsplit("/", 1)[-1]
            become(pg, "employee")
            pg.goto(base + "/#/new")
            pg.get_by_label("제목").fill("메일 전송이 안 돼요")
            pg.get_by_label("자세한 내용").fill("아웃룩에서 메일을 보내면 실패합니다")
            expect(pg.locator(".panel", has_text="이미 처리 중인 장애")).to_contain_text("메일 전송 장애")
            pg.screenshot(path=str(out / "flow-incident-join.png"), full_page=True)
            pg.get_by_role("button", name="나도 같은 문제예요").click()
            pg.wait_for_url("**/#/ticket/*")
            joined = pg.url.rsplit("/", 1)[-1]
            expect(pg.locator(".callout.warn", has_text="메일 전송 장애")).to_be_visible()
            become(pg, "tech")
            pg.locator("a.quest", has_text="메일 전송 장애").click()
            pg.get_by_role("button", name="처리 시작").click()
            pg.get_by_label("안내 내용").fill("20분 안에 복구 예정입니다")
            pg.get_by_role("button", name="안내 보내기").click()
            expect(pg.get_by_label("안내 내용")).to_have_value("")
            pg.get_by_label("조치 내용").fill("조치: 메일 서버를 재시작했습니다")
            pg.screenshot(path=str(out / "flow-incident-handle.png"), full_page=True)
            pg.get_by_role("button", name="4건 해결 보고").click()
            expect(pg.locator(".member", has_text="확인 대기")).to_have_count(4)
            become(pg, "employee")
            expect(pg.locator(".quest .due").first).to_contain_text("뒤 자동 완료")
            pg.goto(f"{base}/#/ticket/{joined}")
            expect(pg.get_by_text("20분 안에 복구 예정입니다")).to_be_visible()
            expect(pg.locator(".panel", has_text="해결되었나요?")).to_contain_text("뒤 자동 완료")
            pg.screenshot(path=str(out / "flow-confirm-due.png"), full_page=True)
            # the deadline passes: completed by itself, and it can be opened again
            desk = app_of(server).state.desk
            desk.store.update("tickets", int(joined), confirm_due="2026-01-01T00:00:00+00:00")
            desk.tick()
            pg.reload()
            expect(pg.get_by_text("자동 완료", exact=True)).to_be_visible()
            pg.get_by_label("다시 여는 이유").fill("오후에 또 안 됩니다")
            pg.get_by_role("button", name="다시 열기").click()
            expect(pg.locator(".hero")).to_contain_text("진행 중")
            # a guide draft from three solved, similar tickets
            who = {u["login"]: u for u in desk.users()}
            for login, title in (("minjun", "프린터 용지가 걸렸어요"), ("jiwoo", "프린터 용지 걸림"), ("haeun", "프린터에 용지가 걸려요")):
                t = desk.create(who[login], title, "3층 프린터 용지가 걸려 출력이 안 됩니다", 1, 1)
                desk.assign(t, who["junseo"]["id"], "admin", "시험")
                desk.act(who["junseo"], t, "start")
                desk.act(who["junseo"], t, "resolve", {"solution": "뒷면 덮개를 열어 용지를 뺍니다\n용지함을 다시 끼웁니다"})
            become(pg, "admin")
            pg.goto(base + "/#/guides")
            pg.get_by_role("button", name="반복 문제 찾기").click()
            expect(pg.locator(".proposal", has_text="자동 초안")).to_contain_text("비슷한 요청 3건")
            pg.screenshot(path=str(out / "flow-guide-draft.png"), full_page=True)
            # one tab saves only its own settings, and data that arrives late keeps the edit
            pg.route("**/api/admin/overview", lambda r: (time.sleep(0.6), r.continue_()))
            pg.goto(base + "/#/settings/auto")
            pg.get_by_label("완료 후 다시 열 수 있는 기간").fill("5")
            pg.wait_for_timeout(1200)
            expect(pg.get_by_label("완료 후 다시 열 수 있는 기간")).to_have_value("5")
            pg.unroute("**/api/admin/overview")
            desk.update_settings(desk.users("admin")[0], {"threshold": 0.5})
            pg.get_by_role("button", name="저장").click()
            expect(pg.locator(".toast", has_text="설정을 저장했습니다").last).to_be_visible()
            if (desk.settings()["reopen_days"], desk.settings()["threshold"]) != (5, 0.5):
                problems.append("자동 처리 탭 저장이 다른 탭 설정을 덮어씀")
            desk.update_settings(desk.users("admin")[0], {"threshold": 0.45, "reopen_days": 7})
            # days off: a run of days is listed, one is removed
            pg.get_by_role("navigation", name="설정 메뉴").get_by_role("link", name="휴무일").click()
            box2 = pg.locator(".panel", has=pg.get_by_role("heading", name="휴무일"))
            day = [(datetime.now() + timedelta(days=n)).date().isoformat() for n in (30, 31)]
            box2.get_by_label("시작일").fill(day[0])
            box2.get_by_label("종료일").fill(day[1])
            box2.get_by_label("이름").fill("가" * 40)  # longest name must fit at every width
            box2.get_by_role("button", name="등록").click()
            expect(box2.locator(".member")).to_have_count(2)
            box2.locator(".member button").first.click()
            expect(box2.locator(".member")).to_have_count(1)
            # duty plan: pick one day, fill the rest; it shows on the start page and on the technician's board
            pg.get_by_role("navigation", name="설정 메뉴").get_by_role("link", name="당직").click()
            first = pg.locator(".duty li").first
            first.locator("select").select_option(label="강태호")
            expect(pg.locator(".toast", has_text="당직을 강태호님으로")).to_be_visible()
            pg.get_by_role("button", name="빈 날 채우기").click()
            expect(pg.locator(".toast", has_text="빈 날 27일을 채웠습니다")).to_be_visible()
            expect(pg.get_by_text("모두 정함")).to_be_visible()
            expect(first.locator("select option:checked")).to_have_text("강태호")
            pg.screenshot(path=str(out / "flow-duty.png"), full_page=True)
            pg.goto(base + "/#/control")
            expect(pg.get_by_role("link", name="오늘 당직 강태호")).to_be_visible()
            become(pg, "tech")
            expect(pg.get_by_text("오늘 당직")).to_be_visible()
            become(pg, "admin")
            # Friday 22:00: only P1 keeps running (a past date, so the watcher closes nothing)
            real = desk.clock
            desk.clock = lambda: datetime.fromisoformat("2026-12-04T22:00:00+09:00")
            try:
                become(pg, "employee")
                pg.goto(base + "/#/new")
                pg.get_by_label("제목").fill("VPN 접속이 안 됩니다")
                expect(pg.get_by_text("부터 처리")).to_contain_text("12. 7.")
                expect(pg.get_by_text("업무 시간 8시간 안에 처리")).to_be_visible()
                pg.screenshot(path=str(out / "flow-night-report.png"), full_page=True)
                pg.get_by_label("제목").fill("전사 서버 장애로 전원 접속 불가")
                expect(pg.get_by_text("밤·휴일에도 1시간 안에 처리")).to_be_visible()
                expect(pg.get_by_text("부터 처리")).to_have_count(0)
                become(pg, "admin")
                pg.goto(base + "/#/all")
                expect(pg.get_by_role("img", name="업무 시간 외 멈춤").first).to_be_visible()
                pg.screenshot(path=str(out / "flow-night-tickets.png"), full_page=True)
            finally:
                desk.clock = real
            become(pg, "admin")
            # alerts outside the app: nothing really leaves, the wire is replaced first
            wire, notifier = [], app_of(server).state.notifier
            notifier.http = lambda url, body, headers=None: (wire.append((url, body)), (200, "{}", 0))[1]
            notifier.start()
            pg.goto(base + "/#/control")
            pg.get_by_role("link", name="긴급 알림을 받을 메신저나 문자가 연결되지 않았습니다").click()
            expect(pg.get_by_role("button", name="시험 보내기")).to_be_disabled()   # visible before anything is connected
            pg.get_by_label("웹훅 주소").fill("https://example.com/hook")
            pg.get_by_role("button", name="연결").first.click()
            expect(pg.locator(".toast", has_text="웹훅 주소만 쓸 수 있습니다")).to_be_visible()
            problems[:] = [x for x in problems if "status of 400" not in x]   # the refusal above, on purpose
            pg.get_by_label("웹훅 주소").fill("https://hooks.slack.com/services/T0/B0/hidden-part")
            pg.get_by_role("button", name="연결").first.click()
            expect(pg.get_by_text("Slack 연결됨")).to_be_visible()
            expect(pg.get_by_label("웹훅 주소")).to_have_value("")
            pg.get_by_label("API Key").fill("TESTKEY123456789")
            pg.get_by_label("API Secret").fill("testsecret0123456789")
            pg.get_by_label("발신번호").fill("02-123-4567")
            pg.get_by_role("button", name="연결", exact=True).click()
            expect(pg.get_by_text("발신 *****4567")).to_be_visible()
            for name, number in (("서민호", "010-0000-0001"), ("강태호", "010-0000-0002"), ("박민준", "010-0000-0003")):
                pg.get_by_label("사람").select_option(label=next(x for x in pg.get_by_label("사람").locator("option").all_inner_texts() if x.startswith(name)))
                pg.get_by_label("휴대폰").fill(number)
                pg.get_by_role("button", name="등록").click()
                expect(pg.get_by_role("list", name="등록된 번호")).to_contain_text(name)
            pg.get_by_role("button", name="서민호에게 시험 문자").click()
            pg.get_by_role("button", name="시험 보내기").click()
            recent = pg.get_by_role("list", name="최근 알림")
            expect(recent.get_by_text("보냄")).to_have_count(2)
            t = desk.create(who["minjun"], "전사 VPN 장애로 전원 접속 불가", "모든 사람이 업무를 못 합니다", 3, 200)
            deadline = time.time() + 10
            while time.time() < deadline and not any("긴급 접수" in b.get("text", "") for _, b in wire):
                time.sleep(0.1)
            if not any("긴급 접수" in b.get("text", "") for _, b in wire):
                problems.append("긴급 알림이 메신저로 나가지 않음")
            pg.reload()
            expect(recent).to_contain_text("긴급 접수")
            if any(x in pg.content() for x in ("hidden-part", "TESTKEY", "010-0000-0002", "01000000002")):
                problems.append("알림 설정 화면에 비밀 값이 보임")
            pg.screenshot(path=str(out / "flow-notify.png"), full_page=True)
            # a second outage stays open for the size checks
            pg.goto(base + "/#/control")
            for n in range(2):
                pg.get_by_role("button", name="시연 장애").click()
                expect(box).to_have_count(1)
                if n == 0:
                    box.get_by_label("맡을 담당자").select_option(index=1)
                    box.get_by_role("button", name="3건 묶기").click()
                    expect(box).to_have_count(0)
            open_iid = desk.store.one("select max(id) n from incidents")["n"]
            # leave one waiting proposal so every size below shows the queue
            become(pg, "tech")
            pg.goto(base + "/#/guides")
            pg.get_by_role("button", name="가이드 제안").click()
            pg.locator("form").get_by_label("분야").select_option("hardware")
            pg.locator("form").get_by_label("가이드 제목").fill("모니터가 켜지지 않을 때")
            pg.locator("form").get_by_label("해결 순서").fill("전원 케이블을 다시 꽂습니다\n입력 신호를 바꿔 봅니다")
            pg.get_by_role("button", name="승인 요청").click()
            expect(pg.locator(".proposal")).to_have_count(1)
            become(pg, "admin")
        except Exception:
            pg.screenshot(path=str(out / "fail.png"), full_page=True)
            print("흐름 실패 화면:", out / "fail.png")
            raise
        ctx.close()

        # -- 2. every page, size and theme ------------------------------------
        for w, h in sizes:
            for theme in themes:
                ctx, pg = page(w, h, theme)
                tag = f"{w}-{theme}"
                pg.screenshot(path=str(out / f"{tag}-select.png"), full_page=True)
                overflow(pg, f"{tag} select")
                words(pg, f"{tag} select")
                for role, names in PAGES.items():
                    become(pg, role)
                    for name in names:
                        pg.goto(f"{base}/#/{name}")
                        pg.wait_for_timeout(350)
                        if (role, name) == ("admin", "guides"):
                            pg.locator(".archived summary").click()
                        overflow(pg, f"{tag} {role}/{name}")
                        words(pg, f"{tag} {role}/{name}")
                        if w in (390, 1600) or name in ("control", "board", "home"):
                            pg.screenshot(path=str(out / f"{tag}-{role}-{name.replace('/', '-')}.png"), full_page=True)
                    if w < 900:
                        expect(pg.locator(".tabbar")).to_be_visible()
                    else:
                        expect(pg.locator(".tabs")).to_be_visible()
                pg.goto(f"{base}/#/incident/{open_iid}")
                pg.wait_for_timeout(300)
                overflow(pg, f"{tag} incident")
                words(pg, f"{tag} incident")
                pg.screenshot(path=str(out / f"{tag}-incident.png"), full_page=True)
                pg.goto(f"{base}/#/ticket/{qid}")
                pg.wait_for_timeout(300)
                overflow(pg, f"{tag} ticket")
                words(pg, f"{tag} ticket")
                pg.screenshot(path=str(out / f"{tag}-ticket.png"), full_page=True)
                pg.get_by_role("button", name="팀 대화에 공유").click()
                toast_clear(pg, f"{tag} chat", w)
                overflow(pg, f"{tag} chat")
                pg.screenshot(path=str(out / f"{tag}-chat-toast.png"))
                ctx.close()
        b.close()
    server.should_exit = True
    if problems:
        print("\n".join(problems))
        sys.exit(1)
    print(f"OK · 흐름 1회 + {len(sizes)}개 크기 × {len(themes)}개 테마 · 화면 {out}")


if __name__ == "__main__":
    main()
