import { useState } from "react";
import { ArrowLeft, Bot, Siren, MessagesSquare, Camera, Check, MessageSquare, Pause, Play, RotateCcw, Shuffle, Sparkles, SquareTerminal, Radar, Star, BookOpen, Upload } from "lucide-react";
import { api, Json, Ticket } from "./api";
import {
  Avatar, clock, Decision, Empty, Fill, Gallery, Loading, Panel, PhotoPicker, Picked, Prio, Status, Timer, Track,
  answerLeft, uploadPhotos, useApp, useLoad, tno } from "./ui";

const EVENT_LABEL: Record<string, [string, string]> = {
  created: ["요청 접수", "me"], ai: ["자동 분류", "ai"], assigned: ["담당자 배정", "ok"], started: ["처리 시작", "ok"],
  hold: ["요청자 확인 요청", "warn"], resumed: ["다시 진행", "ok"], resolved: ["해결 보고", "ok"], closed: ["완료", "ok"],
  reopened: ["다시 열림", "warn"], comment: ["메시지", ""], override: ["관리자가 자동 배정 변경", "warn"],
  reclassified: ["분야·우선순위 수정", "warn"], sla_warning: ["목표 시간 임박", "warn"], sla_breach: ["목표 시간 초과", "bad"],
  handoff: ["담당자 교대", "warn"], incident: ["장애 묶음", "warn"], notice: ["장애 안내", "warn"], reminder: ["답변 요청", "warn"], photo: ["사진 첨부", "me"], link: ["PLAC", "ok"], access: ["서버 접속", "me"], access_note: ["작업 메모", "me"],
};

// What a person wrote gets a box; what the system noted stays plain.
const SAID = new Set(["comment", "hold", "resolved", "reopened", "override", "handoff", "notice", "access_note"]);

type After = (p: Promise<Json>, msg: string) => Promise<void>;

