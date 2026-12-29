"""SQLite store for people, tickets, their timelines, photos, guides and settings.

Passwords and secrets are not stored (alert keys: see notify.py): this local build signs people in
through a one-time launch token and a persona chosen on screen.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
create table if not exists users(
  id integer primary key, login text unique not null, name text not null,
  role text not null check(role in ('employee','tech','admin')),
  dept text default '', title text default '', color text default '#4fd1c5',
  skills text default '{}', max_load integer default 4, on_shift integer default 1,
  points integer default 0, created text not null, phone text not null default '');
create table if not exists tickets(
  id integer primary key, title text not null, body text not null,
  category text not null, rank text not null, status text not null,
  urgency integer default 1, affected integer default 1,
  requester_id integer not null references users(id), assignee_id integer references users(id),
  assigned_by text default 'none', ai text default '{}',
  created text not null, updated text not null, due text, started text, resolved text, closed text,
  solution text default '', rating integer, reopen_count integer default 0,
  flags text default '[]', incident_id integer, incident_skip integer not null default 0,
  confirm_due text, hold_due text, sla_from text);
create table if not exists incidents(
  id integer primary key, title text not null, category text not null, status text not null, lead_id integer not null references users(id),
  created text not null, created_by integer not null, started text, resolved text, solution text default '');
create table if not exists incident_notes(
  id integer primary key, incident_id integer not null references incidents(id), user_id integer, kind text not null,
  text text default '', at text not null);
create table if not exists events(
  id integer primary key, ticket_id integer not null references tickets(id) on delete cascade,
  at text not null, actor_id integer, kind text not null, text text default '', data text default '{}');
create table if not exists training(
  id integer primary key, text text not null, category text not null, weight integer default 1,
  source text not null, ticket_id integer, at text not null);
create table if not exists guides(
  id integer primary key, category text not null, title text not null, steps text not null,
  author_id integer, uses integer default 0, created text not null, ticket_id integer,
  status text not null default 'approved', reviewer_id integer, reviewed text, review_note text default '', sources text default '[]');
create table if not exists attachments(
  id integer primary key, ticket_id integer not null references tickets(id) on delete cascade,
  user_id integer not null references users(id), name text not null, mime text not null,
  size integer not null, sha256 text not null, file text not null, created text not null);
create table if not exists audit(
  id integer primary key, user_id integer, ticket_id integer, action text not null,
  detail text default '', at text not null);
create table if not exists holidays(day text primary key, name text not null, by_user integer, at text not null);
create table if not exists duty(day text primary key, user_id integer not null references users(id), by_user integer, at text not null);
create table if not exists outbox(
  id integer primary key, channel text not null, kind text not null, text text not null, ticket_id integer, user_id integer,
  created text not null, after text not null, status text not null, tries integer not null default 0, error text not null default '', sent text);
create index if not exists outbox_status on outbox(status, channel);
create table if not exists link_events(
  id text primary key, ticket_id integer references tickets(id), host text not null, target text not null,
  state text not null, at text not null, received text not null);
create index if not exists link_events_target on link_events(host, target);
create index if not exists link_events_ticket on link_events(ticket_id);
create table if not exists access_works(
  id text primary key, ticket_id integer not null references tickets(id), user_id integer not null references users(id), created text not null);
create table if not exists access_sessions(
  id text primary key, work_id text not null references access_works(id), ticket_id integer not null references tickets(id),
  user_id integer not null references users(id), server text not null, opened text not null, closed text, seconds real, ending text);
create table if not exists access_results(id text primary key, work_id text not null references access_works(id), at text not null);
create table if not exists ai_skills(
  id integer primary key, name text not null, fingerprint text unique not null, host text not null, files integer not null, status text not null,
  data text not null default '{}', created text not null, decided text, decided_by integer, reason text not null default '');
create table if not exists ai_texts(skill_id integer primary key references ai_skills(id) on delete cascade, body blob not null);
create table if not exists ai_blocks(
  id text primary key, host text not null, what text not null, name text not null, fingerprint text not null, why text not null, at text not null);
create table if not exists ai_checks(
  host text primary key, at text not null, level text not null, dirs integer not null, data text not null, ticket_id integer references tickets(id));
create table if not exists credits(
  ticket_id integer primary key references tickets(id) on delete cascade, user_id integer not null references users(id),
  category text not null, points integer not null, at text not null);
create index if not exists credits_user on credits(user_id, category);
create table if not exists settings(key text primary key, value text not null);
create table if not exists messages(id integer primary key autoincrement, user_id integer references users(id), body text not null default '',
  ticket_id integer references tickets(id), at text not null);
create table if not exists chat_reads(user_id integer primary key references users(id), last_id integer not null default 0);
create index if not exists tickets_status on tickets(status);
create index if not exists tickets_assignee on tickets(assignee_id, status);
create index if not exists tickets_requester on tickets(requester_id);
create index if not exists events_kind on events(kind);
create index if not exists events_ticket on events(ticket_id);
create index if not exists attachments_ticket on attachments(ticket_id);
"""

# Columns added after the first release: existing databases get them on start.
# Guides that were already public stay public.
ADDED = {"users": {"phone": "text not null default ''"},
         "guides": {"status": "text not null default 'approved'", "reviewer_id": "integer",
                    "reviewed": "text", "review_note": "text default ''",
                    "sources": "text default '[]'"},
         "tickets": {"incident_id": "integer", "incident_skip": "integer not null default 0",
                     "confirm_due": "text", "hold_due": "text", "sla_from": "text"}}

JSON_COLS = {"skills", "ai", "flags", "data", "steps", "value", "sources"}


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        self.con.row_factory = sqlite3.Row
        self.con.execute("pragma foreign_keys=on")
        self.con.execute("pragma journal_mode=wal")
        with self.con:
            self.con.executescript(SCHEMA)
            for table, cols in ADDED.items():
                have = {r["name"] for r in self.con.execute(f"pragma table_info({table})")}
                for name, kind in cols.items():
                    if name not in have:
                        self.con.execute(f"alter table {table} add column {name} {kind}")
            self.con.execute("create index if not exists tickets_incident on tickets(incident_id)")
        os.chmod(self.path, 0o600)

    @staticmethod
    def _row(r):
        if r is None:
            return None
        d = dict(r)
        for k in JSON_COLS & d.keys():
            if isinstance(d[k], str):
                d[k] = json.loads(d[k] or "null")
        return d

    def q(self, sql, args=()):
        with self.lock:
            return [self._row(r) for r in self.con.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql, args=()):
        with self.lock, self.con:
            return self.con.execute(sql, args).lastrowid

    def insert(self, table, **f):
        f = {k: json.dumps(v, ensure_ascii=False) if k in JSON_COLS and not isinstance(v, str) else v for k, v in f.items()}
        cols = ",".join(f)
        return self.x(f"insert into {table}({cols}) values({','.join('?' * len(f))})", tuple(f.values()))

    def update(self, table, key, **f):
        if not f:
            return
        f = {k: json.dumps(v, ensure_ascii=False) if k in JSON_COLS and not isinstance(v, str) else v for k, v in f.items()}
        cols = ",".join(f"{k}=?" for k in f)
        self.x(f"update {table} set {cols} where id=?", (*f.values(), key))

    # settings
    def setting(self, key, default=None):
        r = self.one("select value from settings where key=?", (key,))
        return r["value"] if r else default

    def put_setting(self, key, value):
        self.x("insert into settings(key,value) values(?,?) on conflict(key) do update set value=excluded.value",
               (key, json.dumps(value, ensure_ascii=False)))
