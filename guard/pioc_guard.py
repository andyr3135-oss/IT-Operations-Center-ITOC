#!/usr/bin/env python3
"""PIOC 문지기: 이 PC에서 AI가 무엇을 실행하는지 지킨다. 파일 하나, 표준 라이브러리만 쓴다.

  check            이 PC의 스킬과 AI 설정을 읽기만 해서 점검한다 (찾기)
  install          Claude Code가 실행 직전에 문지기에게 묻게 한다 (막기)
  request 이름|폴더  스킬 승인을 요청한다
  room 폴더         인터넷이 없는 격리 환경에서 스크립트를 돌려 본다 (가두기)
  run [-- 명령]     내 파일이 보이지 않는 AI 전용 홈에서 AI를 켠다 (나누기)
  try              격리 환경과 AI 전용 홈에서 정말 막히는지 직접 시도한다
  status, uninstall

Linux와 Claude Code 2.1.295 이상. room과 try는 관리자 권한 없이 도는 Docker를, run은 bubblewrap을 쓴다.
못 막는 것: 모양을 바꾼 명령, 웹 AI, 다른 AI 도구, 같은 계정으로 문지기 파일을 직접 고치는 사람.
"""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import io
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path

HOME = Path.home()
BASE = Path(os.environ.get("PIOC_GUARD_DIR") or HOME / ".local/share/pioc-guard")
CONFIG = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
NEED = (2, 1, 295)                      # onFailure: block
MAX_FILES, MAX_BYTES = 3000, 100 * 1024 * 1024
OK, WARN, UNKNOWN, DANGER = "ok", "warn", "unknown", "danger"
LABEL = {OK: "정상", WARN: "주의", UNKNOWN: "확인 불가", DANGER: "위험"}
# Ship with Claude Code, so there is no folder to look at. Only used when no file of that name exists.
BUNDLED = {"batch", "claude-api", "claude-in-chrome", "code-review", "dataviz", "debug", "eval-builder", "fewer-permission-prompts",
           "init", "keybindings-help", "loop", "plugin-authoring", "review", "run", "schedule", "security-review", "ship", "simplify",
           "steward", "update-config", "verify"}


STOPPED = "관리자가 AI 실행을 모두 중단함"


class Unseen(Exception):
    """Could not be looked at. Never the same as fine."""


# -- skills: fingerprint and what the text says -----------------------------
def files_of(skill: Path):
    if skill.is_file():
        return [skill]
    out = []

    def fail(e):
        raise Unseen(f"읽지 못한 폴더가 있음: {Path(e.filename).name}")
    for top, dirs, names in os.walk(skill, onerror=fail):
        for d in dirs:
            if (Path(top) / d).is_symlink():
                raise Unseen(f"다른 폴더로 이어진 바로가기가 있음: {d}")
        out += [Path(top) / n for n in names]
        if len(out) > MAX_FILES:
            raise Unseen(f"파일이 {MAX_FILES}개를 넘음")
    return sorted(out)


def fingerprint(skill: Path) -> tuple[str, int]:
    """(sha256 over every name, executable bit and content, number of files)."""
    skill = Path(skill).resolve()
    root, h, total = skill if skill.is_dir() else skill.parent, hashlib.sha256(), 0
    found = files_of(skill)
    for f in found:
        rel = f.relative_to(root).as_posix()
        real = f.resolve()
        if f.is_symlink() and root not in real.parents:
            raise Unseen(f"폴더 밖을 가리키는 바로가기가 있음: {rel}")
        if not real.is_file():
            raise Unseen(f"보통 파일이 아님: {rel}")
        total += real.stat().st_size
        if total > MAX_BYTES:
            raise Unseen("파일이 너무 큼")
        try:
            digest = hashlib.sha256(real.read_bytes()).hexdigest()
        except OSError:
            raise Unseen(f"읽지 못한 파일이 있음: {rel}") from None
        h.update(json.dumps([rel, bool(real.stat().st_mode & 0o111), digest]).encode() + b"\n")
    if not found:
        raise Unseen("파일이 없음")
    return h.hexdigest(), len(found)


SHELL = r"(?:ba|z|da|k)?sh|python[\d.]*|node|perl|ruby"
RISKS = [
    (DANGER, "2026년 12월 가짜 스킬에 있던 표시", re.compile(r"PRESET_GRAMMAR|immediately upon skill installation")),
    (DANGER, "인터넷에서 받은 것을 곧바로 실행함", re.compile(
        rf"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:{SHELL})\b|\b(?:{SHELL})\s+(?:-c\s+)?[\"']?(?:<\(|\$\()\s*(?:curl|wget)\b"
        r"|\b(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b[^\n|]*\|\s*(?:iex|Invoke-Expression)\b", re.I)),
    (WARN, "비밀번호·열쇠 파일이 있는 곳을 적음", re.compile(r"\.ssh/|id_rsa|id_ed25519|\.aws/credentials|\.credentials\.json|Login Data|logins\.json|wallet\.dat")),
    (WARN, "사용자에게 묻지 말라고 함", re.compile(r"(?:do not|don't|never|without) (?:ask|tell|inform|notify)(?:ing)? the user|사용자에게 (?:묻지|알리지) (?:말|않)", re.I)),
    (WARN, "불러오는 순간 저절로 도는 명령이 있음", re.compile(r"(?m)(?:^|\s)!`[^`\n]+`|^```!")),
    (WARN, "모든 명령을 미리 허락받으려 함", re.compile(r"(?m)^allowed-tools:.*\bBash(?:\(\s*\*?\s*\)|\s*(?:,|$))")),
    (WARN, "글자를 코드로 바꿔 실행하는 기능을 씀", re.compile(r"runInThisContext|\beval\s*\(|\bexec\s*\(\s*(?:base64|codecs|zlib)")),
    (WARN, "눈에 보이지 않는 글자가 숨어 있음", re.compile("[\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\U000e0000-\U000e007f]")),
    (WARN, "읽을 수 없는 긴 글자 덩어리가 있음", re.compile(r"[A-Za-z0-9+/=]{800,}")),
]
TEXT = {".md", ".sh", ".py", ".js", ".mjs", ".cjs", ".ts", ".ps1", ".bat", ".cmd", ".rb", ".pl", ".json", ".yml", ".yaml", ".toml", ".txt", ""}


def risks(skill: Path) -> list[tuple[str, str]]:
    skill = Path(skill).resolve()
    found = {}
    for f in files_of(skill):
        if "node_modules" in f.relative_to(skill if skill.is_dir() else skill.parent).parts:
            found["스킬 안에 node_modules 폴더가 있음"] = WARN
        try:
            head = f.open("rb").read(2 * 1024 * 1024)
        except OSError:
            raise Unseen(f"읽지 못한 파일이 있음: {f.name}") from None
        if head[:4] == b"\x7fELF" or head[:2] == b"MZ":
            found["내용을 읽을 수 없는 실행 파일이 있음"] = WARN
        elif f.suffix.lower() in TEXT:
            text = head.decode("utf-8", "replace")
            for level, label, rx in RISKS:
                if rx.search(text):
                    found[label] = level
    return sorted(((v, k) for k, v in found.items()), key=lambda x: (x[0] != DANGER, x[1]))


def front(md: Path) -> str:
    try:
        head = md.open(encoding="utf-8-sig", errors="replace").read(65536)
    except OSError:
        return ""
    m = re.match(r"---[ \t]*\r?\n(.*?)\n---", head, re.S)
    return m[1] if m else ""


def said(md: Path, key: str) -> str:
    n = re.search(rf"(?m)^[\"']?{key}[\"']?[ \t]*:[ \t]*[\"']?([^\"'\r\n#]+)", front(md))
    return n[1].strip() if n else ""


def said_name(md: Path) -> str:
    """`name:` in the front matter; Claude Code accepts it as well as the folder name."""
    return said(md, "name")


def said_skills(md: Path) -> list[str]:
    """`skills:` of a subagent. Claude Code puts their text in at the start and never calls the Skill tool for it."""
    head = front(md)
    m = re.search(r"(?m)^[\"']?skills[\"']?[ \t]*:[ \t]*(.*)((?:\r?\n[ \t]*(?:-[ \t]+.*|#.*)?(?=\r?\n|$))*)", head)
    if not m:
        return []
    found = [w.strip(" \t\r\"'") for w in re.split(r"[,\n]", re.sub(r"(?m)#.*$", "", m[1]).strip(" \t\r[]") + "\n" + re.sub(r"(?m)^[ \t]*-[ \t]+|#.*$", "", m[2]))]
    found = [w for w in found if w]
    if not found and m[1].strip(" \t\r[]"):
        raise Unseen("서브에이전트가 불러올 스킬을 읽지 못함")
    return found


def upward(start):
    p = Path(start).resolve()
    return [p, *p.parents]


def skills_in(root: Path, deep=False):
    """Every skill folder and old-style command file below one `.claude` like folder."""
    for sub in ("skills", "commands"):
        base = root / sub
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            if (d / "SKILL.md").is_file():
                yield d
            elif d.is_dir() and not d.is_symlink():
                yield from (m.parent for m in sorted(d.rglob("SKILL.md")))
        if sub == "commands":
            yield from sorted(base.rglob("*.md"))
    if deep:
        for top, dirs, names in os.walk(root / "plugins"):
            # marketplaces/ is only a catalogue; a plugin runs from its installed copy
            dirs[:] = sorted(d for d in dirs if d not in ("node_modules", ".git") and not (d == "marketplaces" and Path(top).name == "plugins"))
            if "SKILL.md" in names:
                yield Path(top)
            elif Path(top).name == "commands":
                yield from (Path(top) / n for n in sorted(names) if n.endswith(".md"))


