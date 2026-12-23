import { ReactNode, useState } from "react";
import { ArrowLeft, Check, Link2, Megaphone, Play, Plus, Siren, Undo2, X } from "lucide-react";
import { api, Json, Person } from "./api";
import { ago, Avatar, clock, Empty, Loading, Panel, Prio, tno, useApp, useLoad } from "./ui";

interface Member { id: number; title: string; rank: string; status: string; status_label: string; requester: Person; assignee: Person | null; created: string }
export interface Incident {
  id: number; title: string; category_label: string; status: string; status_label: string; created: string; started?: string | null;
  lead: Person; count: number; people: number; rank: string; solution?: string; tickets?: Member[]; similar?: Member[]; notes?: Json[];
}

/** One outage as one piece of work: used on the board and the overview. */
export function IncidentCard({ i }: { i: Incident }) {
  return (
    <a className={`quest p-${i.rank}`} href={`#/incident/${i.id}`}>
      <span className="stub"><span className="no"><Siren size={18} aria-hidden="true" /></span><Prio r={i.rank} /></span>
      <div className="grow">
        <div className="t">{i.title}</div>
        <div className="meta"><span>요청 {i.count}건</span><span>{i.category_label}</span><span>{ago(i.created)}</span></div>
      </div>
      <div className="side">
        <div className="row">
          <span className={`tag ${i.started ? "info" : "warn"}`}>{i.started ? "장애 처리 중" : "장애 배정"}</span>
          <span className="row small muted"><Avatar p={i.lead} size="sm" />{i.lead.name}</span>
        </div>
      </div>
    </a>
  );
}

const MemberRow = ({ t, children }: { t: Member; children?: ReactNode }) => (
  <li className="member">
    <Prio r={t.rank} />
    <a className="grow" href={`#/ticket/${t.id}`}><span className="mono faint">{tno(t.id)}</span> {t.title}</a>
    <span className="small muted">{t.requester.name}</span>
    <span className="tag">{t.status_label}</span>
    {children}
  </li>
);

/** Admin: similar reports arrived together. Group them, or say they differ. */
export function Suggestion({ g, techs, run }: { g: Json; techs: Json[]; run: (p: Promise<Json>, m: string) => void }) {
  const [title, setTitle] = useState<string>(g.title);
  const [lead, setLead] = useState<number | "">(g.lead_id ?? "");
  const [off, setOff] = useState<number[]>([]);
  const ids = g.tickets.map((t: Member) => t.id).filter((x: number) => !off.includes(x));
  return (
    <div className="suggest" role="group" aria-label="같은 장애로 보임">
      <ul className="members">
        {g.tickets.map((t: Member) => (
          <MemberRow key={t.id} t={t}>
            <input type="checkbox" aria-label={`${tno(t.id)} 포함`} checked={!off.includes(t.id)}
              onChange={(e) => setOff(e.target.checked ? off.filter((x) => x !== t.id) : [...off, t.id])} />
          </MemberRow>
        ))}
      </ul>
      <div className="grid2">
        <label className="field">장애 이름<input value={title} maxLength={80} onChange={(e) => setTitle(e.target.value)} /></label>
        <label className="field">맡을 담당자
          <select value={lead} onChange={(e) => setLead(e.target.value ? Number(e.target.value) : "")}>
            <option value="">선택</option>
            {techs.map((t) => <option key={t.id} value={t.id}>{t.name}{t.on_shift ? "" : " (근무 외)"} · {t.open}/{t.max_load}</option>)}
          </select>
        </label>
      </div>
      <div className="row">
        <button className="btn primary" disabled={ids.length < 2 || !lead || title.trim().length < 2}
          onClick={() => run(api.post("/api/incidents", { ticket_ids: ids, title, lead_id: lead }), `요청 ${ids.length}건을 하나의 장애로 묶었습니다.`)}>
          <Link2 size={16} aria-hidden="true" />{ids.length}건 묶기
        </button>
        <button className="btn ghost" onClick={() => run(api.post("/api/incidents/rule-out", { ticket_ids: g.tickets.map((t: Member) => t.id) }), "따로 처리합니다. 다시 제안하지 않습니다.")}>같은 장애 아님</button>
      </div>
    </div>
  );
}

const NOTE: Record<string, string> = { grouped: "묶음", started: "처리 시작", notice: "안내", resolved: "해결", assigned: "담당자 변경", added: "요청 추가", detached: "요청 제외", undone: "묶음 해제" };

