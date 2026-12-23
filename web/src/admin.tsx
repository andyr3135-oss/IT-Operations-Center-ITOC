import { useEffect, useState } from "react";
import { BellRing, Bot, Siren, Check, Power, Radar, Sparkles, TriangleAlert, Users } from "lucide-react";
import { api, Json, Ticket } from "./api";
import { Incident, IncidentCard, Suggestion } from "./incidents";
import { Avatar, Empty, Loading, Panel, Prio, Status, TicketCard, Timer, useApp, useLoad, tno } from "./ui";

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
        <a className="callout warn notify-warn" href="#/settings/alerts"><BellRing size={16} aria-hidden="true" />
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
            actions={o.review.length > 0 && <span className="tag warn">{o.review.length}</span>}>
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
        </div>
        <div className="stack">
          <Roster roster={o.roster} run={run} />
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
