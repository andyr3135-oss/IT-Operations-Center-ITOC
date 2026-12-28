"""PIOC and PDAS together: link them, send a month, read and print the report.

    .venv/bin/python -m tests.check_report [--pdas ~/data-studio] [--out folder]
Both run on temporary data and free ports. The tickets are the made-up example ones.
"""
from __future__ import annotations

import argparse
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from itoc.api.app import create_app
from itoc.core.seed import showcase
from tests.check_browser import SIZES, THEMES

PDAS = """
import sys, uvicorn
from apps.backend.main import create
folder, port = sys.argv[1], int(sys.argv[2])
app = create(folder, port, "check")
app.state.pioc.start()
uvicorn.run(app, host="127.0.0.1", port=port, log_level="error", access_log=False)
"""


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdas", type=Path, default=Path.home() / "data-studio")
    ap.add_argument("--out", type=Path, default=Path(tempfile.mkdtemp(prefix="itoc-report-")))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    app = create_app(Path(tempfile.mkdtemp(prefix="itoc-report-")), token="check", ticker=False)
    showcase(app.state.desk)
    p1, p2, problems = port(), port(), []
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=p1, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    pdas = subprocess.Popen([a.pdas / ".venv/bin/python", "-c", PDAS, tempfile.mkdtemp(prefix="pdas-report-"), str(p2)], cwd=a.pdas)
    try:
        for _ in range(200):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{p2}/", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 1280, "height": 800}, color_scheme="light", reduced_motion="reduce")
            ctx.set_default_timeout(15000)

            def watch(pg):
                pg.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
                pg.on("pageerror", lambda e: problems.append(f"page error: {e}"))
                return pg
            pioc = watch(ctx.new_page())
            pioc.goto(f"http://127.0.0.1:{p1}/enter/check")
            pioc.get_by_role("button", name="서민호").click()

            # Not linked yet: the button leads to the settings.
            pioc.get_by_role("button", name="월간 보고서").click()
            pioc.get_by_role("link", name="PDAS 연결하기").click()
            panel = pioc.locator(".panel", has=pioc.get_by_role("heading", name="PDAS"))
            panel.get_by_role("button", name="연결 키 만들기").click()
            key = pioc.get_by_label("PDAS 연결 키").input_value()
            pioc.screenshot(path=a.out / "pioc-link.png", full_page=True)

            own = watch(ctx.new_page())
            own.goto(f"http://127.0.0.1:{p2}/#access=check")
            own.get_by_role("button", name="프로젝트", exact=True).first.click()
            own.get_by_role("button", name="PIOC 연결").click()
            box = own.locator("dialog")
            expect(box.get_by_role("status")).to_have_text("연결 안 됨")
            box.get_by_label("PIOC 포트").fill(str(p1))
            box.get_by_label("연결 키").fill(key)
            own.screenshot(path=a.out / "pdas-link.png")
            box.get_by_role("button", name="연결", exact=True).click()
            expect(box.get_by_role("status")).to_have_text("연결됨")
            if key in own.content():
                problems.append("연결 키가 PDAS 화면에 남음")
            own.close()

            pioc.goto(f"http://127.0.0.1:{p1}/#/control")
            pioc.reload()
            pioc.get_by_role("button", name="월간 보고서").click()
            expect(pioc.locator("select.month")).to_be_visible()
            pioc.screenshot(path=a.out / "pioc-pick.png")
            months = pioc.locator("select.month option").evaluate_all("(xs) => xs.map((x) => x.value)")
            with ctx.expect_page() as tab:
                pioc.get_by_role("button", name="PDAS에서 열기").click()
            rep = watch(tab.value)
            y, m = map(int, months[0].split("-"))
            expect(rep.locator(".monthlyPage h2")).to_have_text(f"{y}년 {m}월 IT 지원 월간 보고서")
            if "pioc=" in rep.url:
                problems.append("일회용 번호가 주소에 남음")

            # The next month arrives in the same tab, which stays open.
            pioc.get_by_role("button", name="월간 보고서").click()
            pioc.locator("select.month").select_option(months[1])
            pioc.get_by_role("button", name="PDAS에서 열기").click()
            y, m = map(int, months[1].split("-"))
            expect(rep.locator(".monthlyPage h2")).to_have_text(f"{y}년 {m}월 IT 지원 월간 보고서")
            if len(ctx.pages) != 2:
                problems.append(f"탭 {len(ctx.pages)}개")
            rep.get_by_role("button", name=f"[예시] IT 지원 월간 보고서 {months[0]}", exact=True).first.click()
            y, m = map(int, months[0].split("-"))
            expect(rep.locator(".monthlyPage h2")).to_have_text(f"{y}년 {m}월 IT 지원 월간 보고서")
            expect(rep.locator(".itReport .lead")).to_contain_text("요청")

            text = rep.locator(".itReport").inner_text()
            names = [u["name"] for u in app.state.desk.users()]
            if any(n in text for n in names):
                problems.append("보고서에 사람 이름이 있음")
            shown = [int(x) for x in rep.locator(".monthlyPage > .itReport .trafficStats strong").all_inner_texts()[:3]]
            want = app.state.desk.store.one("select count(*) n from tickets where strftime('%Y-%m', created, '+9 hours')=?", (months[0],))["n"]
            if shown[0] != want:
                problems.append(f"접수 {shown[0]} ≠ PIOC {want}")

            rep.get_by_role("button", name="인쇄 · 저장").click()
            with rep.expect_download() as d:
                rep.get_by_role("button", name="HTML 저장").click()
            html = a.out / "report.html"
            d.value.save_as(html)
            rep.screenshot(path=a.out / "pdas-preview.png")
            rep.keyboard.press("Escape")
            paper = watch(ctx.new_page())
            paper.goto(html.as_uri())
            paper.pdf(path=a.out / "report.pdf", prefer_css_page_size=True)
            pages = len(re.findall(rb"/Type\s*/Page\b", (a.out / "report.pdf").read_bytes()))
            if pages > 3:
                problems.append(f"A4 {pages}쪽")
            paper.close()

            for w, h in SIZES:
                rep.set_viewport_size({"width": w, "height": h})
                for theme in THEMES:
                    rep.locator(f'[data-theme-choice="{theme}"]').click()
                    for lang in ("ko", "en"):
                        if rep.evaluate("document.documentElement.lang") != lang:
                            rep.get_by_title("한국어 / English").click()
                        expect(rep.locator(".itReport .lead")).to_contain_text("요청" if lang == "ko" else "tickets")
                        rep.wait_for_timeout(120)
                        rep.screenshot(path=a.out / f"pdas-{w}-{theme}-{lang}.png")
                        wide = rep.evaluate("document.documentElement.scrollWidth - innerWidth")
                        if wide > 1:
                            problems.append(f"{w} {theme} {lang}: 가로 넘침 {wide}px")
                        if lang == "en" and re.search("[가-힣]", rep.locator(".itReport").inner_text()):
                            problems.append(f"{w}: 영어 보고서에 한글")
            rep.get_by_title("한국어 / English").click()
            for w, theme in ((1280, "light"), (1280, "dark"), (390, "light")):
                rep.set_viewport_size({"width": w, "height": 2600})
                rep.locator(f'[data-theme-choice="{theme}"]').click()
                rep.wait_for_timeout(150)
                rep.screenshot(path=a.out / f"pdas-long-{w}-{theme}.png")

            # PDAS goes away: PIOC says so and nothing opens.
            app.state.desk.store.put_setting("report_seen", {"at": "2026-01-01T00:00:00+00:00", "port": p2})
            pdas.terminate()
            pdas.wait(10)
            pioc.get_by_role("button", name="월간 보고서").click()
            pioc.get_by_role("button", name="PDAS에서 열기").click()
            expect(pioc.locator(".toast", has_text="PDAS가 꺼져 있습니다")).to_be_visible()
            b.close()
    finally:
        pdas.terminate()
        server.should_exit = True
    problems = [x for x in problems if "400 (Bad Request)" not in x and "ERR_CONNECTION" not in x]
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"OK · 연결부터 인쇄까지 · A4 {pages}쪽 · 화면 {a.out}")


if __name__ == "__main__":
    main()
