import { Component, createContext, memo, ReactNode, useCallback, useContext, useEffect, useState, useSyncExternalStore, useRef } from "react";
import { Bot, Camera, Clock, Hourglass, ImagePlus, Moon, Users, X } from "lucide-react";
import { linkState } from "./api";
import type { Meta, Person, Ticket, Sla } from "./api";

// ---- shared app context ------------------------------------------------------
export interface Ctx {
  me: Person;
  meta: Meta;
  guideTodo: number;
  toast: (text: string, kind?: "ok" | "bad") => void;
  refreshMe: () => Promise<void>;
  tick: number; // bumps when data changed somewhere, so views reload
  bump: () => void;
  unread: number; // team chat messages not read yet (staff only)
  chatSeen: () => void;
  openChat: () => void;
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
export function Prio({ r, full }: { r: string; full?: boolean }) {
  const { meta } = useApp();
  return (
    <span className={`prio ${r}`} title={`${meta.codes[r]} ${meta.ranks[r]} · ${meta.hints[r]}`}>
      {meta.codes[r]}{full && <span>{meta.ranks[r]}</span>}
    </span>
  );
}

export const Avatar = ({ p, size }: { p: Pick<Person, "name" | "color">; size?: "sm" | "lg" }) => (
  <span className={`avatar${size ? " " + size : ""}`} ref={(el) => el?.style.setProperty("--c", p.color)} aria-hidden="true">
    {p.name.slice(-2)}
  </span>
);

export function Fill({ pct, className = "" }: { pct: number; className?: string }) {
  return <i className={className} ref={(el) => { if (el) el.style.width = `${Math.max(0, Math.min(100, pct))}%`; }} />;
}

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

export const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);

// One shared 30-second clock for every countdown on screen, instead of one
// interval per card. It pauses while the tab is hidden.
const clockSubs = new Set<() => void>();
let clockNow = Date.now();
let clockId = 0;
function clockStart() {
  if (clockId || document.hidden) return;
  clockId = window.setInterval(() => { clockNow = Date.now(); clockSubs.forEach((f) => f()); }, 30000);
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { clearInterval(clockId); clockId = 0; return; }
  clockNow = Date.now(); clockSubs.forEach((f) => f()); if (clockSubs.size) clockStart();
});
function useClock(on: boolean) {
  return useSyncExternalStore((cb) => {
    if (!on) return () => {};
    clockSubs.add(cb); clockStart();
    return () => { clockSubs.delete(cb); if (!clockSubs.size) { clearInterval(clockId); clockId = 0; } };
  }, () => clockNow);
}

const workTime = (sec: number) => {
  const m = Math.floor(Math.abs(sec) / 60);
  return m >= 60 ? `${Math.floor(m / 60)}시간 ${m % 60}분` : `${m}분`;
};

/** Countdown to the target time. The server counts office hours; between two
 *  loads it runs on here, and it stands still (moon) outside office hours. */
const loadedAt = new WeakMap<Sla, number>();
export function Timer({ sla, done }: { sla: Sla | null; done?: boolean }) {
  useClock(!done && !!sla?.running);
  if (!sla) return null;
  if (!loadedAt.has(sla)) loadedAt.set(sla, Date.now());
  const left = done || !sla.running ? sla.left : sla.left - (Date.now() - loadedAt.get(sla)!) / 1000;
  const late = sla.breached || left < 0;
  const used = late ? 1 : sla.total > 0 ? 1 - left / sla.total : 0;
  const kind = late ? "bad" : used >= 0.75 ? "warn" : "ok";
  const paused = !done && !sla.running;
  return (
    <span className="row" title={`목표 시간 ${clock(sla.due)}${paused ? " · 업무 시간 외 멈춤" : ""}`}>
      <span className={`timer ${kind}`}>
        {paused ? <Moon size={13} role="img" aria-label="업무 시간 외 멈춤" /> : <Hourglass size={13} aria-hidden="true" />}
        {done ? (sla.breached ? "목표 시간 초과 후 해결" : "목표 시간 안에 해결") : `${workTime(left)} ${late ? "초과" : "남음"}`}
      </span>
      {!done && (
        <span className={`slabar ${kind}`} aria-hidden="true"><Fill pct={used * 100} /></span>
      )}
    </span>
  );
}

