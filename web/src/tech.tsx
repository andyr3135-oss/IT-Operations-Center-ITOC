import { useState } from "react";
import { Award, Flame, Medal, Swords, Target, Trophy } from "lucide-react";
import { api, Json, Quest } from "./api";
import { ago, Avatar, Empty, Fill, Loading, Panel, QuestCard, useApp, useLoad, XpBar } from "./ui";

const RANK_ORDER = { S: 0, A: 1, B: 2, C: 3 } as const;
const byUrgency = (a: Quest, b: Quest) =>
  RANK_ORDER[a.rank] - RANK_ORDER[b.rank] || (a.sla?.left ?? 0) - (b.sla?.left ?? 0);

export function Board() {
  const app = useApp();
  const me = app.me;
  const [mine, , e1] = useLoad<{ items: Quest[] }>(() => api.get("/api/tickets?scope=mine"), [app.tick]);
  const [board, , e2] = useLoad<{ items: Quest[] }>(() => api.get("/api/tickets?scope=board"), [app.tick]);
  const [filter, setFilter] = useState("all");
  if (!mine || !board) return <Loading err={e1 || e2} />;
  const active = mine.items.filter((q) => ["assigned", "in_progress", "on_hold"].includes(q.status)).sort(byUrgency);
  const waiting = mine.items.filter((q) => q.status === "resolved");
  const open = board.items.filter((q) => q.status === "new").sort(byUrgency);
  const others = board.items.filter((q) => q.assignee && q.assignee.id !== me.id && (filter === "all" || q.rank === filter)).sort(byUrgency);
  const load = active.length;
  return (
    <>
      <section className="panel hero glow fx-rise">
        <div className="stack">
          <span className="eyebrow">QUEST BOARD · {me.on_shift ? "근무 중" : "근무 외"}</span>
          <h1>{me.name} 기사, 출동 대기</h1>
          <p>AI가 숙련도와 여유 슬롯을 보고 퀘스트를 배정합니다. 배정되지 않은 퀘스트는 직접 맡을 수 있습니다.</p>
        </div>
        <div className="stack tight player-card">
          <span className="lv">Lv.{me.level} · {me.level_title}</span>
          <XpBar p={me} />
          <span className="tiny muted">다음 레벨까지 {me.span - me.into} XP</span>
          <div className="row small"><span className="muted">슬롯</span>
            <span className="load" aria-label={`진행 ${load}/${me.max_load}`}>
              {Array.from({ length: me.max_load || 0 }, (_, i) => <i key={i} className={i < load ? (load >= (me.max_load || 0) ? "full" : "on") : ""} />)}
            </span>
          </div>
        </div>
      </section>
      <div className="stats">
        <div className="stat stat-c"><small>내 진행</small><b>{active.length}</b></div>
        <div className="stat stat-ok"><small>확인 대기</small><b>{waiting.length}</b></div>
        <div className="stat stat-warn"><small>배정 대기</small><b>{open.length}</b></div>
        <div className="stat stat-bad"><small>시간 초과</small><b>{active.filter((q) => q.sla?.breached).length}</b></div>
      </div>
      <div className="split">
        <div className="stack">
          <Panel title="내 퀘스트" icon={<Swords size={18} aria-hidden="true" />}>
            <div className="quests">
              {active.map((q) => <QuestCard key={q.id} q={q} show="requester" />)}
              {active.length === 0 && <Empty>진행 중인 퀘스트가 없습니다.</Empty>}
            </div>
          </Panel>
          {waiting.length > 0 && (
            <Panel title="의뢰인 확인 대기">
              <div className="quests">{waiting.map((q) => <QuestCard key={q.id} q={q} show="requester" />)}</div>
            </Panel>
          )}
          <Panel title="동료 진행 현황" actions={
            <div className="chips" role="group" aria-label="등급 필터">
              {["all", "S", "A", "B", "C"].map((r) => (
                <button key={r} className={`btn small${filter === r ? " primary" : ""}`} aria-pressed={filter === r} onClick={() => setFilter(r)}>{r === "all" ? "전체" : r}</button>
              ))}
            </div>}>
            <div className="quests">
              {others.map((q) => <QuestCard key={q.id} q={q} />)}
              {others.length === 0 && <Empty>해당 퀘스트가 없습니다.</Empty>}
            </div>
          </Panel>
        </div>
        <div className="stack">
          <Panel title="배정 대기 · 자원 가능" icon={<Target size={18} aria-hidden="true" />} className={open.length ? "glow" : ""}>
            <div className="quests">
              {open.map((q) => <QuestCard key={q.id} q={q} show="requester" />)}
              {open.length === 0 && <Empty>모든 퀘스트에 담당자가 있습니다.</Empty>}
            </div>
          </Panel>
          <Missions />
        </div>
      </div>
    </>
  );
}