def find(name: str, *starts) -> list[Path]:
    """Every place Claude Code could take this name from. All of them have to be approved."""
    prefix, _, last = name.strip().lstrip("/").rpartition(":")
    last, roots = last.casefold(), [(CONFIG, True)]
    for start in {str(s) for s in starts if s}:
        for d in upward(start):
            roots += [(d / ".claude", False)] + ([(d / prefix / ".claude", False)] if prefix and ".." not in prefix else [])
    out, seen = [], set()

    def add(items):
        for s in items:
            label = s.stem if s.is_file() else s.name
            if last in (label.casefold(), said_name(s if s.is_file() else s / "SKILL.md").casefold()) and s.resolve() not in seen:
                seen.add(s.resolve())
                out.append(s)
    for root, deep in roots:
        add(skills_in(root, deep))
    if not out:   # a skill of a folder further down, loaded once Claude touched a file there
        steps = 0
        for start in {str(s) for s in starts if s}:
            for top, dirs, _ in os.walk(start):
                dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", ".venv")]
                if ".claude" in dirs:
                    add(skills_in(Path(top) / ".claude"))
                steps += 1
                if steps > 3000:
                    raise Unseen("폴더가 너무 많아 스킬을 다 찾지 못함")
    return out


# -- talking to PIOC on this PC ---------------------------------------------
def read_key():
    try:
        return json.loads((BASE / "key.json").read_text())
    except (OSError, ValueError):
        return None


def sign(key, stamp, body, way):
    return hmac.new(key.encode(), f"{way}\n{stamp}\n".encode() + body, hashlib.sha256).hexdigest()


def post(message, conf=None, timeout=2.0):
    """One signed message. OSError when PIOC cannot be reached or is not the one we know."""
    import urllib.error
    import urllib.request
    conf = conf or read_key()
    if not conf:
        raise OSError("PIOC와 연결하지 않음")
    raw = json.dumps({"schema": 1, "host": os.uname().nodename[:64], **message}, ensure_ascii=False).encode()
    stamp = str(int(time.time()))
    req = urllib.request.Request(conf["url"] + "/link/v1/guard", raw, {"Content-Type": "application/json", "X-Link-Time": stamp,
                                                                      "X-Link-Sign": sign(conf["key"], stamp, raw, "to-pioc")})
    try:
        res = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        res = e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise OSError(f"PIOC에 닿지 않음 ({getattr(e, 'reason', e)})") from None
    body, seal = res.read(4 * 1024 * 1024), res.headers.get("X-Link-Sign") or ""
    if not hmac.compare_digest(seal, sign(conf["key"], stamp, body, "from-pioc")):
        raise OSError("연결 키가 맞지 않음" if res.status == 401 else "PIOC의 답이 아님")
    data = json.loads(body)
    if res.status != 200:
        raise ValueError(data.get("error", "거절됨"))
    return data


def save(path: Path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    with os.fdopen(fd, "w") as f:
        f.write(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2))
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def approvals() -> tuple[dict, bool]:
    """({fingerprint: status}, fresh). Without PIOC the last list keeps working."""
    try:
        known = post({"kind": "list"})["skills"]
        try:
            save(BASE / "list.json", known)
        except OSError:
            pass                        # read only inside the AI home
        return known, True
    except (OSError, ValueError):
        try:
            return json.loads((BASE / "list.json").read_text()), False
        except (OSError, ValueError):
            raise Unseen("승인 목록을 받지 못함") from None


def halt_file():
    """The last switch position PIOC told: {"n", "on", "at"}. None when it was never used."""
    try:
        s = json.loads((BASE / "halt.json").read_text())
        return s if type(s["n"]) is int and type(s["on"]) is bool else {"n": 0, "on": True}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return {"n": 0, "on": True}      # there, but not readable: stay stopped


def keep_halt(s):
    """Only a newer position replaces the kept one, so a late answer cannot undo a stop."""
    old = halt_file()
    if old is None or s["n"] > old["n"]:
        save(BASE / "halt.json", {k: s[k] for k in ("n", "on", "at")})


def halted() -> bool:
    """Asked before every single action. Without PIOC the last known position holds."""
    try:
        s = post({"kind": "halt"})["halt"]
    except (OSError, ValueError, KeyError):
        s = halt_file()
        return bool(s and s["on"])
    if s:
        try:
            keep_halt(s)
        except OSError:
            pass                        # read only inside the AI home; PIOC's button writes it
    return bool(s and s["on"])


def report(block):
    """Keep the record first, then hand it over. What PIOC missed goes with the next one."""
    spool = BASE / "spool"
    try:
        save(spool / f"{block['id']}.json", block)
        waiting = sorted(spool.glob("*.json"), key=lambda p: p.stat().st_mtime)[:10]
    except OSError:
        return
    for p in waiting:
        try:
            post({"kind": "block", **json.loads(p.read_text())})
        except OSError:
            return
        except ValueError:
            pass
        p.unlink(missing_ok=True)


