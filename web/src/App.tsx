import { useCallback, useEffect, useState } from "react";
import {
  BookOpen, Crown, Gamepad2, Headset, LayoutGrid, ListChecks, LogOut, Moon, Plus, ScrollText, SlidersHorizontal, Sun, Swords, Trophy, Award,
} from "lucide-react";
import { api, ApiError, Json, Meta, Person } from "./api";
import { go, useRoute } from "./route";
import { AppCtx, Avatar, Loading, useToasts, XpBar } from "./ui";
import { EmployeeHome, Guides, NewQuest } from "./employee";
import { Board, Leaderboard, Progress } from "./tech";
import { AllQuests, Control, Policy } from "./admin";
import { QuestPage } from "./quest";

const MODES = {
  employee: { name: "의뢰인 모드", sub: "IT 문제 접수", icon: Gamepad2, home: "home" },
  tech: { name: "기사 모드", sub: "퀘스트 처리", icon: Headset, home: "board" },
  admin: { name: "길드 마스터 모드", sub: "AI 배정 관제", icon: Crown, home: "control" },
} as const;

type Nav = { to: string; label: string; icon: typeof Plus; count?: number };
function navFor(role: Person["role"]): Nav[] {
  if (role === "employee")
    return [
      { to: "home", label: "내 의뢰", icon: ScrollText },
      { to: "new", label: "새 퀘스트", icon: Plus },
      { to: "guides", label: "공략집", icon: BookOpen },
      { to: "ranking", label: "명예의 전당", icon: Trophy },
    ];
  if (role === "tech")
    return [
      { to: "board", label: "퀘스트 보드", icon: Swords },
      { to: "progress", label: "성장·업적", icon: Award },
      { to: "guides", label: "공략집", icon: BookOpen },
      { to: "ranking", label: "명예의 전당", icon: Trophy },
    ];
  return [
    { to: "control", label: "관제실", icon: LayoutGrid },
    { to: "policy", label: "배정 정책", icon: SlidersHorizontal },
    { to: "all", label: "전체 퀘스트", icon: ListChecks },
    { to: "ranking", label: "명예의 전당", icon: Trophy },
  ];
}

function useTheme(): [string, () => void] {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "dark");
  const flip = () => {
    const t = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    localStorage.setItem("itoc-theme", t);
    setTheme(t);
  };
  return [theme, flip];
}

