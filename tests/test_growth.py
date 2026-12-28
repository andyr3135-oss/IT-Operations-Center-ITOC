"""Engineer growth: starting level, credits, skills used in assignment, badges."""
import unittest
from datetime import timedelta

from itoc.core import career
from itoc.core.desk import Denied, Desk, Invalid
from itoc.core.seed import showcase
from itoc.core.triage import CATEGORIES
from tests.test_core import fresh, who


class Growth(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.gm, self.emp = who(self.d, "gm"), who(self.d, "minjun")

    def ticket(self, tech, category="network", rank="B"):
        tid = self.d.create(self.emp, "VPN 연결이 안 됩니다", "재택에서 접속이 실패합니다.", 2, 1)
        self.d.store.update("tickets", tid, category=category, rank=rank, assignee_id=tech["id"], status="in_progress")
        return tid

    def finish(self, tid, rating=5):
        t = self.d.ticket(tid)
        self.d.act(self.d.user(t["assignee_id"]), tid, "resolve", {"solution": "설정을 고쳤습니다."})
        self.d.act(self.emp, tid, "confirm", {"rating": rating})

    def new(self, name="김새내", **skills):
        return self.d.user(self.d.add_tech(self.gm, name, "", skills or None)["id"])

    def step(self, u, c="network"):
        return next(t for t in self.d.tech_stats() if t["id"] == u["id"])["skills"][c]

    def test_new_engineer_starts_at_the_basics(self):
        g = self.d.growth(self.new())
        self.assertEqual((g["level"], g["points"]), (1, 0))
        self.assertEqual({s["step"] for s in g["skills"]}, {1})
        self.assertFalse(any(b["tier"] for b in g["badges"]))

    def test_more_skills_start_higher(self):
        levels = [self.d.growth(self.new(f"담당{i}", **s))["level"] for i, s in enumerate(
            ({}, {"network": 3}, {"network": 5}, {"network": 5, "security": 5}, {c: 5 for c in CATEGORIES}))]
        self.assertEqual(levels, sorted(set(levels)))
        self.assertGreaterEqual(levels[3], career.MIN_STAGE["S"])

    def test_work_raises_level_and_only_that_category(self):
        u = self.new()
        for i in range(3):
            self.assertEqual(self.step(u), 1)
            self.finish(self.ticket(u))
        self.assertEqual((self.step(u), self.step(u, "hardware")), (2, 1))
        self.assertEqual(self.d.growth(u)["level"], career.stage(300))

    def test_not_handled_stays_not_handled(self):
        u = self.new(network=0)
        for _ in range(4):
            self.finish(self.ticket(u))
        self.assertEqual(self.step(u), 0)
        self.d.update_tech(self.gm, u["id"], {"skills": {"network": 1}})
        self.assertEqual(self.step(u), 2)   # the work done counts once they take the category

    def test_reopening_takes_the_credit_back(self):
        u = self.new()
        tid = self.ticket(u)
        self.finish(tid)
        self.assertEqual(self.d.growth(u)["points"], 100)
        self.d.act(self.emp, tid, "reopen", {"note": "다시 안 됩니다."})
        g = self.d.growth(u)
        self.assertEqual((g["points"], g["skills"][0]["have"], g["badges"][0]["earned"]), (0, 0, None))
        self.finish(tid)
        self.assertEqual(self.d.growth(u)["points"], 100)

    def test_credit_goes_to_who_solved_it(self):
        a, b = self.new("담당가"), self.new("담당나")
        tid = self.ticket(a)
        self.finish(tid)
        self.d.act(self.emp, tid, "reopen", {"note": "다시 안 됩니다."})
        self.d.store.update("tickets", tid, assignee_id=b["id"])
        self.finish(tid)
        self.assertEqual([self.d.user(x["id"])["points"] for x in (a, b)], [0, 100])

    def test_one_outage_counts_once(self):
        u = self.new()
        ids = [self.ticket(u) for _ in range(3)]
        iid = self.d.store.insert("incidents", title="VPN 장애", category="network", status="resolved", lead_id=u["id"], created="2026-12-01T03:00:00+00:00", created_by=self.gm["id"])
        for tid in ids:
            self.d.store.update("tickets", tid, incident_id=iid, status="resolved", resolved="2026-12-01T03:30:00+00:00")
            self.d.act(self.emp, tid, "confirm", {"rating": 5})
        g = self.d.growth(u)
        self.assertEqual(g["points"], 100)
        self.assertTrue(next(b for b in g["badges"] if b["id"] == "outage")["earned"])

    def badge(self, u, i):
        return next(b for b in self.d.growth(u)["badges"] if b["id"] == i)

    def test_badges_rise_through_the_tiers(self):
        u = self.new()
        self.assertEqual([self.badge(u, "solve")[k] for k in ("tier", "have", "next", "earned")], [0, 0, 1, None])
        ids = []
        for n in range(1, 11):
            ids.append(self.ticket(u))
            self.finish(ids[-1])
            self.clock.t += timedelta(minutes=1)
            b = self.badge(u, "solve")
            self.assertEqual((b["tier"], b["next"]), (1, 10) if n < 10 else (2, 50))
        self.assertEqual(self.badge(u, "trusted")["tier"], 2)
        self.assertEqual(b["earned"], self.d.store.one("select at from credits where ticket_id=?", (ids[-1],))["at"])
        self.d.act(self.emp, ids[-1], "reopen", {"note": "다시 안 됩니다."})
        self.assertEqual(self.badge(u, "solve")["tier"], 1)

    def test_every_tier_can_be_reached(self):
        for i, *_, goals in career.BADGES:
            self.assertEqual(len(goals), len(career.TIERS), i)
            self.assertEqual(list(goals), sorted(set(goals)), i)
        u = self.new()
        for c in CATEGORIES:
            self.finish(self.ticket(u, c))
        b = self.badge(u, "broad")   # the last tier is every category there is
        self.assertEqual((b["tier"], b["next"]), (6, None))

    def test_example_screens(self):
        showcase(self.d)
        showcase(self.d)   # a second start adds nothing
        for login, tier in (("taeho", 3), ("junseo", 2)):
            u = who(self.d, login)
            self.assertEqual({b["id"]: b["tier"] for b in self.d.growth(u)["badges"]}, {b[0]: tier for b in career.BADGES}, login)
            earned = self.d.store.one("select sum(points) n from credits where user_id=?", (u["id"],))["n"]
            self.assertEqual(self.d.gained(u["id"])[u["id"]] and sum(self.d.gained(u["id"])[u["id"]].values()), earned)

    def test_changing_start_keeps_earned_work(self):
        u = self.new()
        self.finish(self.ticket(u))
        self.d.update_tech(self.gm, u["id"], {"skills": {"security": 5}})
        self.assertEqual(self.d.user(u["id"])["points"], 600)
        self.d.update_tech(self.gm, u["id"], {"skills": {"security": 5}})   # saved again: nothing added
        self.d.update_tech(self.gm, u["id"], {"skills": {"security": 1}})
        self.assertEqual(self.d.user(u["id"])["points"], 100)

    def test_who_may_and_bad_input(self):
        tech = who(self.d, "taeho")
        with self.assertRaises(Denied):
            self.d.add_tech(tech, "누군가")
        with self.assertRaises(Denied):
            self.d.update_tech(tech, tech["id"], {"skills": {"network": 5}})
        with self.assertRaises(Denied):
            self.d.growth(self.emp)
        for name, skills in (("", None), ("가" * 21, None), ("강태호", None), (None, None), ("김하나", {"network": 6}),
                             ("김하나", {"network": True}), ("김하나", {"x": 1}), ("김하나", {c: 0 for c in CATEGORIES}), ("김하나", [1])):
            with self.assertRaises(Invalid, msg=(name, skills)):
                self.d.add_tech(self.gm, name, "", skills)

    def test_database_from_before(self):
        before = {u["id"]: u["points"] for u in self.d.users("tech")}
        want = self.d.gained()
        self.assertTrue(want)
        self.d.store.x("delete from credits")
        self.d.store.x("delete from settings where key='growth_ready'")
        again = Desk(self.d.store, self.clock)
        self.assertEqual({u["id"]: u["points"] for u in again.users("tech")}, before)
        self.assertEqual(again.gained(), want)


if __name__ == "__main__":
    unittest.main()
