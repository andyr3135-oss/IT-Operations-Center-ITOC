import { ReactNode, useContext, useEffect, useState } from "react";
import { Ban, Check, ChevronLeft, CalendarClock, CirclePlay, DoorClosed, FileText, FlaskConical, Laptop, PhoneCall, Save, OctagonX, ScanSearch, ScrollText, Search, Send, ShieldAlert, ShieldCheck, X } from "lucide-react";
import { api, Json } from "./api";
import { go } from "./route";
import { ago, AppCtx, clock, Empty, Loading, PageHead, Panel, tno, useApp, useLoad } from "./ui";

type Section = { key: "ok" | "ask" | "never" | "done"; label: string; lines: string[] };
type Manual = { halted: boolean; phone: string; at: string | null; sections: Section[] };
const TONE: Record<string, string> = { ok: "ok", ask: "warn", never: "bad", done: "info" };
const NAME: Record<string, string> = { ok: "정상", warn: "주의", unknown: "확인 불가", danger: "위험" };
const LEVEL: Record<string, string> = { ok: "ok", warn: "warn", unknown: "info", danger: "bad" };

/** "[개발] ..." marks a line for people whose AI runs commands on their PC. */
function Line({ text }: { text: string }) {
  const dev = text.startsWith("[개발]");
  return <>{dev && <><span className="tag">개발</span>{" "}</>}{dev ? text.slice(4).trim() : text}</>;
}

/** One button that starts a job on this PC: which one is running, and why it failed. */
function useJob() {
  const [busy, setBusy] = useState("");
  const [bad, setBad] = useState("");
  const run = async (name: string, start: () => Promise<Json>, done: (r: Json) => void) => {
    setBusy(name);
    setBad("");
    try {
      done(await start());
    } catch (e) {
      setBad((e as Error).message);
    } finally {
      setBusy("");
    }
  };
  return { busy, bad, run };
}

type Found = { name: string; fingerprint: string; status: string | null; gated: boolean };
type Look = { id: string; at: string; host: string; dirs: number; level: string; items: [string, string, string][]; skills: Found[] };

let kept: { r: Look; sent: boolean } | null = null;   // still there after a look at another tab

/** Looks at the PC PIOC runs on. Nothing is kept until the person sends it. */
function PcCheck({ changed }: { changed?: () => void }) {
  const [r, setR] = useState<Look | null>(kept?.r ?? null);
  const [said, setSaid] = useState("");
  const [sent, setSent] = useState(kept?.sent ?? false);
  useEffect(() => { kept = r && { r, sent }; }, [r, sent]);
  const job = useJob();
  const look = () => job.run("look", () => api.post("/api/ai/look"), (x) => { setR(x); setSaid(""); setSent(false); });
  const fresh = r?.skills.filter((s) => s.gated && !s.status) || [];
  return (
    <section className={`panel ai-banner ${r ? LEVEL[r.level] : ""}`} aria-label="내 PC 점검">
      <div className="row between">
        <div className="row"><Laptop size={24} aria-hidden="true" />
          <div><h2>{r ? `점검 결과: ${NAME[r.level]}` : "내 PC 점검"}</h2>
            <span className="small muted">{r ? `${r.host} · ${clock(r.at)} · AI 폴더 ${r.dirs}개 점검` : "읽기만 합니다. 보내기 전에는 저장하지 않습니다."}</span></div>
        </div>
        <div className="row">
          {r && fresh.length > 0 && <button className="btn" disabled={!!job.busy} onClick={() => job.run("ask", () => api.post(`/api/ai/look/${r.id}/request`, { fingerprints: fresh.map((s) => s.fingerprint) }), () => {
            setR({ ...r, skills: r.skills.map((s) => ({ ...s, status: s.status || (s.gated ? "pending" : null) })) });
            setSaid(`스킬 ${fresh.length}개의 승인을 요청했습니다.`);
            changed?.();
          })}><ShieldCheck size={16} aria-hidden="true" />스킬 {fresh.length}개 승인 요청</button>}
          {r && <button className="btn" disabled={!!job.busy || sent} onClick={() => job.run("send", () => api.post(`/api/ai/look/${r.id}/send`), (x) => { setSent(true); setSaid(x.ticket ? `보냈습니다. 요청 ${tno(x.ticket)}이 접수되었습니다.` : "보냈습니다."); changed?.(); })}><Send size={16} aria-hidden="true" />{sent ? "보냄" : "IT팀에 보내기"}</button>}
          <button className={`btn ${r ? "" : "primary"}`} disabled={!!job.busy} onClick={look}><ScanSearch size={16} aria-hidden="true" />{job.busy === "look" ? "점검하는 중…" : r ? "다시 점검" : "점검하기"}</button>
        </div>
      </div>
      {job.bad && <div className="callout bad" role="alert">{job.bad}</div>}
      {said && <div className="callout ok" role="status">{said}</div>}
      {r && <Levels key={r.id} items={r.items} />}
    </section>
  );
}

/** How many of each level, and the items of the one that is chosen: the worst first. */
function Levels({ items }: { items: [string, string, string][] }) {
  const all = ["danger", "unknown", "warn", "ok"].map((lv) => [lv, items.filter((x) => x[1] === lv)] as const);
  const [lv, setLv] = useState(all.find(([, xs]) => xs.length)?.[0] || "ok");
  return (
    <div className="stack">
      <div className="ai-levels" role="group" aria-label="등급별로 보기">
        {all.map(([k, xs]) => <button key={k} className={LEVEL[k]} aria-pressed={lv === k} disabled={!xs.length} onClick={() => setLv(k)}><span>{NAME[k]}</span><b>{xs.length}</b></button>)}
      </div>
      <ul className="ai-lines ai-scroll" aria-label="점검 결과" tabIndex={0}>{items.filter((x) => x[1] === lv).map((x, i) => <li key={i}><span className="tag">{x[0]}</span><span>{x[2]}</span></li>)}</ul>
      {lv === "ok" && <span className="small muted">본 곳에서 문제를 찾지 못했다는 뜻입니다. 안전하다는 증명은 아닙니다.</span>}
    </div>
  );
}