/** Time left before an unanswered ticket completes by itself. */
export function answerLeft(q: Ticket) {
  if (!q.answer_due) return "";
  const left = (new Date(q.answer_due).getTime() - Date.now()) / 1000;
  return left <= 60 ? "곧 자동 완료" : `${duration(left)} 뒤 자동 완료`;
}

const STAGES = ["접수", "자동 분류", "배정", "처리", "완료"];
export function stageOf(q: Ticket) {
  if (q.status === "closed") return 5;
  if (q.status === "resolved") return 4;
  if (q.status === "in_progress" || q.status === "on_hold") return 3;
  if (q.status === "assigned") return 2;
  return q.ai?.decision ? 1 : 0;
}
export function Track({ q }: { q: Ticket }) {
  const at = stageOf(q);
  return (
    <ol className="track" aria-label="처리 단계">
      {STAGES.map((s, i) => (
        <li key={s} className={i < at ? "done" : i === at ? "now" : ""} aria-current={i === at ? "step" : undefined}>
          {i === 4 && q.status === "resolved" ? "확인 대기" : s}
        </li>
      ))}
    </ol>
  );
}

const DECISION: Record<string, [string, string]> = {
  auto: ["자동 배정", "ai"],
  review: ["승인 대기", "warn"],
  manual: ["수동 배정 대기", "warn"],
  paused: ["자동 배정 중지", "bad"],
};
export const Decision = ({ d }: { d?: string }) =>
  d && DECISION[d] ? (
    <span className={`tag ${DECISION[d][1]}`}><Bot size={12} aria-hidden="true" />{DECISION[d][0]}</span>
  ) : null;

const STATUS_KIND: Record<string, string> = { new: "warn", assigned: "info", in_progress: "info", on_hold: "warn", resolved: "ok", closed: "" };
export const Status = ({ q }: { q: Ticket }) => <span className={`tag ${STATUS_KIND[q.status] || ""}`}>{q.status_label}</span>;

