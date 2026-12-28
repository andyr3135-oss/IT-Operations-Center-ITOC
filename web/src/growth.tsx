import { useEffect, useRef, useState } from "react";
import { Award, BookOpen, Check, Clock, Compass, Layers, LucideIcon, Siren, Smile, Target, Users, Wrench } from "lucide-react";
import { api, Json, Meta, Person } from "./api";
import { Fill, Panel, useApp } from "./ui";

const ICONS: Record<string, LucideIcon> = {
  solve: Check, ontime: Clock, urgent: Siren, broad: Compass, expert: Target, trusted: Smile, outage: Users, guide: BookOpen,
};
const day = (iso: string) => new Date(iso).toLocaleDateString("ko-KR", { year: "numeric", month: "numeric", day: "numeric" });
/** Same rule as career.py: level n begins at 50 × (n − 1)² points. */
export const levelOf = (points: number) => Math.floor(Math.sqrt(Math.max(points, 0) / 50)) + 1;

export function Level({ n }: { n: number }) {
  return <span className="lv" data-growth aria-label={`레벨 ${n}`}>Lv.{n}</span>;
}

function Steps({ n }: { n: number }) {
  return <span className="steps" aria-hidden="true">{[1, 2, 3, 4, 5].map((i) => <i key={i} className={i <= n ? "on" : ""} />)}</span>;
}

/** The engineer's own level, skills and badges. Nobody else's numbers are here. */
export function GrowthPanels({ g }: { g: Json }) {
  const { meta } = useApp();
  const earned = g.badges.filter((b: Json) => b.tier).length;
  return (
    <div className="growth" data-growth>
      <section className="panel level">
        <div className="level-no"><small>레벨</small><b>{g.level}</b></div>
        <div className="stack tight grow">
          <div className="row between small"><span>다음 레벨까지 <b>{g.need - g.have}점</b></span><span className="mono muted">{g.have}/{g.need}</span></div>
          <div className="meter" role="progressbar" aria-label="다음 레벨 진행" aria-valuemin={0} aria-valuemax={g.need} aria-valuenow={g.have}><Fill pct={(g.have / g.need) * 100} /></div>
          <div className="row between">
            <span className={`tag ${g.urgent_left ? "" : "ok"}`}>{g.urgent_left ? `P1 긴급 요청 담당까지 ${g.urgent_left}점` : "P1 긴급 요청 담당 가능"}</span>
            <details className="rule">
              <summary>계산 기준</summary>
              <p className="small muted">
                요청이 완료되면 {["S", "A", "B", "C"].map((r) => `${meta.codes[r]} ${meta.points[r]}점`).join(" · ")}이 레벨과 그 분야의 역량에 더해집니다.
                완료된 요청이 다시 열리면 점수를 빼고, 다시 완료되면 돌려줍니다. 장애 한 번은 요청이 여러 건이어도 한 건입니다.
              </p>
            </details>
          </div>
        </div>
      </section>
      <Panel title="분야별 역량" icon={<Layers size={18} aria-hidden="true" />}>
        <ul className="skills">
          {g.skills.map((s: Json) => (
            <li key={s.category} className={s.step ? "" : "off"}>
              <div className="row between"><b>{s.label}</b><span className="small">{meta.skill_steps[s.step]}</span></div>
              <Steps n={s.step} />
              <small className="muted">{s.step === 0 ? "맡지 않는 분야" : s.need ? `다음 단계까지 ${s.need - s.have}점` : "가장 높은 단계"}</small>
            </li>
          ))}
        </ul>
      </Panel>
      <Panel title={<>배지<span className="count">{earned}/{g.badges.length}</span></>} icon={<Award size={18} aria-hidden="true" />}>
        <ul className="badges">
          {g.badges.map((b: Json) => {
            const Icon = ICONS[b.id] || Award;
            return (
              <li key={b.id} className={b.tier ? `earned t${b.tier}` : ""}>
                <span className="medal"><Icon size={20} aria-hidden="true" /></span>
                <span>
                  <span className="row badge-name"><b>{b.name}</b>{b.tier > 0 && <span className="tier">{meta.tiers[b.tier - 1]}</span>}</span>
                  <small>{b.what}</small>
                  <span className="to-next">
                    <small>{b.next ? <>{meta.tiers[b.tier]}까지 <b>{b.next - b.have}{b.unit}</b></> : "최고 등급"}</small>
                    <small className="when">{b.next ? `${b.have}/${b.next}` : `${b.have}${b.unit}`}</small>
                  </span>
                  {b.next && <span className="meter" aria-hidden="true"><Fill pct={(b.have / b.next) * 100} /></span>}
                  {b.earned && <small>{day(b.earned)} 받음</small>}
                </span>
              </li>
            );
          })}
        </ul>
        <details className="rule tiers">
          <summary>등급 기준</summary>
          <div className="scroll-x" tabIndex={0} role="region" aria-label="등급 기준">
            <table>
              <thead><tr><th>배지</th>{meta.tiers.map((t) => <th key={t}>{t}</th>)}</tr></thead>
              <tbody>
                {g.badges.map((b: Json) => <tr key={b.id}><th scope="row">{b.name}</th>{b.goals.map((n: number, i: number) => <td key={i} className={i < b.tier ? "got" : ""}>{n}{b.unit}</td>)}</tr>)}
              </tbody>
            </table>
          </div>
        </details>
      </Panel>
    </div>
  );
}

