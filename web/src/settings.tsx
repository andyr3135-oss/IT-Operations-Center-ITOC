import { ReactNode, useState } from "react";
import { BrainCircuit, CalendarOff, Gauge, Plus, SlidersHorizontal, Timer as Clock, X } from "lucide-react";
import { api, Json } from "./api";
import { DutyPlan } from "./duty";
import { LinkPage } from "./link";
import { NotifyPage } from "./notify";
import { ago, Decision, Empty, Fill, Loading, Panel, Prio, useApp, useLoad, tno } from "./ui";

const TABS: [string, string][] = [["assign", "배정"], ["auto", "자동 처리"], ["holidays", "휴무일"], ["duty", "당직"], ["alerts", "알림"], ["link", "연결"]];

/** Everything an admin sets up, one tab per subject. */
export function Settings({ tab }: { tab?: string }) {
  const here = TABS.some(([k]) => k === tab) ? tab : "assign";
  return here === "assign" ? <Assign /> : here === "auto" ? <Auto />
    : <><Head here={here!} />{here === "holidays" ? <Holidays /> : here === "duty" ? <DutyPlan /> : here === "link" ? <LinkPage /> : <NotifyPage />}</>;
}

function Head({ here, children }: { here: string; children?: ReactNode }) {
  return (
    <>
      <div className={`pagehead${children ? " stay" : ""}`}><h1>설정</h1>{children && <div className="row">{children}</div>}</div>
      <nav className="subtabs" aria-label="설정 메뉴">
        {TABS.map(([k, label]) => <a key={k} href={`#/settings/${k}`} aria-current={k === here ? "page" : undefined}>{label}</a>)}
      </nav>
    </>
  );
}

/** A form over some of the saved settings; only those keys are sent back. */
function useSettings(keys: string[]) {
  const app = useApp();
  const [o, , err] = useLoad<Json>("overview", (sig) => api.get("/api/admin/overview", sig), [app.tick]);
  // Only what the admin touched is kept here, so fresh data arriving late
  // (the page first shows cached values) can never undo an edit.
  const [edits, setEdits] = useState<Json>({});
  const saved = o && Object.fromEntries(keys.map((k) => [k, o.settings[k]]));
  const s: Json = saved && { ...saved, ...edits };
  const same = (k: string, v: unknown) => JSON.stringify(v) === JSON.stringify(saved![k]);
  const setS = (next: Json) => setEdits(Object.fromEntries(keys.filter((k) => !same(k, next[k])).map((k) => [k, next[k]])));
  const dirty = !!saved && keys.some((k) => k in edits && !same(k, edits[k]));
  const save = async () => {
    try {
      await api.patch("/api/admin/settings", edits);
      app.toast("설정을 저장했습니다. 새 요청부터 적용됩니다.");
      app.bump();
    } catch (e) {
      app.toast((e as Error).message, "bad");
    }
  };
  const buttons = (
    <>
      <button className="btn" disabled={!dirty} onClick={() => setEdits({})}>되돌리기</button>
      <button className="btn primary" disabled={!dirty} onClick={save}>저장</button>
    </>
  );
  return { app, meta: app.meta, o, s, setS, err, buttons };
}

