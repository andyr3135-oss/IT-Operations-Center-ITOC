"""Outage grouping, automatic completion and guide drafts."""
import threading
import time
import unittest
from datetime import datetime, timedelta

from itoc.core import similar
from itoc.core.base import KST, add_work_hours, is_working, iso, next_working, work_time
from itoc.core.desk import Denied, Desk, Invalid
from itoc.core.seed import OUTAGE, simulate_outage
from tests.test_core import fresh, who


class Base(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.gm, self.tech, self.other = who(self.d, "gm"), who(self.d, "taeho"), who(self.d, "yuna")
        self.staff = self.d.users("employee")

    def go(self, **k):
        self.clock.t += timedelta(**k)

    def kinds(self, tid):
        return [e["kind"] for e in self.d.events(tid)]


class Incidents(Base):
    def outage(self):
        return simulate_outage(self.d, self.gm)

    def grouped(self):
        ids = self.outage()
        return ids, self.d.group(self.gm, ids, "메일 전송 장애", self.tech["id"])["id"]

    def suggested(self):
        return [[t["id"] for t in g["tickets"]] for g in self.d.incident_suggestions()]

    def test_suggests_once_enough_people_report(self):
        t = self.staff
        a = self.d.create(t[0], *OUTAGE[0], 2, 1)
        b = self.d.create(t[1], *OUTAGE[1], 2, 1)
        self.assertEqual(self.suggested(), [])
        c = self.d.create(t[2], *OUTAGE[2], 2, 1)
        self.assertEqual(self.suggested(), [[a, b, c]])
        said = [m for m in self.d.chat(self.gm)["items"] if "비슷한 요청 3건" in m["body"]]
        self.assertEqual(len(said), 1)
        self.d.create(t[3], *OUTAGE[1], 2, 1)
        said = [m for m in self.d.chat(self.gm)["items"] if "비슷한 요청" in m["body"]]
        self.assertEqual(len(said), 1)

    def test_category_does_not_have_to_agree(self):
        ids = self.outage()
        for x, c in zip(ids, ("hardware", "account", "account")):
            self.d.store.update("tickets", x, category=c)
        self.assertEqual(self.suggested(), [ids])
        self.assertEqual(self.d.incident_suggestions()[0]["category"], "account")

    def test_no_suggestion_for_other_problems_one_person_or_old_reports(self):
        self.d.create(self.staff[0], "VPN 접속 불가", "VPN 로그인이 안 됩니다", 3, 1)
        self.d.create(self.staff[1], "사내 위키가 안 열립니다", "VPN 연결은 되는데 위키만 접속 불가입니다.", 2, 1)
        self.d.create(self.staff[2], "마우스 클릭 오류", "마우스가 두 번 눌립니다", 1, 1)
        self.assertEqual(self.suggested(), [])
        for x in OUTAGE:
            self.d.create(self.staff[0], *x, 2, 1)
        self.assertEqual(self.suggested(), [])
        self.d.create(self.staff[1], *OUTAGE[0], 2, 1)
        self.assertEqual(len(self.suggested()), 1)
        self.go(minutes=61)
        self.assertEqual(self.suggested(), [])

    def test_group_start_notice_resolve_once_for_all(self):
        ids, iid = self.grouped()
        self.assertEqual({self.d.ticket(x)["assignee_id"] for x in ids}, {self.tech["id"]})
        self.assertEqual(self.suggested(), [])
        load = next(s for s in self.d.tech_stats() if s["id"] == self.tech["id"])["open"]
        with self.assertRaises(Invalid):
            self.d.incident_act(self.tech, iid, "resolve", {"solution": "메일 서버 재시작"})
        self.d.incident_act(self.tech, iid, "start", {})
        self.d.incident_act(self.tech, iid, "notice", {"text": "20분 안에 복구됩니다"})
        for x in ids:
            self.assertEqual(self.d.ticket(x)["status"], "in_progress")
            self.assertEqual(self.kinds(x).count("notice"), 1)
            with self.assertRaises(Invalid):
                self.d.act(self.tech, x, "resolve", {"solution": "따로 해결"})
            with self.assertRaises(Invalid):
                self.d.override(self.gm, x, self.other["id"], "바꾸기")
        self.d.incident_act(self.tech, iid, "resolve", {"solution": "메일 서버를 재시작했습니다"})
        for x in ids:
            t = self.d.ticket(x)
            self.assertEqual((t["status"], t["solution"]), ("resolved", "메일 서버를 재시작했습니다"))
            self.assertIsNotNone(t["confirm_due"])
        after = next(s for s in self.d.tech_stats() if s["id"] == self.tech["id"])["open"]
        self.assertEqual(load - after, 1)   # an outage counts as one piece of work
        # afterwards each person answers on their own
        t = self.d.ticket(ids[0])
        self.d.act(self.d.user(t["requester_id"]), ids[0], "reopen", {"note": "저는 아직 안 돼요"})
        self.d.act(self.tech, ids[0], "resolve", {"solution": "계정 재설정"})
        self.assertEqual(self.d.ticket(ids[1])["solution"], "메일 서버를 재시작했습니다")

    def test_writer_is_told_and_can_join(self):
        ids, iid = self.grouped()
        self.d.incident_act(self.tech, iid, "start", {})
        p = self.d.report_preview("메일 전송이 안 돼요", "아웃룩 메일이 안 나갑니다")
        self.assertEqual(p["incident"]["id"], iid)
        self.assertIsNone(self.d.report_preview("모니터가 안 켜져요", "화면이 검습니다")["incident"])
        new = self.d.create(self.staff[3], "메일 전송이 안 돼요", "아웃룩 메일이 안 나갑니다", 2, 1, iid)
        t = self.d.ticket(new)
        self.assertEqual((t["incident_id"], t["assignee_id"], t["status"]), (iid, self.tech["id"], "in_progress"))
        self.assertIsNone(next(e for e in self.d.events(new) if e["kind"] == "assigned")["actor_id"])
        n = self.d.store.one("select count(*) n from tickets")["n"]
        for bad in (("모니터가 안 켜져요", "화면이 검습니다", iid), ("메일 전송이 안 돼요", "아웃룩 메일이 안 나갑니다", 999)):
            with self.assertRaises(Invalid):
                self.d.create(self.staff[3], bad[0], bad[1], 2, 1, bad[2])
        self.assertEqual(self.d.store.one("select count(*) n from tickets")["n"], n)
        v = self.d.view(t, self.staff[3], detail=True)["incident"]
        self.assertEqual(v, {"id": iid, "title": "메일 전송 장애", "open": True})

    def test_add_detach_undo_reassign(self):
        ids, iid = self.grouped()
        late = self.d.create(self.staff[3], *OUTAGE[0], 2, 1)
        self.assertEqual([t["id"] for t in self.d.incident_view(self.gm, iid)["similar"]], [late])
        self.d.incident_act(self.gm, iid, "add", {"ticket_ids": [late]})
        self.d.incident_act(self.gm, iid, "detach", {"ticket_id": ids[0]})
        self.assertIsNone(self.d.ticket(ids[0])["incident_id"])
        self.d.act(self.tech, ids[0], "start")       # on its own again
        self.d.incident_act(self.gm, iid, "assign", {"lead_id": self.other["id"]})
        self.assertEqual(self.d.ticket(late)["assignee_id"], self.other["id"])
        self.assertEqual(self.d.ticket(ids[0])["assignee_id"], self.tech["id"])
        self.d.incident_act(self.gm, iid, "undo", {})
        self.assertEqual(self.suggested(), [])       # not suggested right again
        with self.assertRaises(Invalid):
            self.d.incident_act(self.gm, iid, "undo", {})

    def test_ruled_out_reports_stay_quiet(self):
        ids = self.outage()
        self.d.rule_out(self.gm, ids)
        self.assertEqual(self.suggested(), [])

    def test_roles_and_bad_input(self):
        ids = self.outage()
        for u in (self.tech, self.staff[0]):
            with self.assertRaises(Denied):
                self.d.group(u, ids, "장애", self.tech["id"])
            with self.assertRaises(Denied):
                self.d.rule_out(u, ids)
        for args in ((ids[:1], "장애", self.tech["id"]), (ids, "", self.tech["id"]), (ids, "장애", self.gm["id"]), (ids, "장애", None),
                     ("1,2", "장애", self.tech["id"]), ([ids[0], 9999], "장애", self.tech["id"]), ([True, ids[0]], "장애", self.tech["id"])):
            with self.assertRaises(Invalid):
                self.d.group(self.gm, *args)
        iid = self.d.group(self.gm, ids, "메일 장애", self.tech["id"])["id"]
        with self.assertRaises(Invalid):
            self.d.group(self.gm, ids, "또 묶기", self.tech["id"])
        with self.assertRaises(Denied):
            self.d.incident_view(self.staff[0], iid)
        with self.assertRaises(Invalid):
            self.d.incident_act(self.other, iid, "start", {})
        for action in ("assign", "undo", "detach", "add"):
            with self.assertRaises(Denied):
                self.d.incident_act(self.tech, iid, action, {})

    def test_lead_going_off_shift_does_not_split_it(self):
        ids, iid = self.grouped()
        self.d.update_tech(self.gm, self.tech["id"], {"on_shift": False})
        self.assertEqual({self.d.ticket(x)["assignee_id"] for x in ids}, {self.tech["id"]})
        self.assertIn("담당자가 근무를 마쳤습니다", self.d.chat(self.gm)["items"][-1]["body"])


class Waiting(Base):
    def solved(self):
        tid = self.d.create(self.staff[0], "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)
        self.who = self.d.user(self.d.ticket(tid)["assignee_id"])
        self.d.act(self.who, tid, "start")
        self.d.act(self.who, tid, "resolve", {"solution": "인증서를 다시 발급했습니다"})
        return tid

    def status(self, tid):
        return self.d.ticket(tid)["status"]


class Completion(Waiting):
    def test_completes_after_one_working_day_with_one_reminder(self):
        tid = self.solved()
        self.go(hours=4); self.d.tick()          # 16:00, 5.5 of 9.5 hours left
        self.assertNotIn("reminder", self.kinds(tid))
        self.go(hours=1); self.d.tick(); self.d.tick()
        self.assertEqual(self.kinds(tid).count("reminder"), 1)
        self.go(hours=18, minutes=59); self.d.tick()
        self.assertEqual(self.status(tid), "resolved")
        self.go(minutes=1); self.d.tick(); self.d.tick()
        t = self.d.ticket(tid)
        self.assertEqual((t["status"], t["rating"], "auto_closed" in t["flags"]), ("closed", None, True))
        self.assertEqual(self.kinds(tid).count("closed"), 1)

    def test_answer_in_time_or_reopen_stops_it(self):
        a, b = self.solved(), self.solved()
        self.d.act(self.staff[0], a, "confirm", {"rating": 4})
        self.d.act(self.staff[0], b, "reopen", {"note": "아직"})
        self.go(hours=30); self.d.tick()
        self.assertEqual((self.status(a), self.d.ticket(a)["rating"], self.status(b)), ("closed", 4, "in_progress"))

    def test_reopen_for_seven_days_and_credit_once(self):
        tid = self.solved()
        self.go(hours=25); self.d.tick()
        points = self.d.user(self.who["id"])["points"]
        self.go(days=6)
        self.assertTrue(self.d.view(self.d.ticket(tid), self.staff[0], detail=True)["can_reopen"])
        self.d.act(self.staff[0], tid, "reopen", {"note": "다시 안 됩니다"})
        s = self.d.sla(self.d.ticket(tid))
        self.assertFalse(s["breached"]); self.assertLess(s["used"], 0.01)
        self.d.act(self.who, tid, "resolve", {"solution": "다시 처리했습니다"})
        self.d.act(self.staff[0], tid, "confirm", {"rating": 5})
        self.assertEqual(self.d.user(self.who["id"])["points"], points)
        self.go(days=8)
        with self.assertRaises(Invalid):
            self.d.act(self.staff[0], tid, "reopen", {"note": "너무 늦음"})

    def test_unanswered_hold_completes_without_credit(self):
        tid = self.d.create(self.staff[0], "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)
        tech = self.d.user(self.d.ticket(tid)["assignee_id"])
        self.d.act(tech, tid, "start")
        self.d.act(tech, tid, "hold", {"note": "화면을 보내 주세요"})
        done = self.d.performance(tech["id"], iso(self.clock.t - timedelta(days=1)))["resolved"]
        self.go(hours=71); self.d.tick()
        self.assertEqual(self.status(tid), "on_hold")
        self.go(hours=1); self.d.tick()
        self.assertEqual(self.status(tid), "closed")
        self.assertEqual(self.d.user(tech["id"])["points"], tech["points"])
        self.assertEqual(self.d.performance(tech["id"], iso(self.clock.t - timedelta(days=9)))["resolved"], done)

    def test_policy_change_keeps_promised_deadline(self):
        self.d.update_settings(self.gm, {"confirm_days": 3})
        a = self.solved()
        self.d.update_settings(self.gm, {"confirm_days": 1})
        b = self.solved()
        self.go(hours=24); self.d.tick()
        self.assertEqual((self.status(a), self.status(b)), ("resolved", "closed"))
        for bad in ({"confirm_days": 0}, {"confirm_days": "1"}, {"hold_days": 1.5}, {"incident_min": 1}, {"draft_min": True}):
            with self.assertRaises(Invalid):
                self.d.update_settings(self.gm, bad)

    def test_tickets_solved_before_this_rule_get_full_time(self):
        tid = self.solved()
        self.d.store.update("tickets", tid, confirm_due=None)
        self.go(days=30); self.d.tick()
        self.assertEqual(self.status(tid), "resolved")
        self.go(hours=24); self.d.tick()
        self.assertEqual(self.status(tid), "closed")


class Weekends(Waiting):
    """2026-12-04 is a Friday."""
    at = staticmethod(lambda day, h, m=0: datetime(2026, 12, day, h, m, tzinfo=KST))

    def test_counts_office_hours_only(self):
        for start, hours, end in (((3, 10), 4, (3, 14)), ((3, 15), 4, (4, 9, 30)), ((3, 15), 9.5, (4, 15)), ((3, 8), 9.5, (3, 17, 30)),
                                  ((3, 7), 1, (3, 9)), ((3, 17, 30), 1, (4, 9)), ((3, 22), 9.5, (4, 17, 30)), ((4, 15), 9.5, (7, 15)),
                                  ((5, 9), 1, (7, 9)), ((6, 23, 59), 1, (7, 9)), ((4, 12), 95, (18, 12))):
            got = add_work_hours(self.at(*start), hours)
            self.assertEqual(got, self.at(*end), (start, hours))
            self.assertEqual(work_time(self.at(*start), got), timedelta(hours=hours))
        self.assertEqual(work_time(self.at(4, 17, 30), self.at(7, 8)), timedelta(0))
        self.assertEqual([is_working(self.at(4, *t)) for t in ((7, 59), (8, 0), (17, 29), (17, 30))], [False, True, True, False])
        self.assertEqual((next_working(self.at(4, 18)), next_working(self.at(4, 9))), (self.at(7, 8), self.at(4, 9)))

    def test_uses_korean_hours_with_a_utc_clock(self):
        friday_utc = datetime.fromisoformat("2026-12-04T16:00:00+00:00")   # Saturday 01:00 in Korea
        self.assertEqual(add_work_hours(friday_utc, 1), self.at(7, 9))

    def test_friday_evening_waits_until_monday_evening(self):
        self.clock.t = self.at(4, 18)
        tid = self.solved()
        for when in (self.at(5, 18), self.at(6, 23), self.at(7, 7, 59), self.at(7, 12)):
            self.clock.t = when; self.d.tick()
            self.assertEqual(self.status(tid), "resolved")
            self.assertNotIn("reminder", self.kinds(tid))
        self.clock.t = self.at(7, 13); self.d.tick()
        note = next(e["text"] for e in self.d.events(tid) if e["kind"] == "reminder")
        self.assertIn("12월 7일 17:30까지", note)
        self.clock.t = self.at(7, 17, 29); self.d.tick()
        self.assertEqual(self.status(tid), "resolved")
        self.clock.t = self.at(7, 17, 30); self.d.tick()
        self.assertEqual(self.status(tid), "closed")

    def test_hold_skips_the_weekend_too(self):
        self.clock.t = self.at(4, 12)
        tid = self.d.create(self.staff[0], "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)
        tech = self.d.user(self.d.ticket(tid)["assignee_id"])
        self.d.act(tech, tid, "start"); self.d.act(tech, tid, "hold", {"note": "화면을 보내 주세요"})
        self.assertEqual(datetime.fromisoformat(self.d.ticket(tid)["hold_due"]), self.at(9, 12))


class OfficeHours(Waiting):
    """Target times: P1 around the clock, the others 08:00-17:30."""
    at = staticmethod(Weekends.at)

    def due(self, tid):
        return datetime.fromisoformat(self.d.ticket(tid)["due"])

    def vpn(self, affected=1):
        if affected > 1:
            return self.d.create(self.staff[0], "전사 VPN 장애로 전원 접속 불가", "모든 사람이 업무를 못 합니다", 3, affected)
        return self.d.create(self.staff[0], "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)   # P3: 8 hours

    def test_night_counts_for_urgent_only(self):
        self.clock.t = self.at(4, 22)     # Friday night
        s, b = self.vpn(200), self.vpn()
        self.assertEqual((self.d.ticket(s)["rank"], self.d.ticket(b)["rank"]), ("S", "B"))
        self.assertEqual((self.due(s), self.due(b)), (self.at(4, 23), self.at(7, 16)))
        self.clock.t = self.at(5, 12); self.d.tick()
        self.assertIn("sla_breach", self.kinds(s)); self.assertNotIn("sla_warning", self.kinds(b))
        x, y = self.d.sla(self.d.ticket(s)), self.d.sla(self.d.ticket(b))
        self.assertEqual((x["left"], x["breached"], x["running"]), (-13 * 3600, True, True))
        self.assertEqual((y["left"], y["used"], y["breached"], y["running"]), (8 * 3600, 0, False, False))
        self.clock.t = self.at(7, 16, 30); self.d.tick()
        y = self.d.sla(self.d.ticket(b))
        self.assertEqual((y["left"], y["breached"], y["running"]), (-1800, True, True))
        self.assertEqual(self.kinds(b).count("sla_breach"), 1)

    def test_preview_says_when_work_starts(self):
        self.clock.t = self.at(4, 22)
        self.assertEqual(datetime.fromisoformat(self.d.preview("VPN 접속이 안 됩니다", "재택", 3, 1)["starts"]), self.at(7, 8))
        self.assertIsNone(self.d.preview("전사 VPN 장애로 전원 접속 불가", "모든 사람이 업무를 못 합니다", 3, 200)["starts"])
        self.clock.t = self.at(4, 10)
        self.assertIsNone(self.d.preview("VPN 접속이 안 됩니다", "재택", 3, 1)["starts"])

    def test_priority_change_switches_the_clock(self):
        self.clock.t = self.at(4, 17)
        tid = self.vpn()
        self.d.reclassify(self.gm, tid, "network", "S", "")
        self.assertEqual(self.due(tid), self.at(4, 18))
        self.d.reclassify(self.gm, tid, "network", "A", "")
        self.assertEqual(self.due(tid), self.at(7, 11, 30))

    def test_day_off_moves_target_except_urgent(self):
        self.clock.t = self.at(24, 16)
        b, s = self.vpn(), self.vpn(200)
        before = self.due(s)
        self.d.add_holidays(self.gm, "2026-12-25", None, "성탄절")
        self.assertEqual((self.due(b), self.due(s)), (self.at(28, 14, 30), before))
        self.assertEqual(self.due(self.vpn()), self.at(28, 14, 30))

    def test_average_time_leaves_out_the_night(self):
        self.d.store.x("update tickets set status='closed', assignee_id=null")
        self.clock.t = self.at(3, 17)
        tid = self.vpn(); tech = self.d.user(self.d.ticket(tid)["assignee_id"])
        self.d.act(tech, tid, "start")
        self.clock.t = self.at(4, 9)
        self.d.act(tech, tid, "resolve", {"solution": "처리했습니다"})
        p = self.d.performance(tech["id"], iso(self.at(1, 0)))
        self.assertEqual((p["avg_hours"], p["sla_rate"]), (1.5, 1.0))

    def test_older_data_changes_once_and_only_gets_later(self):
        self.clock.t = self.at(3, 17)
        b, s = self.vpn(), self.vpn(200)
        st, day = self.d.store, self.due(s)
        st.x("delete from settings where key in ('office_hours','confirm_days','hold_days')")
        st.put_setting("confirm_hours", 48); st.put_setting("hold_hours", 72)
        st.update("tickets", b, due=iso(self.at(4, 1)), flags=["breach", "vip", "warn"])
        self.clock.t = self.at(4, 8, 30)
        d = Desk(st, self.clock)
        self.assertEqual((self.due(b), self.due(s)), (self.at(4, 15, 30), day))
        self.assertEqual(self.d.ticket(b)["flags"], ["vip"])
        self.assertEqual((d.settings()["confirm_days"], d.settings()["hold_days"], st.setting("confirm_hours")), (2, 3, None))
        st.update("tickets", b, due=iso(self.at(4, 9)))
        Desk(st, self.clock)
        self.assertEqual(self.due(b), self.at(4, 9))


class Holidays(Waiting):
    """2026-12-24 is a Thursday, 12-25 a Friday."""
    at = staticmethod(Weekends.at)

    def setUp(self):
        super().setUp()
        self.d.store.x("update tickets set status='closed', assignee_id=null")   # seeded at the real time: would count as moved

    def due(self, tid, col="confirm_due"):
        return datetime.fromisoformat(self.d.ticket(tid)[col])

    def test_day_off_moves_new_and_waiting_deadlines(self):
        self.clock.t = self.at(24, 15)
        a = self.solved()
        self.assertEqual(self.due(a), self.at(25, 15))
        self.assertEqual(self.d.add_holidays(self.gm, "2026-12-25", None, "성탄절")["moved"], 1)
        b = self.solved()
        self.assertEqual((self.due(a), self.due(b)), (self.at(28, 15), self.at(28, 15)))
        self.clock.t = self.at(25, 16); self.d.tick()
        self.assertEqual(self.status(a), "resolved")
        self.assertNotIn("reminder", self.kinds(a))
        self.clock.t = self.at(28, 15); self.d.tick()
        self.assertEqual((self.status(a), self.status(b)), ("closed", "closed"))

    def test_registering_twice_or_irrelevant_days_moves_nothing(self):
        self.clock.t = self.at(24, 15)
        tid = self.solved()
        self.d.add_holidays(self.gm, "2026-12-25", None, "성탄절")
        self.assertEqual(self.d.add_holidays(self.gm, "2026-12-25", None, "크리스마스")["moved"], 0)
        self.assertEqual(self.d.add_holidays(self.gm, "2026-12-26", None, "토요일")["moved"], 0)
        self.assertEqual(self.d.add_holidays(self.gm, "2026-12-30", None, "나중")["moved"], 0)
        self.assertEqual(self.due(tid), self.at(28, 15))
        self.assertEqual([h["name"] for h in self.d.holidays(self.tech)], ["크리스마스", "토요일", "나중"])

    def test_range_during_the_day_off_and_hold(self):
        self.clock.t = self.at(24, 12)
        tid = self.d.create(self.staff[0], "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)
        tech = self.d.user(self.d.ticket(tid)["assignee_id"])
        self.d.act(tech, tid, "start"); self.d.act(tech, tid, "hold", {"note": "화면을 보내 주세요"})
        self.assertEqual(self.due(tid, "hold_due"), self.at(29, 12))
        self.assertEqual(len(self.d.add_holidays(self.gm, "2026-12-24", "2026-12-28", "연말 휴무")["items"]), 5)
        # three working days, none of them used yet, now start on the 29th
        self.assertEqual(self.due(tid, "hold_due"), self.at(31, 17, 30))

    def test_removing_keeps_promised_deadlines(self):
        self.clock.t = self.at(24, 15)
        self.d.add_holidays(self.gm, "2026-12-25", None, "성탄절")
        a = self.solved()
        self.assertEqual(self.d.remove_holiday(self.gm, "2026-12-25")["items"], [])
        self.assertEqual((self.due(a), self.due(self.solved())), (self.at(28, 15), self.at(25, 15)))

    def test_roles_and_bad_input(self):
        self.clock.t = self.at(24, 15)
        for u in (self.tech, self.staff[0]):
            with self.assertRaises(Denied):
                self.d.add_holidays(u, "2026-12-25", None, "성탄절")
            with self.assertRaises(Denied):
                self.d.remove_holiday(u, "2026-12-25")
        for bad in (("2026-12-23", None, "지남"), ("2026-12-32", None, "없는 날"), ("", None, "빈 날"), (None, None, "없음"), (20261225, None, "숫자"),
                    ("2026-12-25", "2026-12-24", "거꾸로"), ("2026-12-25", "2027-02-01", "너무 김"), ("2030-01-01", None, "너무 멂"),
                    ("2026-12-25", None, " "), ("2026-12-25", None, "가" * 41)):
            with self.assertRaises(Invalid, msg=str(bad)):
                self.d.add_holidays(self.gm, *bad)
        with self.assertRaises(Invalid):
            self.d.remove_holiday(self.gm, "2026-12-25")
        self.assertEqual(self.d.holidays(self.gm), [])


class Drafts(Base):
    TEXTS = [("프린터 용지가 걸렸어요", "3층 프린터에 용지가 걸려 출력이 안 됩니다"), ("프린터 용지 걸림", "프린터 출력 중 용지가 걸렸습니다"),
             ("프린터 출력이 안 돼요", "용지가 걸렸다고 프린터에 나옵니다")]
    FIXES = ["원인: 급지함 용지 과다\n조치: 뒷면 덮개를 열어 용지를 뺍니다\n용지함을 다시 끼웁니다",
             "뒷면 덮개를 열어 용지를 뺍니다\n시험 출력을 합니다", "1. 뒷면 덮개를 열어 용지를 뺍니다\n2. 용지함을 다시 끼웁니다"]

    def solve(self, n=3):
        out = []
        for i in range(n):
            tid = self.d.create(self.staff[i], *self.TEXTS[i], 1, 1)
            self.d.assign(tid, self.tech["id"], "admin", "시험")
            self.d.act(self.tech, tid, "start")
            self.d.act(self.tech, tid, "resolve", {"solution": self.FIXES[i]})
            out.append(tid)
        return out

    def drafts(self):
        return [g for g in self.d.guide_proposals(self.gm) if g["sources"]]

    def test_draft_waits_for_approval_and_is_made_once(self):
        ids = self.solve()
        self.assertEqual(self.d.find_drafts(self.gm)["created"], 1)
        g = self.drafts()[0]
        self.assertEqual((g["sources"], g["status"], g["author"]), (ids, "pending", None))
        self.assertEqual(g["steps"][0], "뒷면 덮개를 열어 용지를 뺍니다")
        self.assertFalse([s for s in g["steps"] if "원인" in s or s.startswith("1.")])
        self.assertEqual(len(g["steps"]), 3)
        self.assertNotIn(g["id"], [x["id"] for x in self.d.guides(limit=200)])
        self.assertEqual(self.d.find_drafts(self.gm)["created"], 0)
        self.d.review_guide(self.gm, g["id"], False, note="필요 없음")
        self.assertEqual(self.d.find_drafts(self.gm)["created"], 0)

    def test_not_enough_or_already_covered(self):
        self.solve(2)
        self.assertEqual(self.d.find_drafts(self.gm)["created"], 0)
        self.d.propose_guide(self.gm, "hardware", "프린터 용지가 걸렸을 때", ["덮개를 엽니다"])
        tid = self.d.create(self.staff[2], *self.TEXTS[2], 1, 1)
        self.d.assign(tid, self.tech["id"], "admin", "시험")
        self.d.act(self.tech, tid, "start"); self.d.act(self.tech, tid, "resolve", {"solution": self.FIXES[2]})
        self.assertEqual(self.d.find_drafts(self.gm)["created"], 0)

    def test_one_outage_is_one_occurrence(self):
        ids = simulate_outage(self.d, self.gm)
        iid = self.d.group(self.gm, ids, "메일 장애", self.tech["id"])["id"]
        self.d.incident_act(self.tech, iid, "start", {})
        self.d.incident_act(self.tech, iid, "resolve", {"solution": "메일 서버를 재시작했습니다"})
        self.assertEqual(self.d.find_drafts(self.gm)["created"], 0)

    def test_weekly_and_off_switch(self):
        self.d.tick()
        self.solve()
        self.go(days=6); self.d.tick()
        self.assertEqual(self.drafts(), [])
        self.d.update_settings(self.gm, {"draft_auto": False})
        self.go(days=2); self.d.tick()
        self.assertEqual(self.drafts(), [])
        self.d.update_settings(self.gm, {"draft_auto": True})
        self.d.tick()
        self.assertEqual(len(self.drafts()), 1)
        with self.assertRaises(Denied):
            self.d.find_drafts(self.tech)

    def test_grouping_600_reports_is_quick(self):
        words = ["프린터", "모니터", "키보드", "와이파이", "메일", "위키", "계정", "빌드", "마이크", "폴더"]
        rows = [{"text": f"{words[i % 10]} {words[(i * 7) % 9]} 문제 {words[(i * 3) % 10]} 화면이 이상합니다"} for i in range(600)]
        t = time.perf_counter()
        similar.groups(rows, 3)
        self.assertLess(time.perf_counter() - t, 5)


class Races(Base):
    def test_watcher_and_requester_do_not_both_complete(self):
        tid = self.d.create(self.staff[0], "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)
        tech = self.d.user(self.d.ticket(tid)["assignee_id"])
        self.d.act(tech, tid, "start"); self.d.act(tech, tid, "resolve", {"solution": "처리했습니다"})
        self.go(hours=25)

        def confirm():
            try:
                self.d.act(self.staff[0], tid, "confirm", {"rating": 5})
            except Invalid:
                pass
        jobs = [threading.Thread(target=f) for f in (self.d.tick, confirm, self.d.tick)]
        [j.start() for j in jobs]; [j.join() for j in jobs]
        self.assertEqual(self.kinds(tid).count("closed"), 1)


if __name__ == "__main__":
    unittest.main()
