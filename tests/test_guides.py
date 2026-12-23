"""Guide proposals: technicians propose, an admin decides, employees see approved only."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from itoc.core.desk import Denied, Invalid
from itoc.core.store import Store
from tests.test_core import fresh, who

STEPS = ["앱을 종료합니다", "다시 로그인합니다"]


class GuideApproval(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.tech, self.other = who(self.d, "taeho"), who(self.d, "yuna")
        self.admin = who(self.d, "gm")
        self.emp = self.d.users("employee")[0]

    def propose(self, title="VPN 재로그인"):
        return self.d.propose_guide(self.tech, "network", title, STEPS)["id"]

    def public_ids(self):
        return {g["id"] for g in self.d.guides(limit=200)}

    def approve(self, gid, title="VPN 재로그인", steps=STEPS):
        return self.d.review_guide(self.admin, gid, True, "network", title, steps)

    def test_hidden_until_approved(self):
        gid = self.propose()
        self.assertNotIn(gid, self.public_ids())
        self.assertNotIn(gid, {g["id"] for g in self.d.preview("VPN 재로그인", "")["guides"]})
        with self.assertRaises(Invalid):
            self.d.self_fixed(self.emp, gid)
        self.assertEqual([g["id"] for g in self.d.guide_proposals(self.admin)], [gid])
        self.assertEqual(self.d.guide_todo(self.admin), 1)
        self.approve(gid)
        self.assertIn(gid, self.public_ids())
        self.assertEqual((self.d.guide_todo(self.admin), self.d.guide_proposals(self.tech)), (0, []))

    def test_only_admin_decides_and_employee_is_out(self):
        gid = self.propose()
        for u in (self.tech, self.emp):
            with self.assertRaises(Denied):
                self.d.review_guide(u, gid, True, "network", "제목", STEPS)
        with self.assertRaises(Denied):
            self.d.propose_guide(self.emp, "network", "제목", STEPS)
        with self.assertRaises(Denied):
            self.d.guide_proposals(self.emp)
        self.assertEqual(self.d.guide_todo(self.emp), 0)

    def test_public_view_has_no_review_data(self):
        for g in self.d.guides():
            self.assertFalse({"note", "review_note", "author_id", "reviewer_id", "ticket_id"} & g.keys())

    def test_reject_fix_resubmit(self):
        gid = self.propose()
        with self.assertRaises(Invalid):
            self.d.review_guide(self.admin, gid, False, note=" ")
        self.d.review_guide(self.admin, gid, False, note="2단계를 자세히")
        self.assertEqual(self.d.guide_proposals(self.tech)[0]["note"], "2단계를 자세히")
        self.assertEqual((self.d.guide_todo(self.tech), self.d.guide_todo(self.other), self.d.guide_todo(self.admin)), (1, 0, 0))
        with self.assertRaises(Invalid):
            self.approve(gid)  # already decided
        self.d.revise_guide(self.tech, gid, "network", "VPN 재로그인", STEPS + ["OTP를 새로 받습니다"])
        g = self.d.guide_proposals(self.admin)[0]
        self.assertEqual((g["id"], g["status"], g["note"], len(g["steps"])), (gid, "pending", "", 3))

    def test_only_the_author_changes_a_proposal(self):
        gid = self.propose()
        self.assertEqual(self.d.guide_proposals(self.other), [])
        with self.assertRaises(Invalid):
            self.d.revise_guide(self.other, gid, "network", "제목", STEPS)
        with self.assertRaises(Invalid):
            self.d.withdraw_guide(self.other, gid)
        self.d.withdraw_guide(self.tech, gid)
        self.assertEqual(self.d.guide_proposals(self.admin), [])
        gid = self.propose()
        self.approve(gid)
        with self.assertRaises(Invalid):
            self.d.revise_guide(self.tech, gid, "network", "몰래 변경", STEPS)
        with self.assertRaises(Invalid):
            self.d.withdraw_guide(self.tech, gid)

    def test_admin_publishes_what_they_saw(self):
        gid = self.propose()
        self.d.revise_guide(self.tech, gid, "network", "그 사이 바뀐 제목", STEPS)
        self.approve(gid, "관리자가 본 제목")
        g = next(g for g in self.d.guides(limit=200) if g["id"] == gid)
        self.assertEqual(g["title"], "관리자가 본 제목")

    def test_admin_adds_directly(self):
        self.assertIn(self.d.propose_guide(self.admin, "account", "비밀번호 규칙", STEPS)["id"], self.public_ids())

    def test_edit_take_down_and_restore(self):
        g = self.d.guides()[0]
        self.d.self_fixed(self.emp, g["id"])
        self.d.edit_guide(self.admin, g["id"], "account", "새 제목", ["하나"])
        now = next(x for x in self.d.guides(limit=200) if x["id"] == g["id"])
        self.assertEqual((now["title"], now["category"], now["steps"], now["uses"]), ("새 제목", "account", ["하나"], g["uses"] + 1))
        self.d.archive_guide(self.admin, g["id"], True)
        self.assertNotIn(g["id"], self.public_ids())
        self.assertEqual([x["id"] for x in self.d.archived_guides(self.admin)], [g["id"]])
        for call in (lambda: self.d.self_fixed(self.emp, g["id"]), lambda: self.d.archive_guide(self.admin, g["id"], True),
                     lambda: self.d.edit_guide(self.admin, g["id"], "account", "내린 것", ["하나"]),
                     lambda: self.d.archive_guide(self.admin, g["id"], "false")):
            with self.assertRaises(Invalid):
                call()
        self.d.archive_guide(self.admin, g["id"], False)
        self.assertIn(g["id"], self.public_ids())
        self.assertEqual(self.d.archived_guides(self.admin), [])

    def test_only_admin_manages_public_guides(self):
        gid = self.d.guides()[0]["id"]
        for u in (self.tech, self.emp):
            for call in (lambda: self.d.edit_guide(u, gid, "account", "새 제목", STEPS), lambda: self.d.archive_guide(u, gid, True),
                         lambda: self.d.archived_guides(u)):
                with self.assertRaises(Denied):
                    call()

    def test_author_cannot_touch_a_taken_down_guide(self):
        gid = self.propose()
        with self.assertRaises(Invalid):
            self.d.edit_guide(self.admin, gid, "network", "승인 우회", STEPS)
        with self.assertRaises(Invalid):
            self.d.archive_guide(self.admin, gid, False)
        self.approve(gid)
        self.d.archive_guide(self.admin, gid, True)
        self.assertEqual(self.d.guide_proposals(self.tech), [])
        for call in (lambda: self.d.revise_guide(self.tech, gid, "network", "다시", STEPS), lambda: self.d.withdraw_guide(self.tech, gid)):
            with self.assertRaises(Invalid):
                call()

    def test_resolve_proposes_once_per_ticket(self):
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)
        tech = self.d.user(self.d.ticket(tid)["assignee_id"])
        self.d.act(tech, tid, "start")
        self.d.act(tech, tid, "resolve", {"solution": "인증서 재발급\n재접속", "guide": True})
        self.d.act(self.emp, tid, "reopen", {"note": "아직"})
        self.d.act(tech, tid, "resolve", {"solution": "OTP 시간 맞춤\n" + "가" * 400, "guide": True})
        rows = self.d.store.q("select * from guides where ticket_id=?", (tid,))
        self.assertEqual([(g["status"], g["steps"][0], len(g["steps"][1])) for g in rows], [("pending", "OTP 시간 맞춤", 300)])
        self.assertNotIn(rows[0]["id"], self.public_ids())

    def test_bad_input(self):
        for args in (("nope", "제목", STEPS), (["network"], "제목", STEPS), ("network", "x", STEPS), ("network", "가" * 81, STEPS),
                     ("network", None, STEPS), ("network", "제목", []), ("network", "제목", "문자열"), ("network", "제목", [1]),
                     ("network", "제목", ["a"] * 11), ("network", "제목", ["a" * 301]), ("network", "제\x00목", STEPS)):
            with self.assertRaises(Invalid, msg=str(args)[:60]):
                self.d.propose_guide(self.tech, *args)
        with self.assertRaises(Invalid):
            self.d.review_guide(self.admin, self.propose(), "false")

    def test_old_database_keeps_its_guides_public(self):
        path = Path(tempfile.mkdtemp(prefix="itoc-test-")) / "old.sqlite3"
        con = sqlite3.connect(path)
        con.execute("create table guides(id integer primary key, category text not null, title text not null, steps text not null, "
                    "author_id integer, uses integer default 0, created text not null, ticket_id integer)")
        con.execute("insert into guides(category,title,steps,created) values('network','예전','[\"a\"]','2026-12-01')")
        con.commit(); con.close()
        for _ in range(2):  # a second start changes nothing
            g = Store(path).one("select * from guides")
            self.assertEqual((g["title"], g["status"], g["review_note"]), ("예전", "approved", ""))


if __name__ == "__main__":
    unittest.main()