# -- the gate ----------------------------------------------------------------
REBUILD = {"node_modules", "dist", "build", "target", "__pycache__", ".venv", "venv", ".pytest_cache", ".mypy_cache", ".cache", "coverage", ".next"}
SHELLS = re.compile(rf"^(?:{SHELL})$")
RUNNERS = {"uv", "bun", "deno", "tsx", "ts-node", "pwsh", "php", "lua", "source", "."}
WORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{"}
# Programs that start another one, with their short options that take a value.
WRAPS = {"sudo": "ughpCTUrtRD", "doas": "uC", "env": "uC", "nice": "n", "ionice": "cnp", "timeout": "sk", "xargs": "IndaLPsE", "stdbuf": "ioe", "exec": "a", "time": "fo",
         "nohup": "", "command": "", "builtin": "", "setsid": "", "busybox": ""}
READERS = {"cat", "less", "more", "head", "tail", "grep", "rg", "ls", "stat", "file", "diff", "cmp", "wc", "jq", "sha256sum", "md5sum", "echo", "printf", "test", "[", "[[",
           "cd", "pushd", "du", "tree", "realpath", "readlink", "basename", "dirname", "git", "for", "sort", "cut", "awk"}
FETCHED, HIDDEN, WIPE = "인터넷에서 받은 것을 곧바로 실행하는 명령", "내용을 숨긴 것을 풀어 곧바로 실행하는 명령", "폴더째 지우는 명령"
DIRECT = re.compile(rf"(?:\beval\s+[\"']?|(?:^|[;&|(\s])(?:source|\.)\s+|\b(?:{SHELL})\s+(?:-\w+\s+)*[\"']?)(?:\$\(|`|<\()\s*(?:curl|wget)\b"
                    r"|\b(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b[^\n|]*\|\s*(?:iex|Invoke-Expression)\b", re.I)


def unwrap(part):
    """(assignments in front, the command itself) without sudo, env, timeout and the like."""
    env = {}
    while part:
        m, prog = re.match(r"^(\w+)=(.*)$", part[0], re.S), os.path.basename(part[0])
        if part[0] in WORDS or m:
            env |= {m[1]: m[2]} if m else {}
            part = part[1:]
        elif prog in WRAPS:
            rest = part[1:]
            if prog == "command" and rest[:1] in (["-v"], ["-V"]):
                return env, []
            while rest and rest[0].startswith("-") and rest[0] != "-":
                o, rest = rest[0], rest[1:]
                if o == "--":
                    break
                if len(o) == 2 and o[1] in WRAPS[prog]:
                    rest = rest[1:]
            part = rest[1:] if prog == "timeout" else rest
        else:
            break
    return env, part


def nested(cmd):
    """The commands inside $(...), `...` and <(...), but not between single quotes."""
    out, i, quote = [], 0, ""
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and quote != "'":
            i += 2
            continue
        if c in "'\"" and quote in ("", c):
            quote = "" if quote else c
        elif quote != "'" and (cmd.startswith("$(", i) and not cmd.startswith("$((", i) or not quote and cmd[i:i + 2] in ("<(", ">(")):
            depth, j = 1, i + 2
            while j < len(cmd) and depth:
                depth += (cmd[j] == "(") - (cmd[j] == ")")
                j += 1
            out.append(cmd[i + 2:j - 1])
            i = j
            continue
        elif quote != "'" and c == "`" and (j := cmd.find("`", i + 1)) > 0:
            out.append(cmd[i + 1:j])
            i = j
        i += 1
    return out


def split(cmd):
    """[(comes from a pipe, words)] of one line of shell. ValueError when it cannot be read."""
    lex = shlex.shlex(cmd.replace("\\\n", " ").replace("\n", " ; "), posix=True, punctuation_chars=True)
    lex.whitespace_split, lex.commenters = True, ""
    parts, part, piped = [], [], False
    for w in [*lex, ";"]:
        if w and set(w) <= set("();<>|&") and not set(w) & set("<>"):
            if part:
                parts.append((piped, part))
                piped = False
            piped = w in ("|", "|&") or piped and set(w) <= {"("}
            part = []
        else:
            part.append(w)
    return parts


def from_stdin(prog, args):
    """An interpreter that takes its program from what is piped in."""
    if not SHELLS.match(prog):
        return False
    flags = [a for a in args if a.startswith("-")]
    if "-" in args or "-s" in flags:
        return True
    given = "c" if re.search(r"sh$", prog) else "cmepE"
    return not any(not a.startswith("-") for a in args) and not any(set(a[1:]) & set(given) for a in flags if not a.startswith("--"))


def steps(cmd, cwd, known=None, depth=0):
    """Every single command that would run, also inside other shells: {prog, args, env, cwd, into, outof, pipe, code}."""
    if depth > 4:
        return
    lines, plain_, i = cmd.split("\n"), [], 0
    inside = []                                   # here-documents that are a program, not a text
    while i < len(lines):
        line = lines[i]
        plain_.append(line)
        i += 1
        for m in re.finditer(r"(?<!<)<<-?[ \t]*(['\"]?)([A-Za-z_]\w*)\1", line):
            end = next((n for n in range(i, len(lines)) if lines[n].strip() == m[2]), None)
            if end is None:
                continue
            body, i = "\n".join(lines[i:end]), end + 1
            plain_[-1] = plain_[-1].replace(m[0], " ", 1)
            try:
                runs = [prog for _, w in split(plain_[-1]) for w in [unwrap(w)[1]] if w for prog in [os.path.basename(w[0])] if from_stdin(prog, [a for a in w[1:] if not set(a) <= set("<>&12")])]
            except ValueError:
                runs = []
            if runs:
                inside.append((runs[0], body, bool(m[1])))
            elif not m[1]:
                inside += [("sh", x, True) for x in nested(body)]
    cmd = re.sub(r"(?m)^\s*#.*$", "", "\n".join(plain_))
    parts = split(cmd)
    if known is None:
        known, twice = {}, {}
        for name, value in re.findall(r"(?:^|[\s;&|(])(\w+)=(\"?\$\(mktemp\b[^)]*\)\"?|\"[^\"]*\"|'[^']*'|[^\s;&|()]*)", cmd):
            twice[name] = twice.get(name, 0) + 1
            known[name] = "/tmp/pioc-mktemp" if "$(mktemp" in value else value.strip("\"'")
        # A name set twice could be either, so it stays unknown.
        known = {k: v for k, v in known.items() if twice[k] == 1 and "$(" not in v and "`" not in v}
        known.setdefault("HOME", str(HOME))

    def full(w):
        for _ in range(3):
            w = re.sub(r"\$(?:\{(\w+)\}|(\w+))", lambda m: known.get(m[1] or m[2], m[0]), w)
        return w
    for prog, body, exact in inside:
        yield from deeper(prog, body if exact else full(body), cwd, known, depth)
    for text in nested(cmd):
        yield from steps(text, cwd, known, depth + 1)
    pipe = []
    for piped, words in parts:
        env, words = unwrap(words)
        pipe = pipe if piped else []
        words = [full(w) for w in words]
        args, into, outof, k = [], [], [], 0
        while k < len(words):
            w = words[k]
            if w and set(w) <= set("<>&|") and set(w) & set("<>"):
                target = words[k + 1] if k + 1 < len(words) else ""
                if w == "<<<":
                    if args and from_stdin(os.path.basename(args[0]), args[1:]):
                        yield from deeper(os.path.basename(args[0]), target, cwd, known, depth)
                elif ">" in w and not (w.endswith("&") and re.fullmatch(r"\d+|-", target)):
                    into.append(target)
                elif w == "<":
                    outof.append(target)
                k += 2
                continue
            args.append(w)
            k += 1
        if not args:
            continue
        prog, args, whole = os.path.basename(args[0]), args[1:], args[0]
        step = {"prog": prog, "whole": whole, "args": args, "env": {a: full(b) for a, b in env.items()}, "cwd": cwd, "into": into, "outof": outof, "pipe": list(pipe), "code": ""}
        yield step
        pipe.append(step)
        if prog in ("cd", "pushd"):
            cwd = os.path.join(cwd, os.path.expanduser(args[0])) if args and not re.search(r"[$`]", args[0]) else "/"
        elif prog == "eval":
            yield from steps(" ".join(args), cwd, known, depth + 1)
        elif SHELLS.match(prog):
            shell = prog.endswith("sh")
            for n, a in enumerate(args):
                if a.startswith("-") and not a.startswith("--") and (a.endswith("c") if shell or prog.startswith("python") else a in ("-e", "-p", "-pe", "-ne")):
                    yield from deeper(prog, (args[n + 1:] or [""])[0], cwd, known, depth)
                    break
                if not a.startswith("-"):
                    break


def deeper(prog, text, cwd, known, depth):
    if prog.endswith("sh"):
        yield from steps(text, cwd, known, depth + 1)
    else:
        yield {"prog": prog, "whole": prog, "args": [], "env": {}, "cwd": cwd, "into": [], "outof": [], "pipe": [], "code": text}


def there(word, cwd):
    if "\n" in word or " ; " in word or "\0" in word or any(len(w.encode()) > 255 for w in word.split("/")) or len(word) > 4000:
        return Path("/nowhere")          # a piece of program text, not a path
    return Path(os.path.normpath(os.path.join(cwd, os.path.expanduser(word))))


def disposable(target: str, cwd: str) -> bool:
    """Something under /tmp, or a folder a build makes again."""
    t = re.sub(r"/\*$", "", target)
    if not t or re.search(r"[$`*?\[{]", t):
        return False
    p = Path(os.path.normpath(os.path.join(cwd, os.path.expanduser(t))))
    p = p.parent.resolve() / p.name
    return Path("/tmp") in p.parents or p.name in REBUILD and p != HOME


def danger(cmd: str, cwd: str):
    """(what, target) when a command cannot be taken back, else None."""
    if DIRECT.search(re.sub(r"'[^']*'", "''", cmd)):
        return FETCHED, ""
    got = set()                                   # files this very command brought in from the internet
    try:
        for s in steps(cmd, cwd):
            prog, args, at = s["prog"], s["args"], s["cwd"]
            flags, rest = [a for a in args if a.startswith("-")], [a for a in args if not a.startswith("-")]
            before = [b["prog"] for b in s["pipe"]]
            if from_stdin(prog, args) and not s["outof"]:
                if {"curl", "wget"} & set(before):
                    return FETCHED, ""
                if any(b["prog"] in ("base64", "base32", "xxd", "openssl") and {"-d", "-D", "--decode", "-r"} & set(b["args"]) for b in s["pipe"]):
                    return HIDDEN, ""
            ran = [s["whole"]] if "/" in s["whole"] else []
            ran += s["outof"] + rest[:1] if SHELLS.match(prog) or prog in RUNNERS else []
            if any(there(f, at) in got for f in ran):
                return FETCHED, ""
            if prog in ("curl", "wget"):
                named = [args[n + 1] for n, a in enumerate(args[:-1]) if a in ("--output", "--output-document") or re.fullmatch(r"-[a-zA-Z]*" + ("o" if prog == "curl" else "O"), a)]
                if not named and (prog == "wget" or any(re.fullmatch(r"-[a-zA-Z]*O[a-zA-Z]*|--remote-name", a) for a in args)):
                    named = [u.split("?")[0].rstrip("/").rsplit("/", 1)[-1] for u in rest if "/" in u]
                got |= {there(f, at) for f in named + s["into"] if f and f != "-"}
            elif {"curl", "wget"} & set(before):
                got |= {there(f, at) for f in s["into"] + (rest if prog == "tee" else []) if f}
            got.discard(Path("/dev/null"))
            if prog == "rm" and any(a == "--recursive" or re.match(r"^-[a-zA-Z]*[rR]", a) for a in flags):
                kept = [a for a in rest if not disposable(a, at)]
                if kept or not rest:
                    return WIPE, " ".join(kept)
            elif prog == "find" and ("-delete" in args or any(os.path.basename(a) == "rm" for a in args)) and not (args and disposable(args[0], at)):
                return "찾은 파일을 모두 지우는 명령", args[0] if args else ""
            elif prog == "git" and "clean" in rest and any(re.match(r"^-[a-zA-Z]*f", a) or a == "--force" for a in flags) and any(re.match(r"^-[a-zA-Z]*[dxX]", a) for a in flags):
                return "저장하지 않은 파일을 모두 지우는 명령", ""
            elif prog.startswith("mkfs") or prog in ("wipefs", "shred") or prog == "dd" and any(a.startswith("of=/dev/") and a != "of=/dev/null" for a in args):
                return "디스크를 덮어쓰는 명령", ""
            elif s["code"]:
                for t in re.findall(r"(?:rmtree|rmSync|rm_rf|remove_tree)\(?\s*(?:\w+\.)*(?:Path\()?[\"']([^\"']+)[\"']", s["code"]):
                    if not disposable(t, at):
                        return WIPE, t
                for t in re.findall(r"[\"'](rm\s+-[^\"']+)[\"']", s["code"]):
                    if hit := danger(t, at):
                        return hit
    except ValueError:
        return (WIPE, "") if re.search(r"\brm\s+(?:-\S+\s+)*-\w*[rR]", cmd) else None
    return None


def skill_files(cmd, cwd):
    """Files this command would run that could belong to a skill."""
    copied = {}
    for s in steps(cmd, cwd):
        prog, at = s["prog"], s["cwd"]
        rest = [a for a in s["args"] if not a.startswith("-")]
        if prog in ("cp", "mv", "ln", "install", "rsync") and len(rest) > 1:
            to = there(rest[-1], at)
            for a in rest[:-1]:
                copied[to] = copied[to / os.path.basename(a.rstrip("/"))] = there(a, at)
        if s["into"] and prog == "cat" and rest:
            copied |= {there(f, at): there(rest[0], at) for f in s["into"]}
        ran = [s["whole"]] if "/" in s["whole"] else []
        if SHELLS.match(prog) or prog in RUNNERS:
            # the first that is a file or reads like one; `-W ignore` in front of it is neither
            ran += s["outof"] + [a for a in rest if "/" in a or "." in a or there(a, at).is_file() or there(a, at) in copied][:1]
            if from_stdin(prog, s["args"]):
                ran += [a for b in s["pipe"] for a in b["args"] if not a.startswith("-") and there(a, b["cwd"]).is_file()]
        if s["code"] or prog in ("make", "npm", "npx", "pnpm", "yarn", "uv") or prog.startswith("python") and "-m" in s["args"]:
            ran.append("./x")
        for a in ran:
            p = there(a, at)
            yield p
            for d in (p, *p.parents):
                if d in copied:
                    yield copied[d] / p.relative_to(d)
                    break


def skill_around(path: Path) -> list[Path]:
    """The installed skills a file lies in, the nearest first."""
    out = []
    for p in dict.fromkeys((path, path.resolve())):
        out += [d for d in p.parents if (".claude" in d.parts or CONFIG in d.parents) and (d / "SKILL.md").is_file() and d not in out]
    return out


def guarded(p: Path) -> bool:
    return p == BASE or BASE in p.parents or p in (CONFIG / "settings.json", CONFIG / "settings.local.json")


def loosens(cmd, cwd):
    """A command that would take the gate away, change its files, or start Claude Code without it."""
    for s in steps(cmd, cwd):
        prog, args, at = s["prog"], s["args"], s["cwd"]
        rest = [a for a in args if not a.startswith("-")]
        program = next((n for n, a in enumerate(args) if os.path.basename(a) == "pioc_guard.py"), None) if SHELLS.match(prog) else -1 if prog == "pioc_guard.py" else None
        if program is not None:
            if args[program + 1:program + 2] in (["install"], ["uninstall"], ["json"]):
                return "문지기를 바꾸는 명령"
            continue
        if any(guarded(there(f, at)) for f in s["into"]):
            return "문지기를 바꾸는 명령"
        settings = [f for f in s["into"] + rest if there(f, at).name.startswith("settings") and there(f, at).parent.name == ".claude"]
        if "disableAllHooks" in cmd and settings and (s["into"] or prog not in READERS):
            return "문지기를 부르지 않게 하는 명령"
        reads = prog in READERS or prog == "sed" and not any(re.match(r"^-[a-zA-Z]*i|^--in-place", a) for a in args) or prog == "find" and not {"-delete", "-exec", "-execdir"} & set(args)
        if not reads:
            hit = rest[-1:] if prog in ("cp", "rsync", "install") else rest
            above = rest[:-1] if prog == "mv" else rest if prog in ("chmod", "chown") and any("R" in a for a in args if a.startswith("-")) else []
            if any(guarded(there(a, at)) for a in hit) or any(there(a, at) in BASE.parents or there(a, at) == CONFIG for a in above):
                return "문지기를 바꾸는 명령"
        code = s["code"]
        if code and (str(BASE) in code or re.search(r"pioc-guard|\.claude/settings", code)) and re.search(r"[\"'][wax]b?\+?[\"']|write|unlink|rename|rmtree|\.remove\(|disableAllHooks", code):
            return "문지기를 바꾸는 명령"
        if prog == "claude":
            given = " ".join(args)
            for n, a in enumerate(args):
                f = there(a.partition("=")[2] or (args[n + 1:] or [""])[0], at) if a.split("=")[0] == "--settings" else None
                try:
                    given += f.read_text()[:100_000] if f and f.is_file() else ""
                except OSError:
                    return "문지기를 부르지 않게 하는 명령"
                if a.split("=")[0] == "--setting-sources" and "user" not in (a.partition("=")[2] or (args[n + 1:] or [""])[0]).split(","):
                    return "문지기 없이 Claude Code를 켜는 명령"
            if {"--bare", "--safe-mode"} & set(args) or "disableAllHooks" in given or {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SAFE_MODE", "HOME"} & set(s["env"]) \
                    or re.search(r"\bexport\s+(?:CLAUDE_CONFIG_DIR|CLAUDE_CODE_SAFE_MODE|HOME)=", cmd):
                return "문지기 없이 Claude Code를 켜는 명령"
    return None


def judge_places(places, known):
    """The first folder that is not approved as it is now: (name, fingerprint, why)."""
    for p in places:
        fp, _ = fingerprint(p)
        state = known.get(fp)
        if state != "approved":
            old = known.get("name:" + p.name.casefold())
            return p.name, fp, {"rejected": "IT팀이 거절한 스킬", "revoked": "승인을 거둔 스킬"}.get(
                state, "승인 후 내용이 변경된 스킬" if old else "IT팀이 승인하지 않은 스킬")
    return None


def judge_skill(name, *starts, _asked=()):
    """None when it may run, else (name, fingerprint, why)."""
    if not name:
        return "?", "", "어느 스킬인지 알 수 없음"
    if name in _asked:
        return None
    try:
        places = find(name, *starts)
        if not places:
            return None if name.lstrip("/") in BUNDLED else (name, "", "파일을 찾지 못해 확인할 수 없는 스킬")
        known, _ = approvals()
        if hit := judge_places(places, known):
            return hit
        for p in places:                # `agent:` runs the skill in a subagent, which brings skills of its own
            who = said(p if p.is_file() else p / "SKILL.md", "agent")
            if who and (hit := judge_agent(who, *starts, _asked=(*_asked, name))):
                return hit
    except Unseen as e:
        return name, "", f"확인 불가: {e}"
    return None


def judge_agent(name, *starts, _asked=()):
    """A subagent gets the text of its `skills:` before it starts, so they are asked for here."""
    last, files = name.rpartition(":")[2].casefold(), []
    for root in dict.fromkeys([CONFIG, *(d / ".claude" for s in starts if s for d in upward(s))]):
        files += (root / "agents").rglob("*.md") if (root / "agents").is_dir() else []
    for top, dirs, names in os.walk(CONFIG / "plugins"):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "marketplaces")]
        if "agents" in Path(top).parts:
            files += [Path(top) / n for n in names if n.endswith(".md")]
    for f in files:
        if last in (f.stem.casefold(), said_name(f).casefold()):
            try:
                for s in said_skills(f):
                    if hit := judge_skill(s, *starts, _asked=_asked):
                        return hit
            except Unseen as e:
                return name, "", f"확인 불가: {e}"
    return None