/** What the gate would do with the skills of this PC if it went up now. */
function Preview({ r }: { r: Look }) {
  const mine = r.skills.filter((s) => s.gated);
  const names = [...new Set(mine.map((s) => s.name))];
  const shut = names.filter((n) => mine.some((s) => s.name === n && s.status !== "approved"));   // every place of a name has to be approved
  const why = (n: string) => { const st = mine.filter((s) => s.name === n).map((s) => s.status); return st.includes("rejected") ? "거절" : st.includes("revoked") ? "승인 철회" : st.includes("pending") ? "승인 대기" : "요청 안 함"; };
  const unseen = r.items.filter(([a, lv]) => a === "스킬" && lv === "unknown").length;
  const outside = r.skills.length - mine.length;
  return (
    <div className="stack" role="group" aria-label="적용 시 영향">
      <div className="ai-pre"><div className="ok"><span>실행 허용</span><b>{names.length - shut.length}</b></div><div className="bad"><span>차단</span><b>{shut.length + unseen}</b></div></div>
      {shut.length > 0 && <details open={shut.length <= 8}><summary>차단 대상 스킬 {shut.length}</summary><ul className="ai-lines ai-scroll">{shut.map((n) => <li key={n}><span className="tag warn">{why(n)}</span><span>{n}</span></li>)}</ul></details>}
      {unseen > 0 && <span className="small">확인 불가 스킬 {unseen}개도 차단됩니다.</span>}
      <span className="small muted">Claude Code에 내장된 스킬은 그대로 실행됩니다. 다른 작업 폴더에 든 스킬은 세지 않았습니다.{outside > 0 && ` Codex 같은 다른 AI 도구의 스킬 ${outside}개는 막지 못합니다.`}</span>
      {shut.length > 0 && <div><a className="btn small" href="#/safe/skills">스킬 목록에서 먼저 정리</a></div>}
    </div>
  );
}

