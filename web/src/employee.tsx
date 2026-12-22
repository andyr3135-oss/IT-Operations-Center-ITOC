import { useEffect, useRef, useState } from "react";
import { BookOpen, Bot, Check, ChevronRight, Plus, ScrollText, Search, Sparkles, Wand2 } from "lucide-react";
import { api, Json, Quest } from "./api";
import { go } from "./route";
import { Empty, Fill, Loading, Panel, QuestCard, Rank, useApp, useLoad, XpBar } from "./ui";

export function EmployeeHome() {
  const app = useApp();
  const [data, , err] = useLoad<{ items: Quest[] }>(() => api.get("/api/tickets?scope=mine"), [app.tick]);
  const me = app.me;
  const items = data?.items || [];
  const waiting = items.filter((q) => q.status === "resolved");
  const active = items.filter((q) => !["resolved", "closed"].includes(q.status));
  const done = items.filter((q) => q.status === "closed");
  return (
    <>
      <section className="panel hero glow fx-rise">
        <div className="stack">
          <span className="eyebrow">{me.dept} · {me.level_title}</span>
          <h1>무엇이 막혔나요, {me.name}님?</h1>
          <p>증상을 적으면 AI가 분야와 긴급도를 판정하고 가장 알맞은 IT 기사를 바로 붙여 드립니다. 먼저 해 볼 공략도 함께 보여 드려요.</p>
          <div className="row">
            <a className="btn primary big" href="#/new"><Plus size={18} aria-hidden="true" />새 퀘스트 의뢰</a>
            <a className="btn big" href="#/guides"><BookOpen size={18} aria-hidden="true" />공략집 보기</a>
          </div>
        </div>
        <div className="stack tight player-card">
          <span className="lv">Lv.{me.level} 의뢰인</span>
          <XpBar p={me} />
          <span className="tiny muted">다음 레벨까지 {me.span - me.into} XP · 정확한 의뢰와 확인으로 올라갑니다</span>
        </div>
      </section>
      {!data ? <Loading err={err} /> : (
        <>
          {waiting.length > 0 && (
            <div className="callout ok row between">
              <span><b>{waiting.length}건</b>이 해결 보고됐습니다. 확인하고 평가하면 완료됩니다.</span>
              <a className="btn small" href={`#/quest/${waiting[0].id}`}>확인하기<ChevronRight size={14} aria-hidden="true" /></a>
            </div>
          )}
          <div className="grid2">
            <Panel title="진행 중인 의뢰" icon={<ScrollText size={18} aria-hidden="true" />} actions={<span className="tag">{active.length + waiting.length}</span>}>
              <div className="quests">
                {[...waiting, ...active].map((q) => <QuestCard key={q.id} q={q} />)}
                {active.length + waiting.length === 0 && <Empty>진행 중인 의뢰가 없습니다. 오늘도 평화롭네요.</Empty>}
              </div>
            </Panel>
            <Panel title="완료한 의뢰" icon={<Check size={18} aria-hidden="true" />} actions={<span className="tag">{done.length}</span>}>
              <div className="quests">
                {done.slice(0, 6).map((q) => <QuestCard key={q.id} q={q} />)}
                {done.length === 0 && <Empty>아직 완료한 의뢰가 없습니다.</Empty>}
              </div>
            </Panel>
          </div>
        </>
      )}
    </>
  );
}

const URGENCY = [
  { v: 1, t: "불편해요", s: "일은 할 수 있음" },
  { v: 2, t: "느려졌어요", s: "일부 업무 지연" },
  { v: 3, t: "업무 중단", s: "지금 아무것도 못 함" },
];
const AFFECTED = [
  { v: 1, t: "나만", s: "1명" },
  { v: 5, t: "우리 파트", s: "약 5명" },
  { v: 20, t: "팀 전체", s: "20명 이상" },
];

