"""On-call duty: who takes P1 outside office hours."""
import unittest
from collections import Counter
from datetime import datetime

from itoc.core.base import KST
from itoc.core.desk import Denied, Invalid
from tests.test_core import fresh, who

P1 = ("서버가 완전히 다운되고 외부 공격", "해킹 의심", 3, 1)


class DutyPlan(unittest.TestCase):
    """2026-12-04 is a Friday."""
    at = staticmethod(lambda day, h, m=0: datetime(2026, 12, day, h, m, tzinfo=KST))

    def setUp(self):
        self.d, self.clock = fresh()
        self.gm, self.emp, self.taeho, self.yuna, self.junseo, self.sora = (
            who(self.d, x) for x in ("gm", "minjun", "taeho", "yuna", "junseo", "sora"))
        self.d.store.x("update tickets set status='closed'")
        self.clock.t = self.at(3, 10)

    def p1(self):
        t = self.d.ticket(self.d.create(self.emp, *P1))
        self.assertEqual(t["rank"], "S")
        return t

    def test_night_p1_goes_to_the_person_on_duty(self):
        self.d.set_duty(self.gm, "2026-12-04", self.sora["id"])   # not skilled in security, low stage: the admin chose
        self.d.store.x("update users set on_shift=0 where role='tech'")
        for t, want in ((self.at(4, 17, 30), "sora"), (self.at(4, 23), "sora"), (self.at(5, 7, 59), "sora"), (self.at(5, 8), None)):
            self.clock.t = t
            got = self.p1()
            self.assertEqual(got["assignee_id"], self.sora["id"] if want else None, t)
            self.assertEqual(got["ai"]["decision"], "auto" if want else "review", t)
        self.assertIn("당직", self.d.events(got["id"] - 1)[-1]["text"])

    def test_office_hours_and_lower_priorities_ignore_duty(self):
        self.d.set_duty(self.gm, "2026-12-03", self.sora["id"])
        self.assertEqual(self.p1()["assignee_id"], self.taeho["id"])   # Thursday 10:00
        self.clock.t = self.at(3, 20)
        t = self.d.ticket(self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1))
        self.assertNotEqual(t["assignee_id"], self.sora["id"])
        self.assertEqual(self.p1()["assignee_id"], self.sora["id"])

    def test_weekend_and_day_off_are_covered_all_day(self):
        self.d.add_holidays(self.gm, "2026-12-07", None, "휴무")
        self.d.set_duty(self.gm, "2026-12-05", self.yuna["id"])
        self.d.set_duty(self.gm, "2026-12-07", self.junseo["id"])
        self.clock.t = self.at(5, 14)
        self.assertEqual(self.p1()["assignee_id"], self.yuna["id"])
        self.clock.t = self.at(7, 14)
        self.assertEqual(self.p1()["assignee_id"], self.junseo["id"])
        self.assertEqual([x["off"] for x in self.d.duty_plan(self.gm)["items"][:2]], [True, False])

    def test_admin_switches_still_hold(self):
        self.d.set_duty(self.gm, "2026-12-03", self.yuna["id"])
        self.clock.t = self.at(3, 22)
        for patch, back, want in (({"review_ranks": ["S"]}, {"review_ranks": []}, "review"), ({"ai_enabled": False}, {"ai_enabled": True}, "paused"),
                                  ({"policies": {"security": "manual"}}, {"policies": {"security": "auto"}}, "manual")):
            self.d.update_settings(self.gm, patch)
            t = self.p1()
            self.assertEqual((t["ai"]["decision"], t["assignee_id"]), (want, None))
            self.d.update_settings(self.gm, back)

    def test_waiting_p1_is_picked_up_when_duty_is_set(self):
        self.d.store.x("update users set on_shift=0 where role='tech'")
        self.clock.t = self.at(3, 22)
        t = self.p1()
        self.assertIsNone(t["assignee_id"])
        self.d.set_duty(self.gm, "2026-12-04", self.yuna["id"])     # tomorrow: not yet
        self.assertIsNone(self.d.ticket(t["id"])["assignee_id"])
        self.d.set_duty(self.gm, "2026-12-03", self.yuna["id"])
        self.assertEqual(self.d.ticket(t["id"])["assignee_id"], self.yuna["id"])

    def test_going_off_shift_hands_p1_to_duty_but_duty_keeps_it(self):
        self.d.set_duty(self.gm, "2026-12-03", self.yuna["id"])
        t = self.p1()
        self.assertEqual(t["assignee_id"], self.taeho["id"])
        self.clock.t = self.at(3, 18)
        self.d.update_tech(self.taeho, self.taeho["id"], {"on_shift": False})
        self.assertEqual(self.d.ticket(t["id"])["assignee_id"], self.yuna["id"])
        n = len(self.d.events(t["id"]))
        self.d.update_tech(self.yuna, self.yuna["id"], {"on_shift": False})
        self.assertEqual((self.d.ticket(t["id"])["assignee_id"], len(self.d.events(t["id"]))), (self.yuna["id"], n))

    def test_fill_is_fair_and_keeps_what_is_set(self):
        self.d.set_duty(self.gm, "2026-12-10", self.sora["id"])
        ids = [self.taeho["id"], self.yuna["id"], self.junseo["id"]]
        r = self.d.fill_duty(self.gm, ids)
        plan = r["items"]
        self.assertEqual((r["filled"], len(plan)), (27, 28))
        self.assertEqual(next(x["user_id"] for x in plan if x["day"] == "2026-12-10"), self.sora["id"])
        for off in (True, False):
            c = Counter(x["user_id"] for x in plan if x["off"] is off and x["user_id"] in ids)
            self.assertLessEqual(max(c.values()) - min(c.values()), 1, (off, c))
        self.assertFalse([1 for a, b in zip(plan, plan[1:]) if a["user_id"] == b["user_id"]])
        self.assertEqual(self.d.fill_duty(self.gm, ids)["filled"], 0)
        self.assertFalse([x for x in self.d.clear_duty(self.gm)["items"] if x["user_id"]])
        self.assertEqual(self.d.fill_duty(self.gm, ids[:1])["filled"], 28)   # one person: every day

    def test_technician_sees_own_turns(self):
        self.assertEqual(self.d.my_duty(self.yuna), {"today": False, "next": None})
        self.d.set_duty(self.gm, "2026-12-03", self.yuna["id"])
        self.d.set_duty(self.gm, "2026-12-08", self.yuna["id"])
        self.assertEqual(self.d.my_duty(self.yuna), {"today": True, "next": "2026-12-08"})
        self.assertEqual(self.d.overview(self.gm)["duty"]["name"], self.yuna["name"])
        self.d.set_duty(self.gm, "2026-12-03", None)
        self.assertIsNone(self.d.overview(self.gm)["duty"])

    def test_roles_and_bad_input(self):
        for u in (self.emp, self.taeho):
            for f in (lambda: self.d.duty_plan(u), lambda: self.d.set_duty(u, "2026-12-03", self.yuna["id"]),
                      lambda: self.d.fill_duty(u, [self.yuna["id"]]), lambda: self.d.clear_duty(u)):
                with self.assertRaises(Denied):
                    f()
        with self.assertRaises(Denied):
            self.d.my_duty(self.emp)
        for day, uid in (("2026-12-02", self.yuna["id"]), ("2026-12-31", self.yuna["id"]), ("없음", self.yuna["id"]), (None, self.yuna["id"]),
                         ("2026-12-03", self.emp["id"]), ("2026-12-03", "1"), ("2026-12-03", True), ("2026-12-03", 999)):
            with self.assertRaises(Invalid, msg=f"{day} {uid}"):
                self.d.set_duty(self.gm, day, uid)
        for ids in (None, [], "1", [self.emp["id"]]):
            with self.assertRaises(Invalid):
                self.d.fill_duty(self.gm, ids)