/** Admin: the gate on this PC, up or down. */
function Gate() {
  const app = useApp();
  const [on, setOn] = useState<boolean | null>(null);
  const [old, setOld] = useState(false);
  const [sure, setSure] = useState(false);
  const [pre, setPre] = useState<Look | null>(null);
  const job = useJob();
  const { run } = job;
  useEffect(() => { run("see", () => api.get("/api/ai/gate"), (r) => { setOn(r.installed); setOld(r.old); }); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (to: boolean) => { setSure(false); run("set", () => api.post("/api/ai/gate", { on: to }), (r) => {
    setOn(r.installed);
    setOld(r.old);
    app.toast(to ? "문지기를 켰습니다. 열어 둔 Claude Code는 닫고 새로 여세요." : "문지기를 껐습니다.");
    app.bump();
  }); };
  return (
    <section className="panel ai-gate" aria-label="이 PC의 문지기">
      <div className="row between">
        <span className="row"><DoorClosed size={20} aria-hidden="true" /><b>이 PC의 문지기</b><span className={`tag ${on ? "ok" : on === false ? "warn" : ""}`}>{on ? "켜짐" : on === false ? "꺼짐" : job.bad ? "확인 불가" : "확인 중"}</span></span>
        {!sure && <button className={`btn ${on ? "" : "primary"}`} disabled={on === null || !!job.busy} onClick={() => (on ? setSure(true) : run("look", () => api.post("/api/ai/look"), (x) => { setPre(x); setSure(true); }))}>{job.busy === "look" ? "막힐 것을 찾는 중…" : job.busy === "set" ? "바꾸는 중…" : on ? "끄기" : "켜기"}</button>}
      </div>
      {on && old && !sure && <div className="callout warn row between"><span>문지기가 이전 버전입니다. 새 버전을 적용해야 보강한 차단 기준이 동작합니다.</span><button className="btn small primary" disabled={!!job.busy} onClick={() => set(true)}>새 버전 적용</button></div>}
      {sure && !on && pre && <Preview r={pre} />}
      {sure && (
        <div className="callout warn row between">
          <span>{on ? "승인하지 않은 스킬도 다시 실행됩니다." : "이 PC의 Claude Code에서 승인하지 않은 스킬이 모두 차단됩니다. 필요하면 언제든 해제할 수 있습니다."}</span>
          <span className="row"><button className="btn small" onClick={() => setSure(false)}>취소</button><button className="btn small primary" onClick={() => set(!on)}>{on ? "문지기 끄기" : "문지기 켜기"}</button></span>
        </div>
      )}
      {job.bad && <div className="callout bad" role="alert">{job.bad}</div>}
    </section>
  );
}

type Halted = { on: boolean; at: string | null; by: string | null; reason: string; installed: boolean | null };
const WHY = ["이상 동작 확인", "자료 유출 의심", "사고 신고 접수", "중단 훈련"];

/** Staff: stop everything the AI would start. Going on again is for an admin, with a reason. */
function Halt() {
  const app = useApp();
  const [h, , err] = useLoad<Halted>("ai-halt", (sig) => api.get("/api/ai/halt", sig), [app.tick], 30000);
  const [sure, setSure] = useState(false);
  const [why, setWhy] = useState(WHY[0]);
  const [reason, setReason] = useState("");
  const job = useJob();
  const set = (on: boolean) => job.run("set", () => api.post("/api/ai/halt", { on, reason: on ? why : reason }), () => {
    app.toast(on ? "AI 실행을 모두 중단했습니다." : "AI 실행을 다시 허용했습니다.");
    setReason("");
  }).finally(() => { setSure(false); app.bump(); });      // a failed step still leaves a decision to show
  const admin = app.me.role === "admin";
  const leak = !!h?.on && h.installed !== true;
  return (
    <section className={`panel ai-banner ai-halt ${h?.on ? "bad" : ""}`} aria-label="AI 실행 중단">
      <div className="row between">
        <h2 className="row"><OctagonX size={22} aria-hidden="true" />{h?.on ? "AI 실행을 모두 중단함" : "AI 실행"}{h && !h.on && <span className="tag ok">허용 중</span>}</h2>
        {h && !h.on && !sure && <button className="btn danger" disabled={!!job.busy} onClick={() => setSure(true)}>모두 중단</button>}
      </div>
      {!h && err && <div className="callout bad" role="alert">{err}</div>}
      {h && !h.on && sure && (
        <form className="stack" onSubmit={(e) => { e.preventDefault(); set(true); }}>
          <span>이 PC의 Claude Code에서 스킬, 명령, 편집, MCP까지 새 실행을 모두 막습니다. 이미 돌고 있는 명령과 다른 AI 도구는 멈추지 않습니다.{h.installed === false && " 문지기가 꺼져 있어 함께 켜고, 중단을 풀면 다시 끕니다."}</span>
          <label className="field">사유<select value={why} onChange={(e) => setWhy(e.target.value)}>{WHY.map((w) => <option key={w}>{w}</option>)}</select></label>
          <div className="row"><button className="btn danger" disabled={!!job.busy}>{job.busy ? "중단하는 중…" : "지금 중단"}</button><button type="button" className="btn ghost" disabled={!!job.busy} onClick={() => setSure(false)}>취소</button></div>
        </form>
      )}
      {h?.on && <div>{h.by} · {clock(h.at)} · {h.reason}</div>}
      {leak && <div className="callout bad"><b>이 PC에서 차단 여부를 확인하지 못했습니다.</b> 문지기가 {h.installed === false ? "꺼져 있습니다" : "켜져 있는지 알 수 없습니다"}. AI 프로그램을 직접 닫아 주세요. <button className="btn small" disabled={!!job.busy} onClick={() => set(true)}>다시 중단</button></div>}
      {h?.on && (admin ? (
        <form className="row" onSubmit={(e) => { e.preventDefault(); set(false); }}>
          <input className="grow" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} placeholder="허용 재개 사유 (5자 이상)" aria-label="허용 재개 사유" />
          <button className="btn" disabled={!!job.busy || reason.trim().length < 5}><CirclePlay size={16} aria-hidden="true" />{job.busy ? "푸는 중…" : "다시 허용"}</button>
        </form>
      ) : <span className="small muted">다시 허용하는 것은 관리자만 할 수 있습니다.</span>)}
      {job.bad && <div className="callout bad" role="alert">{job.bad}</div>}
    </section>
  );
}

type Try = [string, boolean, boolean, string];
type Isolation = { at: string; by: string; room: Try[]; home: Try[] };

/** The closed room and the AI's own home, tried for real. The last answer stays with its time. */
function Separation({ last }: { last: Isolation | null }) {
  const [now, setNow] = useState<Isolation | null>(null);
  const job = useJob();
  const seen = now || last;
  const yes = (b: boolean) => (b ? "가능" : "불가");
  const group = (name: string, who: string, hint: string, rows: Try[]) => {
    const bad = rows.filter((r) => r[3] === "danger").length, dark = rows.filter((r) => r[3] === "unknown").length;
    return (
      <section className="ai-try" aria-label={`${name} 확인 결과`}>
        <div className="row"><h3>{name}</h3><span className={`tag ${bad ? "bad" : dark ? "info" : "ok"}`}>{bad ? `이상 ${bad}` : dark ? `확인 불가 ${dark}` : "차단 확인"}</span></div>
        <span className="small muted">{hint}</span>
        <ul className="ai-lines">{rows.map(([what, mine, ai, lv]) => <li key={what}><span className={`tag ${LEVEL[lv]}`}>{lv === "ok" ? "정상" : lv === "danger" ? "이상" : "확인 불가"}</span><span>{what} <span className="muted">내 계정 {yes(mine)} · {who} {yes(ai)}</span></span></li>)}</ul>
      </section>
    );
  };
  return (
    <Panel title="격리 확인" icon={<ShieldCheck size={18} aria-hidden="true" />}>
      <div className="stack">
        <div className="row">
          <button className="btn" disabled={!!job.busy} onClick={() => job.run("try", () => api.post("/api/ai/try"), setNow)}>{job.busy ? "점검 중…" : "격리 점검 실행"}</button>
          <span className="small muted">{seen ? `${seen.by} · ${clock(seen.at)}에 점검` : "점검 이력 없음"}</span>
        </div>
        <span className="small muted">내 계정과 격리 환경에서 같은 작업을 시도해 결과를 비교합니다. 인터넷 점검은 example.com에 연결만 하며 데이터를 전송하지 않습니다.</span>
        {job.bad && <div className="callout bad" role="alert">{job.bad}</div>}
        {seen && <div className="ai-tries">
          {group("격리 환경", "격리 환경", "신규 스킬을 사전 실행하는 도커 컨테이너입니다. 네트워크를 연결하지 않습니다.", seen.room)}
          {group("AI 전용 홈", "AI", "AI가 작업하는 환경입니다. 인터넷과 작업 폴더는 허용합니다.", seen.home)}
        </div>}
      </div>
    </Panel>
  );
}

/** The manual and the report form. Works without signing in. */
export function AiGuide() {
  const app = useContext(AppCtx);      // nobody is signed in on the open page
  const [m, , err] = useLoad<Manual>("ai-manual", (sig) => api.get("/open/ai/manual", sig), []);
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState<{ q: string; items: { key: string; label: string; line: string }[] } | null>(null);
  const [bad, setBad] = useState("");
  if (!m) return <Loading err={err} />;
  const ask = async () => {
    try {
      const said = q.trim();
      setAsked({ q: said, ...(await api.get(`/open/ai/ask?${new URLSearchParams({ q: said })}`)) });
      setBad("");
    } catch (e) {
      setBad((e as Error).message);
    }
  };
  return (
    <>
      <PageHead title="AI 사용" />
      {app?.me.role === "tech" ? <Halt /> : m.halted && <div className="callout bad"><b>지금은 AI 실행이 중단되어 있습니다.</b> IT팀이 다시 허용할 때까지 기다려 주세요.</div>}
      <div className="callout bad ai-call">
        <PhoneCall size={22} aria-hidden="true" />
        <div><b>수상한 것을 이미 실행했다면 인터넷을 끊고 IT팀에 전화하세요.</b>
          <div>{m.phone ? <span className="mono">{m.phone}</span> : "전화번호가 아직 등록되지 않았습니다."}</div></div>
      </div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (q.trim()) ask(); }}>
        <label className="grow search"><Search size={16} aria-hidden="true" />
          <input value={q} maxLength={200} onChange={(e) => setQ(e.target.value)} placeholder="예: 거래처 견적서를 요약해도 되나요?" aria-label="매뉴얼에 묻기" /></label>
        <button className="btn primary" disabled={!q.trim()}>찾기</button>
      </form>
      {bad && <div className="callout bad" role="alert">{bad}</div>}
      {asked && (
        <Panel title={`‘${asked.q}’와 관련된 규칙`}>
          {asked.items.length ? (
            <ul className="ai-lines" aria-label="찾은 규칙">{asked.items.map((x, i) => <li key={i}><span className={`tag ${TONE[x.key]}`}>{x.label}</span><span><Line text={x.line} /></span></li>)}</ul>
          ) : <div className="callout warn"><b>매뉴얼에 없습니다. 넣지 말고 먼저 물어보세요.</b></div>}
        </Panel>
      )}
      <PcCheck />
      <div className="grid2">
        {m.sections.map((s) => (
          <section className={`panel ai-sec ${TONE[s.key]}`} key={s.key} aria-label={s.label}>
            <h2>{s.label}</h2>
            <ul>{s.lines.map((l, i) => <li key={i}><Line text={l} /></li>)}</ul>
          </section>
        ))}
      </div>
      <Report />
    </>
  );
}

