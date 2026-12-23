import { useEffect, useRef, useState } from "react";
import { BookOpen, Bot, Check, Plus, Send, Siren } from "lucide-react";
import { api, Json, Ticket } from "./api";
import { go } from "./route";
import { clock, Empty, Fill, Loading, PageHead, Panel, PhotoPicker, Picked, Prio, TicketCard, uploadPhotos, useApp, useLoad } from "./ui";

export function EmployeeHome() {
  const app = useApp();
  const [data, , err] = useLoad<{ items: Ticket[]; closed: number }>("emp-mine", (sig) => api.get("/api/tickets?scope=mine", sig), [app.tick]);
  const items = data?.items || [];
  const waiting = items.filter((q) => q.status === "resolved");
  const active = items.filter((q) => !["resolved", "closed"].includes(q.status));
  const done = items.filter((q) => q.status === "closed");
  return (
    <>
      <section className="help">
        <h1>Help?</h1>
        <a className="btn primary big" href="#/new"><Plus size={18} aria-hidden="true" />요청 접수</a>
      </section>
      {!data ? <Loading err={err} /> : (
        <>
          <section className="list">
            <h2>진행 중<span className="count">{active.length + waiting.length}</span></h2>
            <div className="quests">
              {[...waiting, ...active].map((q) => <TicketCard key={q.id} q={q} lite />)}
              {active.length + waiting.length === 0 && <Empty>진행 중인 요청이 없습니다.</Empty>}
            </div>
          </section>
          {done.length > 0 && (
            <section className="list">
              <h2>완료<span className="count">{data.closed}</span></h2>
              <div className="quests">
                {done.map((q) => <TicketCard key={q.id} q={q} lite />)}
              </div>
            </section>
          )}
        </>
      )}
    </>
  );
}

const URGENCY = [
  { v: 1, t: "불편함", s: "업무는 가능" },
  { v: 2, t: "지연됨", s: "일부 업무 지연" },
  { v: 3, t: "업무 중단", s: "지금 일을 할 수 없음" },
];
const AFFECTED = [
  { v: 1, t: "나만", s: "1명" },
  { v: 5, t: "우리 파트", s: "약 5명" },
  { v: 20, t: "팀 전체", s: "20명 이상" },
];

