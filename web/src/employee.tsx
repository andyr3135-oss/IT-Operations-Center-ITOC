import { useEffect, useRef, useState } from "react";
import { BookOpen, Bot, Check, ChevronRight, Plus, Search, Send, Inbox } from "lucide-react";
import { api, Json, Ticket } from "./api";
import { go } from "./route";
import { Empty, Fill, Loading, Panel, PhotoPicker, Picked, Prio, TicketCard, uploadPhotos, useApp, useLoad } from "./ui";

export function EmployeeHome() {
  const app = useApp();
  const [data, , err] = useLoad<{ items: Ticket[] }>("emp-mine", () => api.get("/api/tickets?scope=mine"), [app.tick]);
  const me = app.me;
  const items = data?.items || [];
  const waiting = items.filter((q) => q.status === "resolved");
  const active = items.filter((q) => !["resolved", "closed"].includes(q.status));
  const done = items.filter((q) => q.status === "closed");
  return (
    <>
      <section className="panel hero glow">
        <div className="stack">
          <span className="eyebrow">{me.dept} · {me.name}</span>
          <h1>IT 지원 요청</h1>
          <p>PC·계정·네트워크·개발 환경에 문제가 생기면 접수하세요. 화면이나 장비를 사진으로 찍어 붙이면 더 빨리 해결됩니다. 접수하면 분야와 우선순위를 자동으로 정해 담당자를 바로 배정합니다.</p>
          <div className="row">
            <a className="btn primary big" href="#/new"><Plus size={18} aria-hidden="true" />요청 접수</a>
            <a className="btn big" href="#/guides"><BookOpen size={18} aria-hidden="true" />해결 가이드</a>
          </div>
        </div>
        <div className="stack tight summary">
          <div className="row between"><span className="muted small">처리 중</span><b className="num">{active.length}</b></div>
          <div className="row between"><span className="muted small">확인 대기</span><b className="num">{waiting.length}</b></div>
          <div className="row between"><span className="muted small">완료</span><b className="num">{done.length}</b></div>
        </div>
      </section>
      {!data ? <Loading err={err} /> : (
        <>
          {waiting.length > 0 && (
            <div className="callout ok row between">
              <span><b>{waiting.length}건</b>의 해결 보고가 왔습니다. 확인하면 완료됩니다.</span>
              <a className="btn small" href={`#/ticket/${waiting[0].id}`}>확인하기<ChevronRight size={14} aria-hidden="true" /></a>
            </div>
          )}
          <div className="grid2">
            <Panel title="처리 중인 요청" icon={<Inbox size={18} aria-hidden="true" />} actions={<span className="tag">{active.length + waiting.length}</span>}>
              <div className="quests">
                {[...waiting, ...active].map((q) => <TicketCard key={q.id} q={q} />)}
                {active.length + waiting.length === 0 && <Empty>처리 중인 요청이 없습니다.</Empty>}
              </div>
            </Panel>
            <Panel title="완료된 요청" icon={<Check size={18} aria-hidden="true" />} actions={<span className="tag">{done.length}</span>}>
              <div className="quests">
                {done.slice(0, 6).map((q) => <TicketCard key={q.id} q={q} />)}
                {done.length === 0 && <Empty>아직 완료된 요청이 없습니다.</Empty>}
              </div>
            </Panel>
          </div>
        </>
      )}
    </>
  );
}

const URGENCY = [
  { v: 1, t: "불편함", s: "업무는 가능" },
  { v: 2, t: "지연됨", s: "일부 업무 지연" },
  { v: 3, t: "업무 중단", s: "지금 일을 할 수 없음" },
];
const AFFECTED = [
  { v: 1, t: "나만", s: "1명" },
  { v: 5, t: "우리 파트", s: "약 5명" },
  { v: 20, t: "팀 전체", s: "20명 이상" },
];