function Report() {
  const blank = { kind: "incident", what: "", who: "", where: "", ran: false };
  const [f, setF] = useState(blank);
  const [sent, setSent] = useState<{ ticket: number; phone: string } | null>(null);
  const [bad, setBad] = useState("");
  const [busy, setBusy] = useState(false);
  const incident = f.kind === "incident";
  const send = async () => {
    setBusy(true);
    setBad("");
    try {
      setSent(await api.post("/open/ai/report", f));
      setF(blank);
    } catch (e) {
      setBad((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  if (sent)
    return (
      <Panel title="접수되었습니다" className="glow">
        <div className="stack">
          <b className="mono ai-no">{tno(sent.ticket)}</b>
          <span>담당자가 연락합니다.{sent.phone && ` 급하면 ${sent.phone}번으로 전화하세요.`}</span>
          <div><button className="btn" onClick={() => setSent(null)}>다시 쓰기</button></div>
        </div>
      </Panel>
    );
  return (
    <Panel title="신고와 문의" icon={<Send size={18} aria-hidden="true" />}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <div className="seg" role="radiogroup" aria-label="종류">
          <label><input type="radio" name="kind" checked={incident} onChange={() => setF({ ...f, kind: "incident" })} />사고 신고<small>잘못 넣었거나 수상함</small></label>
          <label><input type="radio" name="kind" checked={!incident} onChange={() => setF({ ...f, kind: "question", ran: false })} />사용 문의<small>넣어도 되는지 궁금함</small></label>
        </div>
        <label className="field">무슨 일인가요?
          <textarea value={f.what} maxLength={2000} onChange={(e) => setF({ ...f, what: e.target.value })} placeholder={incident ? "어떤 AI에 무엇을 넣었는지, 언제였는지 적어 주세요." : "어떤 자료를 어디에 쓰려는지 적어 주세요."} />
          {incident && <small>고객 정보나 비밀번호 자체는 적지 마세요.</small>}
        </label>
        {incident && <label className="ai-check"><input type="checkbox" checked={f.ran} onChange={(e) => setF({ ...f, ran: e.target.checked })} />수상한 것을 실행했거나, 실행했는지 모르겠습니다</label>}
        <div className="holiday-form">
          <label className="field">이름<input value={f.who} maxLength={40} onChange={(e) => setF({ ...f, who: e.target.value })} /></label>
          <label className="field">부서와 위치<input value={f.where} maxLength={80} onChange={(e) => setF({ ...f, where: e.target.value })} /></label>
        </div>
        {bad && <div className="callout bad" role="alert">{bad}</div>}
        <div><button className="btn primary" disabled={busy || f.what.trim().length < 5 || (incident && !f.who.trim())}><Send size={16} aria-hidden="true" />{incident ? "신고하기" : "문의하기"}</button></div>
      </form>
    </Panel>
  );
}

// ---- admin ---------------------------------------------------------------------
type Room = { runs: { name: string; code: number | null; seen: string[] }[]; unseen: string[] } | null;
type Skill = { id: number; name: string; host: string; files: number; fingerprint: string; status: string; status_label: string; created: string; decided: string | null;
  reason: string; by: string | null; risks: [string, string][]; room: Room; changed: boolean; source?: string; grade: "high" | "mid" | "low" };
type PC = { host: string; at: string; level: string; level_label: string; dirs: number; items: [string, string, string][]; ticket_id: number | null; old: boolean };
type Block = { id: string; host: string; what_label: string; name: string; fingerprint: string; why: string; at: string };
type Day = { on: boolean; hour: number; last: string | null; tried: string | null; error: string; new: string[]; changed: string[]; danger: number; next: string | null };
type Page = { linked: boolean; daily: Day; isolation: Isolation | null; skills: Skill[]; checks: PC[]; blocks: Block[]; counts: Record<"pending" | "danger" | "unknown" | "blocked", number> };

const TABS: [string, string][] = [["now", "현황"], ["log", "기록"], ["checks", "점검 결과"], ["skills", "스킬 목록"], ["gate", "문지기 설정"], ["manual", "매뉴얼"]];

export function AiSafety({ tab, part }: { tab?: string; part?: string }) {
  const old = tab === "blocks";      // the address of the page before this one
  const here = old ? "log" : TABS.some(([k]) => k === tab) ? tab! : "now";
  const app = useApp();
  const [p, , err] = useLoad<Page>("ai-page", (sig) => api.get("/api/ai", sig), [app.tick], 30000);
  return (
    <>
      <PageHead title="AI 보안" />
      <nav className="subtabs" aria-label="AI 보안 메뉴">
        {TABS.map(([k, label]) => <a key={k} href={`#/safe/${k}`} aria-current={k === here ? "page" : undefined} ref={k === here ? (a) => a?.scrollIntoView({ block: "nearest", inline: "center" }) : undefined}>{label}{k === "skills" && p && p.counts.pending > 0 && <span className="count" aria-label={`승인 대기 ${p.counts.pending}`}>{p.counts.pending}</span>}</a>)}
      </nav>
      {here === "manual" ? <ManualForm /> : here === "gate" ? <><Gate /><Separation last={p?.isolation ?? null} /></> : here === "log" ? <Log kind={old ? "block" : part || ""} /> : !p ? <Loading err={err} /> : here === "skills" ? <SkillList p={p} /> : here === "checks" ? <Checks p={p} /> : <Now p={p} />}
    </>
  );
}

/** What needs a person now; every number leads to its own page. */
function Now({ p }: { p: Page }) {
  const wait = p.skills.filter((s) => s.status === "pending");
  const bad = p.checks.filter((c) => c.level === "danger");
  const missed = p.daily.on && !!p.daily.error;
  const cells: [string, number, string, string][] = [["승인 대기", p.counts.pending, "warn", "skills"], ["위험한 PC", p.counts.danger, "bad", "checks"],
    ["확인 불가 · 오래된 점검", p.counts.unknown, "c", "checks"], ["최근 7일 차단", p.counts.blocked, "ok", "log/block"]];
  return (
    <>
      <Halt />
      <div className="stats">{cells.map(([k, n, tone, to]) => <a className={`stat stat-${tone}${n ? "" : " zero"}`} key={k} href={`#/safe/${to}`}><small>{k}</small><b>{n}</b></a>)}</div>
      <div className="split">
        <Panel title="조치 필요 항목" className={wait.length || bad.length || missed ? "glow" : ""}>
          {!wait.length && !bad.length && !missed ? <Empty>조치가 필요한 항목이 없습니다.</Empty> : (
            <ul className="members" aria-label="조치 필요 항목">
              {missed && <li className="member"><a className="grow" href="#/safe/checks">정기 점검을 하지 못함</a><span className="tag info">확인 불가</span></li>}
              {bad.map((c) => <li className="member" key={c.host}><a className="grow" href={c.ticket_id ? `#/ticket/${c.ticket_id}` : "#/safe/checks"}>{c.host}에서 위험 발견</a><span className="tag bad">위험</span></li>)}
              {wait.slice(0, 5).map((s) => <li className="member" key={s.id}><a className="grow" href="#/safe/skills">{s.name}</a><span className={`tag ${s.grade === "high" ? "bad" : "warn"}`}>{s.grade === "high" ? "위험" : s.changed ? "내용 변경" : "승인 대기"}</span></li>)}
              {wait.length > 5 && <li className="member"><a href="#/safe/skills">승인 대기 {wait.length - 5}개 더 보기</a></li>}
            </ul>
          )}
        </Panel>
        <Panel title="최근 차단 내역" icon={<Ban size={18} aria-hidden="true" />} actions={p.blocks.length > 0 && <a className="btn small" href="#/safe/log">기록 보기</a>}>
          <BlockList rows={p.blocks.slice(0, 5)} />
        </Panel>
      </div>
    </>
  );
}

function BlockList({ rows }: { rows: Block[] }) {
  if (!rows.length) return <Empty>차단 기록이 없습니다.</Empty>;
  return (
    <ul className="members" aria-label="차단 기록">{rows.map((b) => (
      <li className="member" key={b.id}>
        <span className="holiday"><b>{b.why}</b><span className="mono small">{b.name}{b.fingerprint && ` · ${b.fingerprint}`}</span><span className="muted small">{b.host} · {clock(b.at)}</span></span>
        <span className="tag">{b.what_label}</span>
      </li>))}
    </ul>
  );
}

type Entry = { key: string; kind: string; at: string; who: string; pc: boolean; did: string; what: string; fingerprint: string; why: string };
type Records = { kinds: [string, string, number][]; items: Entry[]; total: number; since: string | null };
const KIND: Record<string, string> = { ask: "info", decide: "ok", block: "warn", stop: "bad" };
const DID: Record<string, string> = { "거절": "bad", "승인 철회": "bad", "다시 허용": "ok", "문지기 켬": "ok" };

/** Requests, decisions, blocks and stops in one line of time. Every row says when, who, what and why. */
function Log({ kind }: { kind: string }) {
  const app = useApp();
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(50);
  useEffect(() => setLimit(50), [kind, q]);
  const [r, , err] = useLoad<Records>(`ai-log-${kind}-${q}-${limit}`, (sig) => api.get(`/api/ai/log?${new URLSearchParams({ kind, q, limit: String(limit) })}`, sig), [app.tick, kind, q, limit], 30000);
  const all = r?.kinds.reduce((n, [, , c]) => n + c, 0) ?? 0;
  return (
    <Panel title="기록" icon={<ScrollText size={18} aria-hidden="true" />}>
      <div className="stack">
        <nav className="ai-levels ai-kinds" aria-label="기록 종류">
          {[["", "전체", all] as const, ...(r?.kinds ?? [])].map(([k, label, n]) => <a key={k} className={KIND[k] || ""} href={`#/safe/log${k && `/${k}`}`} aria-current={k === kind ? "true" : undefined}><span>{label}</span><b>{r ? n : "–"}</b></a>)}
        </nav>
        <form className="row" onSubmit={(e) => { e.preventDefault(); setQ(typed.trim()); }}>
          <label className="grow search"><Search size={16} aria-hidden="true" />
            <input value={typed} maxLength={100} onChange={(e) => { setTyped(e.target.value); if (!e.target.value) setQ(""); }} placeholder="사람, PC, 스킬 이름, 사유" aria-label="기록에서 찾기" /></label>
          <button className="btn">찾기</button>
        </form>
        {err && <div className="callout bad" role="alert">{err}</div>}
        {!r ? !err && <Loading /> : !r.items.length ? <Empty>{q ? `‘${q}’에 맞는 기록이 없습니다.` : "남은 기록이 없습니다."}</Empty> : (
          <table className="ai-log" aria-label="AI 보안 기록">
            <thead><tr><th scope="col">일시</th><th scope="col">주체</th><th scope="col">작업 내용</th><th scope="col">사유</th></tr></thead>
            <tbody>{r.items.map((x) => (
              <tr key={x.key}>
                <td className="small">{clock(x.at)}</td>
                <td><span className="ai-by">{x.pc && <Laptop size={15} aria-label="PC" />}{x.who}</span></td>
                <td><span className={`tag ${DID[x.did] || KIND[x.kind]}`}>{x.did}</span> <b>{x.what}</b>{x.fingerprint && <span className="mono small muted"> {x.fingerprint}</span>}</td>
                <td>{x.why}</td>
              </tr>))}
            </tbody>
          </table>
        )}
        {r && r.items.length < r.total && limit < 5000 && <div><button className="btn" onClick={() => setLimit(Math.min(5000, limit + 100))}>더 보기 ({r.items.length} / {r.total})</button></div>}
        <span className="small muted">요청과 차단은 사람이 아니라 PC 이름으로 남습니다. 문지기가 꺼져 있던 동안 실행한 것은 여기에 없습니다.{r?.since && ` 차단은 최근 1,000건만 보관해 ${clock(r.since)}부터 보입니다.`}</span>
      </div>
    </Panel>
  );
}

/** The same check, once a day and unasked. It speaks only of what is new. */
function Daily({ d }: { d: Day }) {
  const app = useApp();
  const job = useJob();
  const set = (on: boolean, hour: number) => job.run("set", () => api.post("/api/ai/daily", { on, hour }), () => app.bump());
  const found = [...d.new.map((n) => ["신규 스킬", n]), ...d.changed.map((n) => ["변경된 스킬", n])];
  return (
    <Panel title="정기 점검" icon={<CalendarClock size={18} aria-hidden="true" />} actions={
      <label className="switch"><input type="checkbox" checked={d.on} disabled={!!job.busy} aria-label="매일 자동으로 점검" onChange={(e) => set(e.target.checked, d.hour)} />{job.busy ? "점검하는 중…" : d.on ? "켜짐" : "꺼짐"}</label>}>
      <div className="stack">
        <div className="row">
          <span>매일</span><select className="ai-hour" value={d.hour} disabled={!!job.busy} aria-label="점검 시각" onChange={(e) => set(d.on, Number(e.target.value))}>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}:00</option>)}</select>
          {d.next && <span className="small muted">다음 점검 {clock(d.next)}</span>}
        </div>
        {job.bad && <div className="callout bad" role="alert">{job.bad}</div>}
        {d.on && d.error && <div className="callout warn"><b>점검하지 못했습니다.</b> {d.error} 10분마다 다시 시도합니다.</div>}
        {d.last && <div className="row"><span>마지막 점검 {clock(d.last)}</span>
          {d.danger > 0 && <span className="tag bad">위험 {d.danger}</span>}
          {found.length ? <><span className="tag warn">신규 스킬 {d.new.length} · 변경된 스킬 {d.changed.length}</span><a href="#/safe/skills">스킬 목록</a></> : <span className="tag">신규·변경 스킬 없음</span>}</div>}
        {found.length > 0 && <details><summary>찾은 스킬 {found.length}</summary><ul className="ai-lines ai-scroll">{found.map(([k, n], i) => <li key={i}><span className="tag warn">{k}</span><span>{n}</span></li>)}</ul></details>}
        <span className="small muted">켜 두면 결과를 저장하고, 신규 스킬과 변경된 스킬을 승인 대기에 올립니다. PIOC가 꺼져 있던 시간의 점검은 다시 켰을 때 합니다.</span>
      </div>
    </Panel>
  );
}

function Checks({ p }: { p: Page }) {
  const app = useApp();
  return (
    <>
      <PcCheck changed={app.bump} />
      <Daily d={p.daily} />
      <Panel title="받은 점검 결과" icon={<Laptop size={18} aria-hidden="true" />}>
        {!p.checks.length ? <Empty>보낸 점검 결과가 없습니다.</Empty> : p.checks.map((c) => (
          <details className="ai-pc" key={c.host} open={c.level === "danger"}>
            <summary><b className="mono">{c.host}</b><span className="muted small">{ago(c.at)}</span><span className={`tag ${LEVEL[c.level]}`}>{c.level_label}</span>{c.old && <span className="tag warn">30일 지남</span>}</summary>
            {c.ticket_id && <div className="small"><a href={`#/ticket/${c.ticket_id}`}>요청 {tno(c.ticket_id)}</a></div>}
            <Levels items={c.items} />
          </details>
        ))}
      </Panel>
    </>
  );
}

function Seen({ room }: { room: Room }) {
  if (!room) return <div className="callout warn small">격리 환경에서 실행한 결과가 없습니다.</div>;
  return (
    <div className="ai-room">
      <b><FlaskConical size={15} aria-hidden="true" /> 격리 환경 실행 결과</b>
      {room.runs.map((r) => (
        <div key={r.name}><span className="mono small">{r.name}</span>
          <ul>{r.seen.map((x, i) => <li key={i} className={HOT.test(x) ? "hot" : ""}>{x}</li>)}{!r.seen.length && <li>특이 행위 없음</li>}</ul></div>
      ))}
      <details><summary>확인 불가 {room.unseen.length}</summary><ul>{room.unseen.map((x, i) => <li key={i}>{x}</li>)}</ul></details>
    </div>
  );
}

function Facts({ s }: { s: Skill }) {
  return (
    <>
      <div className="row"><b className="ai-name">{s.name}</b>{s.changed && <span className="tag warn">승인 후 내용 변경</span>}<span className="muted small mono">{s.fingerprint} · 파일 {s.files}개 · {s.host}{s.source && ` · ${s.source}`}</span></div>
      <div className="row small">{s.risks.length ? s.risks.map(([lv, t]) => <span key={t} className={`tag ${LEVEL[lv]}`}>{t}</span>) : <span className="muted">내용 검사에서 위험 미발견. 안전하다는 뜻은 아닙니다.</span>}</div>
    </>
  );
}

function useDecide() {
  const app = useApp();
  const [busy, setBusy] = useState(false);
  const decide = async (s: Skill, status: string, reason: string) => {
    setBusy(true);
    try {
      await api.post(`/api/ai/skills/${s.id}`, { status, reason });
      app.toast({ approved: "승인했습니다. 지금부터 실행할 수 있습니다.", rejected: "거절했습니다.", revoked: "승인을 철회했습니다. 지금부터 차단됩니다." }[status]!);
      app.bump();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    } finally {
      setBusy(false);
    }
  };
  return { busy, decide };
}

function Why({ value, set }: { value: string; set: (v: string) => void }): ReactNode {
  return <label className="field">결정 사유<input value={value} maxLength={300} onChange={(e) => set(e.target.value)} placeholder="무엇을 읽고 확인했는지 (5자 이상)" /></label>;
}

type File = { name: string; size: number; text: string | null; why: string; marks: [number, string, string][] };
type Change = { name: string; state: "changed" | "added" | "removed"; lines: [string, number | null, number | null, string][]; cut: boolean; why?: string };
type Inside = { files: File[]; base: { decided: string; fingerprint: string; kept: boolean } | null; changes: Change[] | null };

/** The files of a skill to read before deciding, and what changed since the approved version. */
function Content({ s }: { s: Skill }) {
  const [c, setC] = useState<Inside | null>(null);
  const [all, setAll] = useState(false);
  const [at, setAt] = useState(0);
  const job = useJob();
  const label = s.changed && s.status === "pending" ? "변경된 줄 보기" : "내용 보기";
  if (!c)
    return <div className="stack"><div><button className="btn" disabled={!!job.busy} onClick={() => job.run("read", () => api.get(`/api/ai/skills/${s.id}/content`), (x: Inside) => { setC(x); setAll(!x.changes); })}><FileText size={16} aria-hidden="true" />{job.busy ? "읽는 중…" : label}</button></div>
      {job.bad && <div className="callout bad" role="alert">{job.bad}</div>}</div>;
  const f = c.files[at];
  return (
    <div className="ai-content">
      <div className="row between">
        {c.changes ? <div className="row"><button className="btn small" aria-pressed={!all} onClick={() => setAll(false)}>변경된 줄</button><button className="btn small" aria-pressed={all} onClick={() => setAll(true)}>전체 내용</button></div> : <b>내용</b>}
        <button className="btn small ghost" onClick={() => setC(null)}>닫기</button>
      </div>
      {c.base && !c.base.kept && <div className="callout warn small">승인할 때의 내용을 보관하지 않아 비교할 수 없습니다. 전체를 읽어 주세요.</div>}
      {!all && c.changes ? (
        <>
          <span className="small muted">{clock(c.base!.decided)}에 승인한 {c.base!.fingerprint}과 비교</span>
          {!c.changes.length && <span>글과 파일은 같고 실행 권한만 다릅니다.</span>}
          {c.changes.map((x) => (
            <div className="ai-file" key={x.name}>
              <div className="row"><b className="mono">{x.name}</b><span className={`tag ${x.state === "removed" ? "" : "warn"}`}>{{ changed: "바뀜", added: "새 파일", removed: "지워짐" }[x.state]}</span></div>
              {x.why ? <span className="small muted">{x.why}</span> : <div className="ai-code" tabIndex={0} role="region" aria-label={`${x.name}에서 변경된 줄`}>{x.lines.map(([op, a, b, t], i) => <div key={i} className={op === "+" ? "add" : op === "-" ? "del" : ""}><i>{b ?? a}</i><em>{op}</em><span>{t || " "}</span></div>)}</div>}
              {x.cut && <span className="small">너무 길어 뒤는 보여 주지 않았습니다. 전체 내용에서 확인하세요.</span>}
            </div>
          ))}
        </>
      ) : (
        <>
          {c.files.some((x) => x.text === null) && <div className="callout warn small">여기서 글로 볼 수 없는 파일이 {c.files.filter((x) => x.text === null).length}개 있습니다.</div>}
          <label className="field">파일 {c.files.length}개
            <select value={at} onChange={(e) => setAt(Number(e.target.value))}>{c.files.map((x, i) => <option key={x.name} value={i}>{x.name}{x.marks.length ? ` · 주의 항목 ${x.marks.length}` : ""}{x.text === null ? ` · ${x.why}` : ""}</option>)}</select></label>
          {f.marks.length > 0 && <ul className="ai-lines">{f.marks.map(([n, lv, t], i) => <li key={i}><span className={`tag ${LEVEL[lv]}`}>{n}번째 줄</span><span>{t}</span></li>)}</ul>}
          {f.text === null ? <div className="callout warn small">{f.why}. 확인하지 못했습니다.</div> : (
            <div className="ai-code" tabIndex={0} role="region" aria-label={`${f.name} 내용`}>{f.text.split("\n").map((t, i) => <div key={i} className={f.marks.some(([n]) => n === i + 1) ? "hit" : ""}><i>{i + 1}</i><span>{t || " "}</span></div>)}</div>
          )}
        </>
      )}
    </div>
  );
}

const GRADE = { high: ["위험", "bad", "개별 검토 후 결정하세요."], mid: ["검토 필요", "warn", "주의 항목이 있거나 승인 후 내용이 변경되었습니다."], low: ["위험 미발견", "", "안전하다는 뜻은 아닙니다."] } as const;
const HOT = /^(미끼|지움|연결|바꿈|인터넷 주소)/;      // what the closed room saw

/** Why a request stands where it does: the worst first. */
function Reasons({ s }: { s: Skill }) {
  const hot = s.room?.runs.flatMap((r) => r.seen).filter((t) => HOT.test(t)).length || 0;
  return <>
    {hot > 0 && <span className="tag bad">격리 환경에서 위험 행위 {hot}</span>}
    {s.risks.map(([lv, t]) => <span key={t} className={`tag ${LEVEL[lv]}`}>{t}</span>)}
    {s.changed && <span className="tag warn">내용 변경</span>}
  </>;
}

/** Requests by risk, the riskiest on top. Only those without a finding can be approved together. */
function Waiting({ skills }: { skills: Skill[] }) {
  const app = useApp();
  const [picked, setPicked] = useState<number[]>([]);
  const [open, setOpen] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const job = useJob();
  const low = skills.filter((s) => s.grade === "low");
  const chosen = low.filter((s) => picked.includes(s.id)).map((s) => s.id);
  const from = (s: Skill) => s.source || "출처 모름";
  const flip = (ids: number[], on: boolean) => setPicked((xs) => (on ? [...new Set([...xs, ...ids])] : xs.filter((x) => !ids.includes(x))));
  const row = (s: Skill) => (
    <li className="ai-wait" key={s.id}>
      <div className="row">
        {s.grade === "low" && <input type="checkbox" checked={chosen.includes(s.id)} onChange={(e) => flip([s.id], e.target.checked)} aria-label={`${s.name} 고르기`} />}
        <span className="grow"><b>{s.name}</b> <span className="muted small">파일 {s.files}개{s.grade !== "low" && ` · ${from(s)}`} · {ago(s.created)}</span></span>
        <button className="btn small" aria-expanded={open === s.id} aria-label={`${s.name} ${open === s.id ? "접기" : "열기"}`} onClick={() => setOpen(open === s.id ? null : s.id)}>{open === s.id ? "접기" : "열기"}</button>
      </div>
      {s.grade !== "low" && open !== s.id && <div className="ai-tags"><Reasons s={s} /></div>}
      {open === s.id && <Pending s={s} />}
    </li>
  );
  return (
    <section className="list">
      <h2>승인 대기<span className="count">{skills.length}</span></h2>
      <div className="stack">
        {(["high", "mid", "low"] as const).map((g) => {
          const xs = skills.filter((s) => s.grade === g);
          const [label, tone, hint] = GRADE[g];
          return xs.length > 0 && (
            <section className={`panel ai-grade ${tone}`} key={g} aria-label={`${label} ${xs.length}개`}>
              <div className="row"><h3>{label}</h3><span className="count">{xs.length}</span><span className="small muted">{hint}</span></div>
              {g !== "low" ? <ul className="members">{xs.map(row)}</ul> : [...new Set(xs.map(from))].map((src) => {
                const ids = xs.filter((s) => from(s) === src).map((s) => s.id);
                return (
                  <div key={src}>
                    <div className="row between"><b className="muted">{src}</b><label className="ai-check"><input type="checkbox" checked={ids.every((i) => chosen.includes(i))} onChange={(e) => flip(ids, e.target.checked)} aria-label={`${src}에서 위험이 없는 것 모두 고르기`} />모두 고르기 {ids.length}</label></div>
                    <ul className="members">{xs.filter((s) => from(s) === src).map(row)}</ul>
                  </div>
                );
              })}
            </section>
          );
        })}
        {chosen.length > 0 && (
          <form className="panel glow ai-many" aria-label="한 번에 승인" onSubmit={(e) => { e.preventDefault(); job.run("many", () => api.post("/api/ai/approve", { ids: chosen, reason }), () => { app.toast(`${chosen.length}개를 승인했습니다.`); setPicked([]); setReason(""); app.bump(); }); }}>
            <b>{chosen.length}개 고름</b>
            <input className="grow" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} placeholder="공통 승인 사유 (5자 이상)" aria-label="공통 승인 사유" />
            <button className="btn primary" disabled={!!job.busy || reason.trim().length < 5}><Check size={16} aria-hidden="true" />{job.busy ? "승인하는 중…" : "한 번에 승인"}</button>
            {job.bad && <div className="callout bad" role="alert">{job.bad}</div>}
          </form>
        )}
      </div>
    </section>
  );
}

