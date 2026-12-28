// Thin client for the ITOC API. Every change carries the X-ITOC header;
// the server refuses state changes without it (CSRF guard).
/* eslint-disable @typescript-eslint/no-explicit-any */
export type Json = any;

export class ApiError extends Error {
  status: number;
  locked: boolean;
  constructor(message: string, status: number, locked = false) {
    super(message);
    this.status = status;
    this.locked = locked;
  }
}

/** What the last answers say about the server: reachable, gone, or asking for a new entry token. */
export type Link = "ok" | "down" | "locked";
let link: Link = "ok";
const linkSubs = new Set<() => void>();
const setLink = (l: Link) => { if (l !== link) { link = l; linkSubs.forEach((f) => f()); } };
export const linkState = { get: () => link, subscribe: (f: () => void) => { linkSubs.add(f); return () => { linkSubs.delete(f); }; } };

const TIMEOUT_MS = 20000; // reads only: a write may have reached the server

async function call(method: string, url: string, body?: unknown, signal?: AbortSignal): Promise<Json> {
  let res: Response;
  const stop = new AbortController();
  const leave = () => stop.abort();
  signal?.addEventListener("abort", leave);
  const timer = method === "GET" ? setTimeout(leave, TIMEOUT_MS) : 0;
  try {
    res = await fetch(url, {
    method,
    signal: stop.signal,
    credentials: "same-origin",
    headers: body === undefined ? { "X-ITOC": "1" } : { "Content-Type": "application/json", "X-ITOC": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    if (!signal?.aborted) setLink("down");
    throw new ApiError("PIOC 서버에 닿지 않습니다. 오프라인이거나 ./run.sh 가 꺼져 있습니다.", 0);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", leave);
  }
  let data: Json = null;
  try {
    data = await res.json();
  } catch {
    /* empty body */
  }
  setLink(data?.locked ? "locked" : "ok");
  if (!res.ok) throw new ApiError((data && data.error) || `요청 실패 (${res.status})`, res.status, !!(data && data.locked));
  return data;
}

export const api = {
  get: (url: string, signal?: AbortSignal) => call("GET", url, undefined, signal),
  post: (url: string, body: unknown = {}) => call("POST", url, body),
  patch: (url: string, body: unknown) => call("PATCH", url, body),
};

export interface Person {
  id: number; name: string; role: "employee" | "tech" | "admin"; dept: string; title: string; color: string;
  stage?: number; skills?: Record<string, number>; on_shift?: boolean; max_load?: number;
}
export interface Sla { due: string; total: number; running: boolean; left: number; used: number; breached: boolean }
export interface Photo { id: number; name: string; mime: string; size: number; created: string; user_id: number; by?: string }
export interface Ticket {
  id: number; title: string; category: string; category_label: string; rank: "S" | "A" | "B" | "C"; rank_label: string;
  rank_code: string; status: string; status_label: string; urgency: number; affected: number; created: string; updated: string;
  started?: string; resolved?: string; closed?: string; rating?: number; assigned_by: string; photos: number;
  reopen_count: number; flags: string[]; requester: Person; assignee: Person | null; sla: Sla | null; ai: Json;
  body?: string; solution?: string; events?: Json[]; guides?: Json[]; attachments?: Photo[];
  incident?: { id: number; title: string; open: boolean } | null; answer_due?: string | null; can_reopen?: boolean;
  can_access?: boolean;
  link?: { host: string; target: string; name: string; state: string; state_label: string; at: string } | null;
}
export interface Meta {
  categories: Record<string, string>; ranks: Record<string, string>; codes: Record<string, string>; hints: Record<string, string>;
  sla_hours: Record<string, number>; statuses: Record<string, string>; policies: Record<string, string>;
  factors: Record<string, string>; default_weights: Record<string, number>; min_stage: Record<string, number>;
  points: Record<string, number>; skill_steps: string[]; start_points: number[]; badges: Record<string, string>; tiers: string[];
  max_photo: number; max_photos: number; work_hours: string;
}
