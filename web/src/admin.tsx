import { useEffect, useState } from "react";
import { Bot, BrainCircuit, Check, Gauge, Power, Radar, SlidersHorizontal, Sparkles, TriangleAlert, Users } from "lucide-react";
import { api, Json, Quest } from "./api";
import { ago, Avatar, Decision, Empty, Fill, Loading, Panel, QuestCard, Rank, Status, Timer, useApp, useLoad } from "./ui";

export function Control() {
  const app = useApp();
  const [o, reload, err] = useLoad<Json>(() => api.get("/api/admin/overview"), [app.tick]);
  useEffect(() => {
    const t = setInterval(reload, 20000);
    return () => clearInterval(t);
  }, [reload]);
  if (!o) return <Loading err={err} />;
  const s = o.settings;
  const run = async (p: Promise<Json>, msg: string) => {
    try {
      await p;
      app.toast(msg);
      app.bump();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };
  const acc = o.accuracy;
  return (
    <>
      <section className={`panel killswitch${s.ai_enabled ? " glow" : " off"}`}>
        <div className="row">
          <span className={`ai-core${s.ai_enabled ? " live" : ""}`} aria-hidden="true"><Bot size={26} /></span>
          <div className="stack tight">
            <span className="eyebrow">AI DISPATCH</span>
            <h2>{s.ai_enabled ? "AI가 퀘스트를 판정하고 기사를 배정하는 중" : "AI 자동 배정 정지 · 모든 퀘스트를 직접 배정"}</h2>
            <span className="small muted">확신도 기준 {Math.round(s.threshold * 100)}% · 학습 사례 {o.model.seed + (o.model.closed || 0) + (o.model.correction || 0)}건 (바로잡기 {o.model.correction || 0})</span>
          </div>
        </div>
        <div className="row">
          <button className="btn small" onClick={() => run(api.post("/api/admin/simulate", { count: 3 }), "시연용 퀘스트 3건이 들어왔습니다.")}>
            <Sparkles size={14} aria-hidden="true" />퀘스트 3건 시연
          </button>
          <label className="switch">
            <input type="checkbox" checked={s.ai_enabled} aria-label="AI 자동 배정"
              onChange={(e) => run(api.patch("/api/admin/settings", { ai_enabled: e.target.checked }), e.target.checked ? "AI 자동 배정을 켰습니다." : "AI 자동 배정을 멈췄습니다.")} />
            <Power size={16} aria-hidden="true" />{s.ai_enabled ? "켜짐" : "꺼짐"}
          </label>
        </div>
      </section>

      <div className="stats">
        <div className="stat stat-c"><small>진행 중 퀘스트</small><b>{o.counts.open}</b></div>
        <div className="stat stat-warn"><small>승인 대기</small><b>{o.counts.review}</b></div>
        <div className="stat stat-warn"><small>시간 75% 경과</small><b>{o.counts.risk}</b></div>
        <div className="stat stat-bad"><small>시간 초과</small><b>{o.counts.breach}</b></div>
        <div className="stat stat-ai"><small>AI 배정 유지율</small><b>{acc.kept == null ? "–" : `${Math.round(acc.kept * 100)}%`}</b></div>
      </div>

      <div className="split">
        <div className="stack">
          <Panel title="승인 대기열" icon={<TriangleAlert size={18} aria-hidden="true" />} className={o.review.length ? "glow" : ""}
            actions={<span className="tag warn">{o.review.length}</span>}>
            <div className="stack">
              {o.review.map((q: Json) => <ReviewItem key={q.id} q={q} run={run} />)}
              {o.review.length === 0 && <Empty>AI가 모두 처리했습니다. 대기 중인 퀘스트가 없습니다.</Empty>}
            </div>
          </Panel>
          {o.risk.length > 0 && (
            <Panel title="약속 시간 위험" icon={<Radar size={18} aria-hidden="true" />}>
              <div className="quests">{o.risk.map((q: Quest) => <QuestCard key={q.id} q={q} />)}</div>
            </Panel>
          )}
          <Panel title="AI 판정 로그" icon={<BrainCircuit size={18} aria-hidden="true" />}>
            <div className="feed">
              {o.feed.map((f: Json, i: number) => (
                <a key={i} className="feeditem" href={`#/quest/${f.ticket_id}`}>
                  <Rank r={f.rank} />
                  <div className="grow">
                    <div className="small"><b>#{f.ticket_id} {f.title}</b></div>
                    <div className="tiny muted">{f.text}</div>
                  </div>
                  <div className="stack tight end">
                    <Decision d={f.decision} />
                    <span className="tiny faint">{ago(f.at)} · {Math.round((f.confidence || 0) * 100)}%</span>
                  </div>
                </a>
              ))}
            </div>
          </Panel>
        </div>
        <div className="stack">
          <Roster roster={o.roster} run={run} />
          <Panel title="AI 판단 점검" icon={<Gauge size={18} aria-hidden="true" />}>
            <div className="stack">
              <div className="bars">
                {[
                  ["AI 자동", acc.by.ai || 0, "var(--violet)"],
                  ["승인 후 배정", acc.by.admin_approved || 0, "var(--primary)"],
                  ["관리자 지정", acc.by.admin || 0, "var(--warn)"],
                  ["기사 자원", acc.by.self || 0, "var(--ok)"],
                ].map(([label, n, c]) => {
                  const total = Object.values(acc.by as Record<string, number>).reduce((a, b) => a + b, 0) || 1;
                  return (
                    <div className="bar" key={label as string}>
                      <span className="small">{label}</span>
                      <span className="rail2"><i ref={(el) => { if (el) { el.style.width = `${((n as number) / total) * 100}%`; el.style.background = c as string; } }} /></span>
                      <span className="v">{n}</span>
                    </div>
                  );
                })}
              </div>
              <p className="small muted">관리자가 AI 배정을 바꾼 횟수 {acc.overrides} · 분야를 바로잡은 횟수 {acc.corrections}. 바로잡은 사례는 가중치 3으로 다시 학습합니다.</p>
              <a className="btn small" href="#/policy"><SlidersHorizontal size={14} aria-hidden="true" />배정 정책 조정</a>
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}

function ReviewItem({ q, run }: { q: Json; run: (p: Promise<Json>, m: string) => void }) {
  const ai = q.ai || {};
  const sug = (ai.candidates || []).find((c: Json) => c.user_id === ai.suggested);
  return (
    <div className="review">
      <a className="quest" href={`#/quest/${q.id}`}>
        <Rank r={q.rank} />
        <div className="grow">
          <div className="t">{q.title}</div>
          <div className="meta">
            <span className="mono">#{q.id}</span><span>{q.category_label}</span>
            <span>확신도 {Math.round((ai.classification?.confidence || 0) * 100)}%</span>
          </div>
        </div>
        <div className="side"><Status q={q} /><Timer sla={q.sla} /></div>
      </a>
      <div className="review-bar">
        <span className="small"><Bot size={14} aria-hidden="true" /> {ai.why}</span>
        {sug ? (
          <button className="btn small primary" onClick={() => run(api.post(`/api/tickets/${q.id}/approve`), `${sug.name} 기사에게 배정했습니다.`)}>
            <Check size={14} aria-hidden="true" />{sug.name} 승인 · {Math.round(sug.score * 100)}점
          </button>
        ) : (
          <a className="btn small" href={`#/quest/${q.id}`}>직접 배정</a>
        )}
      </div>
    </div>
  );
}

function Roster({ roster, run }: { roster: Json[]; run: (p: Promise<Json>, m: string) => void }) {
  return (
    <Panel title="기사 현황" icon={<Users size={18} aria-hidden="true" />}>
      <div className="stack tight">
        {roster.map((t) => (
          <div className={`roster${t.on_shift ? "" : " off"}`} key={t.id}>
            <Avatar p={t} />
            <div className="grow stack tight">
              <b className="small">{t.name} <span className="lv">Lv.{t.level}</span></b>
              <span className="load" aria-label={`진행 ${t.open}/${t.max_load}`}>
                {Array.from({ length: t.max_load }, (_, i) => <i key={i} className={i < t.open ? (t.open >= t.max_load ? "full" : "on") : ""} />)}
              </span>
            </div>
            <label className="switch tiny">
              <input type="checkbox" checked={t.on_shift} aria-label={`${t.name} 근무`}
                onChange={(e) => run(api.patch(`/api/techs/${t.id}`, { on_shift: e.target.checked }),
                  e.target.checked ? `${t.name} 근무 시작` : `${t.name} 근무 종료 · 시작 전 퀘스트를 다시 배정합니다`)} />
            </label>
          </div>
        ))}
      </div>
    </Panel>
  );
}

export function Policy() {
  const app = useApp();
  const [o, , err] = useLoad<Json>(() => api.get("/api/admin/overview"), [app.tick]);
  const [s, setS] = useState<Json>(null);
  useEffect(() => { if (o) setS(structuredClone(o.settings)); }, [o]);
  if (!o || !s) return <Loading err={err} />;
  const { meta } = app;
  const total = Object.values(s.weights as Record<string, number>).reduce((a, b) => a + b, 0) || 1;
  const save = async () => {
    try {
      await api.patch("/api/admin/settings", s);
      app.toast("배정 정책을 저장했습니다. 새 퀘스트부터 적용됩니다.");
      app.bump();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };
  const dirty = JSON.stringify(s) !== JSON.stringify(o.settings);
  return (
    <>
      <div className="row between">
        <div className="stack tight">
          <span className="eyebrow">DISPATCH RULES</span>
          <h1>AI 배정 정책</h1>
          <p className="muted">어디까지 AI에게 맡길지 분야마다 정합니다. 저장하면 새 퀘스트와 ‘AI 다시 판단’부터 적용됩니다.</p>
        </div>
        <div className="row">
          <button className="btn" disabled={!dirty} onClick={() => setS(structuredClone(o.settings))}>되돌리기</button>
          <button className="btn primary" disabled={!dirty} onClick={save}>저장</button>
        </div>
      </div>
      <div className="split">
        <Panel title="분야별 권한" icon={<SlidersHorizontal size={18} aria-hidden="true" />}>
          <div className="matrix" role="table" aria-label="분야별 배정 정책">
            <span className="h" />
            {Object.entries(meta.policies).map(([k, v]) => <span className="h" key={k}>{v}</span>)}
            {Object.entries(meta.categories).map(([cat, label]) => (
              <div className="matrix-row" key={cat} role="radiogroup" aria-label={label}>
                <span className="small">{label}</span>
                {Object.keys(meta.policies).map((p) => (
                  <label key={p}>
                    <input type="radio" name={`p-${cat}`} checked={s.policies[cat] === p}
                      onChange={() => setS({ ...s, policies: { ...s.policies, [cat]: p } })} />
                    {p === "auto" ? "자동" : p === "review" ? "승인" : "직접"}
                  </label>
                ))}
              </div>
            ))}
          </div>
          <div className="stack tight gap-top">
            <span className="small muted">이 등급은 언제나 관리자 승인</span>
            <div className="chips">
              {Object.keys(meta.ranks).map((r) => (
                <label key={r} className={`chip-check${s.review_ranks.includes(r) ? " on" : ""}`}>
                  <input type="checkbox" checked={s.review_ranks.includes(r)}
                    onChange={(e) => setS({ ...s, review_ranks: e.target.checked ? [...s.review_ranks, r] : s.review_ranks.filter((x: string) => x !== r) })} />
                  <Rank r={r} /> {meta.ranks[r]}
                </label>
              ))}
            </div>
          </div>
        </Panel>
        <div className="stack">
          <Panel title="확신도 기준" icon={<Gauge size={18} aria-hidden="true" />}>
            <div className="stack">
              <div className="row between"><span className="small muted">이보다 낮으면 승인 대기열로</span><b className="mono">{Math.round(s.threshold * 100)}%</b></div>
              <input type="range" min={0} max={0.95} step={0.05} value={s.threshold} aria-label="확신도 기준"
                onChange={(e) => setS({ ...s, threshold: Number(e.target.value) })} />
              <label className="switch small">
                <input type="checkbox" checked={s.reassign_off_shift} onChange={(e) => setS({ ...s, reassign_off_shift: e.target.checked })} />
                근무를 마친 기사의 시작 전 퀘스트는 다시 배정
              </label>
            </div>
          </Panel>
          <Panel title="담당자 점수 가중치">
            <div className="stack">
              {Object.entries(meta.factors).map(([k, label]) => (
                <div key={k} className="stack tight">
                  <div className="row between small"><span className="legend"><i className={`f-${k}`} />{label}</span><b className="mono">{Math.round((s.weights[k] / total) * 100)}%</b></div>
                  <input type="range" min={0} max={1} step={0.05} value={s.weights[k]} aria-label={`${label} 가중치`}
                    onChange={(e) => setS({ ...s, weights: { ...s.weights, [k]: Number(e.target.value) } })} />
                </div>
              ))}
              <div className="factors big" aria-hidden="true">
                {Object.keys(meta.factors).map((k) => <Fill key={k} pct={(s.weights[k] / total) * 100} className={`f-${k}`} />)}
              </div>
              <button className="btn small ghost" onClick={() => setS({ ...s, weights: { ...meta.default_weights } })}>기본값</button>
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}

export function AllQuests() {
  const app = useApp();
  const [status, setStatus] = useState("");
  const [d, , err] = useLoad<{ items: Quest[] }>(() => api.get(`/api/tickets?scope=all${status ? "&status=" + status : ""}`), [status, app.tick]);
  return (
    <>
      <div className="row between">
        <div className="stack tight"><span className="eyebrow">ALL QUESTS</span><h1>전체 퀘스트</h1></div>
        <select className="narrow" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="상태">
          <option value="">모든 상태</option>
          {Object.entries(app.meta.statuses).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <Panel bodyClass="table">
        {!d ? <Loading err={err} /> : (
          <table>
            <thead><tr><th>등급</th><th>퀘스트</th><th className="hide-sm">분야</th><th>상태</th><th className="hide-sm">의뢰인</th><th>담당</th><th className="hide-sm">배정</th><th className="hide-sm">시간</th></tr></thead>
            <tbody>
              {d.items.map((q) => (
                <tr key={q.id}>
                  <td><Rank r={q.rank} /></td>
                  <td><a href={`#/quest/${q.id}`}><span className="mono faint">#{q.id}</span> {q.title}</a></td>
                  <td className="hide-sm small">{q.category_label}</td>
                  <td><Status q={q} /></td>
                  <td className="hide-sm small">{q.requester.name}</td>
                  <td className="small">{q.assignee?.name || <span className="faint">–</span>}</td>
                  <td className="hide-sm small">{({ ai: "AI", admin: "관리자", admin_approved: "AI·승인", self: "자원", none: "–" } as Record<string, string>)[q.assigned_by] || q.assigned_by}</td>
                  <td className="hide-sm"><Timer sla={q.sla} done={["resolved", "closed"].includes(q.status)} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  );
}
