import { ReactNode, useEffect, useState } from "react";
import { Check, EyeOff, Pencil, Plus, Search, Send, Sparkles, Trash2, Undo2 } from "lucide-react";
import { api, Json, Person } from "./api";
import { ago, Empty, Loading, PageHead, Panel, tno, useApp, useLoad } from "./ui";

interface Guide {
  id: number; category: string; category_label: string; title: string; steps: string[]; uses: number; created: string;
  status?: "pending" | "rejected" | "approved"; status_label?: string; ticket_id?: number | null; note?: string; sources?: number[]; author?: Person | null;
}
type Draft = Pick<Guide, "category" | "title" | "steps">;

const Steps = ({ steps }: { steps: string[] }) => <ol>{steps.map((s, i) => <li key={i}>{s}</li>)}</ol>;

export function Guides() {
  const app = useApp();
  const role = app.me.role;
  const [cat, setCat] = useState("");
  const [q, setQ] = useState("");
  const [qq, setQQ] = useState("");
  const [adding, setAdding] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setQQ(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  const [data, , err] = useLoad<{ items: Guide[] }>(`guides:${cat}:${qq}`,
    (sig) => api.get(`/api/guides?${new URLSearchParams({ ...(cat ? { category: cat } : {}), q: qq })}`, sig), [cat, qq, app.tick]);

  const run = async (p: Promise<Json>, msg: string) => {
    try {
      await p;
      app.toast(msg);
      app.bump();
      return true;
    } catch (e) {
      app.toast((e as Error).message, "bad");
      return false;
    }
  };

  return (
    <>
      <PageHead title="해결 가이드" count={data?.items.length}>
        {role === "admin" && (
          <button className="btn" onClick={async () => {
            try {
              const n = (await api.post("/api/guides/drafts")).created;
              app.toast(n ? `반복 문제 ${n}건의 초안을 만들었습니다.` : "새로 만들 초안이 없습니다.");
              app.bump();
            } catch (e) {
              app.toast((e as Error).message, "bad");
            }
          }}><Sparkles size={16} aria-hidden="true" />반복 문제 찾기</button>
        )}
        {role !== "employee" && !adding && (
          <button className="btn primary" onClick={() => setAdding(true)}><Plus size={16} aria-hidden="true" />{role === "admin" ? "가이드 추가" : "가이드 제안"}</button>
        )}
      </PageHead>
      {adding && (
        <Panel title={role === "admin" ? "가이드 추가" : "가이드 제안"} className="glow">
          <GuideForm onCancel={() => setAdding(false)} label={role === "admin" ? "바로 공개" : "승인 요청"} icon={<Send size={16} aria-hidden="true" />}
            onSave={async (d) => { if (await run(api.post("/api/guides", d), role === "admin" ? "가이드를 공개했습니다." : "승인을 요청했습니다.")) setAdding(false); }} />
        </Panel>
      )}
      {role !== "employee" && <Proposals run={run} />}
      <div className="row">
        <label className="grow search"><Search size={16} aria-hidden="true" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="증상으로 찾기" aria-label="가이드 찾기" /></label>
        <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="분야" className="narrow">
          <option value="">전체 분야</option>
          {Object.entries(app.meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {!data ? <Loading err={err} /> : (
        <div className="grid3">
          {data.items.map((g) => <Published key={g.id} g={g} admin={role === "admin"} run={run} />)}
          {data.items.length === 0 && <Empty>찾는 가이드가 없습니다.</Empty>}
        </div>
      )}
      {role === "admin" && <Archived run={run} />}
    </>
  );
}

function Published({ g, admin, run }: { g: Guide; admin: boolean; run: Run }) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  return (
    <article className="guide panel" aria-label={g.title}>
      <div className="row between"><span className="tag info">{g.category_label}</span><span className="tiny muted">{g.uses}명에게 도움</span></div>
      {editing ? (
        <GuideForm init={g} onCancel={() => setEditing(false)} label="저장" icon={<Check size={16} aria-hidden="true" />}
          onSave={async (d) => { if (await run(api.post(`/api/guides/${g.id}/edit`, d), "가이드를 고쳤습니다.")) setEditing(false); }} />
      ) : (
        <>
          <b>{g.title}</b>
          <Steps steps={g.steps} />
          {admin && (
            <div className="row guide-tools">
              <button className="btn small" onClick={() => setEditing(true)}><Pencil size={14} aria-hidden="true" />수정</button>
              <button className="btn small ghost" disabled={busy}
                onClick={async () => { setBusy(true); await run(api.post(`/api/guides/${g.id}/archive`, { archived: true }), "가이드를 내렸습니다. 아래 ‘내린 가이드’에서 되돌릴 수 있습니다."); setBusy(false); }}>
                <EyeOff size={14} aria-hidden="true" />내리기
              </button>
            </div>
          )}
        </>
      )}
    </article>
  );
}

/** Admin only: guides taken down, folded away until needed. */
function Archived({ run }: { run: Run }) {
  const app = useApp();
  const [data] = useLoad<{ items: Guide[] }>("guides-archived", (sig) => api.get("/api/guides/archived", sig), [app.tick]);
  if (!data?.items.length) return null;
  return (
    <details className="archived">
      <summary>내린 가이드 <span className="count">{data.items.length}</span></summary>
      <div className="grid3">
        {data.items.map((g) => (
          <article className="guide panel" key={g.id} aria-label={g.title}>
            <div className="row between"><span className="tag">내림</span><span className="tag info">{g.category_label}</span></div>
            <b>{g.title}</b>
            <Steps steps={g.steps} />
            <div className="row guide-tools">
              <button className="btn small" onClick={() => run(api.post(`/api/guides/${g.id}/archive`, { archived: false }), "가이드를 다시 공개했습니다.")}><Undo2 size={14} aria-hidden="true" />다시 공개</button>
            </div>
          </article>
        ))}
      </div>
    </details>
  );
}

type Run = (p: Promise<Json>, msg: string) => Promise<boolean>;

/** Admin: the approval queue. Technician: own proposals that are not public yet. */
function Proposals({ run }: { run: Run }) {
  const app = useApp();
  const admin = app.me.role === "admin";
  const [data, , err] = useLoad<{ items: Guide[] }>("guide-proposals", (sig) => api.get("/api/guides/proposals", sig), [app.tick, app.guideTodo]);
  if (!data) return err ? <Loading err={err} /> : null;
  if (!data.items.length) return null;
  return (
    <section className="list">
      <h2>{admin ? "승인 대기" : "내 제안"}<span className="count">{data.items.length}</span></h2>
      <div className="proposals">
        {data.items.map((g) => <Proposal key={g.id} g={g} admin={admin} run={run} />)}
      </div>
    </section>
  );
}

function Proposal({ g, admin, run }: { g: Guide; admin: boolean; run: Run }) {
  const [mode, setMode] = useState<"" | "edit" | "reject">("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async (p: () => Promise<Json>, msg: string) => {
    setBusy(true);
    if (await run(p(), msg)) setMode("");
    setBusy(false);
  };
  const approve = (d: Draft) => go(() => api.post(`/api/guides/${g.id}/review`, { approve: true, ...d }), "승인했습니다. 가이드를 공개합니다.");
  return (
    <article className="guide panel proposal" aria-label={g.title}>
      <div className="row between">
        <span className="row">
          <span className={`tag ${g.status === "rejected" ? "bad" : "warn"}`}>{g.status_label}</span>
          <span className="tag info">{g.category_label}</span>
          {!!g.sources?.length && <span className="tag ai"><Sparkles size={12} aria-hidden="true" />자동 초안</span>}
        </span>
        <span className="row tiny muted">
          {admin && g.author && <span>{g.author.name}</span>}
          <span>{ago(g.created)}</span>
          {g.ticket_id && <a href={`#/ticket/${g.ticket_id}`}>{tno(g.ticket_id)}</a>}
        </span>
      </div>
      {mode === "edit" ? (
        <GuideForm init={g} onCancel={() => setMode("")} label={admin ? "수정 후 승인" : "다시 요청"} icon={<Check size={16} aria-hidden="true" />}
          onSave={(d) => (admin ? approve(d) : go(() => api.patch(`/api/guides/${g.id}`, d), "승인을 다시 요청했습니다."))} />
      ) : (
        <>
          <b>{g.title}</b>
          <Steps steps={g.steps} />
          {!!g.sources?.length && (
            <div className="row tiny muted">비슷한 요청 {g.sources.length}건{g.sources.slice(0, 5).map((x) => <a key={x} href={`#/ticket/${x}`}>{tno(x)}</a>)}</div>
          )}
          {g.status === "rejected" && <div className="callout bad"><b>반려 이유</b> {g.note}</div>}
          {mode === "reject" ? (
            <form className="row" onSubmit={(e) => { e.preventDefault(); go(() => api.post(`/api/guides/${g.id}/review`, { approve: false, note }), "이유와 함께 반려했습니다."); }}>
              <input className="grow" value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} placeholder="고칠 점" aria-label="반려 이유" autoFocus />
              <button className="btn danger" disabled={busy || note.trim().length < 2}>반려</button>
              <button type="button" className="btn ghost" onClick={() => setMode("")}>취소</button>
            </form>
          ) : (
            <div className="row">
              {admin && <button className="btn primary" disabled={busy} onClick={() => approve({ category: g.category, title: g.title, steps: g.steps })}><Check size={16} aria-hidden="true" />승인</button>}
              <button className="btn" disabled={busy} onClick={() => setMode("edit")}><Pencil size={15} aria-hidden="true" />수정</button>
              {admin
                ? <button className="btn danger" disabled={busy} onClick={() => setMode("reject")}><Undo2 size={15} aria-hidden="true" />반려</button>
                : <button className="btn ghost" disabled={busy} onClick={() => go(() => api.post(`/api/guides/${g.id}/withdraw`), "제안을 취소했습니다.")}><Trash2 size={15} aria-hidden="true" />제안 취소</button>}
            </div>
          )}
        </>
      )}
    </article>
  );
}

function GuideForm({ init, label, icon, onSave, onCancel }: {
  init?: Draft; label: string; icon: ReactNode; onSave: (d: Draft) => Promise<void>; onCancel: () => void;
}) {
  const { meta } = useApp();
  const [category, setCategory] = useState(init?.category || "");
  const [title, setTitle] = useState(init?.title || "");
  const [text, setText] = useState(init?.steps.join("\n") || "");
  const [busy, setBusy] = useState(false);
  const steps = text.split("\n").map((s) => s.trim()).filter(Boolean);
  const bad = steps.length > 10 || steps.some((s) => s.length > 300);
  return (
    <form className="stack" onSubmit={async (e) => { e.preventDefault(); setBusy(true); await onSave({ category, title: title.trim(), steps }); setBusy(false); }}>
      <label className="field">분야
        <select value={category} onChange={(e) => setCategory(e.target.value)} required>
          <option value="" disabled>선택</option>
          {Object.entries(meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </label>
      <label className="field">가이드 제목
        <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} placeholder="예: VPN 인증이 반복해서 실패할 때" autoFocus />
      </label>
      <label className="field">해결 순서
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} placeholder={"한 줄에 한 단계씩\nVPN 앱을 완전히 종료합니다\n휴대폰 시간을 자동으로 맞춥니다"} />
      </label>
      <div className="row between">
        <span className={`small mono ${bad ? "bad-text" : "muted"}`}>{steps.length}/10단계{steps.some((s) => s.length > 300) ? " · 한 단계 300자까지" : ""}</span>
        <span className="row">
          <button type="button" className="btn ghost" onClick={onCancel}>취소</button>
          <button className="btn primary" disabled={busy || !category || title.trim().length < 2 || !steps.length || bad}>{icon}{label}</button>
        </span>
      </div>
    </form>
  );
}