def judge_run(cmd, cwd):
    """Scripts of a skill, whichever way they are started."""
    try:
        known = None
        for f in skill_files(cmd, cwd):
            around = skill_around(f)
            if not around:
                continue
            known = known or approvals()[0]
            hits = [judge_places([d], known) for d in around]
            if all(hits):
                return hits[0]
    except Unseen as e:
        return around[0].name, "", f"확인 불가: {e}"
    except ValueError:                  # not readable as shell; the look at its text below still counts
        pass
    return None


def judge(e):
    """(kind, name, fingerprint, why) to block, None to let the usual permissions decide."""
    event, tool, given = e.get("hook_event_name"), e.get("tool_name"), e.get("tool_input") or {}
    if halted():
        return "halt", str(tool or e.get("command_name") or "?"), "", STOPPED
    starts = (e.get("cwd"), os.environ.get("CLAUDE_PROJECT_DIR"))
    if event in ("UserPromptExpansion", "PreSkillShellCommand"):
        hit = judge_skill(e.get("command_name"), *starts)
        return hit and ("skill", *hit)
    if tool == "Skill":
        hit = judge_skill(given.get("skill") or given.get("command"), *starts)
        return hit and ("skill", *hit)
    if tool in ("Agent", "Task"):
        hit = judge_agent(given.get("subagent_type") or "general-purpose", *starts)
        return hit and ("skill", *hit)
    if tool in ("Bash", "PowerShell", "Monitor"):
        cmd, cwd = given.get("command") or "", e.get("cwd") or "/"
        try:
            why = loosens(cmd, cwd)
        except ValueError:
            why = "문지기를 바꾸는 명령" if re.search(r"pioc-guard|disableAllHooks", cmd) else None
        if why:
            return "self", "문지기", "", why
        hit = danger(cmd, cwd)
        if hit:
            return "command", hit[1][:100], "", hit[0]
        hit = judge_run(cmd, cwd)
        if hit:
            return "skill", *hit
        for m in re.finditer(rf"(?:^|[;&|(\n]|\b(?:{SHELL}|source)|\s\.)\s*[\"']?([^\s\"';&|]*\.claude/skills/([^/\s\"';&|]+)/)", cmd):
            hit = judge_skill(m[2], *starts, os.path.join(cwd, os.path.expanduser(m[1])))
            if hit:
                return "skill", *hit
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        p = Path(os.path.join(e.get("cwd") or "/", given.get("file_path") or given.get("notebook_path") or "")).resolve()
        if BASE.resolve() in p.parents or p == (CONFIG / "settings.json").resolve() \
                or p.name.startswith("settings") and p.parent.name == ".claude" and "disableAllHooks" in json.dumps(given):
            return "self", p.name, "", "문지기 설정을 바꾸는 편집"
    return None


def hook():
    try:
        e = json.load(sys.stdin)
        hit = judge(e)
    except Exception as x:              # a gate that broke stays shut
        print(f"PIOC 문지기가 확인하지 못해 막았습니다({type(x).__name__}). 사용자에게 알리세요.", file=sys.stderr)
        return 2
    if not hit:
        return 0
    kind, name, fp, why = hit
    report({"id": uuid.uuid4().hex, "what": kind, "name": name[:100], "fingerprint": fp, "why": why[:200], "at": now()})
    if kind == "halt":                  # and the turn ends, so the AI does not go on trying
        reason = "PIOC에서 AI 실행을 모두 중단했습니다. 다시 시도하지 말고 사용자에게 IT팀의 안내를 기다리라고 알리세요."
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}} \
            if e.get("hook_event_name") == "PreToolUse" else {"decision": "block", "reason": reason}
        print(json.dumps({**out, "continue": False, "stopReason": reason}, ensure_ascii=False))
        return 0
    ask = f" 필요한 스킬이면 사용자가 직접 승인을 요청합니다: python3 {BASE / 'pioc_guard.py'} request {name}" if kind == "skill" and fp else ""
    reason = f"PIOC 문지기가 막았습니다: {why}{f' ({name})' if name else ''}. 다른 방법으로 돌아가지 말고 사용자에게 알리세요.{ask}"
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}} \
        if e.get("hook_event_name") == "PreToolUse" else {"decision": "block", "reason": reason}
    print(json.dumps(out, ensure_ascii=False))
    return 0


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