export function NewRequest() {
  const app = useApp();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [urgency, setUrgency] = useState(1);
  const [affected, setAffected] = useState(1);
  const [photos, setPhotos] = useState<Picked[]>([]);
  const [pv, setPv] = useState<Json>(null);
  const [busy, setBusy] = useState(false);
  const [tried, setTried] = useState<number | null>(null);
  const timer = useRef<number>(0);

  useEffect(() => {
    clearTimeout(timer.current);
    if (title.trim().length < 2) {
      setPv(null);
      return;
    }
    timer.current = window.setTimeout(() => {
      api.post("/api/triage/preview", { title, body, urgency, affected }).then(setPv).catch(() => setPv(null));
    }, 350);
    return () => clearTimeout(timer.current);
  }, [title, body, urgency, affected]);

  const submit = async (incident_id?: number) => {
    setBusy(true);
    let q: Json = null;
    try {
      q = await api.post("/api/tickets", { title, body, urgency, affected, ...(incident_id ? { incident_id } : {}) });
      if (photos.length) await uploadPhotos(q.id, photos);
      photos.forEach((x) => URL.revokeObjectURL(x.url));
      app.toast(q.assignee ? `접수했습니다. 담당자: ${q.assignee.name}` : "접수했습니다. 관리자가 담당자를 배정합니다.");
      app.bump();
      go(`ticket/${q.id}`);
    } catch (e) {
      app.toast((e as Error).message, "bad");
      if (q) go(`ticket/${q.id}`); // the ticket exists; photos can be added there
    } finally {
      setBusy(false);
    }
  };

  const solved = async (gid: number) => {
    try {
      await api.post(`/api/guides/${gid}/solved`);
      app.toast("해결되어 다행입니다. 요청은 접수하지 않았습니다.");
      go("home");
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };

  const cls = pv?.classification;
  return (
    <>
      <PageHead title="요청 접수" />
      <div className="split">
        <Panel title="문제 내용" className="glow">
          <div className="stack">
            <label className="field">제목
              <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} placeholder="예: VPN이 인증 단계에서 계속 실패합니다" autoFocus />
            </label>
            <label className="field">자세한 내용
              <textarea value={body} onChange={(e) => setBody(e.target.value)} maxLength={4000} placeholder="오늘 아침부터 재택에서 VPN 접속 시 OTP 입력 후 실패합니다." />
            </label>
            <div className="field">
              <span>사진</span>
              <PhotoPicker items={photos} setItems={setPhotos} max={app.meta.max_photos} />
            </div>
            <fieldset className="stack tight plain">
              <legend className="field-label">업무 영향</legend>
              <div className="seg">
                {URGENCY.map((u) => (
                  <label key={u.v}><input type="radio" name="urg" checked={urgency === u.v} onChange={() => setUrgency(u.v)} />{u.t}<small>{u.s}</small></label>
                ))}
              </div>
            </fieldset>
            <fieldset className="stack tight plain">
              <legend className="field-label">영향 범위</legend>
              <div className="seg">
                {AFFECTED.map((a) => (
                  <label key={a.v}><input type="radio" name="aff" checked={affected === a.v} onChange={() => setAffected(a.v)} />{a.t}<small>{a.s}</small></label>
                ))}
              </div>
            </fieldset>
            <div className="row between">
              <span className="small muted">{pv && !pv.clear ? "내용을 조금 더 적으면 더 정확하게 배정됩니다." : ""}</span>
              <button className="btn primary big" disabled={busy || title.trim().length < 2} onClick={() => submit()}>
                <Send size={18} aria-hidden="true" />{busy ? "접수 중…" : "접수하기"}
              </button>
            </div>
          </div>
        </Panel>
        <div className="stack">
          {pv?.incident && (
            <Panel title="이미 처리 중인 장애" icon={<Siren size={18} aria-hidden="true" />} className="glow">
              <div className="stack">
                <b>{pv.incident.title}</b>
                <button className="btn primary" disabled={busy} onClick={() => submit(pv.incident.id)}><Check size={16} aria-hidden="true" />나도 같은 문제예요</button>
              </div>
            </Panel>
          )}
          <Panel title="자동 분류 미리보기" icon={<Bot size={18} aria-hidden="true" />}>
            {!pv ? (
              <Empty>제목을 입력하면 표시됩니다.</Empty>
            ) : (
              <div className="stack">
                <div className="row">
                  <Prio r={pv.rank} full />
                  <div className="stack tight grow">
                    <b>{cls.label}</b>
                    <span className="small muted">{pv.rank_hint} · {pv.rank === "S" ? "밤·휴일에도" : "업무 시간"} {pv.sla_hours}시간 안에 처리</span>
                    {pv.starts && <span className="small"><b>{clock(pv.starts)}</b>부터 처리</span>}
                  </div>
                </div>
                <div className="stack tight">
                  <div className="row between small"><span className="muted">분야 확신도</span><b className="mono">{Math.round(cls.confidence * 100)}%</b></div>
                  <div className="meter"><Fill pct={cls.confidence * 100} /></div>
                </div>
                <ul className="reasons">{pv.rank_reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
              </div>
            )}
          </Panel>
          {pv?.guides?.length > 0 && (
            <Panel title="먼저 확인해 보세요" icon={<BookOpen size={18} aria-hidden="true" />}>
              <div className="stack">
                {pv.guides.slice(0, 2).map((g: Json) => (
                  <div className="guide" key={g.id}>
                    <b>{g.title}</b>
                    <ol>{g.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
                    {tried === g.id ? (
                      <div className="row">
                        <button className="btn small primary" onClick={() => solved(g.id)}><Check size={14} aria-hidden="true" />해결됐어요</button>
                        <button className="btn small ghost" onClick={() => setTried(null)}>안 됐어요</button>
                      </div>
                    ) : (
                      <button className="btn small" onClick={() => setTried(g.id)}>이 방법을 해 봤어요</button>
                    )}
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
