import { ReactNode, useState } from "react";
import { ChartNoAxesCombined, Check, Copy, KeyRound, Radar, ShieldAlert, SquareTerminal, Unplug } from "lucide-react";
import { api, Json } from "./api";
import { ago, clock, Empty, Loading, Panel, tno, useApp, useLoad } from "./ui";

type Row = { ticket_id: number | null; title: string | null; host: string; name: string; state: string; state_label: string; at: string };
type Visit = { ticket_id: number; server: string; person: string; opened: string; closed: string | null; spent: string | null; ending: string | null };
type View<R> = { linked: boolean; online: boolean; seen: { at: string; host?: string; port?: number } | null; recent: R[]; key?: string };

export function LinkPage() {
  const app = useApp();
  const plac = useLoad<View<Row>>("link", (sig) => api.get("/api/link", sig), [app.tick]);
  const ptac = useLoad<View<Visit>>("access", (sig) => api.get("/api/access", sig), [app.tick]);
  const pdas = useLoad<View<never>>("report", (sig) => api.get("/api/report", sig), [app.tick]);
  const guard = useLoad<View<never>>("guard", (sig) => api.get("/api/guard", sig), [app.tick]);
  return (
    <div className="stack">
      <div className="split">
        <Partner name="PLAC" path="/api/link" load={plac} icon={<Radar size={18} aria-hidden="true" />} paste="PLAC의 ‘장애 접수’" off="PLAC에서 오는 장애를 더 받지 않습니다." />
        <Panel title="받은 장애">
          {!plac[0]?.recent.length ? <Empty>받은 장애가 없습니다.</Empty> : (
            <ul className="members" aria-label="받은 장애">
              {plac[0].recent.map((r, i) => (
                <li className="member" key={i}>
                  <span className="holiday">
                    <b className="mono">{r.name}{r.ticket_id ? <> <a href={`#/ticket/${r.ticket_id}`}>{tno(r.ticket_id)}</a></> : null}</b>
                    <span className="muted small">{r.host} · {ago(r.at)}</span>
                  </span>
                  <span className={`tag ${r.state === "failed" ? "bad" : r.state === "recovered" ? "ok" : ""}`}>{r.state_label}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
      <div className="split">
        <Partner name="PTAC" path="/api/access" load={ptac} icon={<SquareTerminal size={18} aria-hidden="true" />} paste="PTAC 환경 설정의 ‘PIOC 연결’" off="요청에서 PTAC로 접속할 수 없게 됩니다." />
        <Panel title="서버 접속">
          {!ptac[0]?.recent.length ? <Empty>접속 기록이 없습니다.</Empty> : (
            <ul className="members" aria-label="서버 접속">
              {ptac[0].recent.map((r, i) => (
                <li className="member" key={i}>
                  <span className="holiday">
                    <b className="mono">{r.server} <a href={`#/ticket/${r.ticket_id}`}>{tno(r.ticket_id)}</a></b>
                    <span className="muted small">{r.person} · {clock(r.opened)}{r.spent && ` · ${r.spent}`}</span>
                  </span>
                  <span className={`tag ${r.closed ? "" : "ok"}`}>{r.closed ? r.ending : "접속 중"}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
      <div className="split">
        <Partner name="PDAS" path="/api/report" load={pdas} icon={<ChartNoAxesCombined size={18} aria-hidden="true" />} paste="PDAS 프로젝트 화면의 ‘PIOC 연결’" off="월간 보고서를 PDAS로 보낼 수 없게 됩니다." />
        <Partner name="PC 문지기" path="/api/guard" load={guard} icon={<ShieldAlert size={18} aria-hidden="true" />} paste="python3 pioc_guard.py install 을 치고" off="문지기는 마지막 승인 목록으로 계속 막습니다. 새 승인과 기록은 닿지 않습니다." />
      </div>
    </div>
  );
}

/** One linked product. The key is shown once, right after it is made. */
function Partner<R>({ name, path, load, icon, paste, off }: { name: string; path: string; load: [View<R> | null, () => void, string]; icon: ReactNode; paste: string; off: string }) {
  const app = useApp();
  const [v, reload, err] = load;
  const [key, setKey] = useState("");
  const [copied, setCopied] = useState(false);
  const [sure, setSure] = useState<"" | "key" | "remove">("");
  const [busy, setBusy] = useState(false);
  if (!v) return <Loading err={err} />;

  const run = async (what: "key" | "remove") => {
    setBusy(true);
    setSure("");
    try {
      const r: Json = await api.post(`${path}/${what}`, {});
      setKey(r.key || "");
      setCopied(false);
      app.toast(what === "key" ? `연결 키를 만들었습니다. ${name}에 붙여 넣으세요.` : `${name} 연결을 해제했습니다.`);
      reload();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    } finally {
      setBusy(false);
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(key);
      setCopied(true);
    } catch {
      app.toast("복사하지 못했습니다. 키를 직접 선택해 복사하세요.", "bad");
    }
  };
  const state = !v.linked ? ["연결 안 됨", ""] : v.online ? ["연결됨", "ok"] : v.seen ? ["연락 끊김", "bad"] : [`${name} 기다리는 중`, "warn"];

  return (
    <Panel title={name} icon={icon} actions={<span className={`tag ${state[1]}`}>{state[0]}</span>}>
      <div className="stack">
        {v.linked && v.seen && <div className="row between small"><span>{v.seen.host || (v.seen.port ? `127.0.0.1:${v.seen.port}` : name)}</span><span className="muted">마지막 연락 {ago(v.seen.at)}</span></div>}
        {key && (
          <div className="callout warn stack">
            <b>지금만 보입니다. {paste}에 붙여 넣으세요.</b>
            <div className="row">
              <input className="grow mono" readOnly value={key} aria-label={`${name} 연결 키`} onFocus={(e) => e.target.select()} />
              <button className="btn primary" onClick={copy}>{copied ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}{copied ? "복사됨" : "복사"}</button>
            </div>
          </div>
        )}
        {sure ? (
          <div className="callout warn row between">
            <span>{sure === "key" ? `새 키를 넣을 때까지 ${name} 연결이 끊깁니다.` : off}</span>
            <span className="row"><button className="btn small" onClick={() => setSure("")}>취소</button>
              <button className="btn small danger" disabled={busy} onClick={() => run(sure)}>{sure === "key" ? "새로 만들기" : "해제"}</button></span>
          </div>
        ) : (
          <div className="row">
            <button className={`btn ${v.linked ? "" : "primary"}`} disabled={busy} onClick={() => (v.linked ? setSure("key") : run("key"))}><KeyRound size={16} aria-hidden="true" />{v.linked ? "새 키 만들기" : "연결 키 만들기"}</button>
            {v.linked && <button className="btn ghost" disabled={busy} onClick={() => setSure("remove")}><Unplug size={16} aria-hidden="true" />해제</button>}
          </div>
        )}
      </div>
    </Panel>
  );
}