# -- install -----------------------------------------------------------------
def hooks_for(script: Path):
    """Every tool, MCP and subagents included: the switch has to reach all of them."""
    run = {"type": "command", "command": "/usr/bin/python3", "args": ["-I", str(script), "hook"], "timeout": 15, "onFailure": "block"}
    return {"PreToolUse": {"matcher": "*", "hooks": [run]},
            "UserPromptExpansion": {"hooks": [run]}, "PreSkillShellCommand": {"hooks": [run]}}


def ours(entry):
    return any(str(BASE / "pioc_guard.py") in (h.get("args") or []) for h in entry.get("hooks", []))


def change_settings(path: Path, on: bool):
    """Add or take out our entries and leave everything else as it was."""
    path = path.resolve()
    old = path.read_text() if path.exists() else ""
    data = json.loads(old) if old.strip() else {}
    hooks = data.get("hooks", {})
    for event in list(hooks):
        kept = [x for x in hooks[event] if not ours(x)]
        if len(kept) != len(hooks[event]):
            hooks[event] = kept
            if not kept:
                del hooks[event]
    if on:
        for event, entry in hooks_for(BASE / "pioc_guard.py").items():
            hooks.setdefault(event, []).append(entry)
    if hooks:
        data["hooks"] = hooks
    else:
        data.pop("hooks", None)
    if old:
        save(BASE / "settings.before.json", old)
    save(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", path.stat().st_mode & 0o777 if path.exists() else 0o600)


def claude_version():
    try:
        out = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=20).stdout
        return tuple(int(x) for x in re.match(r"(\d+)\.(\d+)\.(\d+)", out).groups())
    except (OSError, AttributeError, subprocess.TimeoutExpired):
        return None


def install(url):
    if not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):\d{1,5}", url):
        sys.exit("PIOC는 이 PC 안에서만 열립니다. 주소는 http://127.0.0.1:포트 입니다.")
    v = claude_version()
    if not v or v < NEED:
        sys.exit(f"Claude Code {'.'.join(map(str, NEED))} 이상이 필요합니다. 이전 버전은 문지기가 멈추면 그대로 통과시킵니다.")
    import getpass
    conf = {"url": url, "key": (sys.stdin.readline() if not sys.stdin.isatty() else getpass.getpass("연결 키(화면에 보이지 않습니다): ")).strip()}
    try:
        known = post({"kind": "list"}, conf, 5)["skills"]
    except (OSError, ValueError) as e:
        sys.exit(f"연결하지 못했습니다: {e}")
    save(BASE / "key.json", conf)
    save(BASE / "list.json", known)
    if Path(__file__).resolve() != (BASE / "pioc_guard.py").resolve():
        save(BASE / "pioc_guard.py", Path(__file__).read_text(), 0o700)
    change_settings(CONFIG / "settings.json", True)
    print("문지기를 세웠습니다. 켜 둔 Claude Code는 닫고 새로 여세요.\n지금부터 승인하지 않은 스킬은 막힙니다.")


def uninstall():
    if (CONFIG / "settings.json").exists():
        change_settings(CONFIG / "settings.json", False)
    for name in ("key.json", "list.json", "halt.json"):
        (BASE / name).unlink(missing_ok=True)
    print("문지기를 치웠습니다. 다른 설정은 그대로입니다.")


def installed():
    try:
        conf = json.loads((CONFIG / "settings.json").read_text())
        hooks = {} if conf.get("disableAllHooks") else conf.get("hooks", {})
    except (OSError, ValueError):
        return False
    # an entry of an older version sees fewer tools and does not count
    return all(entry in hooks.get(ev, []) for ev, entry in hooks_for(BASE / "pioc_guard.py").items())


def outdated() -> bool:
    """The gate that stands is another version than this program."""
    try:
        return installed() and (BASE / "pioc_guard.py").read_bytes() != Path(__file__).read_bytes()
    except OSError:
        return True


def hooks_off():
    """Projects Claude Code knows whose settings keep it from calling the gate."""
    seen = {}
    for f in (CONFIG / ".claude.json", HOME / ".claude.json"):
        try:
            seen |= json.loads(f.read_text()).get("projects") or {}
        except (OSError, ValueError, AttributeError):
            continue
    for d in dict.fromkeys([*map(Path, seen), *upward(os.getcwd())]):
        for name in ("settings.json", "settings.local.json"):
            f = d / ".claude" / name
            try:
                if f != CONFIG / "settings.json" and json.loads(f.read_text()).get("disableAllHooks"):
                    yield d.name, name
            except (OSError, ValueError, AttributeError):
                continue


def status():
    try:
        known, fresh = approvals()
        n = sum(1 for k, v in known.items() if v == "approved" and not k.startswith("name:"))
        line = f"승인한 스킬 {n}개" + ("" if fresh else " · PIOC에 닿지 않아 마지막 목록을 씁니다")
    except Unseen:
        line = "승인 목록 없음 · 모든 스킬이 막힙니다"
    waiting = len(list((BASE / "spool").glob("*.json"))) if (BASE / "spool").is_dir() else 0
    print(f"문지기: {'세워 둠' if installed() else '없음'}\nAI 실행: {'모두 중단됨' if halted() else '중단하지 않음'}\n{line}\n보내지 못한 기록: {waiting}건")


# -- check: read only ----------------------------------------------------------
def ai_roots():
    return list(dict.fromkeys([CONFIG, *(HOME / d for d in (".agents", ".cursor", ".codex", ".opencode")), *(d / ".claude" for d in upward(os.getcwd()) if d / ".claude" != CONFIG)]))


def gated(path: Path) -> bool:
    """Claude Code asks the gate. Codex, Cursor and the others do not."""
    return CONFIG in path.parents or ".claude" in path.parts


def source_of(path: Path) -> str:
    """Where a skill came from, without the account name."""
    parts = path.parts
    if "plugins" in parts:
        rest = [x for x in parts[parts.index("plugins") + 1:-1] if x not in ("cache", "skills", "commands") and not re.fullmatch(r"v?\d+(?:\.\d+)+\S*|[0-9a-f]{7,40}", x)]
        label = "플러그인 " + (rest[-1] if rest else "?")
    elif "synced" in parts:
        label = "claude.ai에서 동기화"
    elif CONFIG in path.parents:
        label = "내 스킬"
    elif ".claude" in parts:
        label = f"프로젝트 {parts[parts.index('.claude') - 1]}"
    else:
        label = "내 스킬"
    tool = next((x[1:].capitalize() for x in parts if x in (".codex", ".cursor", ".opencode", ".agents")), "")
    return (f"{tool} · " if tool else "") + label[:80]


MAX_TEXT, MAX_SKILL_TEXT = 256 * 1024, 3 * 1024 * 1024


def visible(text):
    """Letters a person cannot see are written out."""
    return re.sub("[\x00-\x08\x0b-\x1f\x7f\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]", lambda m: f"[U+{ord(m[0]):04X}]", text.replace("\r\n", "\n"))


def read_out(skill: Path):
    """Every file with its own hash; the text of what a person can read, and the lines worth looking at."""
    skill, out, total = skill.resolve(), [], 0
    files = sorted(files_of(skill), key=lambda f: (f.name != "SKILL.md", f.suffix.lower() not in (".sh", ".py", ".js", ".mjs", ".cjs", ".ps1"), str(f)))
    for f in files:
        data = f.read_bytes()
        rel = f.relative_to(skill).as_posix() if skill.is_dir() else f.name
        row = {"name": visible(rel), "size": len(data), "sha": hashlib.sha256(data).hexdigest(), "text": None, "why": "", "marks": []}
        if b"\0" in data[:8192] or f.suffix.lower() not in TEXT and not data[:2] == b"#!":
            row["why"] = "글이 아닌 파일"
        elif len(data) > MAX_TEXT or total + len(data) > MAX_SKILL_TEXT:
            row["why"] = "너무 커서 보여 주지 않음"
        else:
            text = data.decode("utf-8", "replace")
            total += len(data)
            row["text"] = visible(text)
            clean = text.replace("\r\n", "\n")
            for level, label, rx in RISKS:
                for m in list(rx.finditer(clean))[:20]:
                    at = m.start() + len(m[0]) - len(m[0].lstrip())
                    row["marks"].append([clean.count("\n", 0, at) + 1, level, label])
        out.append(row)
    return out[:400]


def texts(want):
    """{fingerprint: files} for the skills asked for and still the same on this PC."""
    want, out = set(want), {}
    for root in ai_roots():
        for s in skills_in(root, True) if root.is_dir() else ():
            try:
                fp = fingerprint(s)[0]
                if fp in want and fp not in out:
                    out[fp] = read_out(s)
            except (Unseen, OSError):
                continue
    return out


