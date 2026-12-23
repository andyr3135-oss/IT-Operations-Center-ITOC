import { Fragment, ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, MessagesSquare, Send, X } from "lucide-react";
import { api, Person } from "./api";
import { Avatar, Loading, Prio, tno, useApp } from "./ui";

export interface ChatTicket { id: number; title: string; rank: string; rank_code: string; status: string; status_label: string; assignee?: string | null }
export interface ChatMsg { id: number; at: string; body: string; user: Person | null; ticket: ChatTicket | null }

const POLL_MS = 2500;
const GROUP_MS = 5 * 60 * 1000;

/** "#12" or "#0012" in a message becomes a link to that request. */
function linkify(text: string): ReactNode[] {
  return text.split(/(#\d{1,6}\b)/g).map((part, i) =>
    /^#\d{1,6}$/.test(part) ? <a key={i} href={`#/ticket/${Number(part.slice(1))}`}>{tno(Number(part.slice(1)))}</a> : part);
}

const day = (iso: string) => new Date(iso).toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short" });
const hm = (iso: string) => new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });

function TicketChip({ t }: { t: ChatTicket }) {
  return (
    <a className="chat-ticket" href={`#/ticket/${t.id}`}>
      <span className="no">{tno(t.id)}</span>
      <Prio r={t.rank} />
      <span className="grow t">{t.title}</span>
      <span className="tiny muted">{t.status_label}{t.assignee ? ` · ${t.assignee}` : ""}</span>
    </a>
  );
}

/** The team room as a small window over the page, like a messenger popup. */
export function TeamChat({ onClose }: { onClose: () => void }) {
  const app = useApp();
  const [items, setItems] = useState<ChatMsg[] | null>(null);
  const [more, setMore] = useState(false);
  const [err, setErr] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const last = useRef(0);
  const stick = useRef(true);           // follow new messages while the reader is at the bottom
  const keep = useRef<number | null>(null); // scroll height before older messages were added

  const markRead = useCallback(() => {
    if (document.hidden || !last.current) return;
    api.post("/api/chat/read", { last_id: last.current }).then(() => app.chatSeen()).catch(() => {});
  }, [app]);

  const add = useCallback((xs: ChatMsg[], older = false) => {
    if (!xs.length) return;
    setItems((prev) => {
      const seen = new Set((prev || []).map((m) => m.id));
      const fresh = xs.filter((m) => !seen.has(m.id));
      if (!fresh.length) return prev || [];
      return older ? [...fresh, ...(prev || [])] : [...(prev || []), ...fresh];
    });
    if (!older) last.current = Math.max(last.current, xs[xs.length - 1].id);
  }, []);

  useEffect(() => {
    let live = true;
    api.get("/api/chat").then((d) => {
      if (!live) return;
      setItems([]);
      setMore(d.more);
      add(d.items);
      markRead();
    }).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [add, markRead]);

  const ready = items !== null;
  useEffect(() => {
    if (!ready) return;
    let busy = false;
    const t = setInterval(() => {
      if (document.hidden || busy) return;
      busy = true;
      api.get(`/api/chat?after=${last.current}`).then((d) => {
        if (d.items.length) { add(d.items); markRead(); }
      }).catch(() => {}).finally(() => { busy = false; });
    }, POLL_MS);
    const back = () => { if (!document.hidden) markRead(); };
    document.addEventListener("visibilitychange", back);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", back); };
  }, [ready, add, markRead]);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    if (keep.current != null) {
      el.scrollTop += el.scrollHeight - keep.current;
      keep.current = null;
    } else if (stick.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [items]);

  const older = async () => {
    if (!items?.length || !box.current) return;
    const d = await api.get(`/api/chat?before=${items[0].id}`);
    keep.current = box.current.scrollHeight;
    setMore(d.more);
    add(d.items, true);
  };

  const grow = () => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  };

  const send = async () => {
    const body = text.trim();
    if (!body || busy) return;
    setBusy(true);
    try {
      const m = await api.post("/api/chat", { body });
      setText("");
      requestAnimationFrame(grow);
      stick.current = true;
      add([m]);
    } catch (e) {
      app.toast((e as Error).message, "bad");
    } finally {
      setBusy(false);
      input.current?.focus();
    }
  };

  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  useEffect(() => { if (items) input.current?.focus(); }, [ready]); // eslint-disable-line react-hooks/exhaustive-deps


  let prevDay = "";
  return (
    <section className="chat-pop" role="dialog" aria-label="팀 대화">
      <header className="chat-head">
        <h2><MessagesSquare size={18} aria-hidden="true" />팀 대화</h2>
        <button className="icon-btn" onClick={onClose} aria-label="대화창 닫기"><X size={18} aria-hidden="true" /></button>
      </header>
      {!items ? <Loading err={err} /> : (<>
      <div className="chat-log" ref={box} role="log" aria-live="polite" aria-label="팀 대화"
        onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; }}>
        {more && <button className="btn small ghost chat-more" onClick={older}><ArrowUp size={14} aria-hidden="true" />이전 대화</button>}
        {items.length === 0 && <div className="empty">첫 메시지를 남겨 보세요.</div>}
        {items.map((m, i) => {
          const d = day(m.at);
          const sep = d !== prevDay;
          prevDay = d;
          const prev = items[i - 1];
          const mine = m.user?.id === app.me.id;
          const cont = !sep && prev && prev.user && m.user && prev.user.id === m.user.id &&
            new Date(m.at).getTime() - new Date(prev.at).getTime() < GROUP_MS;
          return (
            <Fragment key={m.id}>
              {sep && <div className="chat-day"><span>{d}</span></div>}
              {!m.user ? (
                <div className="chat-sys">
                  <span>{m.body}</span>
                  {m.ticket && <TicketChip t={m.ticket} />}
                </div>
              ) : (
                <div className={`msg${mine ? " mine" : ""}${cont ? " cont" : ""}`}>
                  {!mine && (cont ? <span className="msg-gap" /> : <Avatar p={m.user} />)}
                  <div className="msg-col">
                    {!mine && !cont && <b className="msg-name">{m.user.name}<small>{m.user.role === "admin" ? "관리자" : m.user.title}</small></b>}
                    <div className="msg-line">
                      <div className="bubble">
                        {m.ticket && <TicketChip t={m.ticket} />}
                        {m.body && <p>{linkify(m.body)}</p>}
                      </div>
                      <time dateTime={m.at}>{hm(m.at)}</time>
                    </div>
                  </div>
                </div>
              )}
            </Fragment>
          );
        })}
      </div>
      <div className="composer">
        <textarea ref={input} rows={1} value={text} maxLength={2000} placeholder="메시지 입력 · #번호로 요청 연결" aria-label="메시지"
          onChange={(e) => { setText(e.target.value); grow(); }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); }
          }} />
        <button className="btn primary send" onClick={send} disabled={busy || !text.trim()} aria-label="보내기"><Send size={18} aria-hidden="true" /></button>
      </div>
      </>)}
    </section>
  );
}
