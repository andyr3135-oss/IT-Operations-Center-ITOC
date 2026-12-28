"""A month of tickets for PDAS: who may send it, what is in it, what never is."""
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from itoc.core.base import KST, Denied, Invalid, iso
from itoc.core.link import Link, check, sign
from itoc.core.report import COLS, Report, shift
from tests.test_core import fresh, who
from tests.test_link import event


class Monthly(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.d.store.x("pragma foreign_keys=off")      # start without the demo's own tickets
        self.d.store.x("delete from tickets")
        self.d.store.x("pragma foreign_keys=on")
        self.clock.t = datetime(2026, 12, 10, 11, tzinfo=KST)
        self.gm, self.emp, self.tech = who(self.d, "gm"), who(self.d, "minjun"), who(self.d, "taeho")
        folder = Path(tempfile.mkdtemp(prefix="itoc-test-"))
        self.link = self.d.link = Link(self.d, folder / "link.json")
        self.report = Report(self.d, folder / "report.json")
        self.key = self.report.new_key(self.gm)["key"]

    def send(self, kind, key=None, source="PDAS", **more):
        raw, stamp = json.dumps({"schema": 1, "source": source, "kind": kind, **more}).encode(), str(int(time.time()))
        status, body, _ = self.report.receive(raw, stamp, sign(key or self.key, stamp, raw, "to-pioc"))
        return status, json.loads(body)

    def ticket(self, created, resolved=None, **f):
        tid = self.d.create(self.emp, "VPN 연결이 안 됩니다", "비밀 메모: 옆자리 김대리 PC", 2, 1)
        self.d.store.update("tickets", tid, created=iso(created), sla_from=None, due=iso(created + timedelta(days=2)), assignee_id=self.tech["id"],
                            resolved=iso(resolved) if resolved else None, status="closed" if resolved else "in_progress", **f)
        return tid

    def sheet(self, month="2026-12"):
        self.send("hello", port=8765)
        code = self.report.grant(self.gm, month)["url"].split("#pioc=")[1]
        status, body = self.send("month", code=code)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.send("month", code=code)[0], 400)        # used once
        return body, [dict(zip(body["cols"], r)) for r in body["rows"]]

    def test_rows(self):
        at = lambda m, d, h=11: datetime(2026, m, d, h, tzinfo=KST)
        old = self.ticket(at(6, 3), at(6, 4))                          # over before the six months
        waiting = self.ticket(at(6, 5))                                # older, still open: part of what is left
        solved = self.ticket(at(12, 1), at(12, 1, 13), rating=5, reopen_count=1)
        late = self.ticket(at(12, 1), at(12, 8), rating=2)
        quiet = self.ticket(at(12, 2), at(12, 3), flags=["no_reply"], rating=None)
        edge = self.ticket(datetime(2026, 11, 30, 23, 30, tzinfo=KST))  # 14:30 UTC: November in Korea
        body, rows = self.sheet()
        got = {int(r["번호"]): r for r in rows}
        self.assertNotIn(old, got)
        self.assertEqual((got[waiting]["상태"], got[waiting]["해결일"], got[waiting]["목표 시간"]), ("처리 중", "", "넘김"))
        self.assertEqual([got[solved][c] for c in COLS[1:]],
                         ["2026-12-01", "2026-12-01", "네트워크·VPN", got[solved]["우선순위"], "해결", "직원 접수", got[solved]["처리 시간(시간)"], "지킴", "5", "1", "0"])
        self.assertGreater(float(got[solved]["처리 시간(시간)"]), 0)
        self.assertEqual((got[late]["목표 시간"], got[late]["만족도"]), ("넘김", "2"))
        self.assertEqual((got[quiet]["상태"], got[quiet]["처리 시간(시간)"], got[quiet]["목표 시간"]), ("답변 없이 종료", "", ""))
        self.assertEqual(got[edge]["접수일"], "2026-11-30")
        self.assertEqual((body["month"], body["asof"], body["example"]), ("2026-12", "2026-12-10 11:00", False))

    def test_no_names_or_words(self):
        self.ticket(self.clock.t - timedelta(days=1), self.clock.t)
        self.link.take(check(event()))
        body, rows = self.sheet()
        text = json.dumps(body, ensure_ascii=False)
        for word in ("박민준", "강태호", "비밀 메모", "VPN 연결이", "web-01", "nginx"):
            self.assertNotIn(word, text)
        self.assertEqual({r["접수 경로"] for r in rows}, {"직원 접수", "PLAC 자동"})

    def test_later_months_are_left_out(self):
        self.ticket(datetime(2026, 11, 5, 11, tzinfo=KST))
        new = self.ticket(datetime(2026, 12, 5, 11, tzinfo=KST))
        _, rows = self.sheet("2026-11")
        self.assertNotIn(str(new), [r["번호"] for r in rows])

    def test_only_an_admin_with_pdas_there(self):
        self.ticket(self.clock.t)
        with self.assertRaisesRegex(Invalid, "꺼져"):
            self.report.grant(self.gm, "2026-12")
        self.send("hello", port=8765)
        for u in (self.tech, self.emp):
            with self.assertRaises(Denied):
                self.report.grant(u, "2026-12")
            with self.assertRaises(Denied):
                self.report.months(u)
        for m in ("2026-01", "", None, 12, "2026-12' or 1"):
            with self.assertRaises(Invalid):
                self.report.grant(self.gm, m)
        code = self.report.grant(self.gm, "2026-12")["url"].split("#pioc=")[1]
        self.clock.t += timedelta(minutes=11)
        self.assertEqual(self.send("month", code=code)[0], 400)
        self.assertEqual(self.send("month", key="0" * 64, code="x")[0], 401)
        self.assertEqual(self.send("month", source="PTAC", code="x")[0], 400)
        self.assertEqual(self.send("hello", port="8765")[0], 400)

    def test_shift(self):
        self.assertEqual([shift("2026-01", -1), shift("2026-12", 1), shift("2026-12", -5)], ["2025-12", "2027-01", "2026-07"])


if __name__ == "__main__":
    unittest.main()