function Pending({ s }: { s: Skill }) {
  const [reason, setReason] = useState("");
  const { busy, decide } = useDecide();
  const app = useApp();
  const job = useJob();
  const no = busy || !!job.busy || reason.trim().length < 5;
  return (
    <article className="panel glow ai-skill" aria-label={s.name}>
      <Facts s={s} />
      <Content s={s} />
      <Seen room={s.room} />
      <div><button className="btn" disabled={!!job.busy} onClick={() => job.run("room", () => api.post(`/api/ai/skills/${s.id}/room`), () => app.bump())}>
        <FlaskConical size={16} aria-hidden="true" />{job.busy ? "격리 환경에서 실행 중…" : s.room ? "다시 실행" : "격리 환경에서 실행"}</button></div>
      {job.bad && <div className="callout bad" role="alert">{job.bad}</div>}
      <Why value={reason} set={setReason} />
      <div className="row">
        <button className="btn primary" disabled={no} onClick={() => decide(s, "approved", reason)}><Check size={16} aria-hidden="true" />승인</button>
        <button className="btn" disabled={no} onClick={() => decide(s, "rejected", reason)}><X size={16} aria-hidden="true" />거절</button>
      </div>
    </article>
  );
}

function SkillList({ p }: { p: Page }) {
  const wait = p.skills.filter((s) => s.status === "pending");
  const done = p.skills.filter((s) => s.status !== "pending");
  if (!p.skills.length) return <Empty>요청한 스킬이 없습니다. ‘점검 결과’에서 이 PC의 스킬을 찾아 승인을 요청할 수 있습니다.</Empty>;
  return (
    <>
      {wait.length > 0 && <Waiting skills={wait} />}
      {done.length > 0 && <section className="list"><h2>결정한 스킬<span className="count">{done.length}</span></h2><div className="stack">{done.map((s) => <Decided key={s.id} s={s} />)}</div></section>}
    </>
  );
}