export const TicketCard = memo(function TicketCard({ q, show = "assignee", lite = false }: { q: Ticket; show?: "assignee" | "requester"; lite?: boolean }) {
  const done = q.status === "resolved" || q.status === "closed";
  const cls = q.sla && !done ? (q.sla.breached ? " breach" : q.sla.used >= 0.75 ? " risk" : "") : "";
  const who = show === "assignee" ? q.assignee : q.requester;
  if (lite)
    return (
      <a className={`quest lite p-${q.rank}${cls}`} href={`#/ticket/${q.id}`}>
        <span className="stub"><span className="no">{tno(q.id)}</span></span>
        <div className="grow">
          <div className="t">{q.title}</div>
          <div className="meta">
            {q.assignee ? <span>{q.assignee.name}</span> : <span>배정 중</span>}
            {q.incident?.open && <span>{q.incident.title}</span>}
            {q.answer_due ? <span className="due">{answerLeft(q)}</span> : <span>{ago(q.created)}</span>}
          </div>
        </div>
        <div className="side"><Status q={q} /></div>
      </a>
    );
  return (
    <a className={`quest p-${q.rank}${cls}`} href={`#/ticket/${q.id}`}>
      <span className="stub"><span className="no">{tno(q.id)}</span><Prio r={q.rank} /></span>
      <div className="grow">
        <div className="t">{q.title}</div>
        <div className="meta">
          <span>{q.category_label}</span>
          {q.affected > 1 && <span className="row"><Users size={12} aria-hidden="true" />{q.affected}명</span>}
          {q.photos > 0 && <span className="row"><Camera size={12} aria-hidden="true" />{q.photos}</span>}
          <span className="row"><Clock size={12} aria-hidden="true" />{ago(q.created)}</span>
          {q.status === "new" && <Decision d={q.ai?.decision} />}
          {q.incident?.open && <span>{q.incident.title}</span>}
          {q.answer_due && <span>{answerLeft(q)}</span>}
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
});

/** Work in hand against the limit; urgent work can go past it. */
export function Load({ open, max }: { open: number; max: number }) {
  return (
    <span className="load" role="img" aria-label={`처리 중 ${open}/${max}`}>
      {Array.from({ length: Math.max(max, open) }, (_, i) => <i key={i} className={i >= open ? "" : i >= max ? "over" : open >= max ? "full" : "on"} />)}
    </span>
  );
}

/** Ticket number as printed on a desk ticket: #0012. */
export const tno = (id: number) => `#${String(id).padStart(4, "0")}`;

/** Page title row: big title, an optional counter and actions. No subtitle. */
export function PageHead({ title, count, children }: { title: ReactNode; count?: ReactNode; children?: ReactNode }) {
  return (
    <div className="pagehead">
      <h1>{title}{count != null && <span className="count">{count}</span>}</h1>
      {children && <div className="row">{children}</div>}
    </div>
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

// Last answer per screen, so going back to a page shows it at once while the
// fresh copy loads (no "불러오는 중" flash). Cleared when the person changes.
const loadCache = new Map<string, unknown>();
export const clearLoadCache = () => loadCache.clear();

/** Load a screen's data. A newer load or leaving the page cancels the request;
 *  `every` refreshes on a timer, but never while an answer is still on its way. */
export function useLoad<T>(key: string, fn: (signal: AbortSignal) => Promise<T>, deps: unknown[], every = 0): [T | null, () => void, string] {
  const [state, setState] = useState<{ key: string; data: T | null }>(() => ({ key, data: (loadCache.get(key) as T) ?? null }));
  const [err, setErr] = useState("");
  const [n, setN] = useState(0);
  const busy = useRef(false);
  useEffect(() => {
    let live = true;
    const stop = new AbortController();
    busy.current = true;
    fn(stop.signal).then((d) => {
      if (!live) return;
      loadCache.set(key, d);
      setState({ key, data: d }); setErr("");
    }).catch((e) => {
      // while the server is gone the page says so once, and loads again by itself
      if (live) setErr(linkState.get() === "down" ? "" : String(e.message || e));
    }).finally(() => { if (live) busy.current = false; });
    return () => { live = false; stop.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, ...deps, n]);
  const reload = useCallback(() => setN((x) => x + 1), []);
  useEffect(() => {
    if (!every) return;
    const again = () => { if (!document.hidden && !busy.current) reload(); };
    const t = setInterval(again, every);
    document.addEventListener("visibilitychange", again);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", again); };
  }, [every, reload]);
  const data = state.key === key ? state.data : ((loadCache.get(key) as T) ?? null);
  return [data, reload, data ? "" : err];
}

export const Loading = ({ err }: { err?: string }) =>
  err ? <div className="callout bad">{err}</div> : <div className="empty pulse">불러오는 중…</div>;

/** Keeps a fault in one part of the screen from blanking all of it. */
export class Guard extends Component<{ children: ReactNode; onClose?: () => void }, { bad: boolean }> {
  state = { bad: false };
  static getDerivedStateFromError() { return { bad: true }; }
  render() {
    if (!this.state.bad) return this.props.children;
    return (
      <div className={`callout bad row between${this.props.onClose ? " chat-fault" : ""}`} role="alert">
        <b>화면을 표시하지 못했습니다.</b>
        <span className="row">
          <button className="btn small" onClick={() => this.setState({ bad: false })}>다시 시도</button>
          <button className="btn small" onClick={this.props.onClose || (() => location.reload())}>{this.props.onClose ? "닫기" : "새로 고침"}</button>
        </span>
      </div>
    );
  }
}

// ---- photos ------------------------------------------------------------------
/** Shrink a camera photo to at most 1920 px as JPEG. Re-encoding also drops
 *  EXIF data such as the GPS position of the phone. */
export async function shrink(file: File): Promise<Blob> {
  let bmp: ImageBitmap;
  try {
    bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    throw new Error(`${file.name}: 이 형식의 사진은 열 수 없습니다. JPEG나 PNG로 찍어 주세요.`);
  }
  const scale = Math.min(1, 1920 / Math.max(bmp.width, bmp.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bmp.width * scale);
  canvas.height = Math.round(bmp.height * scale);
  canvas.getContext("2d")!.drawImage(bmp, 0, 0, canvas.width, canvas.height);
  bmp.close();
  const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, "image/jpeg", 0.85));
  if (!blob) throw new Error(`${file.name}: 사진을 변환하지 못했습니다.`);
  return blob;
}

export interface Picked { id: number; name: string; blob: Blob; url: string }

/** Camera + gallery buttons with previews. The parent uploads the blobs. */
export function PhotoPicker({ items, setItems, max }: { items: Picked[]; setItems: (f: (xs: Picked[]) => Picked[]) => void; max: number }) {
  const { toast } = useApp();
  // one queue: photos added in quick succession keep the order they were added in
  const queue = useRef<Promise<void>>(Promise.resolve());
  const add = (files: FileList | null) => {
    const list = Array.from(files || []); // copy now: the input is cleared right after
    queue.current = queue.current.then(() => convert(list));
  };
  const convert = async (files: File[]) => {
    for (const f of files) {
      try {
        const blob = await shrink(f);
        setItems((xs) => (xs.length >= max ? xs : [...xs, { id: Date.now() + Math.random(), name: f.name.replace(/\.[^.]+$/, "") + ".jpg", blob, url: URL.createObjectURL(blob) }]));
      } catch (e) {
        toast((e as Error).message, "bad");
      }
    }
  };
  const remove = (id: number) => setItems((xs) => xs.filter((x) => { if (x.id === id) URL.revokeObjectURL(x.url); return x.id !== id; }));
  return (
    <div className="stack tight">
      <div className="row">
        <label className="btn">
          <Camera size={16} aria-hidden="true" />사진 찍기
          <input type="file" accept="image/*" capture="environment" className="sr" onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
        </label>
        <label className="btn">
          <ImagePlus size={16} aria-hidden="true" />사진 선택
          <input type="file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif" multiple className="sr" onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
        </label>
        <span className="small muted mono">{items.length}/{max}</span>
      </div>
      {items.length > 0 && (
        <div className="thumbs">
          {items.map((x) => (
            <figure key={x.id} className="thumb">
              <img src={x.url} alt={x.name} />
              <button type="button" className="thumb-x" onClick={() => remove(x.id)} aria-label={`${x.name} 빼기`}><X size={14} aria-hidden="true" /></button>
            </figure>
          ))}
        </div>
      )}
    </div>
  );
}

export function Gallery({ items }: { items: { id: number; name: string; by?: string; created: string }[] }) {
  const [open, setOpen] = useState<number | null>(null);
  useEffect(() => {
    if (open == null) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && setOpen(null);
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open]);
  const cur = items.find((x) => x.id === open);
  return (
    <>
      <div className="thumbs">
        {items.map((a) => (
          <button type="button" key={a.id} className="thumb" onClick={() => setOpen(a.id)} aria-label={`${a.name} 크게 보기`}>
            <img src={`/api/attachments/${a.id}`} alt={a.name} loading="lazy" />
            <span className="thumb-cap">{a.by} · {ago(a.created)}</span>
          </button>
        ))}
      </div>
      {cur && (
        <div className="lightbox" role="dialog" aria-modal="true" aria-label={cur.name} onClick={() => setOpen(null)}>
          <img src={`/api/attachments/${cur.id}`} alt={cur.name} onClick={(e) => e.stopPropagation()} />
          <div className="lightbox-bar" onClick={(e) => e.stopPropagation()}>
            <span className="small">{cur.name} · {cur.by} · {clock(cur.created)}</span>
            <a className="btn small" href={`/api/attachments/${cur.id}`} target="_blank" rel="noreferrer">원본 열기</a>
            <button className="btn small" onClick={() => setOpen(null)} autoFocus>닫기</button>
          </div>
        </div>
      )}
    </>
  );
}

export async function uploadPhotos(tid: number, items: Picked[]) {
  for (const x of items) {
    const res = await fetch(`/api/tickets/${tid}/attachments`, {
      method: "POST", credentials: "same-origin", body: x.blob,
      headers: { "Content-Type": "image/jpeg", "X-ITOC": "1", "X-Filename": encodeURIComponent(x.name) },
    });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(d.error || "사진을 올리지 못했습니다.");
    }
  }
}
