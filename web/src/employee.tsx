import { useEffect, useRef, useState } from "react";
import { BookOpen, Check, Plus, Search, Send } from "lucide-react";
import { api, Json, Ticket } from "./api";
import { go } from "./route";
import { Empty, Loading, PageHead, PhotoPicker, Picked, TicketCard, uploadPhotos, useApp, useLoad } from "./ui";

export function EmployeeHome() {
  const app = useApp();
  const [data, , err] = useLoad<{ items: Ticket[] }>("emp-mine", () => api.get("/api/tickets?scope=mine"), [app.tick]);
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
              <h2>완료<span className="count">{done.length}</span></h2>
              <div className="quests">
                {done.slice(0, 5).map((q) => <TicketCard key={q.id} q={q} lite />)}
              </div>
            </section>
          )}
        </>
      )}
    </>
  );
}

const URGENCY = [
  { v: 1, t: "불편함" },
  { v: 2, t: "일부 지연" },
  { v: 3, t: "업무 중단" },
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

  const submit = async () => {
    setBusy(true);
    let q: Json = null;
    try {
      q = await api.post("/api/tickets", { title, body, urgency, affected });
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

  const g = pv?.guides?.[0];
  return (
    <div className="narrow-page">
      <PageHead title="요청 접수" />
      <div className="stack form">
        <label className="field">제목
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} placeholder="예: 모니터가 안 켜져요" autoFocus />
        </label>
        {g && (
          <details className="hint">
            <summary><BookOpen size={15} aria-hidden="true" /><span className="grow">{g.title}</span><span className="tiny muted">해결 가이드</span></summary>
            <ol>{g.steps.map((x: string, i: number) => <li key={i}>{x}</li>)}</ol>
            {tried === g.id ? (
              <div className="row">
                <button className="btn small primary" onClick={() => solved(g.id)}><Check size={14} aria-hidden="true" />해결됐어요</button>
                <button className="btn small ghost" onClick={() => setTried(null)}>안 됐어요</button>
              </div>
            ) : (
              <button className="btn small" onClick={() => setTried(g.id)}>이 방법을 해 봤어요</button>
            )}
          </details>
        )}
        <label className="field">자세한 내용
          <textarea value={body} onChange={(e) => setBody(e.target.value)} maxLength={4000} rows={3} placeholder="언제부터, 화면에 나온 문구" />
        </label>
        <PhotoPicker items={photos} setItems={setPhotos} max={app.meta.max_photos} />
        <fieldset className="stack tight plain">
          <legend className="field-label">업무 영향</legend>
          <div className="seg">
            {URGENCY.map((u) => (
              <label key={u.v}><input type="radio" name="urg" checked={urgency === u.v} onChange={() => setUrgency(u.v)} />{u.t}</label>
            ))}
          </div>
        </fieldset>
        <label className="check">
          <input type="checkbox" checked={affected > 1} onChange={(e) => setAffected(e.target.checked ? 5 : 1)} />다른 사람도 같은 문제
        </label>
        <button className="btn primary big block" disabled={busy || title.trim().length < 2} onClick={submit}>
          <Send size={18} aria-hidden="true" />{busy ? "접수 중…" : "접수하기"}
        </button>
      </div>
    </div>
  );
}

export function Guides() {
  const app = useApp();
  const [cat, setCat] = useState("");
  const [q, setQ] = useState("");
  const [qq, setQQ] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQQ(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  const [data, , err] = useLoad<{ items: Json[] }>(`guides:${cat}:${qq}`,
    () => api.get(`/api/guides?${new URLSearchParams({ ...(cat ? { category: cat } : {}), q: qq })}`), [cat, qq]);
  return (
    <>
      <PageHead title="해결 가이드" count={data?.items.length} />
      <div className="row">
        <label className="grow search"><Search size={16} aria-hidden="true" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="증상으로 찾기" aria-label="가이드 찾기" /></label>
        <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="분야" className="narrow">
          <option value="">전체 분야</option>
          {Object.entries(app.meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {!data ? <Loading err={err} /> : (
        <div className="grid3">
          {data.items.map((g) => (
            <div className="guide panel" key={g.id}>
              <div className="row between"><span className="tag info">{g.category_label}</span><span className="tiny muted">{g.uses}명에게 도움</span></div>
              <b>{g.title}</b>
              <ol>{g.steps.map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>
            </div>
          ))}
          {data.items.length === 0 && <Empty>찾는 가이드가 없습니다.</Empty>}
        </div>
      )}
    </>
  );
}
