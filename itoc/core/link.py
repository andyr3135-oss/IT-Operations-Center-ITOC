"""Failed services, short disks or memory and lost servers found by PLAC become tickets.

PLAC runs on the same PC and posts small signed events to /link/v1/events.
Both sides hold one key (link.json, readable by the owner only) and sign what
they send, so another program on either port can neither create tickets nor
swallow them. Event format, schema 1:

  {"schema": 1, "source": "PLAC", "id": "<32 hex>", "kind": "service",
   "host": "...", "target": "nginx.service", "state": "failed|recovered|released",
   "urgent": false, "at": "<ISO time with zone>", "detail": "...", "logs": ["..."]}
  the same with "kind": "resource" and "target": "memory" or "disk:<mount point>"
  the same with "kind": "server" and "target": "server": PLAC cannot reach the host
"host" is the server the event is about, in "hello" the PC PLAC runs on.
  {"schema": 1, "source": "PLAC", "kind": "hello", "host": "..."}

The same id twice is one event. One service, disk or memory has at most one open ticket.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from .base import KST, Denied, Invalid, iso, parse
from .triage import CATEGORIES, RANKS

LOGIN = "@plac"                       # the requester of these tickets; nobody can sign in as it
STATES = {"failed": "실패", "recovered": "정상", "released": "감시 제외"}
MAX_BODY = 32 * 1024
CLOCK = 300                           # seconds a signed message stays valid
QUIET = timedelta(minutes=3)          # PLAC says hello every minute
GONE = timedelta(hours=24)            # after this its last word no longer holds a ticket open
NETWORK = re.compile(r"^(ssh|sshd|NetworkManager|networking|systemd-networkd|systemd-resolved|wpa_supplicant|ufw|"
                     r"nftables|openvpn|wg-quick|named|bind9|dnsmasq|haproxy)\b")
DEVENV = re.compile(r"^(docker|containerd|podman|jenkins|gitlab|perforce|p4d|k3s|kubelet)\b")


def kind(target: str) -> str:
    return "server" if target == "server" else "resource" if is_resource(target) else "service"


def is_resource(target: str) -> bool:
    return target == "memory" or target.startswith("disk:/")


def label(target: str) -> str:
    return "서버 접속" if target == "server" else "메모리" if target == "memory" else f"디스크 {target[5:]}" if is_resource(target) else target


def subject(target: str) -> str:
    return "메모리가" if target == "memory" else f"{label(target)} 공간이"


def state_label(r) -> str:
    if (r["state"], r["target"]) == ("failed", "server"):
        return "접속 안 됨"
    return "부족" if r["state"] == "failed" and is_resource(r["target"]) else STATES[r["state"]]


def sign(key: str, stamp: str, body: bytes, way: str) -> str:
    return hmac.new(key.encode(), f"{way}\n{stamp}\n".encode() + body, hashlib.sha256).hexdigest()


def text(v, name, limit, empty=False):
    if not isinstance(v, str) or len(v) > limit or not (empty or v.strip()) or re.search(r"[\x00-\x1f\x7f]", v):
        raise Invalid(f"{name} 값이 올바르지 않습니다.")
    return v.strip()


def moment(v) -> datetime:
    try:
        at = datetime.fromisoformat(v)
    except (TypeError, ValueError):
        at = None
    if at is None or at.tzinfo is None:
        raise Invalid("at 값이 올바르지 않습니다.")
    return at


def check(e) -> dict:
    if not isinstance(e, dict) or type(e.get("schema")) is not int or e["schema"] != 1 or e.get("source") != "PLAC":
        raise Invalid("지원하지 않는 형식입니다.")
    out = {"kind": e.get("kind"), "host": text(e.get("host"), "host", 64)}
    if out["kind"] == "hello":
        return out
    if out["kind"] not in ("service", "resource", "server") or e.get("state") not in STATES or type(e.get("urgent", False)) is not bool:
        raise Invalid("지원하지 않는 사건입니다.")
    if not isinstance(e.get("id"), str) or not re.fullmatch(r"[0-9a-f]{32}", e["id"]):
        raise Invalid("id 값이 올바르지 않습니다.")
    target = text(e.get("target"), "target", 100)
    if kind(target) != out["kind"]:
        raise Invalid("target 값이 올바르지 않습니다.")
    logs = e.get("logs", [])
    if not isinstance(logs, list) or len(logs) > 10:
        raise Invalid("logs 값이 올바르지 않습니다.")
    at = moment(e.get("at"))
    return out | {"id": e["id"], "target": target, "state": e["state"], "at": at,
                  "urgent": e.get("urgent", False), "detail": text(e.get("detail", ""), "detail", 300, empty=True),
                  "logs": [text(x, "logs", 300, empty=True) for x in logs]}


class Partner:
    """One product on this PC, its key and the messages it signs."""
    name, seen_key = "", ""

    def __init__(self, desk, path: Path):
        self.desk, self.path = desk, Path(path)
        try:
            self.key = json.loads(self.path.read_text())["key"]
        except FileNotFoundError:
            self.key = None
        except (OSError, ValueError, KeyError, TypeError):
            print(f"PIOC: 연결 설정 파일을 읽지 못해 {self.name} 연결을 끕니다.", file=sys.stderr)
            self.key = None

    # -- settings (admin) ---------------------------------------------------
    def new_key(self, user):
        """Shown once, to be pasted into the other product. The previous key stops working."""
        self.desk.require(user, "admin")
        key = secrets.token_hex(32)
        with self.desk.lock:
            self._save_key(key)
            self.desk.audit(user, None, "link_key", self.name)
        return {**self.view(user), "key": key}

    def _save_key(self, key):
        tmp = self.path.with_name(self.path.name + ".new")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump({"key": key}, f)
        os.replace(tmp, self.path)
        self.key = key
        self.desk.store.put_setting(self.seen_key, None)

    def remove(self, user):
        self.desk.require(user, "admin")
        with self.desk.lock:
            self.path.unlink(missing_ok=True)
            self.key = None
            self.desk.store.put_setting(self.seen_key, None)
            self.desk.audit(user, None, "link_removed", self.name)
        return self.view(user)

    def seen(self):
        return self.desk.store.setting(self.seen_key)

    def online(self):
        seen = self.seen()
        return bool(self.key and seen and self.desk.now() - parse(seen["at"]) <= QUIET)

    def view(self, user):
        self.desk.require(user, "admin")
        return {"linked": self.key is not None, "seen": self.seen(), "online": self.online(), "recent": self.recent()}

    # -- receiving -----------------------------------------------------------
    def receive(self, raw: bytes, stamp: str, given: str):
        """(status, body, signature) for one message."""
        key = self.key
        good = key is not None and re.fullmatch(r"\d{1,12}", stamp) and abs(time.time() - int(stamp)) <= CLOCK \
            and hmac.compare_digest(sign(key, stamp, raw, "to-pioc").encode(), given.encode())
        if not good:
            return 401, b'{"error": "unauthorized"}', ""
        try:
            status, reply = 200, self.handle(json.loads(raw))
        except (Invalid, Denied, ValueError, RecursionError) as e:
            status, reply = 400, {"error": str(e) if isinstance(e, (Invalid, Denied)) else "JSON 형식이 아닙니다."}
        body = json.dumps(reply, ensure_ascii=False).encode()
        return status, body, sign(key, stamp, body, "from-pioc")


class Link(Partner):
    """PLAC: failures come in as tickets."""
    name, seen_key = "PLAC", "link_seen"

    def handle(self, message):
        return self.take(check(message))

    def recent(self):
        rows = self.desk.store.q("select l.ticket_id, l.host, l.target, l.state, l.at, t.title from link_events l "
                                 "left join tickets t on t.id=l.ticket_id order by l.received desc, l.rowid desc limit 20")
        return [{**r, "name": label(r["target"]), "state_label": state_label(r)} for r in rows]

    # -- about one ticket ----------------------------------------------------
    def last(self, tid):
        r = self.desk.store.one("select host, target, state, at from link_events where ticket_id=? order by rowid desc limit 1", (tid,))
        return r and {**r, "name": label(r["target"]), "state_label": state_label(r)}

    def still_failing(self, tid):
        """PLAC is there and has not seen the service work again."""
        seen = self.desk.store.setting("link_seen")
        if self.key is None or not seen or self.desk.now() - parse(seen["at"]) > GONE:
            return False
        r = self.last(tid)
        return bool(r and r["state"] == "failed")

    def requester(self):
        store = self.desk.store
        u = store.one("select * from users where login=?", (LOGIN,))
        if u is None:
            store.insert("users", login=LOGIN, name="PLAC", role="employee", dept="자동 감지", title="",
                         color="#48bb78", skills={}, created=iso(self.desk.now()))
            u = store.one("select * from users where login=?", (LOGIN,))
        return u

    def take(self, e):
        d = self.desk
        with d.lock:
            before = d.store.setting("link_seen") or {}
            d.store.put_setting("link_seen", {"at": iso(d.now()), "host": e["host"] if e["kind"] == "hello" else before.get("host")})
            if e["kind"] == "hello":
                return {"ok": True}
            old = d.store.one("select ticket_id from link_events where id=?", (e["id"],))
            if old:
                return {"ok": True, "ticket": old["ticket_id"]}
            prev = d.store.one("select t.* from link_events l join tickets t on t.id=l.ticket_id "
                               "where l.host=? and l.target=? order by l.rowid desc limit 1", (e["host"], e["target"]))
            live = prev and prev["status"] != "closed"
            if e["state"] == "failed":
                tid = self._again(prev, e) if live else self._open(prev, e)
            else:
                tid = prev["id"] if prev else None
                if live:
                    what = f"{'서버' if e['target'] == 'server' else label(e['target'])}을(를) 감시에서 제외했습니다." if e["state"] == "released" else \
                        "서버에 다시 접속됩니다." if e["target"] == "server" else \
                        f"{subject(e['target'])} 충분해졌습니다. {e['detail']}".strip() if is_resource(e["target"]) else \
                        f"{e['target']} 정상 동작을 확인했습니다."
                    d.event(tid, None, "link", what, state=e["state"])
            d.store.insert("link_events", id=e["id"], ticket_id=tid, host=e["host"], target=e["target"], state=e["state"],
                           at=iso(e["at"]), received=iso(d.now()))
            return {"ok": True, "ticket": tid}

    def _again(self, t, e):
        """The same trouble came back while its ticket is still open."""
        d = self.desk
        why = ("서버에 다시 접속할 수 없습니다." if e["target"] == "server" else f"{subject(e['target'])} 다시 부족합니다." if is_resource(e["target"]) else f"{e['target']}이(가) 다시 실패했습니다.") + (f" {e['detail']}" if e["detail"] else "")
        if t["status"] == "resolved":
            d.act(self.requester(), t["id"], "reopen", {"note": why})
            d.chat_system("해결한 장애가 다시 생겨 요청을 다시 열었습니다.", t["id"])
            if t["rank"] == "S":
                d.alert("urgent", t["id"])
        else:
            d.event(t["id"], None, "link", why, state="failed")
        return t["id"]

    def _open(self, prev, e):
        d, now = self.desk, self.desk.now()
        # An earlier ticket about this service may have been corrected by a person.
        category = prev["category"] if prev else \
            "network" if e["target"] == "server" or NETWORK.match(e["target"]) else "devenv" if DEVENV.match(e["target"]) else "software"
        rank, why = ("S", f"PLAC에서 긴급으로 정한 {'서버' if e['target'] == 'server' else '서비스'}") if e["urgent"] else ("A", "서버의 서비스가 실패 상태")
        name, short, down = label(e["target"]), is_resource(e["target"]), e["target"] == "server"
        title = "메모리 부족" if e["target"] == "memory" else f"{name} 공간 부족" if short else "서버 접속 안 됨" if down else f"{name} 서비스 중단"
        title = f"{e['host']} · {title}"
        if down and not e["urgent"]:
            why = "서버에 접속할 수 없음"
        if short:
            why = "서버의 메모리가 부족" if e["target"] == "memory" else "서버의 디스크 공간이 부족"
        lines = [f"서버: {e['host']}", *([] if down else [f"{'대상' if short else '서비스'}: {name}"]), f"감지: {e['at'].astimezone(KST):%Y-%m-%d %H:%M:%S}"]
        lines += [f"{'상태' if short or down else '원인'}: {e['detail']}"] if e["detail"] else []
        lines += [f"이전 요청: #{prev['id']:04d}"] if prev else []
        lines += ["", "메모리를 많이 쓰는 프로그램" if short else "최근 로그", *e["logs"]] if e["logs"] else []
        cls = {"category": category, "label": CATEGORIES[category], "confidence": 1.0, "evidence": [name],
               "probs": [{"category": category, "label": CATEGORIES[category], "p": 1.0}]}
        tid = d._new_ticket(self.requester(), title, "\n".join(lines), 3, 1,
                            {"classification": cls, "rank": rank, "rank_label": RANKS[rank], "rank_reasons": [why]},
                            now, flags=("auto",), said="PLAC가 " + (f"{name} 부족을" if short else "서버 접속 실패를" if down else "서비스 실패를") + " 감지해 접수했습니다.")
        d.dispatch(tid)
        if rank == "S":
            d.chat_system("P1 긴급 요청이 접수되었습니다.", tid)
            d.alert("urgent", tid)
        d._hint(tid)
        return tid


def is_auto(t) -> bool:
    return "auto" in (t["flags"] or [])
