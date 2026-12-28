import { useState } from "react";
import { BarChart3, ClipboardList, Inbox, Plus, Users } from "lucide-react";
import { api, Json, Ticket } from "./api";
import { GrowthPanels, Level, TechForm } from "./growth";
import { Incident, IncidentCard } from "./incidents";
import { Avatar, Empty, Load, Loading, Panel, pct, TicketCard, useApp, useLoad, PageHead } from "./ui";

const ORDER = { S: 0, A: 1, B: 2, C: 3 } as const;
const byUrgency = (a: Ticket, b: Ticket) => ORDER[a.rank] - ORDER[b.rank] || (a.sla?.left ?? 0) - (b.sla?.left ?? 0);

export function Board() {
  const app = useApp();
  const me = app.me;
  const [mine, , e1] = useLoad<{ items: Ticket[] }>("tech-mine", (sig) => api.get("/api/tickets?scope=mine", sig), [app.tick]);
  const [board, , e2] = useLoad<{ items: Ticket[] }>("tech-board", (sig) => api.get("/api/tickets?scope=board", sig), [app.tick]);
  const [inc] = useLoad<{ items: Incident[] }>("tech-incidents", (sig) => api.get("/api/incidents", sig), [app.tick]);
  const [duty] = useLoad<{ today: boolean; next: string | null }>("my-duty", (sig) => api.get("/api/duty/mine", sig), [app.tick]);
  const [filter, setFilter] = useState("all");
  const [wide] = useState(() => matchMedia("(min-width: 1181px)").matches); // the side column has room for the team list
  if (!mine || !board) return <Loading err={e1 || e2} />;
  const outages = (inc?.items || []).filter((i) => i.lead.id === me.id);
  const active = mine.items.filter((q) => !q.incident?.open && ["assigned", "in_progress", "on_hold"].includes(q.status)).sort(byUrgency);
  const waiting = mine.items.filter((q) => q.status === "resolved");
  const open = board.items.filter((q) => q.status === "new").sort(byUrgency);
  const others = board.items.filter((q) => q.assignee && q.assignee.id !== me.id && (filter === "all" || q.rank === filter)).sort(byUrgency);
  const load = active.length + outages.length; // an outage is one piece of work
  return (
    <>
      <div className="pagehead">
        <h1>업무 보드<span className="count">{load}/{me.max_load}</span></h1>
        <div className="row">
          {duty?.today ? <span className="tag warn">오늘 당직</span>
            : duty?.next && <span className="tag">다음 당직 {new Date(`${duty.next}T00:00:00`).toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short" })}</span>}
          <Load open={load} max={me.max_load || 0} />
        </div>
      </div>
      <div className="split">
        <div className="stack">
          <Panel title="내 업무" icon={<ClipboardList size={18} aria-hidden="true" />}>
            <div className="quests">
              {outages.map((i) => <IncidentCard key={i.id} i={i} />)}
              {active.map((q) => <TicketCard key={q.id} q={q} show="requester" />)}
              {load === 0 && <Empty>처리 중인 요청이 없습니다.</Empty>}
            </div>
          </Panel>
          {waiting.length > 0 && (
            <Panel title="요청자 확인 대기">
              <div className="quests">{waiting.map((q) => <TicketCard key={q.id} q={q} show="requester" />)}</div>
            </Panel>
          )}
        </div>
        <div className="stack">
          <Panel title="배정 대기" icon={<Inbox size={18} aria-hidden="true" />} className={open.length ? "glow" : ""}>
            <div className="quests">
              {open.map((q) => <TicketCard key={q.id} q={q} show="requester" />)}
              {open.length === 0 && <Empty>모든 요청에 담당자가 있습니다.</Empty>}
            </div>
          </Panel>
          <details className="panel fold" open={wide}>
            <summary><Users size={17} aria-hidden="true" />팀 요청<span className="count">{others.length}</span></summary>
            <div className="body stack">
              <div className="chips" role="group" aria-label="우선순위 필터">
                {["all", "S", "A", "B", "C"].map((r) => (
                  <button key={r} className={`btn small${filter === r ? " primary" : ""}`} aria-pressed={filter === r} onClick={() => setFilter(r)}>{r === "all" ? "전체" : app.meta.codes[r]}</button>
                ))}
              </div>
              <div className="quests">
                {others.map((q) => <TicketCard key={q.id} q={q} />)}
                {others.length === 0 && <Empty>해당 요청이 없습니다.</Empty>}
              </div>
            </div>
          </details>
        </div>
      </div>
    </>
  );
}

export function MyStats() {
  const app = useApp();
  const [d, , err] = useLoad<Json>("my-stats", (sig) => api.get("/api/me/stats", sig), [app.tick]);
  if (!d) return <Loading err={err} />;
  const m = d.month;
  return (
    <>
      <PageHead title="내 성장" />
      <GrowthPanels g={d.growth} />
      <h2 className="part">이번 달 처리</h2>
      <Numbers m={m} />
      <Panel title="최근 해결한 요청" icon={<BarChart3 size={18} aria-hidden="true" />}>
        <div className="quests">
          {d.recent.map((q: Ticket) => <TicketCard key={q.id} q={q} show="requester" />)}
          {d.recent.length === 0 && <Empty>아직 해결한 요청이 없습니다.</Empty>}
        </div>
      </Panel>
    </>
  );
}

export function Numbers({ m }: { m: Json }) {
  return (
    <div className="stats">
      <div className="stat stat-c"><small>해결</small><b>{m.resolved}</b></div>
      <div className="stat stat-ok"><small>목표 시간 준수율</small><b>{pct(m.sla_rate)}</b></div>
      <div className="stat stat-ai"><small>평균 만족도</small><b>{m.rating ?? "–"}</b></div>
      <div className="stat stat-c"><small>평균 처리 시간</small><b>{m.avg_hours == null ? "–" : `${m.avg_hours}h`}</b></div>
      <div className="stat stat-warn"><small>처리 중 · 초과</small><b>{m.open} · {m.late_open}</b></div>
      <div className="stat stat-bad"><small>다시 열린 요청</small><b>{m.reopened}</b></div>
    </div>
  );
}

export function Team() {
  const app = useApp();
  const [form, setForm] = useState<Json>(null); // "new", or the person being edited
  const [d, , err] = useLoad<Json>("team", (sig) => api.get("/api/admin/team", sig), [app.tick]);
  return (
    <>
      <PageHead title="담당자 현황" count="이번 달">
        <button className="btn primary" onClick={() => setForm("new")}><Plus size={16} aria-hidden="true" />담당자 등록</button>
      </PageHead>
      {form && <TechForm key={form.id ?? "new"} who={form === "new" ? null : form} done={() => setForm(null)} />}
      <Panel bodyClass="table">
        {!d ? <Loading err={err} /> : (
          <table>
            <thead><tr><th>담당자</th><th>근무</th><th>처리 중</th><th>해결</th><th className="hide-sm">목표 시간 준수</th><th className="hide-sm">만족도</th><th className="hide-sm">평균 처리</th><th className="hide-sm">재오픈</th><th data-growth>레벨</th></tr></thead>
            <tbody>
              {d.items.map((t: Json) => (
                <tr key={t.id}>
                  <td><span className="row"><Avatar p={t} size="sm" /><span><b className="small">{t.name}</b><br /><span className="tiny muted">{t.title}</span></span></span></td>
                  <td><span className={`tag ${t.on_shift ? "ok" : ""}`}>{t.on_shift ? "근무" : "근무 외"}</span></td>
                  <td className="num">{t.open}/{t.max_load}{t.late_open > 0 && <span className="tag bad">초과 {t.late_open}</span>}</td>
                  <td className="num">{t.resolved}</td>
                  <td className="num hide-sm">{pct(t.sla_rate)}</td>
                  <td className="num hide-sm">{t.rating ?? "–"}</td>
                  <td className="num hide-sm">{t.avg_hours == null ? "–" : `${t.avg_hours}h`}</td>
                  <td className="num hide-sm">{t.reopened}</td>
                  <td className="num"><button className="btn small ghost" onClick={() => { setForm(t); scrollTo({ top: 0 }); }} title="시작 역량 수정" aria-label={`${t.name} 시작 역량 수정, 레벨 ${t.stage}`}><Level n={t.stage} /></button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  );
}