export function NewRequest() {
  const app = useApp();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [urgency, setUrgency] = useState(1);
  const [affected, setAffected] = useState(1);
  const [photos, setPhotos] = useState<Picked[]>([]);
  const [pv, setPv] = useState<Json>(null);
  const [busy, setBusy] = useState(false);
  const [tried, setTried] = useState<number | null>(null);
  const timer = useRef<number>(0);

  useEffect(() => {
    clearTimeout(timer.current);
    if (title.trim().length < 2) {
      setPv(null);
      return;
    }
    timer.current = window.setTimeout(() => {
      api.post("/api/triage/preview", { title, body, urgency, affected }).then(setPv).catch(() => setPv(null));
    }, 350);
    return () => clearTimeout(timer.current);
  }, [title, body, urgency, affected]);

  const submit = async () => {
    setBusy(true);
    let q: Json = null;
    try {
      q = await api.post("/api/tickets", { title, body, urgency, affected });
      if (photos.length) await uploadPhotos(q.id, photos);
      photos.forEach((x) => URL.revokeObjectURL(x.url));
      app.toast(q.assignee ? `접수했습니다. 담당자: ${q.assignee.name}` : "접수했습니다. 관리자가 담당자를 배정합니다.");
      app.bump();
      go(`ticket/${q.id}`);
    } catch (e) {
      app.toast((e as Error).message, "bad");
      if (q) go(`ticket/${q.id}`); // the ticket exists; photos can be added there
    } finally {
      setBusy(false);
    }
  };

  const solved = async (gid: number) => {
    try {
      await api.post(`/api/guides/${gid}/solved`);
      app.toast("해결되어 다행입니다. 요청은 접수하지 않았습니다.");
      go("home");
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };

  const cls = pv?.classification;
  return (
    <>
      <div className="stack tight">
        <h1>요청 접수</h1>
        <p className="muted">무엇이 안 되는지만 적어도 됩니다. 분야와 우선순위는 자동으로 정하고, 담당자가 필요하면 다시 묻습니다.</p>
      </div>
      <div className="split">
        <Panel title="문제 내용" className="glow">
          <div className="stack">
            <label className="field">제목
              <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} placeholder="예: VPN이 인증 단계에서 계속 실패합니다" autoFocus />
            </label>
            <label className="field">자세한 내용 <small>언제부터, 무엇을 하다가, 화면에 나온 문구</small>
              <textarea value={body} onChange={(e) => setBody(e.target.value)} maxLength={4000} placeholder="오늘 아침부터 재택에서 VPN 접속 시 OTP 입력 후 실패합니다." />
            </label>
            <div className="field">
              <span>사진 <small className="muted">오류 화면, 장비 상태, 케이블 연결 등</small></span>
              <PhotoPicker items={photos} setItems={setPhotos} max={app.meta.max_photos} />
            </div>
            <fieldset className="stack tight plain">
              <legend className="field-label">업무 영향</legend>
              <div className="seg">
                {URGENCY.map((u) => (
                  <label key={u.v}><input type="radio" name="urg" checked={urgency === u.v} onChange={() => setUrgency(u.v)} />{u.t}<small>{u.s}</small></label>
                ))}
              </div>
            </fieldset>
            <fieldset className="stack tight plain">
              <legend className="field-label">영향 범위</legend>
              <div className="seg">
                {AFFECTED.map((a) => (
                  <label key={a.v}><input type="radio" name="aff" checked={affected === a.v} onChange={() => setAffected(a.v)} />{a.t}<small>{a.s}</small></label>
                ))}
              </div>
            </fieldset>
            <div className="row between">
              <span className="small muted">{pv && !pv.clear ? "내용을 조금 더 적으면 더 정확하게 배정됩니다." : ""}</span>
              <button className="btn primary big" disabled={busy || title.trim().length < 2} onClick={submit}>
                <Send size={18} aria-hidden="true" />{busy ? "접수 중…" : "접수하기"}
              </button>
            </div>
          </div>
        </Panel>
        <div className="stack">
          <Panel title="자동 분류 미리보기" icon={<Bot size={18} aria-hidden="true" />}>
            {!pv ? (
              <Empty>제목을 적으면 분야와 우선순위를 미리 보여 드립니다.</Empty>
            ) : (
              <div className="stack">
                <div className="row">
                  <Prio r={pv.rank} full />
                  <div className="stack tight grow">
                    <b>{cls.label}</b>
                    <span className="small muted">{pv.rank_hint} · 목표 {pv.sla_hours}시간 안에 처리</span>
                  </div>
                </div>
                <div className="stack tight">
                  <div className="row between small"><span className="muted">분야 확신도</span><b className="mono">{Math.round(cls.confidence * 100)}%</b></div>
                  <div className="meter"><Fill pct={cls.confidence * 100} /></div>
                </div>
                <ul className="reasons">{pv.rank_reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
              </div>
            )}
          </Panel>
          {pv?.guides?.length > 0 && (
            <Panel title="먼저 확인해 보세요" icon={<BookOpen size={18} aria-hidden="true" />}>
              <div className="stack">
                {pv.guides.slice(0, 2).map((g: Json) => (
                  <div className="guide" key={g.id}>
                    <b>{g.title}</b>
                    <ol>{g.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
                    {tried === g.id ? (
                      <div className="row">
                        <button className="btn small primary" onClick={() => solved(g.id)}><Check size={14} aria-hidden="true" />해결됐어요</button>
                        <button className="btn small ghost" onClick={() => setTried(null)}>안 됐어요</button>
                      </div>
                    ) : (
                      <button className="btn small" onClick={() => setTried(g.id)}>이 방법을 해 봤어요</button>
                    )}
                  </div>
                ))}
              </div>
            </Panel>
          )}
        </div>
      </div>
    </>
  );
}

export function Guides() {
  const app = useApp();
  const [cat, setCat] = useState("");
  const [q, setQ] = useState("");
  const [qq, setQQ] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQQ(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  const [data, , err] = useLoad<{ items: Json[] }>(`guides:${cat}:${qq}`,
    () => api.get(`/api/guides?${new URLSearchParams({ ...(cat ? { category: cat } : {}), q: qq })}`), [cat, qq]);
  return (
    <>
      <div className="stack tight">
        <h1>해결 가이드</h1>
        <p className="muted">IT지원팀이 실제 처리 사례로 정리한 방법입니다.</p>
      </div>
      <div className="row">
        <label className="grow search"><Search size={16} aria-hidden="true" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="증상으로 찾기" aria-label="가이드 찾기" /></label>
        <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="분야" className="narrow">
          <option value="">전체 분야</option>
          {Object.entries(app.meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {!data ? <Loading err={err} /> : (
        <div className="grid3">
          {data.items.map((g) => (
            <div className="guide panel" key={g.id}>
              <div className="row between"><span className="tag info">{g.category_label}</span><span className="tiny muted">{g.uses}명에게 도움</span></div>
              <b>{g.title}</b>
              <ol>{g.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
            </div>
          ))}
          {data.items.length === 0 && <Empty>찾는 가이드가 없습니다.</Empty>}
        </div>
      )}
    </>
  );
}
