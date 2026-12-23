"""Core rules: triage, scoring, rewards, AI dispatch and admin control."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from itoc.core import assign, career, triage
from itoc.core.desk import Denied, Desk, Invalid
from itoc.core.seed import seed, simulate
from itoc.core.store import Store


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t


def fresh():
    tmp = tempfile.mkdtemp(prefix="itoc-test-")
    clock = Clock()
    d = Desk(Store(Path(tmp) / "t.sqlite3"), clock)
    seed(d)
    return d, clock


def who(d, login):
    return d.store.one("select * from users where login=?", (login,))


class Triage(unittest.TestCase):
    def setUp(self):
        self.m = triage.Model.trained()

    def test_categories(self):
        cases = {
            "VPN 연결이 계속 실패합니다 재택": "network",
            "포토샵 라이선스 활성화 오류": "software",
            "팀 전체 Git push가 거부됩니다 LFS 용량 초과": "devenv",
            "테스트폰 대여 요청 안드로이드": "devkit",
            "피싱 메일 링크를 눌렀습니다": "security",
            "수상한 메일 첨부파일을 열었어요": "security",
            "피싱 메일이 온 것 같아요": "security",
            "이상한 메일이 왔어요 링크가 있어요": "security",
            "메일 비밀번호를 잊었어요": "account",
            "메일이 안 보내져요 아웃룩에서 전송이 실패합니다": "software",
            "비밀번호를 잊어서 로그인이 안 돼요": "account",
            "모니터가 인식이 안 돼요": "hardware",
        }
        for text, cat in cases.items():
            self.assertEqual(self.m.classify(text).category, cat, text)

    def test_company_wide_outage_is_urgent(self):
        for text, want in (("전사 서버 장애로 전원 접속 불가", "S"), ("회사 전체 인터넷이 안 됩니다", "S"), ("전 직원 메일이 안 됩니다", "S"),
                           ("전사 공지 메일 문구 문의", "A"), ("방송 송전사 연락 불가", "B"), ("컴퓨터 전원이 안 됩니다", "B"), ("VPN 접속이 안 됩니다", "B")):
            self.assertEqual(triage.rank(text, "network", 1, 1)[0], want, text)

    def test_power_is_not_everyone(self):
        """'전원' is usually electric power; the affected-people choice says how many."""
        for text in ("노트북 전원이 안 켜져요", "모니터 전원 불량", "PC 전원이 꺼집니다"):
            self.assertEqual(triage.rank(text, "hardware", 3, 1)[0], "B", text)
            self.assertEqual(triage.rank(text, "hardware", 1, 1)[0], "C", text)
            self.assertEqual(triage.rank(text, "hardware", 3, 5)[0], "A", text)
        rank, why = triage.rank("노트북 전원이 안 켜져요", "hardware", 3, 1)
        self.assertFalse([w for w in why if "여러 사람" in w])
        self.assertEqual(triage.rank("팀 전원 접속 불가", "network", 3, 20)[0], "S")

    def test_vague_text_has_low_confidence(self):
        c = self.m.classify("뭔가 이상해요")
        self.assertLess(c.confidence, 0.45)

    def test_endings_are_not_evidence(self):
        self.assertNotIn("니다", triage.tokens("됩니다 합니다 했습니다"))

    def test_rank_rules(self):
        self.assertEqual(triage.rank("마우스가 조금 느려요", "hardware", 1, 1)[0], "C")
        self.assertEqual(triage.rank("빌드 실패", "devenv", 3, 1)[0], "B")
        self.assertEqual(triage.rank("팀 전체 빌드 실패", "devenv", 3, 12)[0], "A")
        self.assertEqual(triage.rank("라이브 서버 접속 불가", "network", 3, 30)[0], "S")
        # '드라이브' must not count as '라이브'
        self.assertEqual(triage.rank("공유 드라이브 권한 요청", "account", 1, 1)[0], "C")
        self.assertIn(triage.rank("계정 도용이 의심됩니다", "account", 1, 1)[0], ("A", "S"))


class Scoring(unittest.TestCase):
    def tech(self, **k):
        base = dict(id=1, name="가", skills={"network": 5}, xp=1000, on_shift=1, max_load=4, open=0,
                    closed_by_cat={}, closed_total=0, today=0)
        return {**base, **k}

    def test_eligibility(self):
        cands = assign.score([
            self.tech(id=1, name="근무외", on_shift=0),
            self.tech(id=2, name="만석", open=4),
            self.tech(id=3, name="신입", xp=0),
            self.tech(id=4, name="무관", skills={"hardware": 5}),
            self.tech(id=5, name="적임"),
        ], "network", "S")
        self.assertEqual(cands[0].name, "적임")
        self.assertEqual(cands[1].name, "만석")   # P1 does not wait for room
        self.assertEqual([c.eligible for c in cands], [True, True, False, False, False])
        for rank in "ABC":
            self.assertFalse(assign.score([self.tech(open=4)], "network", rank)[0].eligible, rank)

    def test_weights_change_order(self):
        techs = [self.tech(id=1, name="숙련", skills={"network": 5}, open=3),
                 self.tech(id=2, name="한가", skills={"network": 2}, open=0)]
        self.assertEqual(assign.score(techs, "network", "C")[0].name, "숙련")
        w = {"skill": 0.05, "load": 0.9, "level": 0, "history": 0, "fairness": 0}
        self.assertEqual(assign.score(techs, "network", "C", w)[0].name, "한가")


class Career(unittest.TestCase):
    def test_stage(self):
        self.assertEqual(career.stage(0), 1)
        self.assertEqual(career.stage(50), 2)
        self.assertEqual(career.MIN_STAGE["S"], 5)

    def test_no_game_words_in_labels(self):
        words = ("퀘스트", "XP", "Lv.", "길드", "토벌", "공략", "의뢰인", "기사")
        texts = [*triage.RANKS.values(), *triage.RANK_HINT.values(), *assign.FACTOR_LABELS.values()]
        for w in words:
            self.assertFalse([t for t in texts if w in t], w)


class Dispatch(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.emp, self.gm = who(self.d, "minjun"), who(self.d, "gm")

    def test_auto_assigns_best_tech_with_reasons(self):
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택에서 VPN 인증 단계에서 실패합니다", 3, 1)
        t = self.d.ticket(tid)
        self.assertEqual(t["ai"]["decision"], "auto")
        self.assertEqual(t["assignee_id"], who(self.d, "taeho")["id"])
        self.assertEqual(t["assigned_by"], "ai")
        self.assertTrue(t["ai"]["candidates"][0]["reasons"])

    def test_low_confidence_goes_to_review(self):
        tid = self.d.create(self.emp, "뭔가 이상해요", "그냥 좀 이상합니다", 1, 1)
        t = self.d.ticket(tid)
        self.assertEqual((t["status"], t["ai"]["decision"]), ("new", "review"))
        self.d.approve(self.gm, tid, t["ai"]["suggested"])
        t2 = self.d.ticket(tid)
        self.assertEqual((t2["assigned_by"], t2["assignee_id"]), ("admin_approved", t["ai"]["suggested"]))

    def waiting(self):
        tid = self.d.create(self.emp, "뭔가 이상해요", "그냥 좀 이상합니다", 1, 1)
        return tid, self.d.ticket(tid)["ai"]["suggested"]

    def refused(self, tid, seen, words):
        with self.assertRaises(Invalid) as e:
            self.d.approve(self.gm, tid, seen)
        self.assertIn(words, str(e.exception))

    def test_approve_refuses_a_changed_suggestion(self):
        tid, seen = self.waiting()
        self.d.store.update("users", seen, on_shift=0)
        self.d.dispatch(tid, "admin")
        new = self.d.ticket(tid)["ai"]["suggested"]
        self.assertNotEqual(new, seen)
        self.refused(tid, seen, "추천이 바뀌었습니다")
        self.assertEqual((self.d.ticket(tid)["status"], self.d.ticket(tid)["assignee_id"]), ("new", None))
        self.d.approve(self.gm, tid, new)
        self.assertEqual(self.d.ticket(tid)["assignee_id"], new)

    def test_approve_does_not_replace_another_admins_choice(self):
        tid, seen = self.waiting()
        other = next(u["id"] for u in self.d.users("tech") if u["id"] != seen)
        self.d.override(self.gm, tid, other, "직접 지정")
        self.refused(tid, seen, "이미 처리된")
        self.assertEqual(self.d.ticket(tid)["assignee_id"], other)

    def test_approve_does_not_give_work_to_someone_who_left(self):
        tid, seen = self.waiting()
        self.d.update_tech(self.gm, seen, {"on_shift": False})
        self.refused(tid, seen, "근무를 마쳐")
        t = self.d.ticket(tid)
        self.assertIsNone(t["assignee_id"])
        self.assertNotEqual(t["ai"]["suggested"], seen)   # a fresh suggestion is ready

    def test_approve_needs_to_say_who(self):
        tid, seen = self.waiting()
        for bad in (None, str(seen), True, 0):
            self.refused(tid, bad, "추천")
        self.assertEqual(self.d.ticket(tid)["status"], "new")

    def test_urgent_is_never_held_back(self):
        taeho = who(self.d, "taeho")["id"]
        self.d.store.update("users", taeho, max_load=0)   # full
        self.d.update_settings(self.gm, {"threshold": 0.95, "policies": {"security": "review"}})
        new = lambda title, body, urgency: self.d.ticket(self.d.create(self.emp, title, body, urgency, 1))
        t = new("서버가 완전히 다운되고 외부 공격", "해킹 의심", 3)
        self.assertEqual((t["rank"], t["category"]), ("S", "security"))
        self.assertLess(t["ai"]["classification"]["confidence"], 0.95)
        self.assertEqual((t["ai"]["decision"], t["assignee_id"], t["assigned_by"]), ("auto", taeho, "ai"))
        self.assertIn("긴급", t["ai"]["why"])
        # anything below P1 still waits
        t = new("뭔가 이상해요", "그냥 좀 이상합니다", 1)
        self.assertEqual((t["ai"]["decision"], t["assignee_id"]), ("review", None))
        # the admin's own switches still hold P1
        urgent = ("서버가 완전히 다운되고 외부 공격", "해킹 의심", 3)
        for patch, back, want in (({"review_ranks": ["S"]}, {"review_ranks": []}, "review"),
                                  ({"policies": {"security": "manual"}}, {"policies": {"security": "auto"}}, "manual"),
                                  ({"ai_enabled": False}, {"ai_enabled": True}, "paused")):
            self.d.update_settings(self.gm, patch)
            t = new(*urgent)
            self.assertEqual((t["ai"]["decision"], t["assignee_id"]), (want, None))
            self.d.update_settings(self.gm, back)
        # nobody on shift: an admin has to decide
        self.d.store.update("users", taeho, on_shift=0)
        self.assertEqual(new(*urgent)["ai"]["decision"], "review")

    def test_kill_switch_and_policies(self):
        self.d.update_settings(self.gm, {"ai_enabled": False})
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택 VPN 실패", 3, 1)
        self.assertEqual(self.d.ticket(tid)["ai"]["decision"], "paused")
        self.assertIsNone(self.d.ticket(tid)["assignee_id"])
        self.d.update_settings(self.gm, {"ai_enabled": True, "policies": {"network": "manual"}})
        tid = self.d.create(self.emp, "와이파이가 끊겨요", "사내 무선이 자주 끊깁니다", 2, 1)
        self.assertEqual(self.d.ticket(tid)["ai"]["decision"], "manual")
        self.d.update_settings(self.gm, {"policies": {"network": "review"}})
        self.assertEqual(self.d.redispatch(self.gm, tid), "review")
        rank = self.d.ticket(tid)["rank"]
        self.d.update_settings(self.gm, {"policies": {"network": "auto"}, "review_ranks": [rank]})
        self.assertEqual(self.d.redispatch(self.gm, tid), "review")

    def test_override_needs_reason_and_is_recorded(self):
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택 VPN 실패", 3, 1)
        junseo = who(self.d, "junseo")["id"]
        with self.assertRaises(Invalid):
            self.d.override(self.gm, tid, junseo, "")
        self.d.override(self.gm, tid, junseo, "지난주 같은 건 처리")
        t = self.d.ticket(tid)
        self.assertEqual((t["assignee_id"], t["assigned_by"]), (junseo, "admin"))
        self.assertEqual(self.d.overview(self.gm)["accuracy"]["overrides"], 1)

    def test_correction_teaches_model(self):
        before = self.d.model_info().get("correction", 0)
        tid = self.d.create(self.emp, "뭔가 이상해요", "그냥 좀 이상합니다", 1, 1)
        self.d.reclassify(self.gm, tid, "software", "C", "프로그램 문제였음")
        self.assertEqual(self.d.model_info()["correction"], before + 1)
        self.assertEqual(self.d.ticket(tid)["category"], "software")

    def test_finished_work_keeps_its_target(self):
        t = self.d.store.one("select * from tickets where status='closed' and assignee_id is not null limit 1")
        tech = self.d.user(t["assignee_id"])
        with self.assertRaises(Invalid):
            self.d.reclassify(tech, t["id"], t["category"], "C" if t["rank"] != "C" else "B", "")
        self.assertEqual(self.d.ticket(t["id"])["due"], t["due"])
        with self.assertRaises(Invalid):
            self.d.reclassify(tech, 10**6, "network", "B", "")

    def test_roles(self):
        tech = who(self.d, "yuna")
        with self.assertRaises(Denied):
            self.d.update_settings(tech, {"ai_enabled": False})
        with self.assertRaises(Denied):
            self.d.create(tech, "제목입니다", "내용", 1, 1)
        with self.assertRaises(Denied):
            self.d.overview(self.emp)
        with self.assertRaises(Denied):
            self.d.update_tech(tech, who(self.d, "taeho")["id"], {"on_shift": False})
        with self.assertRaises(Denied):
            self.d.list(self.emp, "board")
        with self.assertRaises(Denied):
            simulate(self.d, tech, 1)

    def test_employee_sees_only_own(self):
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택 VPN 실패", 3, 1)
        other = who(self.d, "seoyeon")
        with self.assertRaises(Invalid):
            self.d.act(other, tid, "comment", {"text": "안녕"})
        view = self.d.view(self.d.ticket(tid), self.emp, detail=True)
        self.assertNotIn("candidates", view["ai"])

    def test_off_shift_hands_off(self):
        taeho = who(self.d, "taeho")
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택 VPN 실패", 3, 1)
        self.assertEqual(self.d.ticket(tid)["assignee_id"], taeho["id"])
        self.d.update_tech(taeho, taeho["id"], {"on_shift": False})
        t = self.d.ticket(tid)
        self.assertNotEqual(t["assignee_id"], taeho["id"])


class QuestFlow(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.emp = who(self.d, "minjun")

    def test_full_flow(self):
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택에서 VPN 인증 실패합니다", 3, 1)
        tech = self.d.user(self.d.ticket(tid)["assignee_id"])
        pts0 = tech["points"]
        with self.assertRaises(Invalid):
            self.d.act(self.emp, tid, "start")
        self.d.act(tech, tid, "start")
        self.d.act(tech, tid, "hold", {"note": "오류 화면을 보내 주세요"})
        self.d.act(self.emp, tid, "comment", {"text": "보냈습니다"})
        self.assertEqual(self.d.ticket(tid)["status"], "in_progress")
        self.d.act(tech, tid, "resolve", {"solution": "인증서를 다시 발급했습니다.\nVPN 재접속", "guide": True})
        self.d.act(self.emp, tid, "reopen", {"note": "아직 안 돼요"})
        self.d.act(tech, tid, "resolve", {"solution": "OTP 시간을 맞췄습니다."})
        self.clock.t += timedelta(minutes=30)
        self.d.act(self.emp, tid, "confirm", {"rating": 5})
        t = self.d.ticket(tid)
        self.assertEqual((t["status"], t["reopen_count"], t["rating"]), ("closed", 1, 5))
        self.assertEqual(self.d.user(tech["id"])["points"], pts0 + career.POINTS[t["rank"]])
        self.assertTrue(self.d.store.one("select 1 from guides where ticket_id=?", (tid,)))
        perf = self.d.my_stats(tech)["month"]
        self.assertGreaterEqual(perf["resolved"], 1)
        self.assertEqual(perf["reopened"], 1)

    def test_sla_flags_once(self):
        tid = self.d.create(self.emp, "VPN 접속이 안 됩니다", "재택 VPN 실패", 3, 1)  # B: 8h
        self.clock.t += timedelta(hours=20, minutes=45)   # noon to 08:45: 6 h 15 min of office hours
        self.d.tick(); self.d.tick()
        self.clock.t += timedelta(hours=2)
        self.d.tick()
        kinds = [e["kind"] for e in self.d.events(tid)]
        self.assertEqual((kinds.count("sla_warning"), kinds.count("sla_breach")), (1, 1))

    def test_guide_helped_counts_once_per_person(self):
        g = self.d.guides()[0]
        self.d.self_fixed(self.emp, g["id"])
        self.d.self_fixed(self.emp, g["id"])
        after = self.d.store.one("select uses from guides where id=?", (g["id"],))["uses"]
        self.assertEqual(after, g["uses"] + 1)

    def test_input_checks(self):
        for args in (("x", "", 1, 1), ("제목", "a" * 5000, 1, 1), ("제목", "", 9, 1), ("제목", "", 1, 0), ("제\x00목", "", 1, 1)):
            with self.assertRaises(Invalid):
                self.d.create(self.emp, *args)


if __name__ == "__main__":
    unittest.main()


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


class Photos(unittest.TestCase):
    def setUp(self):
        self.d, _ = fresh()
        self.emp = who(self.d, "minjun")
        self.tid = self.d.create(self.emp, "모니터가 안 켜져요", "전원 불빛만 깜빡입니다", 3, 1)

    def test_attach_and_read(self):
        aid = self.d.attach(self.emp, self.tid, "../../etc/passwd", JPEG)
        path, mime = self.d.photo(self.emp, aid)
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(path.parent, self.d.photo_dir)
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        a = self.d.attachments(self.tid)[0]
        self.assertNotIn("/", a["name"])
        self.assertIn("photo", [e["kind"] for e in self.d.events(self.tid)])
        tech = self.d.user(self.d.ticket(self.tid)["assignee_id"])
        self.d.attach(tech, self.tid, "조치 후.png", PNG)
        self.assertEqual(len(self.d.attachments(self.tid)), 2)

    def test_rejects(self):
        with self.assertRaises(Invalid):
            self.d.attach(self.emp, self.tid, "x.jpg", b"<svg onload=alert(1)>")
        with self.assertRaises(Invalid):
            self.d.attach(self.emp, self.tid, "x.jpg", b"")
        with self.assertRaises(Invalid):
            self.d.attach(self.emp, self.tid, "x.jpg", JPEG + b"0" * (9 * 1024 * 1024))
        other = who(self.d, "seoyeon")
        with self.assertRaises(Invalid):
            self.d.attach(other, self.tid, "x.jpg", JPEG)
        aid = self.d.attach(self.emp, self.tid, "a.jpg", JPEG)
        with self.assertRaises(Invalid):
            self.d.photo(other, aid)
        free_tech = next(u for u in self.d.users("tech") if u["id"] != self.d.ticket(self.tid)["assignee_id"])
        with self.assertRaises(Denied):
            self.d.attach(free_tech, self.tid, "x.jpg", JPEG)
        for _ in range(7):
            self.d.attach(self.emp, self.tid, "a.jpg", JPEG)
        with self.assertRaises(Invalid):
            self.d.attach(self.emp, self.tid, "a.jpg", JPEG)


class Chat(unittest.TestCase):
    def setUp(self):
        self.d, self.clock = fresh()
        self.emp, self.tech, self.gm = who(self.d, "minjun"), who(self.d, "taeho"), who(self.d, "gm")
        self.d.store.x("delete from messages")   # start from an empty room, not the demo talk
        self.d.store.x("delete from chat_reads")

    def test_staff_only(self):
        with self.assertRaises(Denied):
            self.d.chat(self.emp)
        with self.assertRaises(Denied):
            self.d.chat_send(self.emp, "안녕하세요")
        self.assertEqual(self.d.chat_unread(self.emp), 0)

    def test_send_read_and_unread(self):
        m = self.d.chat_send(self.tech, "  VPN 장비 재부팅합니다  ")
        self.assertEqual(m["body"], "VPN 장비 재부팅합니다")
        self.assertEqual(m["user"]["name"], self.tech["name"])
        self.assertEqual(self.d.chat_unread(self.tech), 0)       # own message is read
        self.assertEqual(self.d.chat_unread(self.gm), 1)
        items = self.d.chat(self.gm)["items"]
        self.assertEqual([x["id"] for x in items], [m["id"]])
        self.assertEqual(self.d.chat(self.gm, after=m["id"])["items"], [])
        self.d.chat_mark(self.gm, m["id"])
        self.assertEqual(self.d.chat_unread(self.gm), 0)
        self.d.chat_mark(self.gm, 0)                               # never moves back
        self.assertEqual(self.d.chat_unread(self.gm), 0)
        self.d.chat_mark(self.gm, 10 ** 9)                         # clamped to the newest
        self.assertEqual(self.d.chat_last_read(self.gm), m["id"])

    def test_ticket_share_and_checks(self):
        tid = self.d.create(self.emp, "모니터가 안 켜져요", "전원 불빛만 깜빡입니다", 1, 1)
        m = self.d.chat_send(self.gm, "", tid)
        self.assertEqual(m["ticket"]["id"], tid)
        self.assertIn("status_label", m["ticket"])
        for body, t in (("", None), ("   ", None), ("x" * 2001, None), ("확인", 999999), ("확인", "abc")):
            with self.assertRaises(Invalid):
                self.d.chat_send(self.gm, body, t)

    def test_p1_and_breach_post_to_room(self):
        tid = self.d.create(self.emp, "전사 VPN 장애로 전원 접속 불가", "모든 사람이 업무를 못 합니다", 3, 200)
        self.assertEqual(self.d.ticket(tid)["rank"], "S")
        sys = [x for x in self.d.chat(self.gm)["items"] if x["user"] is None]
        self.assertEqual(len(sys), 1)
        self.assertEqual(sys[0]["ticket"]["id"], tid)
        self.clock.t += timedelta(hours=30)
        self.d.tick()
        self.d.tick()
        sys = [x for x in self.d.chat(self.gm)["items"] if x["user"] is None]
        self.assertTrue(any("목표 시간" in x["body"] for x in sys))
        self.assertEqual(sum("목표 시간" in x["body"] for x in sys), len({x["ticket"]["id"] for x in sys if "목표 시간" in x["body"]}))

    def test_paging(self):
        ids = [self.d.chat_send(self.tech, f"메시지 {i}")["id"] for i in range(Desk.CHAT_PAGE + 5)]
        page = self.d.chat(self.gm)
        self.assertEqual(len(page["items"]), Desk.CHAT_PAGE)
        self.assertTrue(page["more"])
        older = self.d.chat(self.gm, before=page["items"][0]["id"])
        self.assertEqual([x["id"] for x in older["items"]], ids[:5])
        self.assertFalse(older["more"])
