"""API boundary: launch token, session, CSRF header, roles, headers."""
import re
import tempfile
import unittest
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)
from fastapi.testclient import TestClient  # noqa: E402

from itoc.api.app import create_app  # noqa: E402

H = {"X-ITOC": "1"}


class Api(unittest.TestCase):
    def setUp(self):
        self.app = create_app(tempfile.mkdtemp(prefix="itoc-test-"), token="launch", ticker=False)
        self.c = TestClient(self.app)

    def enter(self):
        r = self.c.get("/enter/launch", follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("httponly", r.headers["set-cookie"].lower())
        self.assertIn("samesite=strict", r.headers["set-cookie"].lower())

    def as_(self, login):
        uid = next(u["id"] for u in self.app.state.desk.users() if u["login"] == login)
        self.assertEqual(self.c.post("/api/session/persona", json={"user_id": uid}, headers=H).status_code, 200)

    def test_locked_without_token(self):
        self.assertEqual(self.c.get("/api/session").status_code, 401)
        self.assertEqual(self.c.get("/enter/wrong").status_code, 401)

    def test_csrf_header_and_origin(self):
        self.enter()
        self.assertEqual(self.c.post("/api/session/persona", json={"user_id": 1}).status_code, 403)
        r = self.c.post("/api/session/persona", json={"user_id": 1}, headers={**H, "Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)

    def test_requester_does_not_see_staff_notes(self):
        self.enter()
        self.as_("minjun")
        t = self.c.post("/api/tickets", json={"title": "프린터가 안 됩니다", "body": "인쇄가 되지 않습니다"}, headers=H).json()
        desk = self.app.state.desk
        other = next(u for u in desk.users("tech") if u["id"] != (t["assignee"] or {}).get("id"))
        url = f"/api/tickets/{t['id']}"
        self.as_("gm")
        self.assertEqual(self.c.post(url + "/assign", json={"user_id": other["id"], "reason": "내부 메모 하나"}, headers=H).status_code, 200)
        new = "A" if t["rank"] != "A" else "B"
        self.c.post(url + "/classify", json={"category": t["category"], "rank": new, "reason": "내부 메모 둘"}, headers=H)
        self.assertIn("내부 메모 하나", self.c.get(url).text)
        self.as_("minjun")
        r = self.c.get(url)
        self.assertNotIn("내부 메모", r.text)
        self.assertTrue(all(e["data"] == {} for e in r.json()["events"]))
        kinds = [e["kind"] for e in r.json()["events"]]
        self.assertIn("assigned", kinds)
        self.assertNotIn("override", kinds)

    def test_own_list_stays_short(self):
        self.enter()
        self.as_("minjun")
        desk = self.app.state.desk
        me = next(u for u in desk.users() if u["login"] == "minjun")
        old = desk.store.one("select * from tickets where status='closed' limit 1")
        old.pop("id")
        for _ in range(12):
            desk.store.insert("tickets", **{**old, "requester_id": me["id"]})
        mine = desk.store.q("select id, status from tickets where requester_id=? order by id desc", (me["id"],))
        d = self.c.get("/api/tickets?scope=mine").json()
        done = [t["id"] for t in mine if t["status"] == "closed"]
        self.assertEqual(d["closed"], len(done))
        self.assertEqual([t["id"] for t in d["items"] if t["status"] == "closed"], done[:5])
        self.assertEqual([t["id"] for t in d["items"] if t["status"] != "closed"], [t["id"] for t in mine if t["status"] != "closed"])

    def test_script_files_are_kept_or_missing(self):
        r = self.c.get("/assets/index-old.js")
        self.assertEqual(r.status_code, 404)
        self.assertIn("json", r.headers["content-type"])
        name = re.search(r"/assets/[^\"]+\.js", self.c.get("/").text)[0]
        self.assertIn("immutable", self.c.get(name).headers["cache-control"])
        self.assertEqual(self.c.get("/").headers["cache-control"], "no-cache")

    def test_approve_carries_the_person_seen(self):
        self.enter()
        self.as_("minjun")
        t = self.c.post("/api/tickets", json={"title": "뭔가 이상해요", "body": "그냥 좀 이상합니다"}, headers=H).json()
        url = f"/api/tickets/{t['id']}/approve"
        self.assertEqual(self.c.post(url, json={"user_id": 1}, headers=H).status_code, 403)
        self.as_("gm")
        seen = self.app.state.desk.ticket(t["id"])["ai"]["suggested"]
        self.assertEqual(self.c.post(url, headers=H).status_code, 400)   # a page from before this rule
        self.assertEqual(self.c.post(url, json={"user_id": seen + 1000}, headers=H).status_code, 400)
        r = self.c.post(url, json={"user_id": seen}, headers=H)
        self.assertEqual((r.status_code, r.json()["assignee"]["id"]), (200, seen))

    def test_not_a_number_is_refused(self):
        self.enter()
        self.as_("gm")
        head = {**H, "Content-Type": "application/json"}
        for body in ('{"weights": {"skill": NaN}}', '{"threshold": NaN}'):
            self.assertEqual(self.c.patch("/api/admin/settings", content=body, headers=head).status_code, 400, body)
        self.assertEqual(self.c.get("/api/admin/overview").status_code, 200)

    def test_incident_and_draft_roles(self):
        self.enter()
        self.as_("gm")
        ids = self.c.post("/api/admin/simulate", json={"outage": True}, headers=H).json()["created"]
        lead = next(u["id"] for u in self.app.state.desk.users("tech"))
        body = {"ticket_ids": ids, "title": "메일 장애", "lead_id": lead}
        self.assertEqual(len(self.c.get("/api/admin/overview").json()["suggested"]), 1)
        self.as_("minjun")
        for url in ("/api/incidents", "/api/incidents/rule-out", "/api/guides/drafts"):
            self.assertEqual(self.c.post(url, json=body, headers=H).status_code, 403, url)
        self.assertEqual(self.c.get("/api/incidents").status_code, 403)
        self.as_("gm")
        self.assertEqual(self.c.post("/api/incidents", json=body).status_code, 403)  # no CSRF header
        iid = self.c.post("/api/incidents", json=body, headers=H).json()["id"]
        self.assertEqual(self.c.get("/api/admin/overview").json()["incidents"][0]["count"], 3)
        self.assertEqual(self.c.post("/api/guides/drafts", headers=H).json(), {"created": 0})
        self.as_("minjun")
        self.assertEqual(self.c.get(f"/api/incidents/{iid}").status_code, 403)
        self.assertEqual(self.c.post(f"/api/incidents/{iid}/action", json={"action": "undo"}, headers=H).status_code, 403)

    def test_holiday_roles(self):
        from datetime import datetime, timedelta, timezone
        day = (datetime.now(timezone.utc) + timedelta(days=20)).date().isoformat()
        body = {"first": day, "name": "창립기념일"}
        self.enter()
        for login in ("minjun", "taeho"):
            self.as_(login)
            self.assertEqual(self.c.post("/api/holidays", json=body, headers=H).status_code, 403)
        self.as_("gm")
        self.assertEqual(self.c.post("/api/holidays", json=body).status_code, 403)  # no CSRF header
        self.assertEqual(self.c.post("/api/holidays", json=body, headers=H).status_code, 200)
        self.assertEqual(self.c.get("/api/holidays").json()["items"], [{"day": day, "name": "창립기념일"}])
        self.assertEqual(self.c.post(f"/api/holidays/{day}/remove", headers=H).json()["items"], [])

    def test_duty_roles(self):
        self.enter()
        yuna = next(u["id"] for u in self.app.state.desk.users() if u["login"] == "yuna")
        for login, mine in (("minjun", 403), ("yuna", 200)):
            self.as_(login)
            self.assertEqual(self.c.get("/api/duty/mine").status_code, mine)
            self.assertEqual(self.c.get("/api/duty").status_code, 403)
            for url in ("/api/duty", "/api/duty/fill", "/api/duty/clear"):
                self.assertEqual(self.c.post(url, json={"user_ids": [yuna]}, headers=H).status_code, 403, url)
        self.as_("gm")
        self.assertEqual(self.c.post("/api/duty/fill", json={"user_ids": [yuna]}).status_code, 403)  # no CSRF header
        r = self.c.post("/api/duty/fill", json={"user_ids": [yuna]}, headers=H).json()
        self.assertEqual(r["filled"], 28)
        self.assertNotIn("phone", r["techs"][0])
        day = r["items"][3]["day"]
        self.assertIsNone(self.c.post("/api/duty", json={"day": day, "user_id": None}, headers=H).json()["items"][3]["user_id"])

    def test_guide_approval_roles(self):
        self.enter()
        body = {"category": "network", "title": "VPN 재접속", "steps": ["앱을 껐다 켭니다"]}
        self.as_("taeho")
        self.assertEqual(self.c.post("/api/guides", json=body).status_code, 403)  # no CSRF header
        gid = self.c.post("/api/guides", json=body, headers=H).json()["id"]
        yes = {"approve": True, **body}
        self.assertEqual(self.c.post(f"/api/guides/{gid}/review", json=yes, headers=H).status_code, 403)
        emp = next(u["login"] for u in self.app.state.desk.users("employee"))
        self.as_(emp)
        self.assertEqual(self.c.get("/api/guides/proposals").status_code, 403)
        self.assertEqual(self.c.post("/api/guides", json=body, headers=H).status_code, 403)
        self.assertNotIn(gid, [g["id"] for g in self.c.get("/api/guides").json()["items"]])
        self.as_("gm")
        self.assertEqual(self.c.get("/api/chat/unread").json()["guides"], 1)
        self.assertEqual(self.c.post(f"/api/guides/{gid}/review", json=yes, headers=H).status_code, 200)
        self.assertEqual(self.c.post(f"/api/guides/{gid}/review", json=yes, headers=H).status_code, 400)
        edit = {**body, "title": "VPN 다시 접속"}
        self.assertEqual(self.c.post(f"/api/guides/{gid}/edit", json=edit, headers=H).status_code, 200)
        self.assertEqual(self.c.post(f"/api/guides/{gid}/archive", json={"archived": True}, headers=H).status_code, 200)
        self.assertEqual([g["title"] for g in self.c.get("/api/guides/archived").json()["items"]], ["VPN 다시 접속"])
        self.assertEqual(self.c.post(f"/api/guides/{gid}/archive", json={"archived": False}, headers=H).status_code, 200)
        self.as_(emp)
        self.assertEqual(self.c.get("/api/guides/archived").status_code, 403)
        self.assertEqual(self.c.post(f"/api/guides/{gid}/archive", json={"archived": True}, headers=H).status_code, 403)
        self.assertIn(gid, [g["id"] for g in self.c.get("/api/guides").json()["items"]])

    def test_chat_for_staff_only(self):
        self.enter()
        self.as_("minjun")
        self.assertEqual(self.c.get("/api/chat").status_code, 403)
        self.assertEqual(self.c.get("/api/chat/unread").json()["n"], 0)
        self.as_("taeho")
        self.assertEqual(self.c.post("/api/chat", json={"body": "점검 들어갑니다"}).status_code, 403)   # no CSRF header
        r = self.c.post("/api/chat", json={"body": "<b>점검</b> 들어갑니다"}, headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["body"], "<b>점검</b> 들어갑니다")   # stored as text, rendered as text
        self.assertEqual(self.c.post("/api/chat", json={"body": ""}, headers=H).status_code, 400)
        self.as_("gm")
        self.assertGreaterEqual(self.c.get("/api/chat/unread").json()["n"], 1)
        mid = self.c.get("/api/chat").json()["items"][-1]["id"]
        self.assertEqual(self.c.post("/api/chat/read", json={"last_id": mid}, headers=H).status_code, 200)
        self.assertEqual(self.c.get("/api/chat/unread").json()["n"], 0)

    def test_roles_enforced_on_server(self):
        self.enter()
        self.as_("minjun")
        self.assertEqual(self.c.get("/api/admin/overview").status_code, 403)
        self.assertEqual(self.c.patch("/api/admin/settings", json={"ai_enabled": False}, headers=H).status_code, 403)
        self.assertEqual(self.c.get("/api/tickets?scope=board").status_code, 403)
        r = self.c.post("/api/tickets", json={"title": "VPN 안 됨", "body": "재택 VPN 실패", "urgency": 3}, headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("candidates", r.json()["ai"])
        self.as_("gm")
        o = self.c.get("/api/admin/overview").json()
        self.assertIn("feed", o)
        self.assertEqual(self.c.patch("/api/admin/settings", json={"threshold": 2}, headers=H).status_code, 400)

    def test_photo_upload_and_access(self):
        self.enter()
        self.as_("minjun")
        t = self.c.post("/api/tickets", json={"title": "모니터 안 켜짐", "body": "전원 불빛만 깜빡임"}, headers=H).json()
        jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 100
        r = self.c.post(f"/api/tickets/{t['id']}/attachments", content=jpeg,
                        headers={**H, "Content-Type": "image/jpeg", "X-Filename": "%EC%82%AC%EC%A7%84.jpg"})
        self.assertEqual(r.status_code, 200)
        aid = r.json()["id"]
        self.assertEqual(r.json()["ticket"]["attachments"][0]["name"], "사진.jpg")
        g = self.c.get(f"/api/attachments/{aid}")
        self.assertEqual((g.status_code, g.headers["content-type"], g.content), (200, "image/jpeg", jpeg))
        self.assertEqual(g.headers["x-content-type-options"], "nosniff")
        self.assertEqual(self.c.post(f"/api/tickets/{t['id']}/attachments", content=jpeg).status_code, 403)
        bad = self.c.post(f"/api/tickets/{t['id']}/attachments", content=b"<html>", headers=H)
        self.assertEqual(bad.status_code, 400)
        self.as_("seoyeon")
        self.assertEqual(self.c.get(f"/api/attachments/{aid}").status_code, 400)

    def test_security_headers(self):
        self.enter()
        r = self.c.get("/api/meta")
        self.assertIn("default-src 'self'", r.headers["content-security-policy"])
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(r.headers["x-frame-options"], "DENY")

    def test_no_path_escape(self):
        r = self.c.get("/..%2F..%2Fitoc%2Fapi%2Fapp.py")
        self.assertNotIn(b"create_app", r.content)


if __name__ == "__main__":
    unittest.main()
