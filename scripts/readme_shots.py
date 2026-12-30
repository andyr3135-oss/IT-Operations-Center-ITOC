"""README screenshots from a throwaway demo store.

    .venv/bin/python -m scripts.readme_shots

Writes PNGs to docs/screenshots/. Runs a loopback server on a temporary data
directory with the fictional demo people; the real data is never opened and
nothing is sent outside. The clock is fixed to a weekday morning.
"""
from __future__ import annotations

import base64
import tempfile
from datetime import datetime
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.check_browser import PERSONA, png, serve

OUT = Path(__file__).resolve().parents[1] / "docs/screenshots"
NOW = datetime.fromisoformat("2026-12-23T10:20:00+09:00")


def hero(b):
    uri = lambda n: "data:image/png;base64," + base64.b64encode((OUT / f"{n}.png").read_bytes()).decode()
    tags = "".join(f"<span>{t}</span>" for t in ("사진 접수", "자동 분류·배정", "근거 공개", "당직과 업무 시간", "장애 묶기"))
    p = b.new_page(viewport={"width": 1600, "height": 760})
    p.set_content(f"""<style>
body{{margin:0;font-family:'Noto Sans CJK KR','Malgun Gothic',sans-serif}}
main{{width:1600px;height:760px;background:radial-gradient(900px 620px at 100% 0,#e4572e77,transparent 70%),radial-gradient(800px 560px at 0 100%,#1d5fd066,transparent 70%),#0b1322;position:relative;overflow:hidden;color:#fff}}
.t{{position:absolute;left:76px;top:130px;width:500px}} .k{{font-size:18px;letter-spacing:.16em;color:#ffb59a;font-weight:700}}
h1{{font-size:92px;line-height:1;margin:18px 0 20px;letter-spacing:-.02em}} p{{font-size:27px;line-height:1.5;margin:0;color:#d6e0f2;font-weight:600}}
span{{display:inline-block;border:1px solid #ffffff3d;border-radius:99px;padding:7px 14px;font-size:16px;margin:0 8px 10px 0;color:#f0f5fd}}
img{{position:absolute;border-radius:12px;box-shadow:0 26px 70px rgb(0 0 0/60%)}}</style>
<main><div class=t><div class=k>IT OPERATIONS CENTER</div><h1>PIOC</h1><p>고장 난 화면을 찍어 보내면<br>맡을 사람까지 바로 정해지는<br>사내 IT 지원 센터</p><div style="margin-top:34px">{tags}</div></div>
<img src="{uri('control')}" style="left:620px;top:96px;width:900px"><img src="{uri('phone-new')}" style="left:1290px;top:150px;width:250px;border:6px solid #22304a;border-radius:26px"></main>""")
    p.wait_for_timeout(400)
    p.screenshot(path=OUT / "hero.png")
    p.close()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="itoc-readme-"))
    base, server = serve(tmp / "db")
    desk = server.config.app.state.desk
    start = datetime.now().astimezone()
    desk.clock = lambda: NOW + (datetime.now().astimezone() - start)
    who = {u["login"]: u for r in ("employee", "tech", "admin") for u in desk.users(r)}
    photo = png(tmp / "monitor.png")

    with sync_playwright() as pw:
        b = pw.chromium.launch()

        def page(w, h, theme):
            pg = b.new_context(viewport={"width": w, "height": h}, color_scheme=theme, reduced_motion="reduce", locale="ko-KR").new_page()
            pg.clock.set_fixed_time(NOW)
            pg.set_default_timeout(10000)
            pg.goto(base + "/enter/check")
            return pg

        def become(pg, role, path):
            pg.goto(base + "/#/select")
            pg.get_by_role("button", name=PERSONA[role]).click()
            expect(pg.locator(".hud-me")).to_contain_text(PERSONA[role])
            pg.goto(f"{base}/#/{path}")
            pg.wait_for_timeout(600)

        def shot(pg, name, full=False):
            pg.wait_for_timeout(400)
            pg.screenshot(path=OUT / f"{name}.png", full_page=full)

        def fill(pg):
            pg.get_by_label("제목").fill("모니터 전원이 안 켜져요")
            pg.get_by_label("자세한 내용").fill("케이블을 다시 꽂아도 모니터 화면이 나오지 않습니다. 노트북 화면은 정상입니다.")
            pg.get_by_text("업무 중단").click()
            pg.locator("input[capture]").set_input_files(str(photo))
            expect(pg.locator(".thumb")).to_have_count(1)
            pg.wait_for_timeout(900)

        d, l, m = page(1440, 900, "dark"), page(1440, 900, "light"), page(390, 844, "light")
        become(m, "employee", "new"); fill(m); m.evaluate("scrollTo(0,0)"); shot(m, "phone-new")
        become(l, "employee", "new"); fill(l); shot(l, "new", True)
        l.get_by_role("button", name="접수하기").click()
        l.wait_for_url("**/#/ticket/*")
        tid = int(l.url.rsplit("/", 1)[-1])
        become(l, "admin", "settings/duty")
        l.get_by_role("button", name="빈 날 채우기").click()
        expect(l.get_by_text("모두 정함")).to_be_visible()
        l.wait_for_timeout(6000)  # let the notice go
        shot(l, "duty")
        become(l, "admin", "settings/assign"); shot(l, "policy")
        become(d, "admin", f"ticket/{tid}"); d.set_viewport_size({"width": 1440, "height": 1180}); shot(d, "ticket"); d.set_viewport_size({"width": 1440, "height": 900})
        desk.create(who["doyun"], "전사 VPN 장애로 접속 불가", "모든 사람이 업무를 못 합니다", 3, 200)
        become(d, "admin", "control"); shot(d, "control")
        become(d, "tech", "board"); shot(d, "board")
        become(l, "employee", "home"); shot(l, "home")
        become(l, "employee", "guides"); shot(l, "guides")
        become(l, "admin", "control")
        l.get_by_role("button", name="시연 장애").click()
        expect(l.get_by_role("group", name="같은 장애로 보임").locator(".member")).to_have_count(3)
        l.wait_for_timeout(6000)
        shot(l, "incident")
        hero(b)
        b.close()
    server.should_exit = True


if __name__ == "__main__":
    main()
