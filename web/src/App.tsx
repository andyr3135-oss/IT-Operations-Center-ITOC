import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  BarChart3, BookOpen, ClipboardList, Headset, Inbox, LayoutGrid, ListChecks, LogOut, MessagesSquare, Moon, Plus, ShieldCheck, SlidersHorizontal, Sun, User, Users,
} from "lucide-react";
import { api, ApiError, Json, linkState, Meta, Person } from "./api";
import { go, useRoute } from "./route";
import { AppCtx, Avatar, Guard, Loading, useToasts, clearLoadCache } from "./ui";
import { EmployeeHome, NewRequest } from "./employee";
import { Guides } from "./guides";
import { Board, MyStats, Team } from "./tech";
import { AllTickets, Control } from "./admin";
import { Settings } from "./settings";
import { TicketPage } from "./ticket";
import { IncidentPage } from "./incidents";
import { TeamChat } from "./chat";
import { Level, useGrowth } from "./growth";
import { AiBack, AiGuide, AiIcon, AiSafety } from "./ai";

const MODES = {
  employee: { name: "사원", sub: "IT 지원 요청", icon: User, home: "home" },
  tech: { name: "IT 담당자", sub: "요청 처리", icon: Headset, home: "board" },
  admin: { name: "관리자", sub: "배정·운영 관리", icon: ShieldCheck, home: "control" },
} as const;

type Nav = { to: string; label: string; icon: typeof Plus; count?: number; countLabel?: string };
function navFor(role: Person["role"], guideTodo: number, aiTodo: number): Nav[] {
  if (role === "employee")
    return [
      { to: "home", label: "내 요청", icon: Inbox },
      { to: "new", label: "요청 접수", icon: Plus },
      { to: "guides", label: "해결 가이드", icon: BookOpen },
      { to: "ai", label: "AI 사용", icon: AiIcon },
    ];
  if (role === "tech")
    return [
      { to: "board", label: "업무 보드", icon: ClipboardList },
      { to: "stats", label: "내 성장", icon: BarChart3 },
      { to: "guides", label: "해결 가이드", icon: BookOpen, count: guideTodo, countLabel: "반려된 제안" },
      { to: "ai", label: "AI 사용", icon: AiIcon },
    ];
  return [
    { to: "control", label: "운영 현황", icon: LayoutGrid },
    { to: "all", label: "전체 요청", icon: ListChecks },
    { to: "team", label: "담당자 현황", icon: Users },
    { to: "guides", label: "해결 가이드", icon: BookOpen, count: guideTodo, countLabel: "승인 대기" },
    { to: "safe", label: "AI 보안", icon: AiIcon, count: aiTodo, countLabel: "스킬 승인 대기" },
    { to: "settings", label: "설정", icon: SlidersHorizontal },
  ];
}

function useTheme(): [string, (t: string) => void] {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "light");
  const choose = (t: string) => {
    document.documentElement.dataset.theme = t;
    localStorage.setItem("itoc-theme", t);
    setTheme(t);
  };
  return [theme, choose];
}

/* Same mark, name and theme switch as LAC, TAC and Data Studio. */
function Lockup() {
  return (
    <>
      <img src="/icon.svg" width={48} height={48} alt="" />
      <span><b>PIOC</b><small>IT Operations Center</small></span>
    </>
  );
}

function ThemePicker({ theme, choose }: { theme: string; choose: (t: string) => void }) {
  return (
    <div className="theme-picker" role="group" aria-label="화면 테마">
      <button data-theme-choice="light" aria-label="라이트 테마" title="라이트 테마" aria-pressed={theme !== "dark"} onClick={() => choose("light")}>
        <Sun size={17} aria-hidden="true" />
      </button>
      <button data-theme-choice="dark" aria-label="다크 테마" title="다크 테마" aria-pressed={theme === "dark"} onClick={() => choose("dark")}>
        <Moon size={17} aria-hidden="true" />
      </button>
    </div>
  );
}