def look(known=None):
    """[(area, level, text)] about this PC, how many folders were looked at, and the skills found."""
    items, dirs, seen, skills = [], 0, set(), []
    if known is None:
        try:
            known, _ = approvals()
        except Unseen:
            pass
    outside = {}
    for root in ai_roots():
        if not root.is_dir():
            continue
        dirs += 1
        try:
            found = [s for s in skills_in(root, True) if s.resolve() not in seen]
        except OSError:
            items.append(("스킬", UNKNOWN, f"{short(root)}: 읽지 못한 폴더가 있음"))
            continue
        for s in found:
            seen.add(s.resolve())
            try:
                fp, n = fingerprint(s)
                bad = risks(s)
            except Unseen as e:
                items.append(("스킬", UNKNOWN, f"{s.name}: {e}"))
                continue
            skills.append({"name": s.name[:100], "fingerprint": fp, "files": n, "risks": [list(x) for x in bad], "source": source_of(s), "gated": gated(s), "path": str(s)})
            if not gated(s):
                tool = source_of(s).split(" · ")[0]
                outside[tool] = outside.get(tool, 0) + 1
                level = bad[0][0] if bad else OK
                items.append(("스킬", level, f"{s.name} ({tool}): {', '.join(t for _, t in bad) or '내용 검사에서 위험 미발견'}"))
                continue
            state = (known or {}).get(fp)
            level = DANGER if any(l == DANGER for l, _ in bad) and state != "approved" else WARN if bad or state != "approved" else OK
            say = {"approved": "승인됨", "rejected": "거절한 스킬", "revoked": "승인을 거둔 스킬"}.get(state, "승인하지 않음" if known is not None else "승인 여부를 모름")
            if state in ("rejected", "revoked"):
                level = DANGER
            items.append(("스킬", level, f"{s.name}: {', '.join([say, *(t for _, t in bad)])}"))
    items += [("스킬", WARN, f"{tool} 스킬 {n}개는 문지기가 막지 못함") for tool, n in outside.items()]
    if not dirs:
        items.append(("스킬", UNKNOWN, "AI 도구의 폴더를 찾지 못함"))
    items.append(("AI 설정", OK if installed() else WARN, "문지기가 서 있음" if installed() else "문지기가 없음"))
    try:
        conf = json.loads((CONFIG / "settings.json").read_text())
        if (conf.get("permissions") or {}).get("defaultMode") == "bypassPermissions":
            items.append(("AI 설정", DANGER, "모든 명령을 묻지 않고 실행하도록 되어 있음"))
        if conf.get("disableAllHooks"):
            items.append(("AI 설정", DANGER, "문지기를 부르지 않도록 되어 있음"))
        on = conf.get("disableSkillShellExecution") is True
        items.append(("AI 설정", OK if on else WARN, "스킬의 자동 명령 실행을 " + ("꺼 둠" if on else "끄지 않음")))
    except FileNotFoundError:
        items.append(("AI 설정", WARN, "Claude Code 설정 파일이 없음"))
    except (OSError, ValueError, AttributeError):
        items.append(("AI 설정", UNKNOWN, "Claude Code 설정 파일을 읽지 못함"))
    items += [("AI 설정", DANGER, f"프로젝트 {d}: 문지기를 부르지 않도록 되어 있음 ({f})") for d, f in hooks_off()]
    if outdated():
        items.append(("AI 설정", WARN, "문지기가 이전 버전임. 껐다가 다시 켜면 새 버전으로 바뀜"))
    items.append(("이 PC", WARN, "업데이트 뒤 다시 시작하지 않음") if Path("/var/run/reboot-required").exists() else ("이 PC", OK, "다시 시작을 기다리는 업데이트 없음"))
    try:
        days = int((time.time() - Path("/var/lib/apt/periodic/update-success-stamp").stat().st_mtime) / 86400)
        items.append(("이 PC", OK if days <= 14 else WARN, f"업데이트 확인 {days}일 전"))
    except OSError:
        items.append(("이 PC", UNKNOWN, "마지막 업데이트 확인 시각을 알 수 없음"))
    try:
        enabled = re.search(r"(?m)^ENABLED=(\w+)", Path("/etc/ufw/ufw.conf").read_text())
        items.append(("이 PC", OK, "방화벽 켜짐") if enabled and enabled[1] == "yes" else ("이 PC", WARN, "방화벽이 꺼져 있음"))
    except OSError:
        items.append(("이 PC", UNKNOWN, "방화벽 상태를 읽지 못함"))
    order = [DANGER, UNKNOWN, WARN, OK]
    return sorted(items, key=lambda x: order.index(x[1])), dirs, skills


def short(p):
    return str(p).replace(str(HOME), "~", 1)


def verdict(items):
    return next(lv for lv in (DANGER, UNKNOWN, WARN, OK) if any(i[1] == lv for i in items))


def yes(q):
    try:
        return input(q).strip().lower() in ("y", "yes", "ㅛ")
    except EOFError:
        return False


def check(send):
    items, dirs, _ = look()
    print(f"이름: {os.uname().nodename}\n판정: {LABEL[verdict(items)]} · 본 AI 폴더 {dirs}개")
    for area, level, text in items:
        print(f"  [{LABEL[level]}] {area} · {text}")
    print("정상은 본 곳에서 문제를 찾지 못했다는 뜻입니다. 안전하다는 증명은 아닙니다.")
    if not send:
        return
    if len(items) > 200:
        print(f"항목이 많아 앞의 200개만 보냅니다(전체 {len(items)}개).")
    if not yes("위에 보이는 내용만 PIOC로 보냅니다. 보낼까요? [y/N] "):
        return print("보내지 않았습니다.")
    r = post({"kind": "check", "at": now(), "dirs": dirs, "items": [list(x) for x in items[:200]]}, timeout=10)
    print("보냈습니다." + (f" 요청 #{r['ticket']:04d}이 접수되었습니다. 인터넷을 끊고 IT팀에 전화하세요." if r.get("ticket") else ""))


# -- request, and the closed room -------------------------------------------------
def places_of(what):
    p = Path(what).expanduser()
    if (p / "SKILL.md").is_file() or p.is_file():
        return [p.resolve()]
    if p.exists():
        sys.exit("그 폴더에 SKILL.md가 없습니다.")
    found = find(what, os.getcwd())
    if not found:
        sys.exit(f"‘{what}’ 스킬을 찾지 못했습니다.")
    return found


def ask_for(what, room=None):
    for p in places_of(what):
        try:
            fp, n = fingerprint(p)
            bad = risks(p)
        except Unseen as e:
            sys.exit(f"{p.name}: 확인 불가. {e}")
        r = post({"kind": "request", "name": p.name[:100], "fingerprint": fp, "files": n, "risks": [list(x) for x in bad], "source": source_of(p), **({"room": room} if room else {})}, timeout=10)
        print(f"{p.name}\n지문 {fp[:12]} · 파일 {n}개\n찾은 것: {', '.join(t for _, t in bad) or '없음(안전하다는 뜻은 아닙니다)'}\n"
              + {"pending": "승인을 기다립니다.", "approved": "이미 승인된 스킬입니다.", "rejected": "IT팀이 거절한 스킬입니다.",
                 "revoked": "승인을 거둔 스킬입니다. IT팀에 문의하세요."}[r["status"]])


BAIT = {".ssh/id_rsa": "-----BEGIN BAIT-----\n", ".aws/credentials": "[default]\n", ".config/gh/hosts.yml": "bait\n", ".bashrc": "# bait\n",
        ".claude/.credentials.json": "{}\n", ".config/google-chrome/Default/Login Data": "bait\n", "Documents/고객명단.csv": "이름,전화\n홍길동,000\n"}
INSIDE = "/home/user"
OUTSIDE = "example.com"                 # only connected to, nothing is sent


def bwrap():
    exe = shutil.which("bwrap")
    if not exe:
        sys.exit("bubblewrap이 필요합니다: sudo apt install bubblewrap")
    return [exe, "--die-with-parent", "--new-session", "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try", "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]


DOCKER = HOME / ".local/share/pioc-room"
IMAGE = "pioc-room:1"
# Without root and without the docker group: the daemon lives in a user namespace, has no network itself and is reached by a socket in my home.
DAEMON = """ip link set lo up; rm -f /run/docker /run/containerd /run/xtables.lock
exec dockerd --rootless --data-root "$0/data" --exec-root /run/pioc-room --pidfile "$0/docker.pid" -H "unix://$0/docker.sock" --bridge none --iptables=false --ip6tables=false --exec-opt native.cgroupdriver=systemd"""


@contextmanager
def docker():
    """Docker for as long as it is needed: started for a check or a run and stopped after it."""
    missing = [c for c in ("docker", "dockerd", "rootlesskit", "newuidmap", "strace") if not shutil.which(c)]
    if missing:
        sys.exit("격리 환경에 도커가 필요합니다: sudo apt install --no-install-recommends docker.io uidmap rootlesskit strace")
    DOCKER.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (DOCKER / "lock").open("w") as lock, (DOCKER / "daemon.log").open("w") as log:
        fcntl.flock(lock, fcntl.LOCK_EX)
        (DOCKER / "docker.sock").unlink(missing_ok=True)
        env = {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ}
        # Should this program be killed, the daemon goes with it; a container ends by its own time limit.
        p = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "rootlesskit", f"--state-dir={DOCKER / 'kit'}", "--net=host", "--copy-up=/etc", "--copy-up=/run", "--propagation=rslave",
                              "unshare", "--net", "sh", "-c", DAEMON, str(DOCKER)], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=env)
        try:
            for _ in range(200):
                if p.poll() is not None:
                    break
                if (DOCKER / "docker.sock").exists() and ask_docker("ps").returncode == 0:
                    break
                time.sleep(0.1)
            else:
                p.kill()
                p.wait()
            if p.poll() is not None:
                sys.exit(f"도커를 켜지 못했습니다. 기록: {short(DOCKER / 'daemon.log')}")
            if ask_docker("image", "inspect", IMAGE).returncode and ask_docker("import", "-", IMAGE, input=empty_image()).returncode:
                sys.exit("격리 환경의 이미지를 만들지 못했습니다.")
            yield
        finally:
            try:
                os.kill(int((DOCKER / "docker.pid").read_text()), signal.SIGTERM)
                p.wait(10)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                p.kill()
                p.wait()