export default function App() {
  const [session, setSession] = useState<Json>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [tick, setTick] = useState(0);
  const { toast, view: toasts } = useToasts();
  const route = useRoute();
  const [theme, flip] = useTheme();

  const load = useCallback(async () => {
    try {
      const [s, m] = await Promise.all([api.get("/api/session"), api.get("/api/meta")]);
      setSession(s);
      setMeta(m);
      setError(null);
    } catch (e) {
      setError(e as ApiError);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const refreshMe = useCallback(async () => {
    const s = await api.get("/api/session");
    setSession(s);
  }, []);

  if (error) return <Locked error={error} />;
  if (!session || !meta) return <div className="select-screen"><Loading /></div>;
  const me: Person | null = session.me;

  const pick = async (id: number) => {
    const r = await api.post("/api/session/persona", { user_id: id });
    setSession({ ...session, me: r.me });
    go(MODES[r.me.role as Person["role"]].home);
  };

  if (!me || route[0] === "select") return <Select people={session.people} pick={pick} theme={theme} flip={flip} />;

  const mode = MODES[me.role];
  const nav = navFor(me.role);
  const here = route[0] || mode.home;
  const allowed: Record<string, Person["role"][]> = {
    home: ["employee"], new: ["employee"], board: ["tech"], progress: ["tech"], control: ["admin"], policy: ["admin"], all: ["admin"],
    guides: ["employee", "tech", "admin"], ranking: ["employee", "tech", "admin"], quest: ["employee", "tech", "admin"],
  };
  const page = allowed[here]?.includes(me.role) ? here : mode.home;

  let body;
  switch (page) {
    case "home": body = <EmployeeHome />; break;
    case "new": body = <NewQuest />; break;
    case "guides": body = <Guides />; break;
    case "board": body = <Board />; break;
    case "progress": body = <Progress />; break;
    case "ranking": body = <Leaderboard />; break;
    case "control": body = <Control />; break;
    case "policy": body = <Policy />; break;
    case "all": body = <AllQuests />; break;
    case "quest": body = <QuestPage id={Number(route[1])} />; break;
  }
  const label = page === "quest" ? "퀘스트" : nav.find((n) => n.to === page)?.label || "";
  const ModeIcon = mode.icon;

  return (
    <AppCtx.Provider value={{ me, meta, toast, refreshMe, tick, bump: () => setTick((t) => t + 1) }}>
      <div className="shell" data-role={me.role}>
        <aside className="rail">
          <div className="brand">
            <span className="mark" aria-hidden="true">IT</span>
            <div><b>ITOC</b><small>IT 지원 퀘스트 센터</small></div>
          </div>
          <div className="mode"><b><ModeIcon size={14} aria-hidden="true" /> {mode.name}</b>{mode.sub}</div>
          <nav className="nav" aria-label="주 메뉴">
            {nav.map((n) => (
              <a key={n.to} href={`#/${n.to}`} aria-current={page === n.to ? "page" : undefined}>
                <n.icon size={18} aria-hidden="true" />{n.label}
              </a>
            ))}
          </nav>
          <div className="foot">
            <div className="rail-player">
              <Avatar p={me} />
              <div className="stack tight grow">
                <b className="small">{me.name}</b>
                {me.role === "admin" ? <span className="lv">{me.level_title}</span> : <>
                  <span className="lv">Lv.{me.level} {me.level_title}</span>
                  <XpBar p={me} />
                </>}
              </div>
            </div>
            <a className="btn small" href="#/select"><LogOut size={14} aria-hidden="true" />모드·사람 바꾸기</a>
          </div>
        </aside>
        <div className="main">
          <header className="hud">
            <span className="mark-sm" aria-hidden="true">IT</span>
            <span className="crumb">{label}<small className="hide-sm">{mode.name}</small></span>
            <div className="player">
              {me.role === "tech" && <ShiftToggle me={me} refresh={refreshMe} toast={toast} bump={() => setTick((t) => t + 1)} />}
              <button className="icon-btn" onClick={flip} aria-label={theme === "dark" ? "밝은 테마" : "어두운 테마"}>
                {theme === "dark" ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
              </button>
              <a className="hud-me" href="#/select" aria-label="모드·사람 바꾸기">
                <Avatar p={me} size="sm" />
                <span className="who"><b>{me.name}</b><span className="lv">{me.role === "admin" ? me.level_title : `Lv.${me.level}`}</span></span>
              </a>
            </div>
          </header>
          <main className="page" key={page + (route[1] || "")}>{body}</main>
        </div>
        <nav className="tabbar" aria-label="주 메뉴">
          {nav.map((n) => (
            <a key={n.to} href={`#/${n.to}`} aria-current={page === n.to ? "page" : undefined}>
              <n.icon size={20} aria-hidden="true" />{n.label}
            </a>
          ))}
        </nav>
      </div>
      {toasts}
    </AppCtx.Provider>
  );
}

function ShiftToggle({ me, refresh, toast, bump }: { me: Person; refresh: () => Promise<void>; toast: (t: string, k?: "ok" | "bad") => void; bump: () => void }) {
  const set = async (on: boolean) => {
    try {
      await api.patch(`/api/techs/${me.id}`, { on_shift: on });
      await refresh();
      bump();
      toast(on ? "근무를 시작했습니다. AI가 퀘스트를 보냅니다." : "근무를 마쳤습니다. 시작 전 퀘스트는 동료에게 넘어갑니다.");
    } catch (e) {
      toast((e as Error).message, "bad");
    }
  };
  return (
    <label className="switch small shift">
      <input type="checkbox" checked={!!me.on_shift} onChange={(e) => set(e.target.checked)} aria-label="근무 중" />
      <span className="hide-sm">{me.on_shift ? "근무 중" : "근무 외"}</span>
    </label>
  );
}

function Select({ people, pick, theme, flip }: { people: Person[]; pick: (id: number) => void; theme: string; flip: () => void }) {
  const groups: [Person["role"], string][] = [
    ["employee", "컴퓨터나 계정 문제를 퀘스트로 올리고, 해결을 확인합니다."],
    ["tech", "AI가 배정한 퀘스트를 처리하고 경험치와 업적을 모읍니다."],
    ["admin", "AI의 판정과 배정을 지켜보고, 바꾸고, 규칙을 정합니다."],
  ];
  return (
    <div className="select-screen">
      <div className="select-box fx-rise">
        <div className="row between">
          <div className="brand">
            <span className="mark" aria-hidden="true">IT</span>
            <div><b>ITOC</b><small>IT 지원 퀘스트 센터</small></div>
          </div>
          <button className="icon-btn" onClick={flip} aria-label={theme === "dark" ? "밝은 테마" : "어두운 테마"}>
            {theme === "dark" ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
          </button>
        </div>
        <div className="stack tight">
          <span className="eyebrow">SELECT MODE</span>
          <h1>어떤 역할로 들어갈까요?</h1>
          <p className="muted">시연용 가상 스튜디오입니다. 사람을 고르면 그 사람의 권한으로 서버가 판단합니다.</p>
        </div>
        <div className="roles">
          {groups.map(([role, text]) => {
            const M = MODES[role];
            return (
              <section className={`panel role role-${role}`} key={role}>
                <h2><M.icon size={22} aria-hidden="true" />{M.name}</h2>
                <p>{text}</p>
                <div className="people">
                  {people.filter((p) => p.role === role).map((p) => (
                    <button className="person" key={p.id} onClick={() => pick(p.id)}>
                      <Avatar p={p} />
                      <span><b>{p.name}</b><small>{p.dept} · {p.title}</small></span>
                      <span className="lv">{role === "admin" ? "GM" : `Lv.${p.level}`}</span>
                    </button>
                  ))}
                </div>
              </section>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function Locked({ error }: { error: ApiError }) {
  return (
    <div className="select-screen">
      <section className="panel glow role locked-box">
        <span className="eyebrow">ITOC</span>
        <h1>{error.locked ? "입장 토큰이 필요합니다" : "서버에 연결할 수 없습니다"}</h1>
        <p className="muted">{error.locked ? "터미널에서 ./run.sh 가 출력한 입장 주소로 다시 열어 주세요. 주소는 실행할 때마다 바뀝니다." : error.message}</p>
      </section>
    </div>
  );
}
