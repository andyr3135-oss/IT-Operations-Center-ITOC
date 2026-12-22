import { useState } from "react";
import { ArrowLeft, Bot, Check, MessageSquare, Pause, Play, RotateCcw, Shuffle, Sparkles, Star, Wand2 } from "lucide-react";
import { api, Json, Quest } from "./api";
import { Avatar, clock, Decision, Empty, Fill, Loading, Panel, Rank, Status, Timer, Track, useApp, useLoad } from "./ui";

const EVENT_LABEL: Record<string, [string, string]> = {
  created: ["퀘스트 접수", "me"], ai: ["AI 판정", "ai"], assigned: ["담당자 배정", "ok"], started: ["작업 시작", "ok"],
  hold: ["의뢰인 확인 요청", "warn"], resumed: ["다시 진행", "ok"], resolved: ["해결 보고", "ok"], closed: ["퀘스트 완료", "ok"],
  reopened: ["다시 열림", "warn"], comment: ["메시지", ""], override: ["관리자가 AI 판단 변경", "warn"],
  reclassified: ["분야·등급 수정", "warn"], sla_warning: ["약속 시간 경고", "warn"], sla_breach: ["약속 시간 초과", "bad"],
  handoff: ["담당자 교대", "warn"],
};

export function QuestPage({ id }: { id: number }) {
  const app = useApp();
  const [q, reload, err] = useLoad<Quest>(() => api.get(`/api/tickets/${id}`), [id, app.tick]);
  if (!q) return <Loading err={err} />;
  const role = app.me.role;
  const done = q.status === "resolved" || q.status === "closed";

  const after = async (p: Promise<Json>, msg: string, xp = false) => {
    try {
      await p;
      app.toast(msg, xp ? "xp" : "ok");
      reload();
      app.bump();
      await app.refreshMe();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };

  return (
    <>
      <div className="row">
        <a className="btn ghost small" href={role === "employee" ? "#/home" : role === "tech" ? "#/board" : "#/control"}>
          <ArrowLeft size={16} aria-hidden="true" />목록
        </a>
      </div>
      <section className="panel glow hero fx-rise">
        <div className="stack">
          <div className="row">
            <span className="eyebrow">QUEST #{q.id} · {q.category_label}</span>
            <Status q={q} />
            {q.status === "new" && <Decision d={q.ai?.decision} />}
          </div>
          <h1>{q.title}</h1>
          <div className="row small muted">
            <span className="row"><Avatar p={q.requester} size="sm" />{q.requester.name} · {q.requester.dept}</span>
            <span>{clock(q.created)} 접수</span>
            {q.affected > 1 && <span>영향 {q.affected}명</span>}
          </div>
          <Timer sla={q.sla} done={done} />
        </div>
        <div className="stack">
          <Rank r={q.rank} lg />
        </div>
      </section>
      <Track q={q} />

      <div className="split">
        <div className="stack">
          <Panel title="의뢰 내용">
            <p className="note-body">{q.body || <span className="muted">설명 없음</span>}</p>
          </Panel>
          {q.solution && (
            <Panel title="해결 보고" className="glow">
              <div className="callout ok"><p className="pre">{q.solution}</p></div>
            </Panel>
          )}
          <Actions q={q} after={after} />
          <Panel title="기록" icon={<MessageSquare size={18} aria-hidden="true" />}>
            <ol className="timeline">
              {(q.events || []).map((e: Json) => {
                const [label, kind] = EVENT_LABEL[e.kind] || [e.kind, ""];
                return (
                  <li key={e.id}>
                    <span className={`dot ${kind}`} aria-hidden="true" />
                    <div>
                      <div className="what"><b>{label}</b>{e.actor && <span className="muted"> · {e.actor}</span>}<time>{clock(e.at)}</time></div>
                      {e.text && <div className="note">{e.text}</div>}
                    </div>
                  </li>
                );
              })}
            </ol>
            <Comment id={q.id} after={after} />
          </Panel>
        </div>
        <div className="stack">
          <HeroCard q={q} />
          {role !== "employee" ? <AiPanel q={q} after={after} /> : <AiPlain q={q} />}
          {role === "employee" && q.guides && q.guides.length > 0 && !done && (
            <Panel title="먼저 해 볼 공략" icon={<Wand2 size={18} aria-hidden="true" />}>
              <div className="stack">
                {q.guides.slice(0, 2).map((g: Json) => (
                  <div className="guide" key={g.id}>
                    <b>{g.title}</b>
                    <ol>{g.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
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

function HeroCard({ q }: { q: Quest }) {
  const a = q.assignee;
  if (!a) {
    return (
      <Panel title="담당 기사">
        <Empty>아직 정해지지 않았습니다. {q.ai?.decision === "review" ? "관리자가 AI 추천을 확인하고 있습니다." : ""}</Empty>
      </Panel>
    );
  }
  return (
    <Panel title="담당 기사" className="glow">
      <div className="row">
        <Avatar p={a} size="lg" />
        <div className="stack tight grow">
          <b>{a.name}</b>
          <span className="small muted">{a.title}</span>
          <span className="lv">Lv.{a.level} · {a.level_title}</span>
        </div>
      </div>
      <p className="small muted">
        {q.assigned_by === "ai" ? "AI가 자동으로 지정했습니다." : q.assigned_by === "admin" ? "관리자가 지정했습니다." :
          q.assigned_by === "admin_approved" ? "AI 추천을 관리자가 승인했습니다." : q.assigned_by === "self" ? "담당자가 직접 자원했습니다." : ""}
      </p>
    </Panel>
  );
}

function AiPlain({ q }: { q: Quest }) {
  if (!q.ai?.decision) return null;
  return (
    <Panel title="AI 판정" icon={<Bot size={18} aria-hidden="true" />}>
      <div className="callout ai small">{q.ai.summary}</div>
    </Panel>
  );
}

function AiPanel({ q, after }: { q: Quest; after: (p: Promise<Json>, m: string) => void }) {
  const app = useApp();
  const ai = q.ai || {};
  const cls = ai.classification;
  const isAdmin = app.me.role === "admin";
  const [pick, setPick] = useState<number | "">("");
  const [reason, setReason] = useState("");
  const [cat, setCat] = useState(q.category);
  const [rank, setRank] = useState<string>(q.rank);
  const [why, setWhy] = useState("");
  const open = !["resolved", "closed"].includes(q.status);
  // Each factor's segment is its share of the score, so the bar length is the score.
  const wsum = Object.values((ai.weights || {}) as Record<string, number>).reduce((a, b) => a + b, 0) || 1;
  const sugName = (ai.candidates || []).find((c: Json) => c.user_id === ai.suggested)?.name;
  return (
    <Panel title="AI 판단 근거" icon={<Bot size={18} aria-hidden="true" />} className="glow">
      <div className="stack">
        {ai.why && <div className="callout ai small">{ai.why}</div>}
        {cls && (
          <div className="stack tight">
            <div className="row between small"><span className="muted">분야 판단</span><b>{cls.label} · 확신도 {Math.round(cls.confidence * 100)}%</b></div>
            <div className="bars">
              {cls.probs.map((p: Json) => (
                <div className="bar" key={p.category}>
                  <span className="small">{p.label}</span>
                  <span className="rail2"><Fill pct={p.p * 100} /></span>
                  <span className="v">{Math.round(p.p * 100)}%</span>
                </div>
              ))}
            </div>
            {cls.evidence?.length > 0 && (
              <div className="chips">{cls.evidence.map((w: string) => <span className="tag ai" key={w}>{w}</span>)}</div>
            )}
          </div>
        )}
        {ai.rank_reasons && (
          <div className="stack tight">
            <span className="small muted">등급 근거</span>
            <ul className="reasons">{ai.rank_reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
          </div>
        )}
        {ai.candidates && (
          <div className="stack tight">
            <span className="small muted">담당자 점수</span>
            <div className="cands">
              {ai.candidates.map((c: Json, i: number) => (
                <div className={`cand${i === 0 && c.eligible ? " top" : ""}${c.eligible ? "" : " off"}`} key={c.user_id}>
                  <span className="mono faint">{i + 1}</span>
                  <div className="grow">
                    <b className="small">{c.name}</b>
                    <div className="tiny muted">{c.reasons.join(" · ")}</div>
                    <div className="factors" aria-hidden="true">
                      {Object.entries(c.factors as Record<string, number>).map(([k, v]) => (
                        <Fill key={k} pct={(v * (ai.weights?.[k] ?? 0)) / wsum * 100} className={`f-${k}`} />
                      ))}
                    </div>
                  </div>
                  <span className="score">{Math.round(c.score * 100)}</span>
                </div>
              ))}
            </div>
            <div className="chips tiny">
              {Object.entries(app.meta.factors).map(([k, v]) => <span key={k} className="legend"><i className={`f-${k}`} />{v}</span>)}
            </div>
          </div>
        )}
        {isAdmin && open && (
          <div className="stack control">
            <span className="eyebrow">관리자 제어</span>
            {q.status === "new" && ai.suggested && (
              <button className="btn primary" onClick={() => after(api.post(`/api/tickets/${q.id}/approve`), "AI 추천대로 배정했습니다.")}>
                <Check size={16} aria-hidden="true" />AI 추천대로 {sugName} 기사 배정
              </button>
            )}
            <label className="field">다른 담당자로 지정
              <select value={pick} onChange={(e) => setPick(e.target.value ? Number(e.target.value) : "")}>
                <option value="">담당자 고르기</option>
                {(ai.candidates || []).map((c: Json) => (
                  <option key={c.user_id} value={c.user_id}>{c.name} · {Math.round(c.score * 100)}점{c.eligible ? "" : " (조건 미달)"}</option>
                ))}
              </select>
            </label>
            <label className="field">이유 <small>AI 점검에 쓰입니다</small>
              <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="예: 지난주 같은 장비를 처리함" maxLength={200} />
            </label>
            <div className="row">
              <button className="btn" disabled={!pick || reason.trim().length < 2}
                onClick={() => after(api.post(`/api/tickets/${q.id}/assign`, { user_id: pick, reason }), "담당자를 바꿨습니다.")}>
                <Shuffle size={16} aria-hidden="true" />지정
              </button>
              <button className="btn ghost" onClick={() => after(api.post(`/api/tickets/${q.id}/redispatch`), "AI가 다시 판단했습니다.")}>
                <Sparkles size={16} aria-hidden="true" />AI 다시 판단
              </button>
            </div>
          </div>
        )}
        {open && (
          <details className="fix">
            <summary>분야·등급 바로잡기 {isAdmin ? "" : "(담당자)"}</summary>
            <div className="stack">
              <div className="grid2">
                <label className="field">분야
                  <select value={cat} onChange={(e) => setCat(e.target.value)}>
                    {Object.entries(app.meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </label>
                <label className="field">등급
                  <select value={rank} onChange={(e) => setRank(e.target.value)}>
                    {Object.entries(app.meta.ranks).map(([k, v]) => <option key={k} value={k}>{k} · {v}</option>)}
                  </select>
                </label>
              </div>
              <input value={why} onChange={(e) => setWhy(e.target.value)} placeholder="바로잡는 이유" maxLength={200} aria-label="바로잡는 이유" />
              <button className="btn" disabled={cat === q.category && rank === q.rank}
                onClick={() => after(api.post(`/api/tickets/${q.id}/classify`, { category: cat, rank, reason: why }),
                  cat !== q.category ? "바로잡았습니다. AI가 이 사례를 배웁니다." : "등급을 바꿨습니다.")}>
                저장
              </button>
            </div>
          </details>
        )}
      </div>
    </Panel>
  );
}

function Actions({ q, after }: { q: Quest; after: (p: Promise<Json>, m: string, xp?: boolean) => void }) {
  const app = useApp();
  const me = app.me;
  const mine = q.assignee?.id === me.id;
  const act = (action: string, extra: Json = {}) => api.post(`/api/tickets/${q.id}/action`, { action, ...extra });
  const [sol, setSol] = useState("");
  const [guide, setGuide] = useState(true);
  const [note, setNote] = useState("");
  const [stars, setStars] = useState(0);

  if (me.role === "tech" && q.status === "new") {
    return (
      <Panel title="이 퀘스트에 자원" className="glow">
        <div className="row between">
          <span className="muted small">{q.rank}급은 Lv.{app.meta.min_level[q.rank]}부터 자원할 수 있습니다.</span>
          <button className="btn primary" onClick={() => after(act("claim"), "퀘스트를 맡았습니다.")}>
            <Play size={16} aria-hidden="true" />맡기
          </button>
        </div>
      </Panel>
    );
  }
  if (mine && (q.status === "assigned" || q.status === "on_hold")) {
    return (
      <Panel title="작업" className="glow">
        <div className="row between">
          <span className="muted small">{q.status === "on_hold" ? "의뢰인 답을 기다리는 중입니다." : "출발 준비 완료."}</span>
          <button className="btn primary" onClick={() => after(act("start"), "작업을 시작했습니다.")}>
            <Play size={16} aria-hidden="true" />{q.status === "on_hold" ? "다시 진행" : "작업 시작"}
          </button>
        </div>
      </Panel>
    );
  }
  if (mine && q.status === "in_progress") {
    const reward = app.meta.quest_xp[q.rank];
    return (
      <Panel title="해결 보고" className="glow" actions={<span className="lv">+{reward} XP 이상</span>}>
        <div className="stack">
          <label className="field">무엇을 했나요 <small>줄마다 한 단계, 의뢰인에게 보입니다</small>
            <textarea value={sol} onChange={(e) => setSol(e.target.value)} maxLength={2000} placeholder={"원인: …\n조치: …"} />
          </label>
          <label className="switch small"><input type="checkbox" checked={guide} onChange={(e) => setGuide(e.target.checked)} />공략집에도 올리기 (+40 XP)</label>
          <div className="row">
            <button className="btn primary" disabled={sol.trim().length < 5}
              onClick={() => after(act("resolve", { solution: sol, guide }), "해결을 보고했습니다. 의뢰인 확인을 기다립니다.")}>
              <Check size={16} aria-hidden="true" />해결 보고
            </button>
            <input className="grow" value={note} onChange={(e) => setNote(e.target.value)} placeholder="의뢰인에게 필요한 것" aria-label="보류 이유" maxLength={500} />
            <button className="btn" disabled={!note.trim()} onClick={() => after(act("hold", { note }), "의뢰인에게 확인을 요청했습니다.")}>
              <Pause size={16} aria-hidden="true" />보류
            </button>
          </div>
        </div>
      </Panel>
    );
  }
  if (q.requester.id === me.id && q.status === "resolved") {
    return (
      <Panel title="해결됐나요?" className="glow">
        <div className="stack">
          <p className="muted small">확인하면 퀘스트가 완료되고 담당 기사에게 경험치가 지급됩니다.</p>
          <div className="stars" role="radiogroup" aria-label="평점">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} role="radio" aria-checked={stars === n} aria-label={`${n}점`} className={n <= stars ? "on" : ""} onClick={() => setStars(n)}>
                <Star size={20} aria-hidden="true" fill={n <= stars ? "currentColor" : "none"} />
              </button>
            ))}
          </div>
          <div className="row">
            <button className="btn primary" disabled={!stars} onClick={() => after(act("confirm", { rating: stars }), "퀘스트 완료! +10 XP", true)}>
              <Check size={16} aria-hidden="true" />해결 확인
            </button>
            <input className="grow" value={note} onChange={(e) => setNote(e.target.value)} placeholder="아직 안 되는 점" aria-label="다시 여는 이유" maxLength={500} />
            <button className="btn danger" disabled={!note.trim()} onClick={() => after(act("reopen", { note }), "다시 열었습니다.")}>
              <RotateCcw size={16} aria-hidden="true" />아직 안 됨
            </button>
          </div>
        </div>
      </Panel>
    );
  }
  if (q.status === "closed") {
    return (
      <Panel title="퀘스트 완료">
        <div className="row between">
          <span className="row">{[1, 2, 3, 4, 5].map((n) => <Star key={n} size={18} className={n <= (q.rating || 0) ? "gold" : "faint"} fill={n <= (q.rating || 0) ? "currentColor" : "none"} aria-hidden="true" />)}<span className="sr">평점 {q.rating}</span></span>
          <span className="lv">기사 보상 +{q.xp_awarded} XP</span>
        </div>
      </Panel>
    );
  }
  return null;
}

function Comment({ id, after }: { id: number; after: (p: Promise<Json>, m: string) => void }) {
  const [text, setText] = useState("");
  return (
    <form className="row" onSubmit={(e) => {
      e.preventDefault();
      if (!text.trim()) return;
      after(api.post(`/api/tickets/${id}/action`, { action: "comment", text }), "메시지를 남겼습니다.");
      setText("");
    }}>
      <input className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="메시지 남기기" aria-label="메시지" maxLength={2000} />
      <button className="btn" disabled={!text.trim()}>보내기</button>
    </form>
  );
}
