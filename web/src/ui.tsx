import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { Bot, Clock, Hourglass, Users } from "lucide-react";
import type { Meta, Person, Quest, Sla } from "./api";

// ---- shared app context ------------------------------------------------------
export interface Ctx {
  me: Person;
  meta: Meta;
  toast: (text: string, kind?: "ok" | "bad" | "xp") => void;
  refreshMe: () => Promise<void>;
  tick: number; // bumps when data changed somewhere, so views reload
  bump: () => void;
}
export const AppCtx = createContext<Ctx | null>(null);
export const useApp = () => {
  const c = useContext(AppCtx);
  if (!c) throw new Error("no app context");
  return c;
};

export function useToasts() {
  const [items, setItems] = useState<{ id: number; text: string; kind: string }[]>([]);
  const toast = useCallback((text: string, kind = "ok") => {
    const id = Date.now() + Math.random();
    setItems((xs) => [...xs.slice(-3), { id, text, kind }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 4200);
  }, []);
  const view = (
    <div className="toasts" role="status" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`}>{t.text}</div>
      ))}
    </div>
  );
  return { toast, view };
}

// ---- small pieces ------------------------------------------------------------
export const Rank = ({ r, lg }: { r: string; lg?: boolean }) => (
  <span className={`rank ${r}${lg ? " lg" : ""}`} title={`${r}급`} aria-label={`${r}급`}>{r}</span>
);

export const Avatar = ({ p, size }: { p: Pick<Person, "name" | "color">; size?: "sm" | "lg" }) => (
  <span className={`avatar${size ? " " + size : ""}`} ref={(el) => el?.style.setProperty("--c", p.color)} aria-hidden="true">
    {p.name.slice(-2)}
  </span>
);

export function Fill({ pct, className = "" }: { pct: number; className?: string }) {
  return <i className={className} ref={(el) => { if (el) el.style.width = `${Math.max(0, Math.min(100, pct))}%`; }} />;
}

export const XpBar = ({ p }: { p: Person }) => (
  <div className="xp" role="progressbar" aria-label="경험치" aria-valuemin={0} aria-valuemax={p.span} aria-valuenow={p.into}>
    <Fill pct={(p.into / Math.max(1, p.span)) * 100} />
  </div>
);

export function duration(sec: number) {
  const s = Math.abs(sec);
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  if (d) return `${d}일 ${h}시간`;
  if (h) return `${h}시간 ${m}분`;
  return `${m}분`;
}

export function ago(iso?: string | null) {
  if (!iso) return "";
  const sec = (Date.now() - new Date(iso).getTime()) / 1000;
  if (sec < 60) return "방금";
  return `${duration(sec)} 전`;
}

export function clock(iso?: string | null) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

/** Live countdown to the promised time. */
export function Timer({ sla, done }: { sla: Sla | null; done?: boolean }) {
  const [, setNow] = useState(0);
  useEffect(() => {
    if (done) return;
    const t = setInterval(() => setNow((n) => n + 1), 30000);
    return () => clearInterval(t);
  }, [done]);
  if (!sla) return null;
  const left = done ? sla.left : Math.round((new Date(sla.due).getTime() - Date.now()) / 1000);
  const total = left / Math.max(0.001, 1 - sla.used) || 1;
  const used = done ? sla.used : Math.min(1.5, 1 - left / Math.max(1, total));
  const kind = left < 0 ? "bad" : used >= 0.75 ? "warn" : "ok";
  return (
    <span className="row" title={`약속 시간 ${clock(sla.due)}`}>
      <span className={`timer ${kind}`}>
        <Hourglass size={13} aria-hidden="true" />
        {done ? (sla.breached ? "시간 초과로 해결" : "시간 안에 해결") : left < 0 ? `${duration(left)} 초과` : `${duration(left)} 남음`}
      </span>
      {!done && (
        <span className={`slabar ${kind}`} aria-hidden="true"><Fill pct={used * 100} /></span>
      )}
    </span>
  );
}

const STAGES = ["접수", "AI 판정", "배정", "진행", "완료"];
export function stageOf(q: Quest) {
  if (q.status === "closed") return 5;
  if (q.status === "resolved") return 4;
  if (q.status === "in_progress" || q.status === "on_hold") return 3;
  if (q.status === "assigned") return 2;
  return q.ai?.decision ? 1 : 0;
}
export function Track({ q }: { q: Quest }) {
  const at = stageOf(q);
  return (
    <ol className="track" aria-label="진행 단계">
      {STAGES.map((s, i) => (
        <li key={s} className={i < at ? "done" : i === at ? "now" : ""} aria-current={i === at ? "step" : undefined}>
          {i === 4 && q.status === "resolved" ? "확인 대기" : s}
        </li>
      ))}
    </ol>
  );
}

const DECISION: Record<string, [string, string]> = {
  auto: ["AI 자동 배정", "ai"],
  review: ["승인 대기", "warn"],
  manual: ["직접 배정 대기", "warn"],
  paused: ["AI 정지 중", "bad"],
};
export const Decision = ({ d }: { d?: string }) =>
  d && DECISION[d] ? (
    <span className={`tag ${DECISION[d][1]}`}><Bot size={12} aria-hidden="true" />{DECISION[d][0]}</span>
  ) : null;

const STATUS_KIND: Record<string, string> = { new: "warn", assigned: "info", in_progress: "info", on_hold: "warn", resolved: "ok", closed: "" };
export const Status = ({ q }: { q: Quest }) => <span className={`tag ${STATUS_KIND[q.status] || ""}`}>{q.status_label}</span>;

export function QuestCard({ q, show = "assignee" }: { q: Quest; show?: "assignee" | "requester" }) {
  const done = q.status === "resolved" || q.status === "closed";
  const cls = q.sla && !done ? (q.sla.breached ? " breach" : q.sla.used >= 0.75 ? " risk" : "") : "";
  const who = show === "assignee" ? q.assignee : q.requester;
  return (
    <a className={`quest${cls}`} href={`#/quest/${q.id}`}>
      <Rank r={q.rank} />
      <div className="grow">
        <div className="t">{q.title}</div>
        <div className="meta">
          <span className="mono">#{q.id}</span>
          <span>{q.category_label}</span>
          {q.affected > 1 && <span className="row"><Users size={12} aria-hidden="true" />{q.affected}명</span>}
          <span className="row"><Clock size={12} aria-hidden="true" />{ago(q.created)}</span>
          {q.status === "new" && <Decision d={q.ai?.decision} />}
        </div>
      </div>
      <div className="side">
        <div className="row">
          <Status q={q} />
          {who ? (
            <span className="row small muted"><Avatar p={who} size="sm" />{who.name}</span>
          ) : (
            <span className="small faint">{show === "assignee" ? "담당자 미정" : ""}</span>
          )}
        </div>
        <Timer sla={q.sla} done={done} />
      </div>
    </a>
  );
}

export function Panel({ title, icon, actions, children, className = "", bodyClass = "body" }: {
  title?: ReactNode; icon?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClass?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      {title && (
        <header>
          <h2>{icon}{title}</h2>
          {actions && <div className="row">{actions}</div>}
        </header>
      )}
      <div className={bodyClass}>{children}</div>
    </section>
  );
}

export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>;

export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]): [T | null, () => void, string] {
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => {
    let live = true;
    fn().then((d) => live && (setData(d), setErr(""))).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n]);
  return [data, () => setN((x) => x + 1), err];
}

export const Loading = ({ err }: { err?: string }) =>
  err ? <div className="callout bad">{err}</div> : <div className="empty pulse">불러오는 중…</div>;
