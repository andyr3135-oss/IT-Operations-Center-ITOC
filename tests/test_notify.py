"""Alerts outside the app: who gets what, when, retries and secrets."""
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from itoc.core import notify
from itoc.core.base import KST
from itoc.core.desk import Denied, Invalid
from itoc.core.notify import Failed, Notifier, fit, messenger_kind, size, solapi_auth
from itoc.core.seed import simulate_outage
from tests.test_core import fresh, who

SLACK = "https://hooks.slack.com/services/T000/B000/hidden-part"
KEY, SECRET = "TESTKEY123456789", "testsecret0123456789abcdef"


class Alerts(unittest.TestCase):
    at = staticmethod(lambda day, h, m=0: datetime(2026, 12, day, h, m, tzinfo=KST))   # the 4th is a Friday

    def setUp(self):
        self.d, self.clock = fresh()
        self.clock.t = self.at(3, 10)
        self.gm, self.tech, self.yuna, self.emp = (who(self.d, x) for x in ("gm", "taeho", "yuna", "minjun"))
        self.sent, self.answer = [], (200, "ok", 0)
        self.path = Path(tempfile.mkdtemp(prefix="itoc-test-")) / "notify.json"
        self.n = self.d.notifier = Notifier(self.d, self.path, self.http)

    def http(self, url, body, headers=None):
        self.sent.append((url, body, headers))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def connect(self, *phones):
        self.n.set_messenger(self.gm, SLACK)
        self.n.set_sms(self.gm, KEY, SECRET, "02-123-4567")
        for i, u in enumerate(phones):
            self.n.set_phone(self.gm, u["id"], f"010-0000-000{i}")

    def flush(self):
        self.sent.clear()
        for c in ("messenger", "sms"):
            self.n.flush(c)
        return [b["text"] for u, b, _ in self.sent if u == SLACK], [b["messages"][0] for u, b, _ in self.sent if u != SLACK]

    def test_night_duty_gets_the_text(self):
        self.connect(self.gm, self.tech, self.yuna)
        self.d.set_duty(self.gm, "2026-12-03", self.yuna["id"])
        self.clock.t = self.at(3, 23)
        self.flush()
        self.urgent()
        chat, sms = self.flush()
        self.assertIn(f"담당 {self.yuna['name']}", chat[0])
        self.assertEqual({m["to"] for m in sms}, {"01000000000", "01000000002"})   # the admin and the person on duty

    def urgent(self):
        return self.d.create(self.emp, "전사 VPN 장애로 전원 접속 불가", "모든 사람이 업무를 못 합니다", 3, 200)

    def vpn(self):
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)
        self.d.assign(tid, self.tech["id"], "admin", "시험")
        self.d.act(self.tech, tid, "start")
        return tid

    def rows(self):
        return self.d.store.q("select * from outbox order by id")

    def test_nothing_happens_before_it_is_connected(self):
        self.urgent()
        self.assertEqual((self.rows(), self.flush()), ([], ([], [])))
        self.assertFalse(self.n.health()["ready"])

    def test_urgent_at_night_reaches_messenger_and_phones_at_once(self):
        self.connect(self.gm, self.tech, self.yuna, self.emp)
        self.clock.t = self.at(4, 23)
        tid = self.urgent()
        self.d.store.update("tickets", tid, assignee_id=self.tech["id"])
        self.d.store.x("delete from outbox"); self.d.alert("urgent", tid)
        room, sms = self.flush()
        self.assertEqual(len(room), 1)
        for part in ("긴급 접수", "P1", f"#{tid:04d}", "전사 VPN 장애", "담당 강태호", "목표 00:00까지"):
            self.assertIn(part, room[0])
        self.assertEqual({m["to"] for m in sms}, {"01000000000", "01000000001"})   # admin and the assignee only
        self.assertTrue(all(m["from"] == "021234567" and m["type"] == "SMS" and size(m["text"]) <= 90 for m in sms))
        self.assertEqual(self.flush(), ([], []))
        self.clock.t = self.at(5, 0, 1); self.d.tick(); self.d.tick()
        room, sms = self.flush()
        self.assertEqual((sum("목표 시간 초과" in r and f"#{tid:04d}" in r for r in room), len(sms)), (1, 2))

    def test_without_an_assignee_or_their_number_everyone_available_is_told(self):
        self.connect(self.yuna)
        tid = self.urgent()
        self.d.store.update("tickets", tid, assignee_id=self.tech["id"])
        self.d.store.x("delete from outbox"); self.d.alert("urgent", tid)
        self.assertEqual([m["to"] for m in self.flush()[1]], ["01000000000"])

    def test_normal_tickets_text_nobody_in_it(self):
        self.connect(self.gm, self.tech)
        tid = self.vpn()
        self.assertEqual(self.flush(), ([], []))
        self.clock.t = self.at(4, 17); self.d.tick()
        room, sms = self.flush()
        self.assertTrue(any(f"#{tid:04d}" in r for r in room)); self.assertEqual(sms, [])

    def test_raised_to_urgent(self):
        self.connect(self.gm)
        tid = self.vpn(); self.flush()
        self.d.reclassify(self.gm, tid, "network", "S", "")
        self.assertEqual([len(x) for x in self.flush()], [1, 1])

    def test_requester_is_asked_in_office_hours(self):
        self.connect(self.emp)
        a, b, c = self.vpn(), self.vpn(), self.vpn()
        self.clock.t = self.at(4, 19)
        self.d.act(self.tech, a, "resolve", {"solution": "인증서를 다시 발급했습니다"})
        self.d.act(self.tech, b, "hold", {"note": "비밀스러운 질문 내용"})
        self.d.act(self.tech, c, "resolve", {"solution": "인증서를 다시 발급했습니다"})
        self.d.act(self.emp, c, "confirm", {"rating": 5})
        self.assertEqual(self.flush()[1], [])
        self.clock.t = self.at(7, 8)
        texts = [m["text"] for m in self.flush()[1]]
        self.assertEqual(len(texts), 2)          # c was already confirmed
        self.assertIn("12/7 17:30까지", texts[0]); self.assertIn("질문했습니다", texts[1])
        self.assertNotIn("비밀스러운", texts[1])
        self.assertTrue(all(size(t) <= 90 for t in texts))
        self.d.update_settings(self.gm, {"sms_requester": False})
        n = len(self.rows())
        self.d.act(self.tech, self.vpn(), "resolve", {"solution": "인증서를 다시 발급했습니다"})
        self.assertEqual(len(self.rows()), n)

    def test_demo_tickets_stay_inside(self):
        self.connect(self.gm, self.emp)
        ids = simulate_outage(self.d, self.gm)
        self.clock.t = self.at(9, 12); self.d.tick()
        self.assertFalse({r["ticket_id"] for r in self.rows()} & set(ids))

    def test_outage_hint_is_sent_once(self):
        self.connect()
        from itoc.core.seed import OUTAGE
        for u, (t, b) in zip(self.d.users("employee"), OUTAGE):
            self.d.create(u, t, b, 2, 1)
        self.assertEqual(sum("장애 의심" in r for r in self.flush()[0]), 1)

    def test_retry_then_success_and_giving_up(self):
        self.connect()
        self.urgent()
        self.answer = Failed("연결하지 못했습니다.", retry=True)
        self.assertEqual(len(self.flush()[0]), 1)
        self.assertEqual(len(self.flush()[0]), 0)      # not before its time
        self.clock.t += timedelta(seconds=10)
        self.answer = (429, "", 200)
        self.assertEqual(len(self.flush()[0]), 1)
        self.clock.t += timedelta(seconds=199)
        self.assertEqual(len(self.flush()[0]), 0)      # the provider asked for 200 s
        self.clock.t += timedelta(seconds=1)
        self.answer = (200, "ok", 0)
        self.assertEqual(len(self.flush()[0]), 1)
        self.assertEqual((self.rows()[0]["status"], self.rows()[0]["tries"]), ("sent", 3))
        self.urgent(); self.answer = (503, "", 0)
        for _ in range(8):
            self.flush(); self.clock.t += timedelta(minutes=31)
        r = self.rows()[-1]
        self.assertEqual((r["status"], r["tries"], self.n.health()["failed"]), ("failed", 6, 1))

    def test_refused_is_not_repeated(self):
        self.connect(self.gm)
        self.urgent()
        self.answer = (404, "no_service", 0)
        self.flush()
        self.assertEqual({r["status"] for r in self.rows()}, {"failed"})
        self.urgent()
        self.answer = (200, json.dumps({"failedMessageList": [{"statusCode": "1062", "statusMessage": "발신번호 미등록"}]}), 0)
        self.flush()
        self.assertEqual([r["error"] for r in self.rows() if r["channel"] == "sms"][-1], "SOLAPI가 접수를 거부했습니다. 코드 1062")

    def test_very_late_alerts_are_dropped(self):
        self.connect()
        self.urgent()
        self.clock.t += timedelta(hours=13)
        self.assertEqual(self.flush()[0], [])
        self.assertEqual(self.rows()[0]["status"], "failed")

    def test_secrets_stay_in_a_private_file(self):
        self.connect(self.gm)
        self.urgent(); self.flush()
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.answer = (403, json.dumps({"errorCode": "InvalidAPIKey", "errorMessage": f"{KEY} {SECRET}"}), 0)
        shown = json.dumps(self.n.test(self.gm, "sms", self.gm["id"]), ensure_ascii=False) + json.dumps(self.d.overview(self.gm), ensure_ascii=False)
        self.assertIn("InvalidAPIKey", shown); self.assertIn("010-****-0000", shown)
        dump = "\n".join(self.d.store.con.iterdump())
        for secret in ("hidden-part", KEY, SECRET):
            self.assertNotIn(secret, shown); self.assertNotIn(secret, dump)
        self.assertNotIn("01000000000", shown)
        again = Notifier(self.d, self.path, self.http)
        self.assertEqual(again.conf, self.n.conf)
        self.n.set_messenger(self.gm, None); self.n.set_sms(self.gm, None, None, None)
        self.assertEqual(json.loads(self.path.read_text()), {})

    def test_broken_alert_never_blocks_a_ticket(self):
        self.connect()
        self.n.alert = None
        self.assertTrue(self.urgent())
        self.path.write_text("{broken")
        self.assertEqual(Notifier(self.d, self.path).conf, {})

    def test_roles_and_bad_input(self):
        for u in (self.tech, self.emp):
            for call in (lambda: self.n.view(u), lambda: self.n.set_messenger(u, SLACK), lambda: self.n.set_sms(u, KEY, SECRET, "021234567"),
                         lambda: self.n.set_phone(u, u["id"], "01012345678"), lambda: self.n.test(u, "messenger")):
                with self.assertRaises(Denied):
                    call()
        for call in (lambda: self.n.test(self.gm, "messenger"), lambda: self.n.test(self.gm, "mail"), lambda: self.n.set_sms(self.gm, KEY, "", "021234567"),
                     lambda: self.n.set_sms(self.gm, KEY, SECRET, "번호"), lambda: self.n.set_phone(self.gm, self.gm["id"], "02-123-4567"),
                     lambda: self.n.set_phone(self.gm, "1", "01012345678"), lambda: self.n.set_phone(self.gm, 99999, "01012345678")):
            with self.assertRaises(Invalid):
                call()


