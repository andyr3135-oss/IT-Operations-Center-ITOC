"""Alerts that leave the app: a team messenger webhook and text messages.

Alerts are written to an outbox next to the ticket change and sent by a
background thread, so a slow or broken provider never slows ITOC down.
The webhook address and the SMS keys are secrets: they live in notify.json
(readable by the owner only), never in the database, a log or a response.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .base import KST, OPEN, Invalid, iso, next_working, parse
from .triage import CODES, RANKS

KINDS = {"urgent": "긴급 접수", "breach": "목표 시간 초과", "outage": "장애 의심", "solved": "해결 확인 요청",
         "question": "담당자 질문", "test": "시험"}
RETRY = (10, 60, 300, 900, 1800)      # seconds before each new try
EXPIRE = timedelta(hours=12)          # an alert this late only confuses
SOLAPI = "https://api.solapi.com/messages/v4/send-many/detail"
SMS_BYTES = 90
TIMEOUT = 10


class Failed(Exception):
    """A send that did not work. The text is shown to admins: no address, no key."""

    def __init__(self, text, retry=False, after=0):
        super().__init__(text)
        self.retry, self.after = retry, after


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def post(url: str, body: dict, headers: dict | None = None):
    """POST JSON; returns (status, text, retry-after seconds). Follows no redirect."""
    req = urllib.request.Request(url, json.dumps(body, ensure_ascii=False).encode(), method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "ITOC", **(headers or {})})
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(req, timeout=TIMEOUT) as r:
            return r.status, r.read(65536).decode("utf-8", "replace"), 0
    except urllib.error.HTTPError as e:
        raw = e.headers.get("Retry-After") or e.headers.get("x-retry-after") or ""
        after = float(raw) if re.fullmatch(r"\d+(\.\d+)?", raw) else 0
        return e.code, e.read(65536).decode("utf-8", "replace"), after
    except (OSError, ValueError) as e:      # the message could contain the address
        raise Failed("연결하지 못했습니다.", retry=True) from e


def messenger_kind(url) -> str:
    """Which messenger a webhook address belongs to. Anything else is refused,
    so this server cannot be pointed at other machines."""
    try:
        u = urlsplit(url.strip()) if isinstance(url, str) and len(url) <= 2000 else None
        port = u.port if u else None
    except ValueError:
        u = None
    host = (u.hostname or "").lower() if u else ""
    if u and u.scheme == "https" and not u.username and not u.password and port in (None, 443) and not re.search(r"\s", url.strip()):
        if host == "hooks.slack.com" and u.path.startswith("/services/"):
            return "slack"
        if host in ("discord.com", "discordapp.com") and u.path.startswith("/api/webhooks/"):
            return "discord"
        if host.endswith((".environment.api.powerplatform.com", ".logic.azure.com")):
            return "teams"
        if host.endswith(".webhook.office.com") or host == "outlook.office.com":
            raise Invalid("종료된 Teams 커넥터 주소입니다. Teams의 Workflows에서 새 웹훅을 만들어 주세요.")
    raise Invalid("Slack, Discord, Teams(Workflows)의 https 웹훅 주소만 쓸 수 있습니다.")


LABEL = {"slack": "Slack", "discord": "Discord", "teams": "Teams"}


def messenger_body(kind, text):
    if kind == "slack":
        return {"text": text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")}
    if kind == "discord":
        return {"content": text[:1900], "allowed_mentions": {"parse": []}}
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.2",
        "body": [{"type": "TextBlock", "text": line, "wrap": True} for line in text.split("\n")]}}]}


def size(s):
    return len(s.encode("cp949", "ignore"))


def fit(before, title, after="", limit=SMS_BYTES):
    """One short text message: the title gives way, the rest always fits."""
    clean = lambda s: s.encode("cp949", "ignore").decode("cp949")   # noqa: E731 - emoji cannot be sent
    before, title, after = clean(before), " ".join(clean(title).split()), clean(after)
    room = limit - size(before) - size(after)
    if size(title) > room:
        while title and size(title) > room - 2:
            title = title[:-1]
        title = title.rstrip() + ".."
    return before + title + after


def solapi_auth(key, secret, now=None, salt=None):
    date = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    salt = salt or secrets.token_hex(16)
    sign = hmac.new(secret.encode(), (date + salt).encode(), hashlib.sha256).hexdigest()
    return f"HMAC-SHA256 apiKey={key}, date={date}, salt={salt}, signature={sign}"


def clean_phone(p):
    n = re.sub(r"[\s-]", "", p) if isinstance(p, str) else ""
    if not re.fullmatch(r"01[016789]\d{7,8}", n):
        raise Invalid("휴대폰 번호를 확인해 주세요. 예: 010-1234-5678")
    return n


def mask(p):
    return f"{p[:3]}-****-{p[-4:]}" if p else ""


class Notifier:
    def __init__(self, desk, path: Path, http=post):
        self.desk, self.path, self.http = desk, Path(path), http
        self.wake = {"messenger": threading.Event(), "sms": threading.Event()}
        self.busy = {"messenger": threading.Lock(), "sms": threading.Lock()}
        try:
            self.conf = json.loads(self.path.read_text())
        except FileNotFoundError:
            self.conf = {}
        except (OSError, ValueError):
            print("ITOC: 알림 설정 파일을 읽지 못해 외부 알림을 끕니다.", file=sys.stderr)
            self.conf = {}

    # -- settings (admin) ---------------------------------------------------
    def _save(self, **patch):
        conf = {k: v for k, v in {**self.conf, **patch}.items() if v}
        tmp = self.path.with_name(self.path.name + ".new")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(conf, f)
        os.replace(tmp, self.path)
        self.conf = conf

    def set_messenger(self, user, url):
        self.desk.require(user, "admin")
        with self.desk.lock:
            if url:
                kind = messenger_kind(url)
                self._save(messenger={"kind": kind, "url": url.strip()})
            else:
                self._save(messenger=None)
            self.desk.audit(user, None, "notify_messenger", LABEL[kind] if url else "해제")
        return self.view(user)

    def set_sms(self, user, key, secret, sender):
        self.desk.require(user, "admin")
        with self.desk.lock:
            if key or secret or sender:
                if not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9]{8,64}", x.strip()) for x in (key, secret)):
                    raise Invalid("API Key와 API Secret을 확인해 주세요.")
                number = re.sub(r"[\s-]", "", sender) if isinstance(sender, str) else ""
                if not re.fullmatch(r"\d{8,12}", number):
                    raise Invalid("발신번호는 SOLAPI에 등록한 번호를 숫자로 적어 주세요.")
                self._save(sms={"key": key.strip(), "secret": secret.strip(), "sender": number})
            else:
                self._save(sms=None)
            self.desk.audit(user, None, "notify_sms", "연결" if self.conf.get("sms") else "해제")
        return self.view(user)

    def set_phone(self, user, uid, phone):
        self.desk.require(user, "admin")
        target = self.desk.user(uid) if isinstance(uid, int) else None
        if not target:
            raise Invalid("사람을 골라 주세요.")
        self.desk.store.update("users", uid, phone=clean_phone(phone) if phone else "")
        self.desk.audit(user, None, "notify_phone", f"{target['name']} {'등록' if phone else '삭제'}")
        return self.view(user)

    def view(self, user):
        self.desk.require(user, "admin")
        m, s = self.conf.get("messenger"), self.conf.get("sms")
        people = self.desk.people()
        rows = self.desk.store.q("select * from outbox order by id desc limit 20")
        return {
            "messenger": {"label": LABEL[m["kind"]]} if m else None,
            "sms": {"sender": "*" * (len(s["sender"]) - 4) + s["sender"][-4:]} if s else None,
            "people": [{**self.desk.public(u), "phone": mask(u["phone"])} for u in
                       sorted(self.desk.users(), key=lambda u: (("admin", "tech", "employee").index(u["role"]), u["name"]))],
            "requester": self.desk.settings()["sms_requester"],
            "recent": [{"id": r["id"], "channel": r["channel"], "kind": KINDS[r["kind"]], "ticket_id": r["ticket_id"], "status": r["status"],
                        "error": r["error"], "at": r["sent"] or r["created"], "after": r["after"],
                        "to": people[r["user_id"]]["name"] if r["user_id"] in people else None} for r in rows]}

    def health(self):
        since = iso(self.desk.now() - timedelta(hours=24))
        staff = self.desk.store.one("select count(*) n from users where role!='employee' and phone!=''")["n"]
        return {"ready": bool(self.conf.get("messenger") or self.conf.get("sms") and staff),
                "failed": self.desk.store.one("select count(*) n from outbox where status='failed' and created>=?", (since,))["n"]}

    # -- what is sent to whom -----------------------------------------------
    def alert(self, kind, t):
        who = self.desk.user(t["assignee_id"]) if t["assignee_id"] else None
        no, title = f"#{t['id']:04d}", " ".join(t["title"].split())
        lead = f"담당 {who['name']}" if who else "담당자 없음"
        if kind in ("solved", "question"):
            person = self.desk.user(t["requester_id"])
            if not self.desk.settings()["sms_requester"] or not person["phone"]:
                return
            if kind == "solved":
                d = parse(t["confirm_due"]).astimezone(KST)
                text = fit(f"[PIOC] {no} ", title, f" 해결. {d.month}/{d.day} {d:%H:%M}까지 확인이 없으면 자동 완료")
            else:
                text = fit(f"[PIOC] {no} ", title, " 담당자가 질문했습니다. 앱에서 답해 주세요")
            # not at night: the deadline does not run then either
            self._put("sms", kind, text, t["id"], person["id"], next_working(self.desk.now(), self.desk.days_off()))
            return
        head = {"urgent": "[긴급 접수]", "breach": "[목표 시간 초과]", "outage": "[장애 의심] 비슷한 요청이 몰렸습니다."}[kind]
        lines = [f"{head} {CODES[t['rank']]} {RANKS[t['rank']]} {no}", title, lead]
        if kind == "urgent":
            lines.append(f"목표 {parse(t['due']).astimezone(KST):%H:%M}까지")
        self._put("messenger", kind, "\n".join(lines), t["id"])
        if t["rank"] == "S" and kind in ("urgent", "breach"):
            staff = [u for u in self.desk.users() if u["role"] != "employee"]
            to = [u for u in staff if u["phone"] and (u["role"] == "admin" or not who or u["id"] == who["id"])]
            if not to:      # the people responsible have no number: better anyone than no one
                to = [u for u in staff if u["phone"]]
            for u in to:
                self._put("sms", kind, fit(f"[PIOC {'긴급' if kind == 'urgent' else '긴급 초과'}] {no} ", title, f" {lead}"), t["id"], u["id"])

    def _put(self, channel, kind, text, tid=None, uid=None, after=None):
        if not self.conf.get(channel):
            return
        now = self.desk.now()
        self.desk.store.insert("outbox", channel=channel, kind=kind, text=text, ticket_id=tid, user_id=uid, created=iso(now),
                               after=iso(max(after or now, now)), status="waiting", tries=0, error="")
        self.wake[channel].set()

    # -- sending ------------------------------------------------------------
    def _send(self, channel, text, uid):
        c = self.conf.get(channel)
        if not c:
            raise Failed("연결이 해제되었습니다.")
        if channel == "messenger":
            code, body, after = self.http(c["url"], messenger_body(c["kind"], text))
            if not 200 <= code < 300:
                raise Failed(f"{LABEL[c['kind']]} 응답 {code}", code == 429 or code >= 500, after)
            return
        u = self.desk.user(uid)
        if not u or not u["phone"]:
            raise Failed("받는 번호가 없습니다.")
        msg = {"to": u["phone"], "from": c["sender"], "text": text, "type": "SMS", "autoTypeDetect": False}
        code, body, after = self.http(SOLAPI, {"messages": [msg]}, {"Authorization": solapi_auth(c["key"], c["secret"])})
        try:
            d = json.loads(body)
        except ValueError:
            d = {}
        d = d if isinstance(d, dict) else {}
        if not 200 <= code < 300:
            name = str(d.get("errorCode") or "")
            raise Failed(f"SOLAPI 응답 {code}" + (f" {name}" if re.fullmatch(r"[A-Za-z]{1,60}", name) else ""), code == 429 or code >= 500, after)
        bad = d.get("failedMessageList")
        if bad:
            why = str(bad[0].get("statusCode") or "") if isinstance(bad, list) and isinstance(bad[0], dict) else ""
            raise Failed("SOLAPI가 접수를 거부했습니다." + (f" 코드 {why}" if re.fullmatch(r"\w{1,20}", why) else ""))

    def _outdated(self, r):
        t = self.desk.ticket(r["ticket_id"]) if r["ticket_id"] else None
        if not t:
            return False
        want = {"solved": ("resolved",), "question": ("on_hold",)}.get(r["kind"], OPEN)
        return t["status"] not in want

    def flush(self, channel):
        """Send what is due on one channel. Returns how many rows were handled."""
        store, n = self.desk.store, 0
        with self.busy[channel]:
            for r in store.q("select * from outbox where status='waiting' and channel=? and after<=? order by id limit 50", (channel, iso(self.desk.now()))):
                n += 1
                now = self.desk.now()
                if self._outdated(r):
                    store.update("outbox", r["id"], status="skipped", error="이미 처리된 요청입니다.")
                elif now - max(parse(r["created"]), parse(r["after"])) > EXPIRE:
                    store.update("outbox", r["id"], status="failed", error="너무 늦어 보내지 않았습니다.")
                else:
                    try:
                        self._send(channel, r["text"], r["user_id"])
                    except Failed as e:
                        tries = r["tries"] + 1
                        if e.retry and tries <= len(RETRY):
                            wait = max(RETRY[tries - 1], min(e.after, 3600))
                            store.update("outbox", r["id"], tries=tries, error=str(e), after=iso(self.desk.now() + timedelta(seconds=wait)))
                        else:
                            store.update("outbox", r["id"], status="failed", tries=tries, error=str(e))
                    else:
                        store.update("outbox", r["id"], status="sent", tries=r["tries"] + 1, sent=iso(self.desk.now()), error="")
        return n

    def test(self, user, channel, uid=None):
        """Send one test now and say what happened."""
        self.desk.require(user, "admin")
        if channel not in self.wake or not self.conf.get(channel):
            raise Invalid("먼저 연결해 주세요.")
        if channel == "sms" and not (isinstance(uid, int) and (self.desk.user(uid) or {}).get("phone")):
            raise Invalid("번호가 등록된 사람을 골라 주세요.")
        now, error = iso(self.desk.now()), ""
        try:
            self._send(channel, "[PIOC] 시험 알림입니다.", uid if channel == "sms" else None)
        except Failed as e:
            error = str(e)
        self.desk.store.insert("outbox", channel=channel, kind="test", text="", user_id=uid if channel == "sms" else None, created=now, after=now,
                               status="failed" if error else "sent", tries=1, error=error, sent=None if error else now)
        self.desk.audit(user, None, "notify_test", f"{channel} {error or '성공'}")
        return {"ok": not error, "error": error, **self.view(user)}

    def start(self):
        def loop(channel):
            while True:
                self.wake[channel].wait(5)
                self.wake[channel].clear()
                try:
                    self.flush(channel)
                except Exception as e:      # keep sending; no details, they may hold an address
                    print(f"ITOC: 알림 발송 오류 {type(e).__name__}", file=sys.stderr)
        for channel in self.wake:
            threading.Thread(target=loop, args=(channel,), daemon=True).start()