export function IncidentPage({ id }: { id: number }) {
  const app = useApp();
  const admin = app.me.role === "admin";
  const [i, , err] = useLoad<Incident>(`incident:${id}`, (sig) => api.get(`/api/incidents/${id}`, sig), [id, app.tick]);
  const [team] = useLoad<{ items: Json[] }>("incident-team", (sig) => (admin ? api.get("/api/admin/team", sig) : Promise.resolve({ items: [] })), [admin, app.tick]);
  const [text, setText] = useState("");
  const [sol, setSol] = useState("");
  const [guide, setGuide] = useState(false);
  const [lead, setLead] = useState<number | "">("");
  if (!i) return <Loading err={err} />;
  const open = i.status === "open";
  const mine = i.lead.id === app.me.id;
  const act = async (action: string, extra: Json, msg: string) => {
    try {
      await api.post(`/api/incidents/${id}/action`, { action, ...extra });
      app.toast(msg);
      app.bump();
      return true;
    } catch (e) {
      app.toast((e as Error).message, "bad");
      return false;
    }
  };
  const live = i.tickets!.filter((t) => !["resolved", "closed"].includes(t.status));
  return (
    <>
      <div className="row"><a className="btn ghost small" href={admin ? "#/control" : "#/board"}><ArrowLeft size={16} aria-hidden="true" />목록</a></div>
      <section className="panel glow hero">
        <div className="stack">
          <div className="row">
            <span className="ticket-no"><Siren size={16} aria-hidden="true" /></span>
            <span className="eyebrow">{i.category_label}</span>
            <span className={`tag ${open ? "warn" : i.status === "resolved" ? "ok" : ""}`}>{i.status_label}</span>
          </div>
          <h1>{i.title}</h1>
          <div className="row small muted">
            <span className="row"><Avatar p={i.lead} size="sm" />{i.lead.name}</span><span>요청 {i.count}건 · {i.people}명</span><span>{clock(i.created)}</span>
          </div>
        </div>
        <Prio r={i.rank} full />
      </section>
      <div className="split">
        <div className="stack">
          {open && mine && !i.started && (
            <Panel title="처리" className="glow">
              <button className="btn primary" onClick={() => act("start", {}, "모든 요청의 처리를 시작했습니다.")}><Play size={16} aria-hidden="true" />처리 시작</button>
            </Panel>
          )}
          {open && (mine || admin) && (
            <Panel title="모두에게 안내" icon={<Megaphone size={18} aria-hidden="true" />}>
              <form className="row" onSubmit={async (e) => { e.preventDefault(); if (await act("notice", { text }, `${live.length}명의 요청에 안내를 남겼습니다.`)) setText(""); }}>
                <input className="grow" value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} placeholder="예: 20분 안에 복구 예정입니다" aria-label="안내 내용" />
                <button className="btn" disabled={text.trim().length < 2}>안내 보내기</button>
              </form>
            </Panel>
          )}
          {open && mine && i.started && (
            <Panel title="한 번에 해결 보고" className="glow">
              <div className="stack">
                <label className="field">조치 내용
                  <textarea value={sol} onChange={(e) => setSol(e.target.value)} maxLength={2000} placeholder={"원인: …\n조치: …"} />
                </label>
                <label className="switch small"><input type="checkbox" checked={guide} onChange={(e) => setGuide(e.target.checked)} />해결 가이드로 제안</label>
                <button className="btn primary" disabled={sol.trim().length < 5} onClick={() => act("resolve", { solution: sol, guide }, `요청 ${live.length}건에 해결을 보고했습니다.`)}>
                  <Check size={16} aria-hidden="true" />{live.length}건 해결 보고
                </button>
              </div>
            </Panel>
          )}
          {i.solution && <Panel title="해결 내용"><div className="callout ok"><p className="pre">{i.solution}</p></div></Panel>}
          <Panel title="묶인 요청" actions={<span className="tag">{i.count}</span>}>
            <ul className="members">
              {i.tickets!.map((t) => (
                <MemberRow key={t.id} t={t}>
                  {admin && open && live.length > 1 && live.includes(t) && (
                    <button className="icon-btn" aria-label={`${tno(t.id)} 묶음에서 빼기`} onClick={() => act("detach", { ticket_id: t.id }, "묶음에서 뺐습니다.")}><X size={14} aria-hidden="true" /></button>
                  )}
                </MemberRow>
              ))}
            </ul>
            {i.count === 0 && <Empty>묶인 요청이 없습니다.</Empty>}
          </Panel>
          {admin && i.similar!.length > 0 && (
            <Panel title="비슷한 새 요청" className="glow">
              <ul className="members">
                {i.similar!.map((t) => (
                  <MemberRow key={t.id} t={t}>
                    <button className="btn small" onClick={() => act("add", { ticket_ids: [t.id] }, "장애에 더했습니다.")}><Plus size={14} aria-hidden="true" />더하기</button>
                  </MemberRow>
                ))}
              </ul>
            </Panel>
          )}
        </div>
        <div className="stack">
          {admin && open && (
            <Panel title="관리자 조정">
              <div className="stack">
                <label className="field">담당자 변경
                  <select value={lead} onChange={(e) => setLead(e.target.value ? Number(e.target.value) : "")}>
                    <option value="">담당자 선택</option>
                    {(team?.items || []).filter((t) => t.id !== i.lead.id).map((t) => <option key={t.id} value={t.id}>{t.name}{t.on_shift ? "" : " (근무 외)"}</option>)}
                  </select>
                </label>
                <div className="row">
                  <button className="btn" disabled={!lead} onClick={async () => { if (await act("assign", { lead_id: lead }, "장애 담당자를 바꿨습니다.")) setLead(""); }}>변경</button>
                  <button className="btn ghost" onClick={() => act("undo", {}, "묶음을 풀었습니다. 요청은 각각 처리합니다.")}><Undo2 size={15} aria-hidden="true" />묶음 풀기</button>
                </div>
              </div>
            </Panel>
          )}
          <Panel title="장애 기록">
            <ol className="timeline">
              {i.notes!.map((n) => (
                <li key={n.id} className={["notice", "resolved"].includes(n.kind) ? "said" : ""}>
                  <span className="dot" aria-hidden="true" />
                  <div>
                    <div className="what"><b>{NOTE[n.kind] || n.kind}</b>{n.user && <span className="muted"> · {n.user}</span>}<time>{clock(n.at)}</time></div>
                    {n.text && <div className="note">{n.text}</div>}
                  </div>
                </li>
              ))}
            </ol>
          </Panel>
        </div>
      </div>
    </>
  );
}
