import { useState } from "react";
import { PhoneCall, Shuffle } from "lucide-react";
import { api, Json } from "./api";
import { Loading, Panel, useApp, useLoad } from "./ui";

interface Day { day: string; off: boolean; user_id: number | null }
interface Tech { id: number; name: string; stage: number; count: number; has_phone: boolean; ready: boolean }
interface Plan { items: Day[]; techs: Tech[] }

const at = (d: string) => new Date(`${d}T00:00:00`);
const short = (d: string) => at(d).toLocaleDateString("ko-KR", { month: "numeric", day: "numeric", weekday: "short" });

/** Who takes P1 outside office hours, four weeks ahead. Every change is saved at once. */
export function DutyPlan() {
  const app = useApp();
  const [d, reload, err] = useLoad<Plan>("duty", (sig) => api.get("/api/duty", sig), [app.tick]);
  const [picked, setPicked] = useState<number[] | null>(null);
  const [busy, setBusy] = useState(false);
  if (!d) return <Loading err={err} />;
  const pool = picked ?? d.techs.filter((t) => t.ready).map((t) => t.id);
  const run = async (p: Promise<Json>, msg: (r: Json) => string) => {
    setBusy(true);
    try {
      app.toast(msg(await p));
      reload();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    } finally {
      setBusy(false);
    }
  };
  const empty = d.items.filter((x) => !x.user_id).length;
  const silent = d.techs.filter((t) => t.count > 0 && !t.has_phone);
  return (
    <Panel title="당직표" icon={<PhoneCall size={18} aria-hidden="true" />}
      actions={<span className={`tag ${empty ? "warn" : "ok"}`}>{empty ? `빈 날 ${empty}일` : "모두 정함"}</span>}>
      <div className="stack">
        <div className="row between">
          <div className="chips" role="group" aria-label="당직을 맡을 담당자">
            {d.techs.map((t) => (
              <label key={t.id} className={`chip-check plain${pool.includes(t.id) ? " on" : ""}`}>
                <input type="checkbox" checked={pool.includes(t.id)}
                  onChange={(e) => setPicked(e.target.checked ? [...pool, t.id] : pool.filter((x) => x !== t.id))} />
                {t.name} <span className="mono">{t.count}일</span>
              </label>
            ))}
          </div>
          <div className="row">
            <button className="btn primary" disabled={busy || !empty || !pool.length}
              onClick={() => run(api.post("/api/duty/fill", { user_ids: pool }), (r) => `빈 날 ${r.filled}일을 채웠습니다.`)}>
              <Shuffle size={16} aria-hidden="true" />빈 날 채우기
            </button>
            <button className="btn ghost" disabled={busy || empty === d.items.length}
              onClick={() => confirm("오늘부터의 당직을 모두 비울까요?") && run(api.post("/api/duty/clear"), () => "당직표를 비웠습니다.")}>모두 비우기</button>
          </div>
        </div>
        {silent.length > 0 && (
          <a className="callout warn notify-warn" href="#/settings/alerts"><b>문자 받을 번호가 없는 당직자: {silent.map((t) => t.name).join(", ")}</b></a>
        )}
        <ol className="duty">
          {d.items.map((x, i) => (
            <li key={x.day} className={`${x.off ? "off" : ""}${x.user_id ? "" : " none"}${i === 0 ? " today" : ""}`}
              style={i === 0 ? { gridColumnStart: ((at(x.day).getDay() + 6) % 7) + 1 } : undefined}>
              <span className="when"><b>{short(x.day)}</b><span className="tag">{i === 0 ? "오늘" : x.off ? "종일" : "야간"}</span></span>
              <select value={x.user_id ?? ""} disabled={busy} aria-label={`${short(x.day)} 당직`}
                onChange={(e) => {
                  const id = e.target.value ? Number(e.target.value) : null;
                  run(api.post("/api/duty", { day: x.day, user_id: id }), () => `${short(x.day)} 당직을 ${id ? `${d.techs.find((t) => t.id === id)!.name}님으로 정했습니다.` : "비웠습니다."}`);
                }}>
                <option value="">없음</option>
                {d.techs.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </li>
          ))}
        </ol>
      </div>
    </Panel>
  );
}