function Missions() {
  const app = useApp();
  const [p] = useLoad<Json>(() => api.get("/api/me/progress"), [app.tick]);
  if (!p?.missions) return null;
  return (
    <Panel title="오늘의 미션" icon={<Flame size={18} aria-hidden="true" />}>
      <div className="stack tight">
        {p.missions.map((m: Json) => (
          <div key={m.code} className={`mission${m.have >= m.need ? " done" : ""}`}>
            <span className="small">{m.label}</span>
            <span className="xpv">+{m.xp}</span>
            <div className="xp"><Fill pct={(Math.min(m.have, m.need) / m.need) * 100} /></div>
          </div>
        ))}
      </div>
    </Panel>
  );
}

export function Progress() {
  const app = useApp();
  const [p, , err] = useLoad<Json>(() => api.get("/api/me/progress"), [app.tick]);
  if (!p) return <Loading err={err} />;
  const have = new Set(p.badges.map((b: Json) => b.code));
  return (
    <>
      <section className="panel hero glow fx-rise">
        <div className="row">
          <Avatar p={p} size="lg" />
          <div className="stack tight">
            <span className="eyebrow">{p.dept} · {p.title}</span>
            <h1>{p.name}</h1>
            <span className="lv">Lv.{p.level} · {p.level_title} · 누적 {p.xp.toLocaleString()} XP</span>
          </div>
        </div>
        <div className="stack tight player-card">
          <XpBar p={p} />
          <span className="tiny muted">다음 레벨까지 {p.span - p.into} XP</span>
        </div>
      </section>
      <div className="split">
        <Panel title="업적" icon={<Award size={18} aria-hidden="true" />} actions={<span className="tag">{have.size}/{Object.keys(app.meta.badges).length}</span>}>
          <div className="badges">
            {Object.entries(app.meta.badges).map(([code, b]) => (
              <div key={code} className={`badge${have.has(code) ? "" : " locked"}`}>
                <span className="emblem"><Medal size={22} aria-hidden="true" /></span>
                <b>{b.name}</b>
                <small>{b.text}</small>
                {!have.has(code) && <span className="sr">잠김</span>}
              </div>
            ))}
          </div>
        </Panel>
        <div className="stack">
          {p.missions && <Missions />}
          <Panel title="최근 경험치">
            <div className="stack tight">
              {p.log.map((l: Json) => (
                <div key={l.id} className="row between small">
                  <span className="grow">{l.reason}</span>
                  <span className="faint tiny">{ago(l.at)}</span>
                  <b className="lv">+{l.amount}</b>
                </div>
              ))}
              {p.log.length === 0 && <Empty>아직 기록이 없습니다.</Empty>}
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}

export function Leaderboard() {
  const app = useApp();
  const [role, setRole] = useState("tech");
  const [d, , err] = useLoad<{ items: Json[] }>(() => api.get(`/api/leaderboard?role=${role}`), [role, app.tick]);
  return (
    <>
      <div className="row between">
        <div className="stack tight">
          <span className="eyebrow">SEASON · 이번 달</span>
          <h1>명예의 전당</h1>
        </div>
        <div className="chips" role="group" aria-label="순위 종류">
          <button className={`btn small${role === "tech" ? " primary" : ""}`} aria-pressed={role === "tech"} onClick={() => setRole("tech")}>IT 기사</button>
          <button className={`btn small${role === "employee" ? " primary" : ""}`} aria-pressed={role === "employee"} onClick={() => setRole("employee")}>의뢰인</button>
        </div>
      </div>
      <Panel title="시즌 순위" icon={<Trophy size={18} aria-hidden="true" />}>
        {!d ? <Loading err={err} /> : (
          <div className="ladder">
            {d.items.map((r) => (
              <div className={`rowl${r.id === app.me.id ? " me" : ""}`} key={r.id}>
                <span className="place">{r.place}</span>
                <Avatar p={r} />
                <div className="stack tight grow">
                  <b>{r.name}{r.id === app.me.id && <span className="tag info">나</span>}</b>
                  <span className="tiny muted">Lv.{r.level} {r.level_title} · {r.title}</span>
                </div>
                {role === "tech" ? (
                  <span className="small muted hide-sm">완료 {r.closed} · ★ {r.rating ? r.rating.toFixed(1) : "-"}</span>
                ) : <span className="hide-sm" />}
                <b className="lv">{r.season_xp.toLocaleString()} XP</b>
              </div>
            ))}
            {d.items.length === 0 && <Empty>이번 시즌 기록이 없습니다.</Empty>}
          </div>
        )}
      </Panel>
    </>
  );
}