export default function App() {
  const [session, setSession] = useState<Json>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [tick, setTick] = useState(0);
  const [unread, setUnread] = useState(0);
  const [guideTodo, setGuideTodo] = useState(0);
  const [aiTodo, setAiTodo] = useState(0);
  const { toast, view: toasts } = useToasts();
  const route = useRoute();
  const [theme, choose] = useTheme();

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

  // Server gone: ask every 5 seconds, then load what is on screen again.
  const link = useSyncExternalStore(linkState.subscribe, linkState.get);
  const was = useRef(link);
  useEffect(() => {
    const back = was.current === "down" && link === "ok";
    was.current = link;
    if (back) { load(); setTick((t) => t + 1); }
    if (link !== "down") return;
    const t = setInterval(() => { if (!document.hidden) api.get("/api/session").catch(() => {}); }, 5000);
    return () => clearInterval(t);
  }, [link, load]);

  const refreshMe = useCallback(async () => {
    const s = await api.get("/api/session");
    setSession(s);
  }, []);

  // Unread team messages and guide proposals: a light 15-second check, paused in hidden tabs.
  const staff = session?.me && session.me.role !== "employee";
  useEffect(() => {
    setGuideTodo(0);
    if (!staff) return;
    const check = () => { if (!document.hidden) api.get("/api/chat/unread").then((d) => { setUnread(d.n); setGuideTodo(d.guides); setAiTodo(d.ai); }).catch(() => {}); };
    check();
    const t = setInterval(check, 15000);
    document.addEventListener("visibilitychange", check);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", check); };
  }, [staff, session?.me?.id]);
  useEffect(() => {
    if (staff && tick) api.get("/api/chat/unread").then((d) => { setGuideTodo(d.guides); setAiTodo(d.ai); }).catch(() => {});
  }, [tick]); // eslint-disable-line react-hooks/exhaustive-deps
  const level = useGrowth(session?.me, meta, tick, toast);
  const chatSeen = useCallback(() => setUnread(0), []);
  const [chatOpen, setChatOpen] = useState(false);
  const openChat = useCallback(() => setChatOpen(true), []);
  const closeChat = useCallback(() => setChatOpen(false), []);

  if (route[0] === "ai" && !session?.me) {   // the manual is for everyone, signed in or not
    document.title = "PIOC · AI 사용";
    return <div className="open-page"><div className="row between"><div className="brand"><Lockup /></div><div className="row"><AiBack /><ThemePicker theme={theme} choose={choose} /></div></div><Guard><AiGuide /></Guard></div>;
  }
  if (link === "locked") return <Locked error={new ApiError("", 401, true)} />;
  if (error) return <Locked error={error} />;
  if (!session || !meta) return <div className="select-screen"><Loading /></div>;
  const me: Person | null = session.me;

  const pick = async (id: number) => {
    const r = await api.post("/api/session/persona", { user_id: id });
    clearLoadCache();
    setSession({ ...session, me: r.me });
    go(MODES[r.me.role as Person["role"]].home);
  };

  if (!me || route[0] === "select") document.title = "PIOC · 사용자 선택";
  if (!me || route[0] === "select") return <Select people={session.people} pick={pick} theme={theme} choose={choose} />;

  const mode = MODES[me.role];
  const nav = navFor(me.role, guideTodo, aiTodo);
  const here = route[0] || mode.home;
  const allowed: Record<string, Person["role"][]> = {
    home: ["employee"], new: ["employee"], board: ["tech"], stats: ["tech"], control: ["admin"], settings: ["admin"], all: ["admin"],
    team: ["admin"], guides: ["employee", "tech", "admin"], ticket: ["employee", "tech", "admin"], incident: ["tech", "admin"],
    ai: ["employee", "tech", "admin"], safe: ["admin"],
  };
  const page = allowed[here]?.includes(me.role) ? here : mode.home;

  let body;
  switch (page) {
    case "home": body = <EmployeeHome />; break;
    case "new": body = <NewRequest />; break;
    case "guides": body = <Guides />; break;
    case "board": body = <Board />; break;
    case "ai": body = <AiGuide />; break;
    case "safe": body = <AiSafety tab={route[1]} part={route[2]} />; break;
    case "stats": body = <MyStats />; break;
    case "team": body = <Team />; break;
    case "control": body = <Control />; break;
    case "settings": body = <Settings tab={route[1]} />; break;
    case "all": body = <AllTickets />; break;
    case "incident": body = <IncidentPage id={Number(route[1])} />; break;
    case "ticket": body = <TicketPage id={Number(route[1])} />; break;
  }
  const label = page === "ticket" ? "요청 상세" : page === "incident" ? "장애" : page === "ai" ? "AI 사용" : nav.find((n) => n.to === page)?.label || "";
  document.title = `PIOC · ${label}`;
  const ModeIcon = mode.icon;

  return (
    <AppCtx.Provider value={{ me, meta, toast, refreshMe, tick, bump: () => setTick((t) => t + 1), unread, chatSeen, openChat, guideTodo }}>
      <div className="shell" data-role={me.role}>
        <header className="deskbar">
          <a className="brand" href={`#/${mode.home}`} aria-label="PIOC 처음 화면"><Lockup /></a>
          <span className="desk-role"><ModeIcon size={13} aria-hidden="true" />{mode.name}</span>
          <nav className="tabs" aria-label="주 메뉴">
            {nav.map((n) => (
              <a key={n.to} href={`#/${n.to}`} aria-current={page === n.to ? "page" : undefined}>
                <n.icon size={16} aria-hidden="true" />{n.label}
                {n.count ? <span className="count" aria-label={`${n.countLabel} ${n.count}`}>{n.count > 99 ? "99+" : n.count}</span> : null}
              </a>
            ))}
          </nav>
          <span className="crumb">{label}</span>
          <div className="player">
            {me.role === "tech" && <ShiftToggle me={me} refresh={refreshMe} toast={toast} bump={() => setTick((t) => t + 1)} />}
            <ThemePicker theme={theme} choose={choose} />
            <a className="hud-me" href="#/select" aria-label="사용자 바꾸기">
              <Avatar p={me} size="sm" />
              <b className="who">{me.name}</b>
              {level != null && <Level n={level} />}
              <LogOut size={15} aria-hidden="true" className="hide-sm" />
            </a>
          </div>
        </header>
        <main className="page" key={page + (route[1] || "")}>
          {link === "down" && <div className="callout bad" role="status"><b>서버에 연결할 수 없습니다. 다시 연결하고 있습니다.</b></div>}
          <Guard>{body}</Guard>
        </main>
        {me.role !== "employee" && (chatOpen ? <Guard onClose={closeChat}><TeamChat onClose={closeChat} /></Guard> : (
          <button className="chat-fab" onClick={openChat} aria-label={unread ? `팀 대화 · 읽지 않음 ${unread}` : "팀 대화"}>
            <MessagesSquare size={24} aria-hidden="true" />
            {unread > 0 && <span className="count">{unread > 99 ? "99+" : unread}</span>}
          </button>
        ))}
        <nav className="tabbar" aria-label="주 메뉴">
          {nav.map((n) => (
            <a key={n.to} href={`#/${n.to}`} aria-current={page === n.to ? "page" : undefined}>
              <n.icon size={20} aria-hidden="true" />{n.label}
              {n.count ? <span className="count" aria-label={`${n.countLabel} ${n.count}`}>{n.count > 99 ? "99+" : n.count}</span> : null}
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
      toast(on ? "근무를 시작했습니다. 새 요청이 배정됩니다." : "근무를 마쳤습니다. 시작 전 요청은 동료에게 넘어갑니다.");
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

function Select({ people, pick, theme, choose }: { people: Person[]; pick: (id: number) => void; theme: string; choose: (t: string) => void }) {
  const groups: Person["role"][] = ["employee", "tech", "admin"];
  return (
    <div className="select-screen">
      <div className="select-box fx-rise">
        <div className="row between">
          <div className="brand"><Lockup /></div>
          <ThemePicker theme={theme} choose={choose} />
        </div>
        <h1>사용자 선택</h1>
        <a className="open-link" href="#/ai"><AiIcon size={18} aria-hidden="true" />AI 사용 매뉴얼 · 사고 신고</a>
        <div className="roles">
          {groups.map((role) => {
            const M = MODES[role];
            return (
              <section className={`panel role role-${role}`} key={role}>
                <h2><M.icon size={22} aria-hidden="true" />{M.name}</h2>
                <div className="people">
                  {people.filter((p) => p.role === role).map((p) => (
                    <button className="person" key={p.id} onClick={() => pick(p.id)}>
                      <Avatar p={p} />
                      <span><b>{p.name}</b><small>{p.dept} · {p.title}</small></span>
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
        <span className="eyebrow">PIOC</span>
        <h1>{error.locked ? "입장 토큰이 필요합니다" : "서버에 연결할 수 없습니다"}</h1>
        <p className="muted">{error.locked ? "./run.sh 가 출력한 입장 주소로 열어 주세요." : error.message}</p>
        {error.locked && <a className="open-link" href="#/ai"><AiIcon size={18} aria-hidden="true" />AI 사용 매뉴얼 · 사고 신고</a>}
      </section>
    </div>
  );
}
