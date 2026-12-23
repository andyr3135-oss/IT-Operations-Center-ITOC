import { useState } from "react";
import { BellRing, MessageSquareText, MessagesSquare, Phone, Send, Unplug, X } from "lucide-react";
import { api, Json, Person } from "./api";
import { ago, Avatar, Empty, Loading, Panel, clock, tno, useApp, useLoad } from "./ui";

type Row = { id: number; channel: string; kind: string; ticket_id: number | null; status: string; error: string; at: string; after: string; to: string | null };
type View = {
  messenger: { label: string } | null; sms: { sender: string } | null; requester: boolean;
  people: (Person & { phone: string })[]; recent: Row[];
};
const STATUS: Record<string, [string, string]> = {
  sent: ["보냄", "ok"], waiting: ["대기", "warn"], failed: ["실패", "bad"], skipped: ["생략", ""],
};

/** Where alerts go outside the app. Addresses and keys can be written, never read back. */
export function NotifyPage() {
  const app = useApp();
  const [v, reload, err] = useLoad<View>("notify", () => api.get("/api/notify"), [app.tick]);
  const [url, setUrl] = useState("");
  const [sms, setSms] = useState({ key: "", secret: "", sender: "" });
  const [who, setWho] = useState("");
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  if (!v) return <Loading err={err} />;

  const run = async (path: string, body: Json, msg: string) => {
    setBusy(true);
    try {
      const r = await api.post(`/api/notify/${path}`, body);
      if (r.ok === false) app.toast(`보내지 못했습니다. ${r.error}`, "bad");
      else app.toast(msg);
      reload();
      return r.ok !== false;
    } catch (e) {
      app.toast((e as Error).message, "bad");
      return false;
    } finally {
      setBusy(false);
    }
  };
  const withPhone = v.people.filter((p) => p.phone);
  const linked = (on: boolean, text: string) => <span className={`tag ${on ? "ok" : ""}`}>{on ? text : "연결 안 됨"}</span>;

  return (
    <>
      <div className="pagehead"><h1>알림 설정</h1><a className="btn" href="#/policy">배정 정책</a></div>
      <div className="split">
        <div className="stack">
          <Panel title="메신저" icon={<MessagesSquare size={18} aria-hidden="true" />} actions={linked(!!v.messenger, `${v.messenger?.label} 연결됨`)}>
            <form className="stack" autoComplete="off" onSubmit={async (e) => {
              e.preventDefault();
              if (await run("messenger", { url }, "메신저를 연결했습니다.")) setUrl("");
            }}>
              <label className="field">웹훅 주소<input type="password" autoComplete="new-password" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="Slack · Discord · Teams" /></label>
              <div className="row">
                <button className="btn primary" disabled={busy || !url.trim()}>{v.messenger ? "바꾸기" : "연결"}</button>
                {v.messenger && <>
                  <button type="button" className="btn" disabled={busy} onClick={() => run("test", { channel: "messenger" }, "메신저로 시험 알림을 보냈습니다.")}><Send size={15} aria-hidden="true" />시험 보내기</button>
                  <button type="button" className="btn ghost" disabled={busy} onClick={() => run("messenger", { url: null }, "메신저 연결을 해제했습니다.")}><Unplug size={15} aria-hidden="true" />해제</button>
                </>}
              </div>
            </form>
          </Panel>
          <Panel title="문자 (SOLAPI)" icon={<MessageSquareText size={18} aria-hidden="true" />} actions={linked(!!v.sms, `발신 ${v.sms?.sender}`)}>
            <form className="stack" autoComplete="off" onSubmit={async (e) => {
              e.preventDefault();
              if (await run("sms", sms, "문자를 연결했습니다.")) setSms({ key: "", secret: "", sender: "" });
            }}>
              <label className="field">API Key<input type="password" autoComplete="new-password" value={sms.key} onChange={(e) => setSms({ ...sms, key: e.target.value })} /></label>
              <label className="field">API Secret<input type="password" autoComplete="new-password" value={sms.secret} onChange={(e) => setSms({ ...sms, secret: e.target.value })} /></label>
              <label className="field">발신번호<input type="text" inputMode="tel" value={sms.sender} onChange={(e) => setSms({ ...sms, sender: e.target.value })} placeholder="SOLAPI에 등록한 번호" /></label>
              <div className="row">
                <button className="btn primary" disabled={busy || !sms.key || !sms.secret || !sms.sender}>{v.sms ? "바꾸기" : "연결"}</button>
                {v.sms && <button type="button" className="btn ghost" disabled={busy} onClick={() => run("sms", {}, "문자 연결을 해제했습니다.")}><Unplug size={15} aria-hidden="true" />해제</button>}
              </div>
            </form>
          </Panel>
        </div>
        <div className="stack">
          <Panel title="문자 받을 번호" icon={<Phone size={18} aria-hidden="true" />} actions={<span className="tag">{withPhone.length}명</span>}>
            <div className="stack">
              <form className="holiday-form" autoComplete="off" onSubmit={async (e) => {
                e.preventDefault();
                if (await run("phone", { user_id: Number(who), phone }, "번호를 등록했습니다.")) { setWho(""); setPhone(""); }
              }}>
                <label className="field">사람<select value={who} onChange={(e) => setWho(e.target.value)}>
                  <option value="">선택</option>
                  {v.people.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.role === "admin" ? "관리자" : p.role === "tech" ? "IT 담당자" : p.dept}</option>)}
                </select></label>
                <label className="field">휴대폰<input type="text" inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="010-0000-0000" /></label>
                <button className="btn primary" disabled={busy || !who || !phone.trim()}>등록</button>
              </form>
              {withPhone.length === 0 ? <Empty>등록된 번호가 없습니다.</Empty> : (
                <ul className="members" aria-label="등록된 번호">
                  {withPhone.map((p) => (
                    <li className="member" key={p.id}>
                      <Avatar p={p} size="sm" />
                      <span className="holiday"><b>{p.name}</b><span className="muted mono">{p.phone}</span></span>
                      {v.sms && <button className="btn small" disabled={busy} aria-label={`${p.name}에게 시험 문자`}
                        onClick={() => run("test", { channel: "sms", user_id: p.id }, `${p.name} 님에게 시험 문자를 보냈습니다.`)}>시험</button>}
                      <button className="icon-btn" disabled={busy} aria-label={`${p.name} 번호 삭제`} onClick={() => run("phone", { user_id: p.id, phone: "" }, "번호를 지웠습니다.")}><X size={14} aria-hidden="true" /></button>
                    </li>
                  ))}
                </ul>
              )}
              <label className="switch small">
                <input type="checkbox" checked={v.requester} disabled={busy} onChange={async (e) => {
                  const on = e.target.checked;
                  try { await api.patch("/api/admin/settings", { sms_requester: on }); app.toast(on ? "사원에게도 문자를 보냅니다." : "사원에게는 문자를 보내지 않습니다."); reload(); }
                  catch (x) { app.toast((x as Error).message, "bad"); }
                }} />
                해결 확인과 담당자 질문을 사원에게 문자로 알리기
              </label>
            </div>
          </Panel>
          <Panel title="최근 알림" icon={<BellRing size={18} aria-hidden="true" />}>
            {v.recent.length === 0 ? <Empty>보낸 알림이 없습니다.</Empty> : (
              <ul className="members" aria-label="최근 알림">
                {v.recent.map((r) => (
                  <li className="member" key={r.id}>
                    <span className="holiday">
                      <b>{r.kind}{r.ticket_id ? <> <a href={`#/ticket/${r.ticket_id}`}>{tno(r.ticket_id)}</a></> : null}</b>
                      <span className="muted small">{r.channel === "sms" ? `문자 · ${r.to ?? ""}` : "메신저"} · {r.status === "waiting" ? `${clock(r.after)} 예정` : ago(r.at)}{r.error ? ` · ${r.error}` : ""}</span>
                    </span>
                    <span className={`tag ${STATUS[r.status][1]}`}>{STATUS[r.status][0]}</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </>
  );
}