function Decided({ s }: { s: Skill }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const { busy, decide } = useDecide();
  const next = s.status === "approved" ? "revoked" : "approved";
  return (
    <article className="panel ai-skill" aria-label={s.name}>
      <div className="row between"><span className={`tag ${s.status === "approved" ? "ok" : "bad"}`}>{s.status_label}</span><span className="muted small">{s.by} · {clock(s.decided)}</span></div>
      <Facts s={s} />
      <div>{s.reason}</div>
      <Content s={s} />
      {s.room && <Seen room={s.room} />}
      {open ? (
        <><Why value={reason} set={setReason} />
          <div className="row"><button className="btn primary" disabled={busy || reason.trim().length < 5} onClick={() => decide(s, next, reason)}>{next === "revoked" ? "승인 철회" : "승인"}</button><button className="btn ghost" onClick={() => setOpen(false)}>취소</button></div></>
      ) : <div><button className="btn small" onClick={() => setOpen(true)}>{next === "revoked" ? "승인 철회" : "다시 승인"}</button></div>}
    </article>
  );
}

function ManualForm() {
  const app = useApp();
  const [m, reload, err] = useLoad<Manual>("ai-manual", (sig) => api.get("/open/ai/manual", sig), []);
  const [edit, setEdit] = useState<Record<string, string>>({});
  if (!m) return <Loading err={err} />;
  const value = (k: string) => edit[k] ?? (k === "phone" ? m.phone : m.sections.find((s) => s.key === k)!.lines.join("\n"));
  const save = async () => {
    try {
      const body: Json = { phone: value("phone") };
      m.sections.forEach((s) => { body[s.key] = value(s.key).split("\n"); });
      await api.post("/api/ai/manual", body);
      setEdit({});
      reload();
      app.toast("매뉴얼을 저장했습니다. 모든 직원에게 바로 보입니다.");
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };
  return (
    <Panel title="직원에게 보이는 매뉴얼" actions={<a className="btn small" href="#/ai">직원 화면 보기</a>}>
      <div className="stack">
        <label className="field">사고 때 걸 전화<input value={value("phone")} maxLength={40} onChange={(e) => setEdit({ ...edit, phone: e.target.value })} /></label>
        <div className="grid2">
          {m.sections.map((s) => <label className="field" key={s.key}>{s.label}<textarea rows={8} value={value(s.key)} onChange={(e) => setEdit({ ...edit, [s.key]: e.target.value })} /></label>)}
        </div>
        <div className="row between"><span className="small muted">한 줄에 하나씩 적습니다. 개발자용은 [개발]로 시작합니다.</span>
          <button className="btn primary" disabled={!Object.keys(edit).length} onClick={save}><Save size={16} aria-hidden="true" />저장</button></div>
      </div>
    </Panel>
  );
}

export const AiBack = () => <button className="btn small ghost" onClick={() => go("select")}><ChevronLeft size={15} aria-hidden="true" />처음 화면</button>;
export const AiIcon = ShieldAlert;