/** The level beside the engineer's name, and one short notice when something went up. */
export function useGrowth(me: Person | null | undefined, meta: Meta | null, tick: number, toast: (t: string) => void) {
  const [level, setLevel] = useState<number | null>(null);
  const say = useRef(toast);
  say.current = toast;
  const id = me?.role === "tech" ? me.id : null;
  useEffect(() => {
    setLevel(null);
    if (!id || !meta) return;
    let gone = false;
    const check = async () => {
      if (document.hidden) return;
      const g: Json = await api.get("/api/me/growth").catch(() => null);
      if (!g || gone) return;
      setLevel(g.level);
      const key = `itoc-growth-${id}`;
      let old: Json = null;
      try { old = JSON.parse(localStorage.getItem(key) || "null"); } catch { /* start again */ }
      localStorage.setItem(key, JSON.stringify(g));
      if (!old) return;
      const news = [
        ...(g.level > old.level ? [`레벨 ${g.level}이 되었습니다.`.replace(/([2459])이 되/, "$1가 되")] : []),
        ...Object.keys(g.skills).filter((c) => g.skills[c] > (old.skills?.[c] ?? 9)).map((c) => `${meta.categories[c]} 역량이 ‘${meta.skill_steps[g.skills[c]]}’ 단계로 올랐습니다.`),
        ...Object.keys(g.badges).filter((b) => g.badges[b] > (old.badges?.[b] ?? 9)).map((b) => `‘${meta.badges[b]}’ 배지 ${meta.tiers[g.badges[b] - 1]}를 받았습니다.`),
      ];
      if (news.length) say.current(news.slice(0, 3).join(" ") + (news.length > 3 ? ` 외 ${news.length - 3}건` : ""));
    };
    check();
    const t = setInterval(check, 15000);
    return () => { gone = true; clearInterval(t); };
  }, [id, meta, tick]);
  return level;
}

/** Register an engineer, or correct what one brought along. */
export function TechForm({ who, done }: { who: Json | null; done: () => void }) {
  const app = useApp();
  const { meta } = app;
  const cats = Object.keys(meta.categories);
  const [name, setName] = useState("");
  const [title, setTitle] = useState("");
  const [skills, setSkills] = useState<Record<string, number>>(() => who?.start ?? Object.fromEntries(cats.map((c) => [c, 1])));
  const [busy, setBusy] = useState(false);
  const sum = (s: Record<string, number>) => cats.reduce((n, c) => n + meta.start_points[s[c] ?? 0], 0);
  const level = levelOf(who ? who.points - sum(who.start) + sum(skills) : sum(skills));
  const save = async () => {
    setBusy(true);
    try {
      if (who) await api.patch(`/api/techs/${who.id}`, { skills });
      else await api.post("/api/techs", { name, title, skills });
      await app.refreshMe();
      app.toast(who ? "시작 역량을 저장했습니다." : `${name.trim()} 님을 담당자로 등록했습니다.`);
      app.bump();
      done();
    } catch (e) {
      app.toast((e as Error).message, "bad");
      setBusy(false);
    }
  };
  return (
    <Panel title={who ? `${who.name} · 시작 역량` : "담당자 등록"} icon={<Wrench size={18} aria-hidden="true" />} className="glow">
      <form className="stack" data-growth onSubmit={(e) => { e.preventDefault(); save(); }}>
        {!who && (
          <div className="tech-who">
            <label className="field">이름<input value={name} onChange={(e) => setName(e.target.value)} maxLength={20} autoFocus /></label>
            <label className="field">직함<input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={40} placeholder="IT 엔지니어" /></label>
          </div>
        )}
        <div className="tech-skills">
          {cats.map((c) => (
            <label className="field" key={c}>{meta.categories[c]}
              <select value={skills[c] ?? 0} onChange={(e) => setSkills({ ...skills, [c]: Number(e.target.value) })}>
                {meta.skill_steps.map((s, i) => <option key={s} value={i}>{s}</option>)}
              </select>
            </label>
          ))}
        </div>
        <div className="row between">
          <span>{who ? "저장 후 레벨" : "시작 레벨"} <b className="mono" data-testid="start-level">{level}</b></span>
          <span className="row">
            <button type="button" className="btn ghost" onClick={done}>취소</button>
            <button className="btn primary" disabled={busy || (!who && name.trim().length < 2)}>{who ? "저장" : "등록"}</button>
          </span>
        </div>
      </form>
    </Panel>
  );
}
