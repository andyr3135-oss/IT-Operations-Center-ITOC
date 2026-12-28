import { useState } from "react";
import { BellRing, FileText, Siren, Check, Power, Radar, Sparkles, TriangleAlert, Users, Bot } from "lucide-react";
import { api, Json, Ticket } from "./api";
import { Incident, IncidentCard, Suggestion } from "./incidents";
import { Avatar, Empty, Loading, Panel, Prio, Status, TicketCard, Timer, useApp, useLoad, tno, Load, PageHead } from "./ui";

/** Pick a month; PDAS opens with its report. */
function MonthlyReport({ close }: { close: () => void }) {
  const app = useApp();
  const [d, , err] = useLoad<Json>("report-months", (sig) => api.get("/api/report/months", sig), [app.tick]);
  const [month, setMonth] = useState("");
  const [busy, setBusy] = useState(false);
  if (!d) return <Loading err={err} />;
  const chosen = month || d.months[0]?.month;
  const open = async () => {
    // Opened inside the click so that the browser allows it.
    const tab = window.open("", "pdas");
    setBusy(true);
    try {
      const { url } = await api.post("/api/report/open", { month: chosen });
      if (tab) { tab.location.href = url; close(); }
      else { app.toast("브라우저가 새 탭을 막았습니다. 이 주소의 팝업을 허용하세요.", "bad"); setBusy(false); }
    } catch (e) {
      try { if (tab?.location.href === "about:blank") tab.close(); } catch { /* PDAS is open there: leave it */ }
      app.toast((e as Error).message, "bad");
      setBusy(false);
    }
  };
  return (
    <Panel title="월간 보고서" icon={<FileText size={18} aria-hidden="true" />} className="glow">
      <div className="row between">
        <label className="row"><b>대상 달</b>
          <select className="month" value={chosen || ""} onChange={(e) => setMonth(e.target.value)}>
            {d.months.map((m: Json) => <option key={m.month} value={m.month}>{m.month.replace("-", "년 ")}월 · 접수 {m.count}건</option>)}
          </select>
        </label>
        <span className="row">
          <button className="btn ghost" onClick={close}>취소</button>
          {d.linked
            ? <button className="btn primary" disabled={busy || !chosen} onClick={open}>PDAS에서 열기</button>
            : <a className="btn primary" href="#/settings/link">PDAS 연결하기</a>}
        </span>
      </div>
    </Panel>
  );
}

export function Control() {
  const app = useApp();
  const [report, setReport] = useState(false);
  const [o, , err] = useLoad<Json>("overview", (sig) => api.get("/api/admin/overview", sig), [app.tick], 20000);
  if (!o) return <Loading err={err} />;
  const s = o.settings;
  const run = async (p: Promise<Json>, msg: string) => {
    try {
      await p;
      app.toast(msg);
      app.bump();
    } catch (e) {
      app.toast((e as Error).message, "bad");
      app.bump(); // refused often means the page is behind
    }
  };
  const acc = o.accuracy;
  return (
    <>
      <PageHead title="운영 현황">
        <button className="btn small" aria-expanded={report} onClick={() => setReport(!report)}><FileText size={14} aria-hidden="true" />월간 보고서</button>
        <button className="btn small" onClick={() => run(api.post("/api/admin/simulate", { count: 3 }), "시연용 요청 3건이 접수되었습니다.")}>
          <Sparkles size={14} aria-hidden="true" />시연 요청 3건
        </button>
        <button className="btn small" onClick={() => run(api.post("/api/admin/simulate", { outage: true }), "같은 장애를 신고하는 시연 요청이 접수되었습니다.")}>
          <Siren size={14} aria-hidden="true" />시연 장애
        </button>
        <label className="switch power">
          <input type="checkbox" checked={s.ai_enabled} aria-label="자동 배정"
            onChange={(e) => run(api.patch("/api/admin/settings", { ai_enabled: e.target.checked }), e.target.checked ? "자동 배정을 켰습니다." : "자동 배정을 멈췄습니다.")} />
          자동 배정 {s.ai_enabled ? "켜짐" : "꺼짐"}
        </label>
      </PageHead>
      {report && <MonthlyReport close={() => setReport(false)} />}
      {!s.ai_enabled && (
        <div className="callout bad notify-warn" role="status"><Power size={16} aria-hidden="true" /><b>자동 배정 중지 · 새 요청은 관리자가 배정합니다</b></div>
      )}

      {o.notify && (o.notify.failed > 0 || !o.notify.ready) && (
        <a className="callout warn notify-warn" href="#/settings/alerts"><BellRing size={16} aria-hidden="true" />
          <b>{o.notify.failed > 0 ? `보내지 못한 알림 ${o.notify.failed}건` : "긴급 알림을 받을 메신저나 문자가 연결되지 않았습니다"}</b></a>
      )}
      <div className="stats">
        <div className={`stat stat-c${o.counts.open ? "" : " zero"}`}><small>처리 중 요청</small><b>{o.counts.open}</b></div>
        <div className={`stat stat-warn${o.counts.review ? "" : " zero"}`}><small>승인 대기</small><b>{o.counts.review}</b></div>
        <div className={`stat stat-warn${o.counts.risk ? "" : " zero"}`}><small>목표 시간 임박</small><b>{o.counts.risk}</b></div>
        <div className={`stat stat-bad${o.counts.breach ? "" : " zero"}`}><small>목표 시간 초과</small><b>{o.counts.breach}</b></div>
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
          <Roster roster={o.roster} duty={o.duty} run={run} />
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
          <button className="btn small primary" onClick={() => run(api.post(`/api/tickets/${q.id}/approve`, { user_id: sug.user_id }), `${sug.name} 님에게 배정했습니다.`)}>
            <Check size={14} aria-hidden="true" />{sug.name} 승인 · {Math.round(sug.score * 100)}점
          </button>
        ) : (
          <a className="btn small" href={`#/ticket/${q.id}`}>직접 배정</a>
        )}
      </div>
    </div>
  );
}

function Roster({ roster, duty, run }: { roster: Json[]; duty: Json | null; run: (p: Promise<Json>, m: string) => void }) {
  return (
    <Panel title="담당자 근무" icon={<Users size={18} aria-hidden="true" />}
      actions={<a className={`tag ${duty ? "" : "warn"}`} href="#/settings/duty">{duty ? `오늘 당직 ${duty.name}` : "오늘 당직 없음"}</a>}>
      <div className="stack tight">
        {roster.map((t) => (
          <div className={`roster${t.on_shift ? "" : " off"}`} key={t.id}>
            <Avatar p={t} />
            <div className="grow stack tight">
              <b className="small">{t.name} <span className="tiny muted">숙련 {t.stage}단계</span></b>
              <Load open={t.open} max={t.max_load} />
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
  const [d, , err] = useLoad<{ items: Ticket[] }>(`all:${status}`, (sig) => api.get(`/api/tickets?scope=all${status ? "&status=" + status : ""}`, sig), [status, app.tick]);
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
                  <td><a className="rowlink" href={`#/ticket/${q.id}`}><span className="mono faint">{tno(q.id)}</span> {q.title}</a></td>
                  <td className="hide-sm small">{q.category_label}</td>
                  <td><Status q={q} /></td>
                  <td className="hide-sm small nowrap">{q.requester.name}</td>
                  <td className="small nowrap">{q.assignee?.name || <span className="faint">–</span>}</td>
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