class Wire(unittest.TestCase):
    def test_only_known_messengers(self):
        good = {SLACK: "slack", "https://discord.com/api/webhooks/1/abc": "discord",
                "https://default1.0a.environment.api.powerplatform.com:443/powerautomate/automations/direct/x?sig=1": "teams",
                "https://prod-01.koreacentral.logic.azure.com:443/workflows/x": "teams"}
        for url, kind in good.items():
            self.assertEqual(messenger_kind(url), kind)
        for bad in (None, "", 5, "http://hooks.slack.com/services/x", "https://hooks.slack.com.evil.example/services/x", "https://evil.example/services/x",
                    "https://u:p@hooks.slack.com/services/x", "https://hooks.slack.com:8443/services/x", "https://hooks.slack.com:x/services/x",
                    "https://127.0.0.1/api/webhooks/1", "https://discord.com/login", "https://logic.azure.com.evil.example/x", "https://a.webhook.office.com/x",
                    "https://hooks.slack.com/services/a b", "https://[::1/services"):
            with self.assertRaises(Invalid, msg=str(bad)):
                messenger_kind(bad)

    def test_text_cannot_ping_or_link(self):
        self.assertEqual(notify.messenger_body("slack", "<!channel> A&B")["text"], "&lt;!channel&gt; A&amp;B")
        self.assertEqual(notify.messenger_body("discord", "@everyone")["allowed_mentions"], {"parse": []})
        self.assertEqual(len(notify.messenger_body("teams", "가\n나")["attachments"][0]["content"]["body"]), 2)

    def test_sms_length_and_emoji(self):
        t = fit("[ITOC 긴급] #0001 ", "가" * 100 + "🔥", " 담당 강태호")
        self.assertLessEqual(size(t), 90); self.assertGreaterEqual(size(t), 88)
        self.assertTrue(t.endswith(".. 담당 강태호"))
        self.assertEqual(fit("a ", "불🔥이\n났어요"), "a 불이 났어요")

    def test_signature_matches_the_documented_method(self):
        import hashlib
        import hmac
        h = solapi_auth("K", "S", datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc), "abc123abc123")
        want = hmac.new(b"S", b"2026-01-02T03:04:05Zabc123abc123", hashlib.sha256).hexdigest()
        self.assertEqual(h, f"HMAC-SHA256 apiKey=K, date=2026-01-02T03:04:05Z, salt=abc123abc123, signature={want}")
        self.assertNotEqual(solapi_auth("K", "S"), solapi_auth("K", "S"))

    def test_real_http_no_redirect_and_no_address_in_errors(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                code = {"/ok": 200, "/move": 302, "/slow": 429}[self.path]
                self.send_response(code)
                if code == 302:
                    self.send_header("Location", "/ok")
                if code == 429:
                    self.send_header("Retry-After", "7")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass
        s = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{s.server_port}"
        self.assertEqual(notify.post(base + "/ok", {"text": "한글"}), (200, "ok", 0))
        self.assertEqual(notify.post(base + "/move", {})[0], 302)
        self.assertEqual(notify.post(base + "/slow", {})[::2], (429, 7))
        self.assertEqual([p for p, _ in seen], ["/ok", "/move", "/slow"]); self.assertEqual(seen[0][1], {"text": "한글"})
        s.shutdown(); s.server_close()
        with self.assertRaises(Failed) as e:
            notify.post(base + "/ok", {})
        self.assertTrue(e.exception.retry); self.assertNotIn("127", str(e.exception))
