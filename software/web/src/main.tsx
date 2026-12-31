import "@fontsource-variable/golos-text";
import "@fontsource-variable/jetbrains-mono";
import "./styles.css";
import { BellOff, Bell, Bug, Clock, FolderOpen, Phone, Radio, SlidersHorizontal, X } from "lucide-react";
import { lazy, StrictMode, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, deliveryProblem, useBridge } from "./api";
import { Case } from "./case";
import { DebugPage } from "./debug";
import { HistoryPage } from "./history";
import { LaunchDialog } from "./launch";
import { PhonePage } from "./phone";
import { ProjectsPage } from "./projects";
import { SettingsPage } from "./settings";
import { unlockSound, useCallSounds } from "./sound";
import { StationPage } from "./station";
import type { Project } from "./types";
import { AppContext, go, type App } from "./ui";

const TerminalPage = lazy(() => import("./terminal").then((module) => ({ default: module.TerminalPage })));

const PAGES = [
  { path: "/", name: "Phone", icon: Phone }, { path: "/history", name: "History", icon: Clock },
  { path: "/projects", name: "Projects", icon: FolderOpen },
  { path: "/station", name: "Station", icon: Radio }, { path: "/settings", name: "Settings", icon: SlidersHorizontal },
];
const DEBUG_PAGE = { path: "/debug", name: "Debug", icon: Bug };
const SENT = { answered: "Answer sent to", allowed: "Allowed once for", denied: "Denied for", task: "Task sent to" };

function usePath() {
  const [path, setPath] = useState(location.hash.slice(1) || "/");
  useEffect(() => {
    const change = () => { setPath(location.hash.slice(1) || "/"); scrollTo(0, 0); };
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  return path;
}

function Pairing({ onDone }: { onDone: () => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const pair = async (value: string) => {
    try {
      await api.post("/pair", { code: value });
      onDone();
    } catch (problem) {
      setError((problem as Error).message);
      setCode("");
    }
  };
  return (
    <main className="gate">
      <h1>Connect this device</h1>
      <p>On the Mac, open RedPhone, go to Settings and select “Get a code”.</p>
      <form onSubmit={(event) => { event.preventDefault(); void pair(code); }}>
        <label htmlFor="code">Code from the Mac</label>
        <input id="code" inputMode="numeric" autoComplete="one-time-code" maxLength={7} value={code} autoFocus
          onChange={(event) => {
            const digits = event.target.value.replace(/\D/g, "").slice(0, 6);
            setCode(digits);
            setError("");
            if (digits.length === 6) void pair(digits);
          }} />
        {error && <p role="alert">{error}</p>}
      </form>
    </main>
  );
}

const MINE = "redphone-picked-up";

function Root() {
  const { snapshot, connection, local, reconnect } = useBridge();
  const path = usePath();
  const [notice, setNotice] = useState("");
  const [launching, setLaunching] = useState<{ preset?: Project } | null>(null);
  const [mine, setMine] = useState(() => sessionStorage.getItem(MINE) === "yes");
  const online = connection === "online";
  useCallSounds(snapshot, online, mine);

  const remember = useCallback((value: boolean) => {
    sessionStorage.setItem(MINE, value ? "yes" : "no");
    setMine(value);
  }, []);
  const line = snapshot?.line;
  useEffect(() => { if (line && line !== "off_hook") remember(false); }, [line, remember]);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 5000);
    return () => clearTimeout(timer);
  }, [notice]);

  // Report each delivery, also from the VEF.
  const last = snapshot?.last;
  const seen = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (!snapshot) return;
    if (last && seen.current !== undefined && last.id !== seen.current) {
      setNotice(deliveryProblem(last.status) || `${SENT[last.action]} ${last.label}`);
    }
    seen.current = last?.id ?? -1;
  }, [last?.id, snapshot === null]);

  // An event of the session on the line is not a separate call.
  const calls = snapshot?.others_waiting ?? 0;
  useEffect(() => {
    document.title = snapshot?.ringing ? `${snapshot.ringing.label} is calling` : calls ? `(${calls}) RedPhone` : "RedPhone";
  }, [snapshot?.ringing?.label, calls]);

  const app = useMemo<App | null>(() => {
    if (!snapshot) return null;
    const run: App["run"] = async (action) => {
      try {
        await action();
        return true;
      } catch (error) {
        setNotice((error as Error).message);
        return false;
      }
    };
    return {
      snapshot, local, mine, run, notify: setNotice,
      pickup: async (sessionId) => {
        remember(true);
        const done = await run(() => api.post("/line/pickup", { session_id: sessionId ?? null }));
        if (!done) remember(false);
        return done;
      },
      hangup: () => run(() => api.post("/line/hangup")),
      startAgent: (preset) => setLaunching({ preset }),
    };
  }, [snapshot, local, mine, remember]);

  if (connection === "unpaired") return <Pairing onDone={reconnect} />;
  if (!app || !snapshot) {
    return (
      <main className="gate">
        <h1>{connection === "offline" ? "The Bridge does not answer" : "Connecting"}</h1>
        {connection === "offline" && <p>Run <code>redphone serve</code> on the Mac. This page connects without a reload.</p>}
      </main>
    );
  }
  const terminal = path.match(/^\/terminal\/(\w+)$/)?.[1];
  const pages = snapshot.debug ? [...PAGES, DEBUG_PAGE] : PAGES;
  const page = pages.find((item) => item.path === path)?.path ?? "/";
  const quiet = snapshot.do_not_disturb;
  return (
    <AppContext value={app}>
      <div className="app" data-page={terminal ? "terminal" : page.slice(1) || "phone"}>
        <Case />
        <div className="desk">
          <nav aria-label="Main">
            {pages.map(({ path: target, name, icon: Icon }) => (
              <a key={target} href={`#${target}`} aria-current={!terminal && page === target ? "page" : undefined}>
                <Icon aria-hidden /><span>{name}</span>
                {target === "/" && calls > 0 && <em aria-label={`${calls} waiting`}>{calls}</em>}
              </a>
            ))}
            <button className="dnd" aria-pressed={quiet} aria-label="Do not disturb"
              onClick={() => void app.run(() => api.patch("/settings", { do_not_disturb: !quiet }))}>
              {quiet ? <BellOff aria-hidden /> : <Bell aria-hidden />}<span>{quiet ? "Silent" : "Ring on"}</span>
            </button>
          </nav>
          {!online && <p className="banner" role="status">No connection to the Bridge. Trying again…</p>}
          {online && snapshot.ringing && (terminal || page !== "/") && (
            <div className="banner ringing" role="status">
              <span>{snapshot.ringing.label} is calling</span>
              <button onClick={() => { go("/"); void app.pickup(); }}>Pick up</button>
            </div>
          )}
          <main inert={!online}>
            {terminal ? <Suspense><TerminalPage key={terminal} id={terminal} /></Suspense>
              : page === "/history" ? <HistoryPage />
              : page === "/projects" ? <ProjectsPage />
              : page === "/debug" ? <DebugPage />
              : page === "/station" ? <StationPage />
              : page === "/settings" ? <SettingsPage />
              : <PhonePage />}
          </main>
        </div>
      </div>
      {launching && <LaunchDialog preset={launching.preset} onClose={() => setLaunching(null)} />}
      <div className="toast" role="status" data-open={Boolean(notice)}>
        {notice && <><span>{notice}</span><button aria-label="Close the message" onClick={() => setNotice("")}><X aria-hidden /></button></>}
      </div>
    </AppContext>
  );
}

unlockSound();
createRoot(document.getElementById("root")!).render(<StrictMode><Root /></StrictMode>);