export function TicketPage({ id }: { id: number }) {
  const app = useApp();
  const [q, reload, err] = useLoad<Ticket>(`ticket:${id}`, (sig) => api.get(`/api/tickets/${id}`, sig), [id, app.tick]);
  if (!q) return <Loading err={err} />;
  const role = app.me.role;
  const done = q.status === "resolved" || q.status === "closed";
  const canAttach = q.status !== "closed" && (q.requester.id === app.me.id || q.assignee?.id === app.me.id || role === "admin");

  const after: After = async (p, msg) => {
    try {
      await p;
      app.toast(msg);
      reload();
      app.bump();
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
      <section className="panel glow hero">
        <div className="stack">
          <div className="row">
            <span className="ticket-no">{tno(q.id)}</span>
            <span className="eyebrow">{q.category_label}</span>
            <Status q={q} />
            {q.status === "new" && <Decision d={q.ai?.decision} />}
            {role !== "employee" && (
              <button className="btn small ghost" onClick={async () => {
                try {
                  await api.post("/api/chat", { ticket_id: q.id });
                  app.toast("팀 대화에 공유했습니다.");
                  app.openChat();
                } catch (e) {
                  app.toast((e as Error).message, "bad");
                }
              }}><MessagesSquare size={14} aria-hidden="true" />팀 대화에 공유</button>
            )}
            {q.can_access && <OpenServer id={q.id} />}
          </div>
          <h1>{q.title}</h1>
          <div className="row small muted">
            <span className="row"><Avatar p={q.requester} size="sm" />{q.requester.name}{q.requester.dept && ` · ${q.requester.dept}`}</span>
            <span>{clock(q.created)} 접수</span>
            {q.affected > 1 && <span>영향 {q.affected}명</span>}
          </div>
          <Timer sla={q.sla} done={done} />
        </div>
        <Prio r={q.rank} full />
      </section>
      {q.incident?.open && (
        <div className="callout warn row between">
          <span className="row"><Siren size={18} aria-hidden="true" /><b>{q.incident.title}</b> 여러 요청을 함께 처리하고 있습니다.</span>
          {role !== "employee" && <a className="btn small" href={`#/incident/${q.incident.id}`}>장애 열기</a>}
        </div>
      )}
      <Track q={q} />

      <div className="split">
        <div className="stack">
          <Panel title="요청 내용">
            <div className="stack">
              <p className="note-body">{q.body || <span className="muted">설명 없음</span>}</p>
              {(q.attachments?.length || 0) > 0 && <Gallery items={q.attachments!} />}
              {canAttach && <AddPhotos q={q} done={() => { reload(); app.bump(); }} />}
            </div>
          </Panel>
          {q.link && (
            <Panel title="PLAC 감지" icon={<Radar size={18} aria-hidden="true" />}
              actions={<span className={`tag ${q.link.state === "failed" ? "bad" : q.link.state === "recovered" ? "ok" : ""}`}>{q.link.state_label}</span>}>
              <div className="row small"><b className="mono">{q.link.name}</b><span className="muted">{q.link.host} · {clock(q.link.at)} 확인</span></div>
            </Panel>
          )}
          {q.solution && (
            <Panel title="해결 내용">
              <div className="callout ok"><p className="pre">{q.solution}</p></div>
            </Panel>
          )}
          <Actions q={q} after={after} />
          <Panel title="처리 기록" icon={<MessageSquare size={18} aria-hidden="true" />}>
            <ol className="timeline">
              {(q.events || []).map((e: Json) => {
                const [label, kind] = EVENT_LABEL[e.kind] || [e.kind, ""];
                return (
                  <li key={e.id} className={SAID.has(e.kind) ? "said" : ""}>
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
          <AssigneeCard q={q} />
          {role !== "employee" ? <AiPanel q={q} after={after} /> : <AiPlain q={q} />}
          {role === "employee" && q.guides && q.guides.length > 0 && !done && (
            <Panel title="먼저 확인해 보세요" icon={<BookOpen size={18} aria-hidden="true" />}>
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

/** The tab opens during the click, or the browser would block it. */
function OpenServer({ id }: { id: number }) {
  const app = useApp();
  const open = async () => {
    const tab = window.open("", "ptac");
    try {
      const { url } = await api.post(`/api/tickets/${id}/access`, {});
      if (tab) tab.location.href = url;
      else app.toast("브라우저가 새 탭을 막았습니다. 이 주소의 팝업을 허용하세요.", "bad");
    } catch (e) {
      try { if (tab?.location.href === "about:blank") tab.close(); } catch { /* PTAC is open there: leave it */ }
      app.toast((e as Error).message, "bad");
    }
  };
  return <button className="btn small" onClick={open}><SquareTerminal size={14} aria-hidden="true" />PTAC로 접속</button>;
}

function AddPhotos({ q, done }: { q: Ticket; done: () => void }) {
  const app = useApp();
  const [items, setItems] = useState<Picked[]>([]);
  const [busy, setBusy] = useState(false);
  const room = app.meta.max_photos - (q.attachments?.length || 0);
  if (room <= 0) return <span className="small muted mono">사진 {app.meta.max_photos}/{app.meta.max_photos}</span>;
  const send = async () => {
    setBusy(true);
    try {
      await uploadPhotos(q.id, items);
      items.forEach((x) => URL.revokeObjectURL(x.url));
      setItems([]);
      app.toast(`사진 ${items.length}장을 붙였습니다.`);
      done();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="stack tight addphotos">
      <span className="small muted"><Camera size={14} aria-hidden="true" /> 사진 추가</span>
      <PhotoPicker items={items} setItems={setItems} max={room} />
      {items.length > 0 && (
        <button className="btn primary" disabled={busy} onClick={send}><Upload size={16} aria-hidden="true" />사진 {items.length}장 올리기</button>
      )}
    </div>
  );
}

function AssigneeCard({ q }: { q: Ticket }) {
  const a = q.assignee;
  if (!a) {
    return (
      <Panel title="담당자">
        <Empty>아직 정해지지 않았습니다. {q.ai?.decision === "review" ? "관리자가 자동 추천을 확인하고 있습니다." : ""}</Empty>
      </Panel>
    );
  }
  return (
    <Panel title="담당자">
      <div className="stack">
        <div className="row">
          <Avatar p={a} size="lg" />
          <div className="stack tight grow">
            <b>{a.name}</b>
            <span className="small muted">{a.dept} · {a.title}</span>
          </div>
        </div>
        {q.assigned_by !== "none" && <span className="tag ai">
          {({ ai: "자동 배정", admin: "관리자 지정", admin_approved: "추천 승인", self: "직접 맡음", incident: "장애 묶음" } as Record<string, string>)[q.assigned_by] || q.assigned_by}
        </span>}
      </div>
    </Panel>
  );
}

function AiPlain({ q }: { q: Ticket }) {
  if (!q.ai?.decision) return null;
  return (
    <Panel title="접수 처리" icon={<Bot size={18} aria-hidden="true" />}>
      <div className="callout ai small">{q.ai.summary}</div>
    </Panel>
  );
}

function AiPanel({ q, after }: { q: Ticket; after: After }) {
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
  const alone = !q.incident?.open; // grouped tickets change hands on the incident page
  // Each factor's segment is its share of the score, so the bar length is the score.
  const wsum = Object.values((ai.weights || {}) as Record<string, number>).reduce((a, b) => a + b, 0) || 1;
  const sugName = (ai.candidates || []).find((c: Json) => c.user_id === ai.suggested)?.name;
  return (
    <Panel title="자동 분류·배정 근거" icon={<Bot size={18} aria-hidden="true" />}>
      <div className="stack">
        {ai.why && <div className="callout ai small">{ai.why}</div>}
        {cls && (
          <div className="stack tight">
            <div className="row between small"><span className="muted">분야</span><b>{cls.label} · 확신도 {Math.round(cls.confidence * 100)}%</b></div>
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
            <span className="small muted">우선순위 근거</span>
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
        {isAdmin && open && alone && (
          <div className="stack control">
            <span className="eyebrow">관리자 조정</span>
            {q.status === "new" && ai.suggested && (
              <button className="btn primary" onClick={() => after(api.post(`/api/tickets/${q.id}/approve`), "추천대로 배정했습니다.")}>
                <Check size={16} aria-hidden="true" />추천대로 {sugName} 배정
              </button>
            )}
            <label className="field">다른 담당자로 지정
              <select value={pick} onChange={(e) => setPick(e.target.value ? Number(e.target.value) : "")}>
                <option value="">담당자 선택</option>
                {(ai.candidates || []).map((c: Json) => (
                  <option key={c.user_id} value={c.user_id}>{c.name} · {Math.round(c.score * 100)}점{c.eligible ? "" : " (조건 미달)"}</option>
                ))}
              </select>
            </label>
            <label className="field">변경 이유
              <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="예: 지난주 같은 장비를 처리함" maxLength={200} />
            </label>
            <div className="row">
              <button className="btn" disabled={!pick || reason.trim().length < 2}
                onClick={() => after(api.post(`/api/tickets/${q.id}/assign`, { user_id: pick, reason }), "담당자를 바꿨습니다.")}>
                <Shuffle size={16} aria-hidden="true" />지정
              </button>
              <button className="btn ghost" onClick={() => after(api.post(`/api/tickets/${q.id}/redispatch`), "다시 분류·배정했습니다.")}>
                <Sparkles size={16} aria-hidden="true" />다시 자동 배정
              </button>
            </div>
          </div>
        )}
        {open && (
          <details className="fix">
            <summary>분야·우선순위 수정</summary>
            <div className="stack">
              <div className="grid2">
                <label className="field">분야
                  <select value={cat} onChange={(e) => setCat(e.target.value)}>
                    {Object.entries(app.meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </label>
                <label className="field">우선순위
                  <select value={rank} onChange={(e) => setRank(e.target.value)}>
                    {Object.entries(app.meta.ranks).map(([k, v]) => <option key={k} value={k}>{app.meta.codes[k]} {v} · {app.meta.hints[k]}</option>)}
                  </select>
                </label>
              </div>
              <input value={why} onChange={(e) => setWhy(e.target.value)} placeholder="수정 이유" maxLength={200} aria-label="수정 이유" />
              <button className="btn" disabled={cat === q.category && rank === q.rank}
                onClick={() => after(api.post(`/api/tickets/${q.id}/classify`, { category: cat, rank, reason: why }),
                  cat !== q.category ? "수정했습니다. 자동 분류가 이 사례를 학습합니다." : "우선순위를 바꿨습니다.")}>
                저장
              </button>
            </div>
          </details>
        )}
      </div>
    </Panel>
  );
}

function Actions({ q, after }: { q: Ticket; after: After }) {
  const app = useApp();
  const me = app.me;
  const mine = q.assignee?.id === me.id;
  const act = (action: string, extra: Json = {}) => api.post(`/api/tickets/${q.id}/action`, { action, ...extra });
  const [sol, setSol] = useState("");
  const [guide, setGuide] = useState(false);
  const [note, setNote] = useState("");
  const [stars, setStars] = useState(0);

  if (q.incident?.open && me.role !== "employee") return null;
  if (me.role === "tech" && q.status === "new") {
    return (
      <Panel title="직접 맡기" className="glow">
        <div className="row between">
          <span className="muted small">{q.rank_code} 요청은 숙련 {app.meta.min_stage[q.rank]}단계 이상이 맡을 수 있습니다.</span>
          <button className="btn primary" onClick={() => after(act("claim"), "요청을 맡았습니다.")}>
            <Play size={16} aria-hidden="true" />맡기
          </button>
        </div>
      </Panel>
    );
  }
  if (mine && (q.status === "assigned" || q.status === "on_hold")) {
    return (
      <Panel title="처리" className="glow">
        <div className="row between">
          <span className="muted small">{q.status === "on_hold" ? "요청자의 답을 기다리는 중입니다." : "배정된 요청입니다."}</span>
          <button className="btn primary" onClick={() => after(act("start"), "처리를 시작했습니다.")}>
            <Play size={16} aria-hidden="true" />{q.status === "on_hold" ? "다시 진행" : "처리 시작"}
          </button>
        </div>
      </Panel>
    );
  }
  if (mine && q.status === "in_progress") {
    return (
      <Panel title="해결 보고" className="glow">
        <div className="stack">
          <label className="field">조치 내용
            <textarea value={sol} onChange={(e) => setSol(e.target.value)} maxLength={2000} placeholder={"원인: …\n조치: …"} />
          </label>
          <label className="switch small"><input type="checkbox" checked={guide} onChange={(e) => setGuide(e.target.checked)} />해결 가이드로 제안</label>
          <div className="row">
            <button className="btn primary" disabled={sol.trim().length < 5}
              onClick={() => after(act("resolve", { solution: sol, guide }), guide ? "해결을 보고하고 가이드 승인을 요청했습니다." : "해결을 보고했습니다. 요청자 확인을 기다립니다.")}>
              <Check size={16} aria-hidden="true" />해결 보고
            </button>
            <input className="grow" value={note} onChange={(e) => setNote(e.target.value)} placeholder="요청자에게 필요한 것" aria-label="보류 이유" maxLength={500} />
            <button className="btn" disabled={!note.trim()} onClick={() => after(act("hold", { note }), "요청자에게 확인을 요청했습니다.")}>
              <Pause size={16} aria-hidden="true" />보류
            </button>
          </div>
        </div>
      </Panel>
    );
  }
  if (q.requester.id === me.id && q.status === "on_hold") {
    return <div className="callout warn"><b>담당자가 답을 기다립니다.</b> 아래에 메시지를 남겨 주세요. {answerLeft(q)}</div>;
  }
  if (q.requester.id === me.id && q.status === "resolved") {
    return (
      <Panel title="해결되었나요?" className="glow" actions={<span className="tag warn">{answerLeft(q)}</span>}>
        <div className="stack">
          <div className="stars" role="radiogroup" aria-label="만족도">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} role="radio" aria-checked={stars === n} aria-label={`${n}점`} className={n <= stars ? "on" : ""} onClick={() => setStars(n)}>
                <Star size={20} aria-hidden="true" fill={n <= stars ? "currentColor" : "none"} />
              </button>
            ))}
          </div>
          <div className="row">
            <button className="btn primary" disabled={!stars} onClick={() => after(act("confirm", { rating: stars }), "완료했습니다. 감사합니다.")}>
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
      <Panel title="완료">
        <div className="row between">
          <span className="row">{!q.rating && <span className="tag">{q.flags.includes("auto_closed") ? "자동 완료" : "완료"}</span>}{!!q.rating && [1, 2, 3, 4, 5].map((n) => <Star key={n} size={18} className={n <= (q.rating || 0) ? "gold" : "faint"} fill={n <= (q.rating || 0) ? "currentColor" : "none"} aria-hidden="true" />)}{!!q.rating && <span className="sr">만족도 {q.rating}</span>}</span>
          <span className="small muted">{clock(q.closed)} 완료</span>
        </div>
        {q.can_reopen && (
          <div className="row gap-top">
            <input className="grow" value={note} onChange={(e) => setNote(e.target.value)} placeholder="다시 안 되는 점" aria-label="다시 여는 이유" maxLength={500} />
            <button className="btn" disabled={!note.trim()} onClick={() => after(act("reopen", { note }), "다시 열었습니다.")}>
              <RotateCcw size={16} aria-hidden="true" />다시 열기
            </button>
          </div>
        )}
      </Panel>
    );
  }
  return null;
}

function Comment({ id, after }: { id: number; after: After }) {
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
