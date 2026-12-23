import { useEffect, useState } from "react";
import { BellRing, Bot, BrainCircuit, CalendarOff, Plus, X, Siren, Timer as Clock, Check, Gauge, Power, Radar, SlidersHorizontal, Sparkles, TriangleAlert, Users } from "lucide-react";
import { api, Json, Ticket } from "./api";
import { Incident, IncidentCard, Suggestion } from "./incidents";
import { ago, Avatar, Decision, Empty, Fill, Loading, Panel, Prio, Status, TicketCard, Timer, useApp, useLoad, tno } from "./ui";

export function Control() {
  const app = useApp();
  const [o, reload, err] = useLoad<Json>("overview", () => api.get("/api/admin/overview"), [app.tick]);
  useEffect(() => {
    const t = setInterval(() => document.hidden || reload(), 20000);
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
            <h2>{s.ai_enabled ? "자동 분류·배정 작동 중" : "자동 배정 중지 · 새 요청은 관리자가 배정합니다"}</h2>
            <span className="small muted">확신도 기준 {Math.round(s.threshold * 100)}% · 분류 학습 사례 {o.model.seed + (o.model.closed || 0) + (o.model.correction || 0)}건 (관리자 수정 {o.model.correction || 0})</span>
          </div>
        </div>
        <div className="row">
          <button className="btn small" onClick={() => run(api.post("/api/admin/simulate", { count: 3 }), "시연용 요청 3건이 접수되었습니다.")}>
            <Sparkles size={14} aria-hidden="true" />시연 요청 3건
          </button>
          <button className="btn small" onClick={() => run(api.post("/api/admin/simulate", { outage: true }), "같은 장애를 신고하는 시연 요청이 접수되었습니다.")}>
            <Siren size={14} aria-hidden="true" />시연 장애
          </button>
          <label className="switch">
            <input type="checkbox" checked={s.ai_enabled} aria-label="자동 배정"
              onChange={(e) => run(api.patch("/api/admin/settings", { ai_enabled: e.target.checked }), e.target.checked ? "자동 배정을 켰습니다." : "자동 배정을 멈췄습니다.")} />
            <Power size={16} aria-hidden="true" />{s.ai_enabled ? "켜짐" : "꺼짐"}
          </label>
        </div>
      </section>

      {o.notify && (o.notify.failed > 0 || !o.notify.ready) && (
        <a className="callout warn notify-warn" href="#/notify"><BellRing size={16} aria-hidden="true" />
          <b>{o.notify.failed > 0 ? `보내지 못한 알림 ${o.notify.failed}건` : "긴급 알림을 받을 메신저나 문자가 연결되지 않았습니다"}</b></a>
      )}
      <div className="stats">
        <div className="stat stat-c"><small>처리 중 요청</small><b>{o.counts.open}</b></div>
        <div className="stat stat-warn"><small>승인 대기</small><b>{o.counts.review}</b></div>
        <div className="stat stat-warn"><small>목표 시간 임박</small><b>{o.counts.risk}</b></div>
        <div className="stat stat-bad"><small>목표 시간 초과</small><b>{o.counts.breach}</b></div>
        <div className="stat stat-ai"><small>자동 배정 유지율</small><b>{acc.kept == null ? "–" : `${Math.round(acc.kept * 100)}%`}</b></div>
      </div>

      <div className="split">
        <div className="stack">
          {o.suggested.map((g: Json) => (
            <Panel key={g.tickets[0].id} title="같은 장애로 보입니다" icon={<Siren size={18} aria-hidden="true" />} className="glow" actions={<span className="tag warn">{g.tickets.length}건</span>}>
              <Suggestion g={g} techs={o.roster} run={run} />
            </Panel>
          ))}
          {o.incidents.length > 0 && (
            <Panel title="처리 중인 장애" icon={<Siren size={18} aria-hidden="true" />}>
              <div className="quests">{o.incidents.map((i: Incident) => <IncidentCard key={i.id} i={i} />)}</div>
            </Panel>
          )}
          <Panel title="승인 대기열" icon={<TriangleAlert size={18} aria-hidden="true" />} className={o.review.length ? "glow" : ""}
            actions={<span className="tag warn">{o.review.length}</span>}>
            <div className="stack">
              {o.review.map((q: Json) => <ReviewItem key={q.id} q={q} run={run} />)}
              {o.review.length === 0 && <Empty>승인을 기다리는 요청이 없습니다.</Empty>}
            </div>
          </Panel>
          {o.risk.length > 0 && (
            <Panel title="목표 시간 임박" icon={<Radar size={18} aria-hidden="true" />}>
              <div className="quests">{o.risk.map((q: Ticket) => <TicketCard key={q.id} q={q} />)}</div>
            </Panel>
          )}
          <Panel title="자동 분류·배정 기록" icon={<BrainCircuit size={18} aria-hidden="true" />}>
            <div className="feed">
              {o.feed.map((f: Json, i: number) => (
                <a key={i} className="feeditem" href={`#/ticket/${f.ticket_id}`}>
                  <Prio r={f.rank} />
                  <div className="grow">
                    <div className="small"><b><span className="mono faint">{tno(f.ticket_id)}</span> {f.title}</b></div>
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
          <Panel title="배정 방식 점검" icon={<Gauge size={18} aria-hidden="true" />}>
            <div className="stack">
              <div className="bars">
                {[
                  ["자동 배정", acc.by.ai || 0, "var(--violet)"],
                  ["승인 후 배정", acc.by.admin_approved || 0, "var(--primary)"],
                  ["관리자 지정", acc.by.admin || 0, "var(--warn)"],
                  ["담당자 직접", acc.by.self || 0, "var(--ok)"],
                  ["장애 묶음", acc.by.incident || 0, "var(--signal)"],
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
              <div className="row small"><span className="tag">배정 변경 {acc.overrides}</span><span className="tag">분야 수정 {acc.corrections}</span></div>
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
      <a className={`quest p-${q.rank}`} href={`#/ticket/${q.id}`}>
        <span className="stub"><span className="no">{tno(q.id)}</span><Prio r={q.rank} /></span>
        <div className="grow">
          <div className="t">{q.title}</div>
          <div className="meta">
            <span>{q.category_label}</span>
            <span>확신도 {Math.round((ai.classification?.confidence || 0) * 100)}%</span>
          </div>
        </div>
        <div className="side"><Status q={q} /><Timer sla={q.sla} /></div>
      </a>
      <div className="review-bar">
        <span className="small"><Bot size={14} aria-hidden="true" /> {ai.why}</span>
        {sug ? (
          <button className="btn small primary" onClick={() => run(api.post(`/api/tickets/${q.id}/approve`), `${sug.name} 님에게 배정했습니다.`)}>
            <Check size={14} aria-hidden="true" />{sug.name} 승인 · {Math.round(sug.score * 100)}점
          </button>
        ) : (
          <a className="btn small" href={`#/ticket/${q.id}`}>직접 배정</a>
        )}
      </div>
    </div>
  );
}

function Roster({ roster, run }: { roster: Json[]; run: (p: Promise<Json>, m: string) => void }) {
  return (
    <Panel title="담당자 근무" icon={<Users size={18} aria-hidden="true" />}>
      <div className="stack tight">
        {roster.map((t) => (
          <div className={`roster${t.on_shift ? "" : " off"}`} key={t.id}>
            <Avatar p={t} />
            <div className="grow stack tight">
              <b className="small">{t.name} <span className="tiny muted">숙련 {t.stage}단계</span></b>
              <span className="load" aria-label={`진행 ${t.open}/${t.max_load}`}>
                {Array.from({ length: t.max_load }, (_, i) => <i key={i} className={i < t.open ? (t.open >= t.max_load ? "full" : "on") : ""} />)}
              </span>
            </div>
            <label className="switch tiny">
              <input type="checkbox" checked={t.on_shift} aria-label={`${t.name} 근무`}
                onChange={(e) => run(api.patch(`/api/techs/${t.id}`, { on_shift: e.target.checked }),
                  e.target.checked ? `${t.name} 근무 시작` : `${t.name} 근무 종료 · 시작 전 요청을 다시 배정합니다`)} />
            </label>
          </div>
        ))}
      </div>
    </Panel>
  );
}

export function Policy() {
  const app = useApp();
  const [o, , err] = useLoad<Json>("overview", () => api.get("/api/admin/overview"), [app.tick]);
  const [s, setS] = useState<Json>(null);
  useEffect(() => { if (o) setS(structuredClone(o.settings)); }, [o]);
  if (!o || !s) return <Loading err={err} />;
  const { meta } = app;
  const total = Object.values(s.weights as Record<string, number>).reduce((a, b) => a + b, 0) || 1;
  const save = async () => {
    try {
      await api.patch("/api/admin/settings", s);
      app.toast("배정 정책을 저장했습니다. 새 요청부터 적용됩니다.");
      app.bump();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };
  const dirty = JSON.stringify(s) !== JSON.stringify(o.settings);
  return (
    <>
      <div className="pagehead">
        <h1>배정 정책</h1>
        <div className="row">
          <a className="btn" href="#/notify"><BellRing size={16} aria-hidden="true" />알림</a>
          <button className="btn" disabled={!dirty} onClick={() => setS(structuredClone(o.settings))}>되돌리기</button>
          <button className="btn primary" disabled={!dirty} onClick={save}>저장</button>
        </div>
      </div>
      <div className="split">
        <div className="stack">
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
            <span className="tag warn">항상 승인</span>
            <div className="chips">
              {Object.keys(meta.ranks).map((r) => (
                <label key={r} className={`chip-check${s.review_ranks.includes(r) ? " on" : ""}`}>
                  <input type="checkbox" checked={s.review_ranks.includes(r)}
                    onChange={(e) => setS({ ...s, review_ranks: e.target.checked ? [...s.review_ranks, r] : s.review_ranks.filter((x: string) => x !== r) })} />
                  <Prio r={r} /> {meta.ranks[r]} · {meta.hints[r]}
                </label>
              ))}
            </div>
          </div>
        </Panel>
        <Holidays />
        </div>
        <div className="stack">
          <Panel title="확신도 기준" icon={<Gauge size={18} aria-hidden="true" />}>
            <div className="stack">
              <div className="row between"><span className="small muted">승인 대기 기준</span><b className="mono">{Math.round(s.threshold * 100)}%</b></div>
              <input type="range" min={0} max={0.95} step={0.05} value={s.threshold} aria-label="확신도 기준"
                onChange={(e) => setS({ ...s, threshold: Number(e.target.value) })} />
              <label className="switch small">
                <input type="checkbox" checked={s.reassign_off_shift} onChange={(e) => setS({ ...s, reassign_off_shift: e.target.checked })} />
                근무를 마친 담당자의 시작 전 요청은 다시 배정
              </label>
            </div>
          </Panel>
          <Panel title="자동 처리" icon={<Clock size={18} aria-hidden="true" />} actions={<span className="tag">평일 {meta.work_hours}</span>}>
            <div className="stack rules">
              {([
                ["confirm_days", "해결 보고 후 확인이 없으면 자동 완료", "근무일", 1, 10],
                ["hold_days", "보류 중 답이 없으면 자동 완료", "근무일", 1, 20],
                ["reopen_days", "완료 후 다시 열 수 있는 기간", "일", 0, 90],
                ["incident_min", "같은 장애로 제안할 비슷한 요청", "건", 2, 20],
                ["incident_minutes", "비슷한 요청을 모아 보는 시간", "분", 5, 1440],
                ["draft_min", "가이드 초안을 만들 반복 횟수", "회", 2, 20],
              ] as [string, string, string, number, number][]).map(([k, label, unit, min, max]) => (
                <label key={k} className="row between small">{label}
                  <span className="row"><input type="number" min={min} max={max} value={Number.isNaN(s[k]) ? "" : s[k]} onChange={(e) => setS({ ...s, [k]: e.target.valueAsNumber })} />{unit}</span>
                </label>
              ))}
              <label className="switch small">
                <input type="checkbox" checked={s.draft_auto} onChange={(e) => setS({ ...s, draft_auto: e.target.checked })} />
                매주 반복 문제로 가이드 초안 만들기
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

const dayLabel = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric", weekday: "short" });

/** Days off stop the automatic-completion clock. Saved at once, apart from the policy form. */
function Holidays() {
  const app = useApp();
  const [d, reload, err] = useLoad<{ items: { day: string; name: string }[] }>("holidays", () => api.get("/api/holidays"), []);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (p: Promise<Json>, msg: (r: Json) => string) => {
    setBusy(true);
    try {
      app.toast(msg(await p));
      reload();
      return true;
    } catch (e) {
      app.toast((e as Error).message, "bad");
      return false;
    } finally {
      setBusy(false);
    }
  };
  return (
    <Panel title="휴무일" icon={<CalendarOff size={18} aria-hidden="true" />}>
      <div className="stack">
        <form className="holiday-form" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(api.post("/api/holidays", { first, last: last || null, name }),
            (r) => (r.moved ? `휴무일을 등록하고 열린 요청 ${r.moved}건의 기한을 늘렸습니다.` : "휴무일을 등록했습니다."))) { setFirst(""); setLast(""); setName(""); }
        }}>
          <label className="field">시작일<input type="date" value={first} onChange={(e) => setFirst(e.target.value)} required /></label>
          <label className="field">종료일 (여러 날일 때)<input type="date" value={last} min={first || undefined} onChange={(e) => setLast(e.target.value)} /></label>
          <label className="field">이름<input value={name} onChange={(e) => setName(e.target.value)} maxLength={40} placeholder="예: 성탄절" /></label>
          <button className="btn primary" disabled={busy || !first || !name.trim()}><Plus size={16} aria-hidden="true" />등록</button>
        </form>
        {!d ? <Loading err={err} /> : d.items.length === 0 ? <Empty>등록된 휴무일이 없습니다.</Empty> : (
          <ul className="members holidays" aria-label="등록된 휴무일">
            {d.items.map((h) => (
              <li className="member" key={h.day}>
                <span className="holiday"><b>{dayLabel(h.day)}</b><span className="muted">{h.name}</span></span>
                <button className="icon-btn" disabled={busy} aria-label={`${dayLabel(h.day)} ${h.name} 삭제`}
                  onClick={() => run(api.post(`/api/holidays/${h.day}/remove`), () => "휴무일을 지웠습니다. 이미 정해진 기한은 그대로입니다.")}><X size={14} aria-hidden="true" /></button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}

export function AllTickets() {
  const app = useApp();
  const [status, setStatus] = useState("");
  const [d, , err] = useLoad<{ items: Ticket[] }>(`all:${status}`, () => api.get(`/api/tickets?scope=all${status ? "&status=" + status : ""}`), [status, app.tick]);
  return (
    <>
      <div className="pagehead">
        <h1>전체 요청{d && <span className="count">{d.items.length}</span>}</h1>
        <select className="narrow" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="상태">
          <option value="">모든 상태</option>
          {Object.entries(app.meta.statuses).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <Panel bodyClass="table">
        {!d ? <Loading err={err} /> : (
          <table>
            <thead><tr><th>우선</th><th>요청</th><th className="hide-sm">분야</th><th>상태</th><th className="hide-sm">요청자</th><th>담당</th><th className="hide-sm">배정</th><th className="hide-sm">시간</th></tr></thead>
            <tbody>
              {d.items.map((q) => (
                <tr key={q.id}>
                  <td><Prio r={q.rank} /></td>
                  <td><a href={`#/ticket/${q.id}`}><span className="mono faint">{tno(q.id)}</span> {q.title}</a></td>
                  <td className="hide-sm small">{q.category_label}</td>
                  <td><Status q={q} /></td>
                  <td className="hide-sm small">{q.requester.name}</td>
                  <td className="small">{q.assignee?.name || <span className="faint">–</span>}</td>
                  <td className="hide-sm small">{({ ai: "자동", admin: "관리자", admin_approved: "추천·승인", self: "직접", incident: "장애 묶음", none: "–" } as Record<string, string>)[q.assigned_by] || q.assigned_by}</td>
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