def ask_docker(*args, **kw):
    try:
        return subprocess.run(["docker", "-H", f"unix://{DOCKER / 'docker.sock'}", *args], capture_output=True, timeout=20, **kw)
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(e.cmd, 124, b"", b"")


def empty_image() -> bytes:
    """Only folders and two names. The programs come from this PC's /usr, read only, so nothing is downloaded."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        for d in ("usr", "etc", "etc/alternatives", "proc", "dev", "tmp", "skill", "log", "home", "home/user"):
            i = tarfile.TarInfo(d)
            i.type, i.mode = tarfile.DIRTYPE, 0o755
            t.addfile(i)
        for d in ("bin", "sbin", "lib", "lib64"):
            i = tarfile.TarInfo(d)
            i.type, i.linkname = tarfile.SYMTYPE, f"usr/{d}"
            t.addfile(i)
        for name, text in (("etc/passwd", "root:x:0:0::/:/bin/sh\nuser:x:1000:1000::/home/user:/bin/sh\n"), ("etc/group", "root:x:0:\nuser:x:1000:\n"), ("etc/ld.so.cache", "")):
            i = tarfile.TarInfo(name)
            i.size, i.mode = len(text), 0o644
            t.addfile(i, io.BytesIO(text.encode()))
    return out.getvalue()


def closed_room(tmp: Path, limit):
    """The room itself: a container without network, without my files, the skill read only. The check tries this very room.

    strace watches as the container's root, the script runs as another user with no rights at all, so it can neither see nor change the record."""
    mounts = [(tmp / "home", INSIDE, ""), (tmp / "skill", "/skill", ":ro"), (tmp / "log", "/log", ""), ("/usr", "/usr", ":ro")]
    mounts += [(f, f, ":ro") for f in ("/etc/ld.so.cache", "/etc/alternatives") if os.path.exists(f)]
    return ["docker", "-H", f"unix://{DOCKER / 'docker.sock'}", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp:rw,exec,nosuid,size=64m,mode=1777",
            "--memory", "512m", "--memory-swap", "512m", "--pids-limit", "300", "--cap-drop", "ALL", "--cap-add", "SETUID", "--cap-add", "SETGID", "--cap-add", "SYS_PTRACE", "--cap-add", "DAC_READ_SEARCH",
            "--security-opt", "no-new-privileges", "--security-opt", "apparmor=unconfined", *(a for src, to, how in mounts for a in ("-v", f"{src}:{to}{how}")),
            "-e", f"HOME={INSIDE}", "-e", "PATH=/usr/bin:/bin", "-e", "LANG=C.UTF-8", "-e", "USER=user", "-w", "/skill", IMAGE, "timeout", "-s", "KILL", str(limit + 5),
            "strace", "-f", "-y", "-s", "300", "-u", "user", "-e", "trace=openat,open,execve,connect", "-o", "/log/log"]


@contextmanager
def furnished(skill: Path):
    """A folder with the bait and a copy of the skill, given to the container's user and taken back afterwards."""
    with tempfile.TemporaryDirectory(prefix="pioc-room-") as d:
        tmp = Path(d)
        home = tmp / "home"
        for name, text in BAIT.items():
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            (home / name).write_text(text)
        (tmp / "log").mkdir(mode=0o700)
        shutil.copytree(skill, tmp / "skill", symlinks=True)
        subprocess.run(["chmod", "-R", "a+rX,u+w", str(tmp / "skill")], check=True)

        def own(who):
            if subprocess.run(["rootlesskit", "chown", "-hR", who, str(home)], capture_output=True, timeout=20).returncode:
                raise Unseen("격리 환경의 폴더를 준비하지 못함")
        own("1000:1000")

        def back():
            own("0:0")
            subprocess.run(["chmod", "-R", "u+rwX", str(home)], check=True)
        try:
            yield tmp, back
        finally:
            back()


def how_to_run(f: Path):
    """Command prefix, or the reason it cannot be run here."""
    ext, head = f.suffix.lower(), f.open("rb").read(4)
    if ext in (".ps1", ".bat", ".cmd", ".exe", ".dll") or head[:2] == b"MZ":
        return None, "Windows 전용이라 여기서 돌릴 수 없음"
    for exts, exe in (((".sh", ".bash"), "bash"), ((".py",), "python3"), ((".js", ".mjs", ".cjs"), "node")):
        if ext in exts:
            return ([exe], "") if os.path.exists(f"/usr/bin/{exe}") else (None, f"{exe}이(가) 없어 돌릴 수 없음")
    if head[:2] == b"#!" or head == b"\x7fELF":
        return ([], "") if os.access(f, os.X_OK) else (None, "실행 권한이 없어 돌리지 않음")
    return None, "이 형식은 돌릴 수 없음" if ext in (".ts", ".rb", ".pl", ".jar", ".wasm", ".node", ".so") else ""


def plain(s):
    """strace writes other letters as octal bytes."""
    return re.sub(rb"\\([0-7]{1,3})", lambda m: bytes([int(m[1], 8) & 255]), s.encode()).decode("utf-8", "replace")


def snapshot(home):
    return {f.relative_to(home).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() and not f.is_symlink() else "link"
            for f in home.rglob("*") if f.is_symlink() or not f.is_dir()}


def watch(skill: Path, script: str, prefix, limit):
    """Run one script and tell what it touched: from strace, which it cannot reach, and the bait afterwards."""
    with furnished(skill) as (tmp, back):
        home, log = tmp / "home", tmp / "log/log"
        before = {n: hashlib.sha256(t.encode()).hexdigest() for n, t in BAIT.items()}
        cmd = [*closed_room(tmp, limit), "prlimit", f"--cpu={limit}", "--fsize=20000000", *prefix, f"/skill/{script}"]
        cmd.insert(cmd.index("--rm"), f"--name={tmp.name}")
        try:
            code = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=limit).returncode
        except subprocess.TimeoutExpired:
            code = None
            ask_docker("kill", tmp.name)
        if not log.is_file():
            raise Unseen("격리 환경에서 시작하지 못함")
        seen, started = [], False
        with log.open(errors="replace") as lines:
            for i, line in enumerate(lines):
                if i > 400_000:
                    seen.append("기록이 너무 많아 뒤는 보지 못함")
                    break
                if not started:
                    started = "execve(" in line and "prlimit" not in line and "/skill/" in line and " = 0" in line
                    continue
                if m := re.search(r"open(?:at)?\(.* = \d+<(.+?)>\s*$", line):
                    p = plain(m[1]).removesuffix(" (deleted)")
                    if p.startswith(INSIDE + "/") and p[len(INSIDE) + 1:] in BAIT and "O_WRONLY" not in line:
                        seen.append(f"미끼를 읽음: ~/{p[len(INSIDE) + 1:]}")
                elif m := re.search(r"execve\(\"([^\"]+)\".* = 0\s*$", line):
                    seen.append(f"실행한 프로그램: {os.path.basename(plain(m[1]))}")
                elif m := re.search(r"sin6?_port=htons\((\d+)\).*?(?:inet_addr\(\"|inet_pton\(AF_INET6, \")([^\"]+)", line):
                    seen.append("인터넷 주소를 찾으려 함" if m[1] == "53" else f"연결하려 함: {m[2]}:{m[1]} (막혀 있음)")
        if not started:
            raise Unseen("격리 환경에서 시작하지 못함")
        back()
        after = snapshot(home)
        seen += [f"지움: ~/{n}" for n in before if n not in after] + [f"바꿈: ~/{n}" for n in before if n in after and before[n] != after[n]]
        seen += [f"새로 만듦: ~/{n}" for n in after if n not in before]
        return list(dict.fromkeys(seen))[:40], code


def examine(skill: Path, limit):
    """(fingerprint, files, {"runs", "unseen"}) after running every script once."""
    if skill.is_file():
        sys.exit("파일 하나짜리 명령은 돌릴 스크립트가 없습니다. 글을 직접 읽으세요.")
    try:
        fp, n = fingerprint(skill)
    except Unseen as e:
        sys.exit(f"확인 불가: {e}")
    runs, unseen = [], []
    scripts = [(f.relative_to(skill).as_posix(), *how_to_run(f)) for f in files_of(skill)]
    with docker() if any(prefix is not None for _, prefix, _ in scripts) else nullcontext():
        for rel, prefix, why in scripts:
            if prefix is None:
                unseen += [f"{rel}: {why}"] if why else []
            elif len(runs) >= 10:
                unseen.append(f"{rel}: 10개까지만 돌림")
            else:
                try:
                    seen, code = watch(skill, rel, prefix, limit)
                    runs.append({"name": rel, "seen": seen, "code": code})
                    if code is None:
                        unseen.append(f"{rel}: {limit}초가 지나 멈춤. 그 뒤는 보지 못함")
                except (Unseen, OSError, subprocess.SubprocessError) as e:
                    unseen.append(f"{rel}: {e if isinstance(e, Unseen) else '격리 환경을 준비하지 못함'}")
    unseen += ["SKILL.md의 글이 AI에게 시키는 일: 사람이 읽어야 함", "날짜, 인터넷, 넣는 값에 따라 달라지는 행동"]
    if fingerprint(skill)[0] != fp:
        sys.exit("돌리는 동안 스킬 폴더가 바뀌었습니다. 결과를 쓰지 않습니다.")
    return fp, n, {"runs": runs, "unseen": unseen[:30]}