function Assign() {
  const { meta, o, s, setS, err, buttons } = useSettings(["policies", "review_ranks", "threshold", "reassign_off_shift", "weights"]);
  if (!o || !s) return <Loading err={err} />;
  const total = Object.values(s.weights as Record<string, number>).reduce((a, b) => a + b, 0) || 1;
  const acc = o.accuracy;
  return (
    <>
      <Head here="assign">{buttons}</Head>
      <div className="split">
        <div className="stack">
        <Panel title="분야별 권한" icon={<SlidersHorizontal size={18} aria-hidden="true" />}>
          <div className="matrix" role="table" aria-label="분야별 배정 정책">
            <span className="h" />
            {Object.entries(meta.policies).map(([k, v]) => <span className="h" key={k}>{v}</span>)}
            {Object.entries(meta.categories).map(([cat, label]) => (
              <div className="matrix-row" key={cat} role="radiogroup" aria-label={label}>
                <span className="small">{label}</span>
                {Object.keys(meta.policies).map((p) => (
                  <label key={p}>
                    <input type="radio" name={`p-${cat}`} checked={s.policies[cat] === p}
                      onChange={() => setS({ ...s, policies: { ...s.policies, [cat]: p } })} />
                    {p === "auto" ? "자동" : p === "review" ? "승인" : "직접"}
                  </label>
                ))}
              </div>
            ))}
          </div>
          <div className="stack tight gap-top">
            <span className="tag warn">항상 승인</span>
            <div className="chips">
              {Object.keys(meta.ranks).map((r) => (
                <label key={r} className={`chip-check${s.review_ranks.includes(r) ? " on" : ""}`}>
                  <input type="checkbox" checked={s.review_ranks.includes(r)}
                    onChange={(e) => setS({ ...s, review_ranks: e.target.checked ? [...s.review_ranks, r] : s.review_ranks.filter((x: string) => x !== r) })} />
                  <Prio r={r} /> {meta.ranks[r]} · {meta.hints[r]}
                </label>
              ))}
            </div>
            {!s.review_ranks.includes("S") && <span className="tag bad">P1은 바로 배정</span>}
          </div>
        </Panel>
          <Panel title="자동 분류·배정 기록" icon={<BrainCircuit size={18} aria-hidden="true" />}>
            <div className="feed">
              {o.feed.length === 0 && <Empty>아직 배정 기록이 없습니다.</Empty>}
              {o.feed.map((f: Json, i: number) => (
                <a key={i} className="feeditem" href={`#/ticket/${f.ticket_id}`}>
                  <Prio r={f.rank} />
                  <div className="grow">
                    <div className="small"><b><span className="mono faint">{tno(f.ticket_id)}</span> {f.title}</b></div>
                    <div className="tiny muted">{f.text}</div>
                  </div>
                  <div className="stack tight end">
                    <Decision d={f.decision} />
                    <span className="tiny faint">{ago(f.at)} · {Math.round((f.confidence || 0) * 100)}%</span>
                  </div>
                </a>
              ))}
            </div>
          </Panel>
        </div>
        <div className="stack">
          <Panel title="확신도 기준" icon={<Gauge size={18} aria-hidden="true" />}>
            <div className="stack">
              <div className="row between"><span className="small muted">승인 대기 기준</span><b className="mono">{Math.round(s.threshold * 100)}%</b></div>
              <input type="range" min={0} max={0.95} step={0.05} value={s.threshold} aria-label="확신도 기준"
                onChange={(e) => setS({ ...s, threshold: Number(e.target.value) })} />
              <label className="switch small">
                <input type="checkbox" checked={s.reassign_off_shift} onChange={(e) => setS({ ...s, reassign_off_shift: e.target.checked })} />
                근무를 마친 담당자의 시작 전 요청은 다시 배정
              </label>
            </div>
          </Panel>
          <Panel title="담당자 점수 가중치">
            <div className="stack">
              {Object.entries(meta.factors).map(([k, label]) => (
                <div key={k} className="stack tight">
                  <div className="row between small"><span className="legend"><i className={`f-${k}`} />{label}</span><b className="mono">{Math.round((s.weights[k] / total) * 100)}%</b></div>
                  <input type="range" min={0} max={1} step={0.05} value={s.weights[k]} aria-label={`${label} 가중치`}
                    onChange={(e) => setS({ ...s, weights: { ...s.weights, [k]: Number(e.target.value) } })} />
                </div>
              ))}
              <div className="factors big" aria-hidden="true">
                {Object.keys(meta.factors).map((k) => <Fill key={k} pct={(s.weights[k] / total) * 100} className={`f-${k}`} />)}
              </div>
              <button className="btn small ghost" onClick={() => setS({ ...s, weights: { ...meta.default_weights } })}>기본값</button>
            </div>
          </Panel>
          <Panel title="배정 방식 점검" icon={<Gauge size={18} aria-hidden="true" />}>
            <div className="stack">
              <div className="bars">
                {[
                  ["자동 배정", acc.by.ai || 0, "var(--ai)"],
                  ["승인 후 배정", acc.by.admin_approved || 0, "var(--primary)"],
                  ["관리자 지정", acc.by.admin || 0, "var(--warn)"],
                  ["담당자 직접", acc.by.self || 0, "var(--ok)"],
                  ["장애 묶음", acc.by.incident || 0, "var(--signal)"],
                ].map(([label, n, c]) => {
                  const total = Object.values(acc.by as Record<string, number>).reduce((a, b) => a + b, 0) || 1;
                  return (
                    <div className="bar" key={label as string}>
                      <span className="small">{label}</span>
                      <span className="rail2"><i ref={(el) => { if (el) { el.style.width = `${((n as number) / total) * 100}%`; el.style.background = c as string; } }} /></span>
                      <span className="v">{n}</span>
                    </div>
                  );
                })}
              </div>
              <div className="row small"><span className="tag">배정 변경 {acc.overrides}</span><span className="tag">분야 수정 {acc.corrections}</span><span className="tag">학습 사례 {o.model.seed + (o.model.closed || 0) + (o.model.correction || 0)}</span></div>
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}

function Auto() {
  const { meta, o, s, setS, err, buttons } = useSettings(["confirm_days", "hold_days", "reopen_days", "incident_min", "incident_minutes", "draft_min", "draft_auto"]);
  if (!o || !s) return <Loading err={err} />;
  return (
    <>
      <Head here="auto">{buttons}</Head>
      <Panel className="form-width" title="자동 처리" icon={<Clock size={18} aria-hidden="true" />} actions={<span className="tag">평일 {meta.work_hours}</span>}>
            <div className="stack rules">
              {([
                ["confirm_days", "해결 보고 후 확인이 없으면 자동 완료", "근무일", 1, 10],
                ["hold_days", "보류 중 답이 없으면 자동 완료", "근무일", 1, 20],
                ["reopen_days", "완료 후 다시 열 수 있는 기간", "일", 0, 90],
                ["incident_min", "같은 장애로 제안할 비슷한 요청", "건", 2, 20],
                ["incident_minutes", "비슷한 요청을 모아 보는 시간", "분", 5, 1440],
                ["draft_min", "가이드 초안을 만들 반복 횟수", "회", 2, 20],
              ] as [string, string, string, number, number][]).map(([k, label, unit, min, max]) => (
                <label key={k} className="row between small">{label}
                  <span className="row"><input type="number" min={min} max={max} value={Number.isNaN(s[k]) ? "" : s[k]} onChange={(e) => setS({ ...s, [k]: e.target.valueAsNumber })} />{unit}</span>
                </label>
              ))}
              <label className="switch small">
                <input type="checkbox" checked={s.draft_auto} onChange={(e) => setS({ ...s, draft_auto: e.target.checked })} />
                매주 반복 문제로 가이드 초안 만들기
              </label>
            </div>
          </Panel>
    </>
  );
}

const dayLabel = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric", weekday: "short" });

/** Days off stop the automatic-completion clock. Saved at once, apart from the policy form. */
function Holidays() {
  const app = useApp();
  const [d, reload, err] = useLoad<{ items: { day: string; name: string }[] }>("holidays", (sig) => api.get("/api/holidays", sig), [app.tick]);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (p: Promise<Json>, msg: (r: Json) => string) => {
    setBusy(true);
    try {
      app.toast(msg(await p));
      reload();
      return true;
    } catch (e) {
      app.toast((e as Error).message, "bad");
      return false;
    } finally {
      setBusy(false);
    }
  };
  return (
    <Panel className="form-width" title="휴무일" icon={<CalendarOff size={18} aria-hidden="true" />}>
      <div className="stack">
        <form className="holiday-form" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(api.post("/api/holidays", { first, last: last || null, name }),
            (r) => (r.moved ? `휴무일을 등록하고 열린 요청 ${r.moved}건의 기한을 늘렸습니다.` : "휴무일을 등록했습니다."))) { setFirst(""); setLast(""); setName(""); }
        }}>
          <label className="field">시작일<input type="date" value={first} onChange={(e) => setFirst(e.target.value)} required /></label>
          <label className="field">종료일 (여러 날일 때)<input type="date" value={last} min={first || undefined} onChange={(e) => setLast(e.target.value)} /></label>
          <label className="field">이름<input value={name} onChange={(e) => setName(e.target.value)} maxLength={40} placeholder="예: 성탄절" /></label>
          <button className="btn primary" disabled={busy || !first || !name.trim()}><Plus size={16} aria-hidden="true" />등록</button>
        </form>
        {!d ? <Loading err={err} /> : d.items.length === 0 ? <Empty>등록된 휴무일이 없습니다.</Empty> : (
          <ul className="members holidays" aria-label="등록된 휴무일">
            {d.items.map((h) => (
              <li className="member" key={h.day}>
                <span className="holiday"><b>{dayLabel(h.day)}</b><span className="muted">{h.name}</span></span>
                <button className="icon-btn" disabled={busy} aria-label={`${dayLabel(h.day)} ${h.name} 삭제`}
                  onClick={() => run(api.post(`/api/holidays/${h.day}/remove`), () => "휴무일을 지웠습니다. 이미 정해진 기한은 그대로입니다.")}><X size={14} aria-hidden="true" /></button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}
