"""Failures reported by PLAC: signatures, one ticket per service, waiting rules."""
import json
import os
import tempfile
import time
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from itoc.api.app import create_app
from itoc.core.base import KST
from itoc.core.link import LOGIN, Link, sign
from tests.test_core import fresh, who


def event(state="failed", target="nginx.service", **more):
    return {"schema": 1, "source": "PLAC", "id": uuid.uuid4().hex, "kind": "service", "host": "web-01", "target": target,
            "state": state, "urgent": False, "at": "2026-12-03T10:00:00+09:00", "detail": "결과 exit-code", "logs": ["line one"], **more}


class Receiving(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.clock.t = datetime(2026, 12, 3, 10, tzinfo=KST)      # a Thursday
        self.gm = who(self.d, "gm")
        self.path = Path(tempfile.mkdtemp(prefix="itoc-test-")) / "link.json"
        self.link = self.d.link = Link(self.d, self.path)
        self.key = self.link.new_key(self.gm)["key"]

    def send(self, e, key=None, stamp=None, raw=None):
        raw = json.dumps(e).encode() if raw is None else raw
        stamp = stamp or str(int(time.time()))
        status, body, seal = self.link.receive(raw, stamp, sign(key or self.key, stamp, raw, "to-pioc"))
        if seal:
            self.assertEqual(seal, sign(self.key, stamp, body, "from-pioc"))
        return status, json.loads(body)

    def ok(self, e):
        status, body = self.send(e)
        self.assertEqual(status, 200, body)
        return self.d.ticket(body["ticket"]) if body.get("ticket") else None

    def test_failure_becomes_an_assigned_ticket(self):
        t = self.ok(event())
        self.assertEqual((t["status"], t["rank"], t["category"]), ("assigned", "A", "software"))
        self.assertIn("web-01", t["body"])
        self.assertIn("line one", t["body"])
        self.assertEqual(self.d.view(t, self.gm, detail=True)["link"]["state"], "failed")
        self.assertEqual(self.ok(event(target="ssh.service"))["category"], "network")
        self.assertEqual(self.ok(event(target="docker.service", urgent=True))["rank"], "S")

    def short(self, state="failed", target="disk:/var", **more):
        return event(state, target, kind="resource", **{"detail": "사용 95.0%", "logs": [], **more})

    def test_short_disk_becomes_a_ticket(self):
        t = self.ok(self.short())
        self.assertEqual((t["title"], t["status"], t["rank"]), ("web-01 · 디스크 /var 공간 부족", "assigned", "A"))
        self.assertIn("대상: 디스크 /var", t["body"])
        self.assertIn("상태: 사용 95.0%", t["body"])
        self.assertNotIn("최근 로그", t["body"])
        last = self.d.view(t, self.gm, detail=True)["link"]
        self.assertEqual((last["name"], last["state_label"]), ("디스크 /var", "부족"))
        self.ok(self.short("recovered", detail="사용 60.0%"))
        self.assertEqual(self.ok(self.short())["id"], t["id"])
        said = [e["text"] for e in self.d.events(t["id"]) if e["kind"] == "link"]
        self.assertEqual(said, ["디스크 /var 공간이 충분해졌습니다. 사용 60.0%", "디스크 /var 공간이 다시 부족합니다. 사용 95.0%"])
        self.assertNotEqual(self.ok(self.short(target="disk:/"))["id"], t["id"])

    def test_short_memory_names_the_programs(self):
        t = self.ok(self.short(target="memory", logs=["java 3.1 GiB"]))
        self.assertEqual(t["title"], "web-01 · 메모리 부족")
        self.assertIn("메모리를 많이 쓰는 프로그램\njava 3.1 GiB", t["body"])
        self.solve(t)
        self.assertTrue(self.link.still_failing(t["id"]))
        self.assertEqual(self.ok(self.short(target="memory"))["status"], "in_progress")

    def test_lost_server(self):
        self.send({"schema": 1, "source": "PLAC", "kind": "hello", "host": "watcher"})
        t = self.ok(event(kind="server", target="server", detail="제한 시간 안에 응답이 없습니다.", logs=[]))
        self.assertEqual((t["title"], t["rank"], t["category"]), ("web-01 · 서버 접속 안 됨", "A", "network"))
        self.assertIn("상태: 제한 시간", t["body"])
        self.assertNotIn("서비스:", t["body"])
        self.assertEqual(self.d.view(t, self.gm, detail=True)["link"]["state_label"], "접속 안 됨")
        self.ok(event("recovered", kind="server", target="server", detail=""))
        self.assertIn("서버에 다시 접속됩니다.", [e["text"] for e in self.d.events(t["id"])])
        self.assertEqual(self.ok(event(kind="server", target="server", host="web-02", urgent=True))["rank"], "S")
        self.assertEqual(self.link.seen()["host"], "watcher")      # the servers it watches are not PLAC

    def test_same_message_twice_is_one_ticket(self):
        e = event()
        self.assertEqual(self.ok(e)["id"], self.ok(e)["id"])
        self.assertEqual(self.d.store.one("select count(*) n from link_events")["n"], 1)

    def test_same_service_stays_on_one_open_ticket(self):
        t = self.ok(event())
        self.ok(event("recovered"))
        self.assertEqual(self.ok(event())["id"], t["id"])
        kinds = [e["data"].get("state") for e in self.d.events(t["id"]) if e["kind"] == "link"]
        self.assertEqual(kinds, ["recovered", "failed"])
        self.assertNotEqual(self.ok(event(host="web-02"))["id"], t["id"])

    def solve(self, t):
        tech = self.d.user(t["assignee_id"])
        self.d.act(tech, t["id"], "start")
        self.d.act(tech, t["id"], "resolve", {"solution": "설정 파일을 고치고 재시작했습니다."})

    def test_failing_again_reopens_and_after_completion_starts_anew(self):
        t = self.ok(event())
        self.solve(t)
        self.assertEqual(self.ok(event())["status"], "in_progress")
        self.d.act(self.d.user(t["assignee_id"]), t["id"], "resolve", {"solution": "의존 서비스를 고쳤습니다."})
        self.ok(event("recovered"))
        self.clock.t += timedelta(days=5)
        self.d.chase()
        self.assertEqual(self.d.ticket(t["id"])["status"], "closed")
        again = self.ok(event())
        self.assertNotEqual(again["id"], t["id"])
        self.assertIn(f"#{t['id']:04d}", again["body"])

    def test_not_completed_while_the_service_still_fails(self):
        t = self.ok(event())
        self.solve(t)
        self.clock.t += timedelta(days=5)
        self.send({"schema": 1, "source": "PLAC", "kind": "hello", "host": "web-01"})
        self.d.chase()
        self.assertEqual(self.d.ticket(t["id"])["status"], "resolved")
        self.clock.t += timedelta(days=2)      # PLAC is gone: its last word no longer counts
        self.d.chase()
        self.assertEqual(self.d.ticket(t["id"])["status"], "closed")
        self.assertIn("복구는 확인하지 못했습니다. PLAC의 마지막 상태: 실패", self.ending(t))

    def ending(self, t):
        return [e["text"] for e in self.d.events(t["id"]) if e["kind"] == "closed"][-1]

    def test_the_record_says_whether_recovery_was_seen(self):
        plain = "기한 안에 확인이 없어 자동으로 완료했습니다."
        unseen = plain + " 복구는 확인하지 못했습니다. PLAC의 마지막 상태: {}"
        disk = {"target": "disk:/var", "kind": "resource"}
        for first, last, expected in (
                (event(), event("recovered"), plain),
                (event(target="b.service"), event("released", "b.service"), unseen.format("감시 제외")),
                (event(**disk), None, unseen.format("부족")),
                (event(target="server", kind="server"), None, unseen.format("접속 안 됨"))):
            with self.subTest(first["target"], last=last and last["state"]):
                t = self.ok(first)
                self.solve(t)
                if last:
                    self.ok(last)
                self.clock.t += timedelta(days=7)
                self.d.chase()
                self.assertEqual(self.d.ticket(t["id"])["status"], "closed")
                self.assertEqual(self.ending(t), expected)

    def test_on_hold_is_not_closed_for_no_answer(self):
        t = self.ok(event())
        tech = self.d.user(t["assignee_id"])
        self.d.act(tech, t["id"], "start")
        self.d.act(tech, t["id"], "hold", {"note": "부품을 기다립니다"})
        self.clock.t += timedelta(days=30)
        self.d.chase()
        self.assertEqual(self.d.ticket(t["id"])["status"], "on_hold")

    def test_a_corrected_category_is_kept_and_nothing_is_learned(self):
        t = self.ok(event())
        before = self.d.store.one("select count(*) n from training")["n"]
        self.d.reclassify(self.gm, t["id"], "network", "A", "프록시")
        self.solve(self.d.ticket(t["id"]))
        self.ok(event("recovered"))
        self.clock.t += timedelta(days=5)
        self.d.chase()
        self.assertEqual(self.d.store.one("select count(*) n from training")["n"], before)
        self.assertEqual(self.ok(event())["category"], "network")

    def test_recovery_of_an_unknown_service_makes_no_ticket(self):
        self.assertIsNone(self.ok(event("recovered")))

    def test_only_signed_fresh_messages(self):
        e = event()
        self.assertEqual(self.send(e, key="0" * 64)[0], 401)
        self.assertEqual(self.send(e, stamp=str(int(time.time()) - 900))[0], 401)
        for stamp, seal in (("", ""), ("abc", "é"), ("1" * 40, "x")):
            self.assertEqual(self.link.receive(b"{}", stamp, seal)[0], 401)
        old = self.key
        self.link.new_key(self.gm)
        self.assertEqual(self.send(e, key=old)[0], 401)
        self.link.remove(self.gm)
        self.assertEqual(self.send(e)[0], 401)
        self.assertEqual(self.d.store.one("select count(*) n from link_events")["n"], 0)

    def test_malformed_events_are_refused(self):
        bad = [event(schema=2), event(schema=True), event(source="X"), event(state="?"), event(id="1"), event(urgent="yes"), event(at="2026-12-03"), event(at=None),
               event(target=""), event(target="a\nb"), event(target="memory"), event(kind="resource"), event(kind="resource", target="disk:x"), event(kind="x"), event(kind="server"), event(target="server"), event(host="x" * 65), event(logs="x"), event(logs=["x"] * 11), event(logs=["x" * 301]), [], None, "x"]
        for e in bad:
            self.assertEqual(self.send(e)[0], 400, e)
        for raw in (b"{", b"\xff", b"[" * 5000):
            self.assertEqual(self.send(None, raw=raw)[0], 400)

    def test_key_file_is_private_and_admin_only(self):
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertNotIn("key", self.link.view(self.gm))
        for call in (self.link.view, self.link.new_key, self.link.remove):
            with self.assertRaises(PermissionError):
                call(who(self.d, "taeho"))

    def test_plac_is_nobody_you_can_pick(self):
        self.ok(event())
        self.assertNotIn(LOGIN, [u["login"] for u in self.d.users()])
        self.assertNotIn(LOGIN, [u["login"] for u in self.d.users("employee")])


class OverHttp(unittest.TestCase):
    def test_endpoint(self):
        app = create_app(Path(tempfile.mkdtemp(prefix="itoc-test-")), token="t", ticker=False)
        c, d = TestClient(app), app.state.desk
        self.assertEqual(c.post("/link/v1/events", content=b"{}").status_code, 401)
        self.assertEqual(c.get("/api/link").status_code, 401)
        key = d.link.new_key(who(d, "gm"))["key"]
        raw, stamp = json.dumps(event()).encode(), str(int(time.time()))
        r = c.post("/link/v1/events", content=raw, headers={"X-Link-Time": stamp, "X-Link-Sign": sign(key, stamp, raw, "to-pioc")})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["x-link-sign"], sign(key, stamp, r.content, "from-pioc"))
        self.assertEqual(c.post("/link/v1/events", content=b"x" * 40000).status_code, 413)
        c.get("/enter/t")
        plac = d.store.one("select id from users where login=?", (LOGIN,))["id"]
        self.assertEqual(c.post("/api/session/persona", json={"user_id": plac}, headers={"X-ITOC": "1"}).status_code, 400)
        self.assertNotIn(plac, [p["id"] for p in c.get("/api/session").json()["people"]])


if __name__ == "__main__":
    unittest.main()
