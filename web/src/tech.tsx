import { useState } from "react";
import { BarChart3, ClipboardList, Inbox, Users } from "lucide-react";
import { api, Json, Ticket } from "./api";
import { Avatar, Empty, Loading, Panel, pct, TicketCard, useApp, useLoad } from "./ui";

const ORDER = { S: 0, A: 1, B: 2, C: 3 } as const;
const byUrgency = (a: Ticket, b: Ticket) => ORDER[a.rank] - ORDER[b.rank] || (a.sla?.left ?? 0) - (b.sla?.left ?? 0);

export function Board() {
  const app = useApp();
  const me = app.me;
  const [mine, , e1] = useLoad<{ items: Ticket[] }>("tech-mine", () => api.get("/api/tickets?scope=mine"), [app.tick]);
  const [board, , e2] = useLoad<{ items: Ticket[] }>("tech-board", () => api.get("/api/tickets?scope=board"), [app.tick]);
  const [filter, setFilter] = useState("all");
  if (!mine || !board) return <Loading err={e1 || e2} />;
  const active = mine.items.filter((q) => ["assigned", "in_progress", "on_hold"].includes(q.status)).sort(byUrgency);
  const waiting = mine.items.filter((q) => q.status === "resolved");
  const open = board.items.filter((q) => q.status === "new").sort(byUrgency);
  const others = board.items.filter((q) => q.assignee && q.assignee.id !== me.id && (filter === "all" || q.rank === filter)).sort(byUrgency);
  const load = active.length;
  return (
    <>
      <div className="row between">
        <div className="stack tight">
          <h1>업무 보드</h1>
          <p className="muted">{me.name} · {me.on_shift ? "근무 중" : "근무 외"} · 처리 중 {load}/{me.max_load}건</p>
        </div>
        <span className="load" aria-label={`처리 중 ${load}/${me.max_load}`}>
          {Array.from({ length: me.max_load || 0 }, (_, i) => <i key={i} className={i < load ? (load >= (me.max_load || 0) ? "full" : "on") : ""} />)}
        </span>
      </div>
      <div className="stats">
        <div className="stat stat-c"><small>내 처리 중</small><b>{active.length}</b></div>
        <div className="stat stat-ok"><small>요청자 확인 대기</small><b>{waiting.length}</b></div>
        <div className="stat stat-warn"><small>배정 대기</small><b>{open.length}</b></div>
        <div className="stat stat-bad"><small>목표 시간 초과</small><b>{active.filter((q) => q.sla?.breached).length}</b></div>
      </div>
      <div className="split">
        <div className="stack">
          <Panel title="내 업무" icon={<ClipboardList size={18} aria-hidden="true" />}>
            <div className="quests">
              {active.map((q) => <TicketCard key={q.id} q={q} show="requester" />)}
              {active.length === 0 && <Empty>처리 중인 요청이 없습니다.</Empty>}
            </div>
          </Panel>
          {waiting.length > 0 && (
            <Panel title="요청자 확인 대기">
              <div className="quests">{waiting.map((q) => <TicketCard key={q.id} q={q} show="requester" />)}</div>
            </Panel>
          )}
          <Panel title="팀 처리 현황" icon={<Users size={18} aria-hidden="true" />} actions={
            <div className="chips" role="group" aria-label="우선순위 필터">
              {["all", "S", "A", "B", "C"].map((r) => (
                <button key={r} className={`btn small${filter === r ? " primary" : ""}`} aria-pressed={filter === r} onClick={() => setFilter(r)}>{r === "all" ? "전체" : app.meta.codes[r]}</button>
              ))}
            </div>}>
            <div className="quests">
              {others.map((q) => <TicketCard key={q.id} q={q} />)}
              {others.length === 0 && <Empty>해당 요청이 없습니다.</Empty>}
            </div>
          </Panel>
        </div>
        <Panel title="배정 대기" icon={<Inbox size={18} aria-hidden="true" />} className={open.length ? "glow" : ""}>
          <div className="quests">
            {open.map((q) => <TicketCard key={q.id} q={q} show="requester" />)}
            {open.length === 0 && <Empty>모든 요청에 담당자가 있습니다.</Empty>}
          </div>
        </Panel>
      </div>
    </>
  );
}

export function MyStats() {
  const app = useApp();
  const [d, , err] = useLoad<Json>("my-stats", () => api.get("/api/me/stats"), [app.tick]);
  if (!d) return <Loading err={err} />;
  const m = d.month;
  return (
    <>
      <div className="stack tight">
        <h1>내 처리 현황</h1>
        <p className="muted">이번 달 기준입니다. 팀장의 업무 검토와 같은 숫자입니다.</p>
      </div>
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
  const [d, , err] = useLoad<Json>("team", () => api.get("/api/admin/team"), [app.tick]);
  return (
    <>
      <div className="stack tight">
        <h1>담당자 현황</h1>
        <p className="muted">이번 달 처리 실적과 현재 업무량입니다. 순위가 아니라 업무 분배를 점검하는 용도입니다.</p>
      </div>
      <Panel bodyClass="table">
        {!d ? <Loading err={err} /> : (
          <table>
            <thead><tr><th>담당자</th><th>근무</th><th>처리 중</th><th>해결</th><th className="hide-sm">목표 시간 준수</th><th className="hide-sm">만족도</th><th className="hide-sm">평균 처리</th><th className="hide-sm">재오픈</th><th className="hide-sm">숙련</th></tr></thead>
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
                  <td className="num hide-sm">{t.stage}단계</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </>
  );
}