export function NewQuest() {
  const app = useApp();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [urgency, setUrgency] = useState(1);
  const [affected, setAffected] = useState(1);
  const [pv, setPv] = useState<Json>(null);
  const [busy, setBusy] = useState(false);
  const [triedGuide, setTriedGuide] = useState<number | null>(null);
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
    try {
      const q = await api.post("/api/tickets", { title, body, urgency, affected });
      app.toast(q.assignee ? `${q.assignee.name} 기사가 출동합니다! +10 XP` : "퀘스트를 올렸습니다. 관리자가 배정합니다. +10 XP", "xp");
      app.bump();
      await app.refreshMe();
      go(`quest/${q.id}`);
    } catch (e) {
      app.toast((e as Error).message, "bad");
    } finally {
      setBusy(false);
    }
  };

  const fixed = async (gid: number) => {
    try {
      const r = await api.post(`/api/guides/${gid}/solved`);
      app.toast(`직접 해결! +${r.xp} XP`, "xp");
      await app.refreshMe();
      go("home");
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };

  const cls = pv?.classification;
  return (
    <>
      <div className="stack tight">
        <span className="eyebrow">NEW QUEST</span>
        <h1>새 퀘스트 의뢰</h1>
      </div>
      <div className="split">
        <Panel title="무슨 일인가요?" className="glow">
          <div className="stack">
            <label className="field">한 줄 요약
              <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} placeholder="예: VPN이 인증 단계에서 계속 실패해요" autoFocus />
            </label>
            <label className="field">자세히 <small>언제부터, 무엇을 하다가, 화면에 뜬 문구</small>
              <textarea value={body} onChange={(e) => setBody(e.target.value)} maxLength={4000} placeholder="오늘 아침부터 재택에서 VPN 접속 시 OTP 입력 후 실패합니다." />
            </label>
            <fieldset className="stack tight plain">
              <legend className="field-label">얼마나 급한가요?</legend>
              <div className="seg">
                {URGENCY.map((u) => (
                  <label key={u.v}><input type="radio" name="urg" checked={urgency === u.v} onChange={() => setUrgency(u.v)} />{u.t}<small>{u.s}</small></label>
                ))}
              </div>
            </fieldset>
            <fieldset className="stack tight plain">
              <legend className="field-label">누가 겪고 있나요?</legend>
              <div className="seg">
                {AFFECTED.map((a) => (
                  <label key={a.v}><input type="radio" name="aff" checked={affected === a.v} onChange={() => setAffected(a.v)} />{a.t}<small>{a.s}</small></label>
                ))}
              </div>
            </fieldset>
            <div className="row between">
              <span className="small muted">{pv?.clear ? "설명이 충분해요. 정확한 의뢰 배지를 받습니다." : "설명을 15자 이상 적으면 더 정확하게 배정됩니다."}</span>
              <button className="btn primary big" disabled={busy || title.trim().length < 2} onClick={submit}>
                <Sparkles size={18} aria-hidden="true" />퀘스트 올리기
              </button>
            </div>
          </div>
        </Panel>
        <div className="stack">
          <Panel title="AI 실시간 판정" icon={<Bot size={18} aria-hidden="true" />}>
            {!pv ? (
              <Empty>제목을 적으면 AI가 분야와 등급을 미리 판정합니다.</Empty>
            ) : (
              <div className="stack">
                <div className="row">
                  <Rank r={pv.rank} lg />
                  <div className="stack tight grow">
                    <b>{pv.rank_label}</b>
                    <span className="small muted">{cls.label} · 목표 {pv.sla_hours}시간 안에 해결</span>
                  </div>
                </div>
                <div className="stack tight">
                  <div className="row between small"><span className="muted">분야 확신도</span><b className="mono">{Math.round(cls.confidence * 100)}%</b></div>
                  <div className="xp"><Fill pct={cls.confidence * 100} /></div>
                </div>
                <ul className="reasons">{pv.rank_reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
                {cls.evidence.length > 0 && <div className="chips">{cls.evidence.map((w: string) => <span key={w} className="tag ai">{w}</span>)}</div>}
              </div>
            )}
          </Panel>
          {pv?.guides?.length > 0 && (
            <Panel title="먼저 해 볼 공략" icon={<Wand2 size={18} aria-hidden="true" />}>
              <div className="stack">
                {pv.guides.slice(0, 2).map((g: Json) => (
                  <div className="guide" key={g.id}>
                    <b>{g.title}</b>
                    <ol>{g.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
                    {triedGuide === g.id ? (
                      <div className="row">
                        <button className="btn small primary" onClick={() => fixed(g.id)}><Check size={14} aria-hidden="true" />해결됐어요 (+30 XP)</button>
                        <button className="btn small ghost" onClick={() => setTriedGuide(null)}>안 됐어요</button>
                      </div>
                    ) : (
                      <button className="btn small" onClick={() => setTriedGuide(g.id)}>이걸로 해 봤어요</button>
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
  const [data, , err] = useLoad<{ items: Json[] }>(
    () => api.get(`/api/guides?${new URLSearchParams({ ...(cat ? { category: cat } : {}), q })}`), [cat, q]);
  return (
    <>
      <div className="stack tight">
        <span className="eyebrow">KNOWLEDGE BASE</span>
        <h1>공략집</h1>
        <p className="muted">기사들이 해결하며 남긴 공략입니다. 직접 해결하면 경험치를 받습니다.</p>
      </div>
      <div className="row">
        <label className="grow search"><Search size={16} aria-hidden="true" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="증상으로 찾기" aria-label="공략 찾기" /></label>
        <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="분야" className="narrow">
          <option value="">전체 분야</option>
          {Object.entries(app.meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {!data ? <Loading err={err} /> : (
        <div className="grid3">
          {data.items.map((g) => (
            <div className="guide panel" key={g.id}>
              <div className="row between"><span className="tag info">{g.category_label}</span><span className="tiny muted">{g.uses}회 사용</span></div>
              <b>{g.title}</b>
              <ol>{g.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
            </div>
          ))}
          {data.items.length === 0 && <Empty>찾는 공략이 없습니다.</Empty>}
        </div>
      )}
    </>
  );
}