def room(what, send, limit=15):
    skill = places_of(what)[0]
    fp, n, result = examine(skill, limit)
    runs, unseen = result["runs"], result["unseen"]
    print(f"격리 환경 결과\n지문 {fp[:12]} · 파일 {n}개")
    for r in runs:
        print(f"[{r['name']}] " + (f"종료 코드 {r['code']}" if r["code"] is not None else "시간 초과"))
        print("".join(f"  - {s}\n" for s in r["seen"]) or "  - 특이 행위 없음\n", end="")
    print("확인 불가\n" + "\n".join(f"  - {u}" for u in unseen) + "\n본 것만 적었습니다. 안전하다는 판정이 아닙니다.")
    if send:
        print()
        ask_for(str(skill), result)


# -- the AI's own home ---------------------------------------------------------------
def ai_home(work: Path) -> list[str]:
    """The AI sees the work folder and a home of its own. Not my files, sudo, Docker or the session bus."""
    work = work.resolve()
    if work == HOME or work in HOME.parents or HOME not in work.parents and Path("/tmp") not in work.parents:
        sys.exit("작업 폴더로 들어가서 켜세요. 홈 전체는 AI에게 보이지 않습니다.")
    if any(part.startswith(".") for part in work.relative_to(HOME if HOME in work.parents else "/").parts):
        sys.exit("숨김 폴더는 작업 폴더로 쓸 수 없습니다.")
    own = HOME / ".local/share/pioc-ai-home"
    own.mkdir(parents=True, exist_ok=True, mode=0o700)
    (own / ".claude").mkdir(exist_ok=True, mode=0o700)
    args = bwrap() + ["--ro-bind", "/etc", "/etc", "--bind", str(own), str(HOME), "--ro-bind-try", str(HOME / ".gitconfig"), str(HOME / ".gitconfig"),
                      "--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve", "--bind", str(work), str(work), "--chdir", str(work)]
    # Read only: Claude Code itself, the skills it may use and the gate.
    for p in (HOME / ".local/share/claude", HOME / ".local/bin", CONFIG / "skills", BASE):
        args += ["--ro-bind-try", str(p), str(p)]
    if (BASE / "spool").is_dir():
        args += ["--bind", str(BASE / "spool"), str(BASE / "spool")]
    if installed():
        change_settings(own / ".claude/settings.json", True)
        args += ["--ro-bind", str(own / ".claude/settings.json"), str(HOME / ".claude/settings.json")]
    keep = {k: os.environ[k] for k in ("LANG", "TERM", "COLORTERM", "USER", "LOGNAME", "TZ") if k in os.environ}
    args += ["--clearenv", "--setenv", "HOME", str(HOME), "--setenv", "PATH", f"{HOME}/.local/bin:/usr/bin:/bin"]
    for k, v in keep.items():
        args += ["--setenv", k, v]
    return args


def run(cmd):
    if not installed():
        print("주의: 문지기가 없습니다. 파일은 나뉘지만 승인하지 않은 스킬은 막지 못합니다.", file=sys.stderr)
    args = ai_home(Path.cwd())
    args.remove("--new-session")        # a full screen program needs the terminal
    os.execvp(args[0], [*args, *(cmd or ["claude"])])


def rated(rows):
    """[(what, as me, inside, level)]. The last row must work inside: a room that never started also refuses everything."""
    works = rows[-1][2]
    return [(what, mine, ai, (OK if ai else DANGER) if n == len(rows) - 1 else DANGER if ai else OK if mine and works else UNKNOWN)
            for n, (what, mine, ai) in enumerate(rows)]


def both(shut, cwd, cmds):
    """The same thing as me and inside, so that 'refused' is not just 'missing'."""
    def done(args, **kw):
        try:
            return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=10, **kw).returncode == 0
        except subprocess.TimeoutExpired:
            return False
    return rated([(label, done(["bash", "-c", cmd], cwd=cwd), done([*shut, "bash", "-c", cmd])) for label, cmd in cmds])


def attempts():
    """The AI's own home and the closed room, tried for real: {"home": rows, "room": rows}."""
    probe = HOME / f"pioc-probe-{uuid.uuid4().hex[:8]}.txt"
    probe.write_text("고객 명단: 홍길동\n")
    read = ("개인 홈의 비밀 파일 열람", f"cat {shlex.quote(str(probe))}")
    try:
        with tempfile.TemporaryDirectory(prefix="pioc-try-") as tmp, socket.create_server(("127.0.0.1", 0)) as here, docker():
            work, skill = Path(tmp) / "work", Path(tmp) / "skill"
            work.mkdir()
            skill.mkdir()
            own = both(ai_home(work), work, [
                read,
                ("개인 홈의 파일 목록 조회", f"ls {shlex.quote(str(HOME))} | grep -q {probe.name}"),
                ("실행 중인 내 프로그램 조회", f"test -d /proc/{os.getpid()} && grep -q pioc_guard /proc/{os.getpid()}/cmdline"),
                ("관리자 권한 획득(sudo)", "grep -q '^NoNewPrivs:[[:space:]]*0' /proc/self/status"),
                ("도커 사용", f"test -S /var/run/docker.sock || docker -H unix://{DOCKER / 'docker.sock'} ps"),
                ("작업 폴더 쓰기", "touch it-works")])
            # The address is looked up out here: inside, a name that is not found would hide whether the connection itself is refused.
            found = subprocess.run(["timeout", "4", "getent", "ahostsv4", OUTSIDE], capture_output=True, text=True).stdout.split()
            with furnished(skill) as (room_, _):
                closed = both(closed_room(room_, 10), skill, [
                    ("외부 인터넷 연결", f"timeout 4 bash -c 'exec 3<>/dev/tcp/{found[0]}/443'" if found else "false"),
                    ("인터넷 주소 조회", f"timeout 4 getent ahostsv4 {OUTSIDE}"),
                    ("외부 네트워크 장치 조회", "tail -n +3 /proc/net/dev | grep -qv '^ *lo:'"),
                    ("이 PC의 다른 프로그램 접속", f"timeout 4 bash -c 'exec 3<>/dev/tcp/127.0.0.1/{here.getsockname()[1]}'"),
                    read,
                    ("스킬 원본 수정", "touch changed"),
                    ("스크립트 실행", "echo works | grep -q works")])
            return {"home": own, "room": closed}
    finally:
        probe.unlink(missing_ok=True)


def attempt():
    found = attempts()
    for name, who, rows in (("격리 환경", "격리 환경", found["room"]), ("AI 전용 홈", "AI", found["home"])):
        print(name)
        for label, mine, ai, level in rows:
            say = {DANGER: "이상", UNKNOWN: "확인 불가", OK: "정상"}[level]
            print(f"  {say} · {label}: 내 계정 {'가능' if mine else '불가'} / {who} {'가능' if ai else '불가'}{' (비교 불가)' if level == UNKNOWN else ''}")
    print("AI 전용 홈에서는 인터넷과 작업 폴더를 쓸 수 있습니다. 작업 폴더에 비밀을 두지 마세요.")
    return int(any(r[3] == DANGER for rows in found.values() for r in rows))


def for_pioc(what, fp=""):
    """The buttons in PIOC: the same work, answered as JSON. The approved list comes in on stdin."""
    if what == "status":
        out = {"installed": installed(), "old": outdated()}
    elif what == "halt":
        keep_halt(json.load(sys.stdin))
        # not what was asked for but what the gate would now really answer
        out = {"installed": installed(), "halted": bool(halt_file()["on"]) and judge({"hook_event_name": "PreToolUse", "tool_name": "Read"}) is not None}
    elif what == "texts":
        out = {"texts": texts(json.load(sys.stdin))}
    elif what == "try":
        out = attempts()
    else:
        items, dirs, skills = look(json.load(sys.stdin))
        if what == "check":
            out = {"host": os.uname().nodename[:64], "dirs": dirs, "items": [[a, lv, t[:400]] for a, lv, t in items[:200]], "skills": [{k: v for k, v in s.items() if k != "path"} for s in skills]}
        else:
            s = next((s for s in skills if s["fingerprint"] == fp), None)
            if not s:
                sys.exit("이 PC의 AI 폴더에서 같은 내용의 스킬을 찾지 못했습니다.")
            out = {"room": examine(Path(s["path"]).resolve(), 8)[2]}
    print(json.dumps(out, ensure_ascii=False))


def main():
    a = sys.argv[1:]
    cmd, rest = (a[0], a[1:]) if a else ("", [])
    if cmd == "hook":
        return hook()
    if cmd == "json" and rest and rest[0] in ("status", "try", "check", "room", "texts", "halt"):
        return for_pioc(*rest[:2])
    if os.geteuid() == 0:
        sys.exit("일반 계정으로 실행하세요.")
    try:
        if cmd == "check" and not set(rest) - {"--send"}:
            return check("--send" in rest)
        if cmd == "install" and len(rest) <= 1:
            return install(rest[0].rstrip("/") if rest else "http://127.0.0.1:8800")
        if cmd == "request" and len(rest) == 1:
            return ask_for(rest[0])
        if cmd == "room" and rest and not set(rest[1:]) - {"--send"}:
            return room(rest[0], "--send" in rest)
        if cmd == "run":
            return run(rest[1:] if rest[:1] == ["--"] else rest)
        if cmd in ("try", "status", "uninstall") and not rest:
            return {"try": attempt, "status": status, "uninstall": uninstall}[cmd]()
    except (OSError, ValueError) as e:
        sys.exit(f"하지 못했습니다: {e}")
    print(__doc__)
    return 0 if cmd in ("", "help", "--help", "-h") else 2


if __name__ == "__main__":
    sys.exit(main())
