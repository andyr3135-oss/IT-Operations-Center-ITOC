"""Opening a ticket's server in PTAC and what comes back."""
import json
import tempfile
import time
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from itoc.api.app import create_app
from itoc.core.access import Access
from itoc.core.base import KST, Denied, Invalid
from itoc.core.link import Link, check, sign
from tests.test_core import fresh, who
from tests.test_link import event

AT = "2026-12-03T10:05:00+09:00"


class Working(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.clock.t = datetime(2026, 12, 3, 10, tzinfo=KST)
        self.gm = who(self.d, "gm")
        folder = Path(tempfile.mkdtemp(prefix="itoc-test-"))
        self.link = self.d.link = Link(self.d, folder / "link.json")
        self.access = self.d.access = Access(self.d, folder / "access.json")
        self.key = self.access.new_key(self.gm)["key"]
        self.t = self.d.ticket(self.link.take(check(event()))["ticket"])
        self.tech = self.d.user(self.t["assignee_id"])
        self.other = next(u for u in self.d.users("tech") if u["id"] != self.tech["id"])

    def send(self, kind, **more):
        raw, stamp = json.dumps({"schema": 1, "source": "PTAC", "kind": kind, **more}).encode(), str(int(time.time()))
        status, body, seal = self.access.receive(raw, stamp, sign(self.key, stamp, raw, "to-pioc"))
        self.assertEqual(seal, sign(self.key, stamp, body, "from-pioc") if status != 401 else "")
        return status, json.loads(body)

    def ok(self, kind, **more):
        status, body = self.send(kind, **more)
        self.assertEqual(status, 200, body)
        return body

    def code(self, user=None):
        self.ok("hello", port=8781)
        return self.access.grant(user or self.tech, self.t["id"])["url"].rsplit("/", 1)[1]

    def work(self, user=None):
        return self.ok("open", code=self.code(user))["work"]

    def status(self):
        return self.d.ticket(self.t["id"])["status"]

    def test_code_is_used_once_and_expires(self):
        code = self.code()
        got = self.ok("open", code=code)
        self.assertEqual((got["ticket"], got["server"], got["service"], got["rank"]), (self.t["id"], "web-01", "nginx.service", "P2"))
        self.assertEqual(self.send("open", code=code)[0], 400)
        code = self.code()
        self.clock.t += timedelta(minutes=11)
        self.assertEqual(self.send("open", code=code)[0], 400)

    def test_only_the_assignee_or_admin_while_ptac_is_there(self):
        self.ok("hello", port=8781)
        self.assertTrue(self.access.grant(self.gm, self.t["id"])["url"].startswith("http://127.0.0.1:8781/pioc/"))
        with self.assertRaises(Denied):
            self.access.grant(self.other, self.t["id"])
        with self.assertRaises(Invalid):
            self.access.grant(who(self.d, "minjun"), self.t["id"])
        self.clock.t += timedelta(minutes=5)
        with self.assertRaisesRegex(Invalid, "꺼져"):
            self.access.grant(self.tech, self.t["id"])
        self.access.remove(self.gm)
        self.assertFalse(self.d.view(self.t, self.tech, detail=True)["can_access"])

    def test_someone_who_lost_the_ticket_cannot_redeem(self):
        code = self.code()
        self.d.override(self.gm, self.t["id"], self.other["id"], "교대")
        self.assertEqual(self.send("open", code=code)[0], 400)

    def test_connection_starts_the_work_and_is_recorded_once(self):
        w, sid = self.work(), uuid.uuid4().hex
        start = dict(id=sid, work=w, state="opened", server="web", at=AT)
        end = dict(id=sid, work=w, state="closed", server="web", at=AT, seconds=725.0, ending="정상 종료")
        for e in (start, start, end, end):
            self.ok("session", **e)
        self.assertEqual(self.status(), "in_progress")
        said = [e["text"] for e in self.d.events(self.t["id"]) if e["kind"] == "access"]
        self.assertEqual(said, ["PTAC에서 web 접속을 열었습니다.", "web 접속을 마쳤습니다 · 12분 · 정상 종료"])
        self.assertEqual(self.access.view(self.gm)["recent"][0]["spent"], "12분")

    def test_admin_looking_does_not_start_it(self):
        self.ok("session", id=uuid.uuid4().hex, work=self.work(self.gm), state="opened", server="web", at=AT)
        self.assertEqual(self.status(), "assigned")

    def test_unknown_end_is_said_so(self):
        w, sid = self.work(), uuid.uuid4().hex
        self.ok("session", id=sid, work=w, state="opened", server="web", at=AT)
        self.ok("session", id=sid, work=w, state="closed", server="web", at=AT, seconds=None, ending="PTAC가 꺼져 확인하지 못함")
        self.assertIn("끝난 시각을 모릅니다", self.d.events(self.t["id"])[-1]["text"])

    def test_note_then_solution(self):
        w = self.work()
        self.ok("result", id=uuid.uuid4().hex, work=w, note="설정 파일 문법 오류 확인", done=False)
        self.assertEqual(self.status(), "assigned")
        rid = uuid.uuid4().hex
        for _ in range(2):      # the answer was lost and it is sent again
            got = self.ok("result", id=rid, work=w, note="설정을 고치고 재시작했습니다.", done=True)
        self.assertEqual((self.status(), got["status"]), ("resolved", self.d.status_label("resolved")))
        self.assertEqual(self.d.ticket(self.t["id"])["solution"], "설정을 고치고 재시작했습니다.")
        self.assertEqual(len([e for e in self.d.events(self.t["id"]) if e["kind"] == "resolved"]), 1)

    def test_who_may_report(self):
        w = self.work(self.gm)
        status, body = self.send("result", id=uuid.uuid4().hex, work=w, note="관리자가 대신 고침", done=True)
        self.assertEqual(status, 400)
        self.assertIn("담당자만", body["error"])
        mine = self.work()
        self.d.override(self.gm, self.t["id"], self.other["id"], "교대")
        for done in (True, False):
            self.assertEqual(self.send("result", id=uuid.uuid4().hex, work=mine, note="고쳤습니다", done=done)[0], 400)
        self.clock.t += timedelta(hours=25)
        self.assertEqual(self.send("result", id=uuid.uuid4().hex, work=w, note="하루 지난 메모", done=False)[0], 400)

    def test_requester_does_not_see_server_work(self):
        boss = who(self.d, "minjun")
        self.d.store.update("tickets", self.t["id"], requester_id=boss["id"])
        w = self.work()
        self.ok("session", id=uuid.uuid4().hex, work=w, state="opened", server="web-secret", at=AT)
        self.ok("result", id=uuid.uuid4().hex, work=w, note="내부 메모입니다", done=False)
        v = self.d.view(self.d.ticket(self.t["id"]), boss, detail=True)
        self.assertFalse(v["can_access"])
        self.assertFalse({"access", "access_note"} & {e["kind"] for e in v["events"]})
        self.assertNotIn("web-secret", json.dumps(v["events"], ensure_ascii=False))

    def test_malformed_and_foreign_messages(self):
        w, sid = self.work(), uuid.uuid4().hex
        for kind, more in (("hello", {"port": 80}), ("hello", {"port": True}), ("hello", {"port": "8781"}), ("open", {}), ("open", {"code": ["x"]}), ("x", {}), (["x"], {}),
                           ("session", {"id": sid, "work": "0" * 32, "state": "opened", "server": "a", "at": AT}),
                           ("session", {"id": sid, "work": w, "state": "closed", "server": "a", "at": AT, "seconds": 1, "ending": "x"}),
                           ("session", {"id": sid, "work": w, "state": "opened", "server": "a\nb", "at": AT}),
                           ("session", {"id": sid, "work": w, "state": "opened", "server": "a", "at": "어제"}),
                           ("result", {"id": sid, "work": w, "note": "짧다", "done": False}), ("result", {"id": sid, "work": w, "note": "충분히 긴 내용", "done": 1}),
                           ("result", {"id": sid, "work": w, "note": ["x"], "done": True})):
            self.assertEqual(self.send(kind, **more)[0], 400, (kind, more))
        plac = self.link.new_key(self.gm)["key"]      # PLAC's key opens nothing here
        raw, stamp = b"{}", str(int(time.time()))
        self.assertEqual(self.access.receive(raw, stamp, sign(plac, stamp, raw, "to-pioc"))[0], 401)

    def test_routes(self):
        app = create_app(Path(tempfile.mkdtemp(prefix="itoc-test-")), token="t", ticker=False)
        c, d = TestClient(app), app.state.desk
        self.assertEqual(c.post("/link/v1/access", content=b"{}").status_code, 401)
        self.assertEqual(c.post("/api/tickets/1/access", headers={"X-ITOC": "1"}).status_code, 401)
        c.get("/enter/t")
        c.post("/api/session/persona", json={"user_id": who(d, "gm")["id"]}, headers={"X-ITOC": "1"})
        self.assertEqual(c.post("/api/tickets/1/access", json={}).status_code, 403)      # CSRF
        self.assertEqual(c.post("/api/tickets/1/access", json={}, headers={"X-ITOC": "1"}).status_code, 400)
        self.assertRegex(c.post("/api/access/key", json={}, headers={"X-ITOC": "1"}).json()["key"], "^[0-9a-f]{64}$")
        self.assertNotIn("key", c.get("/api/access").json())


if __name__ == "__main__":
    unittest.main()
