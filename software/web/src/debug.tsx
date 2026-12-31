import { Clapperboard, Play, Square, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, socketUrl } from "./api";
import { VirtualHandset } from "./handset";
import { play } from "./sound";
import type { Language, LogEntry } from "./types";
import { useApp } from "./ui";

const LEVEL_MAX = 8000;

interface Live { level: number; threshold: number; state: "off" | "listening" | "recording"; events: number }

function useLive() {
  const [live, setLive] = useState<Live>({ level: 0, threshold: 300, state: "off", events: 0 });
  useEffect(() => {
    let socket: WebSocket;
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const connect = () => {
      socket = new WebSocket(socketUrl("/ws/debug"));
      socket.onmessage = ({ data }) => setLive(JSON.parse(data));
      socket.onclose = () => { if (!stopped) timer = setTimeout(connect, 1500); };
    };
    connect();
    return () => { stopped = true; clearTimeout(timer); socket.close(); };
  }, []);
  return live;
}

const STATES = { off: "The phone does not listen", listening: "Waits for speech", recording: "Records your speech" };

/** The level of the microphone on a logarithmic scale. */
function Level({ live }: { live: Live }) {
  const position = (level: number) => `${Math.min(100, 100 * Math.log10(1 + level / 10) / Math.log10(1 + LEVEL_MAX / 10))}%`;
  return (
    <div className="level" data-state={live.state}>
      <div className="level-bar" role="meter" aria-label="Microphone level" aria-valuemin={0} aria-valuemax={LEVEL_MAX} aria-valuenow={live.level}>
        <i style={{ width: position(live.level) }} /><b style={{ left: position(live.threshold) }} />
      </div>
      <p className="hint">{STATES[live.state]}. Level {live.level}, speech starts at {live.threshold}.</p>
    </div>
  );
}

const HIDDEN = new Set(["time", "call", "source", "name", "sound", "id"]);
const SHOWN_FIRST = ["text", "key", "session", "kind", "step", "outcome", "status", "first", "second", "state"];

/** Write the fields of an entry in one line. */
function describe(entry: LogEntry) {
  const fields = Object.entries(entry).filter(([key, value]) => !HIDDEN.has(key) && value !== "" && value !== null && value !== false);
  const rank = (key: string) => { const index = SHOWN_FIRST.indexOf(key); return index < 0 ? SHOWN_FIRST.length : index; };
  return fields.sort(([a], [b]) => rank(a) - rank(b)).map(([key, value]) => {
    const text = typeof value === "object" ? JSON.stringify(value) : String(value);
    return rank(key) < SHOWN_FIRST.length ? text : key.endsWith("_ms") || key === "ms" ? `${key.replace(/_?ms$/, "").replace(/_/g, " ")} ${text} ms`.trim() : `${key}: ${text}`;
  }).join(" · ");
}

function Timeline({ run, entries }: { run: string; entries: LogEntry[] }) {
  const { run: attempt } = useApp();
  const [all, setAll] = useState(false);
  const quiet = new Set(["display", "line", "sound stopped", "step"]);
  const shown = all ? entries : entries.filter((entry) => !quiet.has(entry.name));
  const start = entries[0]?.time ?? 0;
  return (
    <>
      <label className="check"><input type="checkbox" checked={all} onChange={(event) => setAll(event.target.checked)} />
        Show the display, the line and the steps</label>
      <ol className="timeline">
        {shown.map((entry, index) => (
          <li key={index} data-source={entry.source}>
            <time>{(entry.time - start).toFixed(2)}</time>
            <span><b>{entry.name}</b><small>{describe(entry)}</small></span>
            {entry.sound && (
              <button aria-label={`Play ${entry.sound}`} onClick={() => void attempt(() =>
                play(`/api/debug/runs/${run}/${entry.call || "run"}/${entry.sound}`))}><Play aria-hidden /></button>
            )}
          </li>
        ))}
      </ol>
    </>
  );
}

function Calls({ count }: { count: number }) {
  const { run: attempt } = useApp();
  const [runs, setRuns] = useState<{ current: string; runs: string[] } | null>(null);
  const [selected, setSelected] = useState("");
  const [entries, setEntries] = useState<LogEntry[]>([]);
  const [call, setCall] = useState<string | null>(null);
  const loadRuns = useCallback(() => attempt(async () => setRuns(await api.get("/debug/runs"))), []);
  useEffect(() => { void loadRuns(); }, [loadRuns]);
  const run = selected || runs?.current || "";
  const live = run === runs?.current;
  const version = live ? count : 0;
  useEffect(() => {
    if (!run) return;
    let stopped = false;
    const timer = setTimeout(() => void api.get<{ events: LogEntry[] }>(`/debug/runs/${run}`)
      .then(({ events }) => { if (!stopped) setEntries(events); }).catch(() => {}), 300);
    return () => { stopped = true; clearTimeout(timer); };
  }, [run, version]);
  const calls = useMemo(() => [...new Set(entries.map((entry) => entry.call))].filter(Boolean).reverse(), [entries]);
  const active = call ?? calls[0] ?? "";
  if (!runs) return null;
  const name = (text: string) => `${text.slice(6, 8)}.${text.slice(4, 6)} ${text.slice(9, 11)}:${text.slice(11, 13)}:${text.slice(13, 15)}`;
  return (
    <>
      <h2>Calls</h2>
      <div className="row">
        <select aria-label="Run of the Bridge" value={run} onChange={(event) => { setSelected(event.target.value); setCall(null); }}>
          {runs.runs.map((item) => <option key={item} value={item}>{name(item)}{item === runs.current ? " (now)" : ""}</option>)}
        </select>
        <select aria-label="Call" value={active} onChange={(event) => setCall(event.target.value)}>
          {calls.map((item) => <option key={item} value={item}>{item.replace("call-", "Call ").replace(/ 0+/, " ")}</option>)}
          <option value="">Between the calls</option>
        </select>
        {!live && (
          <button onClick={() => {
            if (confirm("Delete the recordings and the log of this run?")) {
              void attempt(() => api.delete(`/debug/runs/${run}`)).then(() => { setSelected(""); void loadRuns(); });
            }
          }}><Trash2 aria-hidden />Delete</button>
        )}
      </div>
      <Timeline key={`${run}/${active}`} run={run} entries={entries.filter((entry) => entry.call === active)} />
    </>
  );
}

type Localized<T> = Record<Language, T>;
interface Story { title: Localized<string>; description: Localized<string>; steps: Localized<string[]> }

const EVENTS: { action: string; title: Localized<string>; text: Localized<string> }[] = [
  { action: "question", title: { en: "Question", ru: "Вопрос" },
    text: { en: "Select an option with a key or your voice.", ru: "Выберите вариант клавишей или голосом." } },
  { action: "questions", title: { en: "Two questions", ru: "Два вопроса" },
    text: { en: "The answers go out after the second one.", ru: "Ответы уходят после второго." } },
  { action: "approval", title: { en: "Permission", ru: "Разрешение" },
    text: { en: "Key 9 allows a command, and key 0 denies it.", ru: "Клавиша 9 разрешает команду, 0 запрещает." } },
  { action: "result", title: { en: "Result", ru: "Результат" },
    text: { en: "Listen to it, then say the next task.", ru: "Послушайте и скажите следующую задачу." } },
  { action: "resolve", title: { en: "Answer in the terminal", ru: "Ответ в терминале" },
    text: { en: "The open question disappears from the phone.", ru: "Открытый вопрос исчезает с телефона." } },
  { action: "close", title: { en: "End the agent", ru: "Завершить агента" },
    text: { en: "The demo agent leaves the line.", ru: "Демо-агент уходит с линии." } },
];

/** Stories with their steps, and single events. */
function Demos() {
  const { snapshot, run } = useApp();
  const [stories, setStories] = useState<Record<string, Story>>({});
  const [language, setLanguage] = useState<Language>("ru");
  useEffect(() => { void run(async () => setStories(await api.get("/demo"))); }, []);
  const active = snapshot.story;
  const start = (name: string, video: boolean) => void run(() => api.post(`/demo/story/${name}?language=${language}&video=${video}`));
  return (
    <>
      <h2>Demos</h2>
      <div className="row">
        {(["ru", "en"] as const).map((item) => (
          <button key={item} aria-pressed={language === item} onClick={() => setLanguage(item)}>{item === "ru" ? "Russian" : "English"}</button>
        ))}
      </div>
      <div className="stories">
        {Object.entries(stories).map(([name, story]) => {
          const playing = active?.story === name ? active : null;
          const shown = playing?.language ?? language;
          return (
            <article key={name} data-playing={Boolean(playing)} lang={shown}>
              <h3>{story.title[shown]}</h3>
              <p>{story.description[shown]}</p>
              <ol>
                {story.steps[shown].map((step, index) => (
                  <li key={step} aria-current={playing?.step === index ? "step" : undefined}
                    data-done={playing !== null && index < playing.step}>{step}</li>
                ))}
              </ol>
              {playing?.error && <p role="alert">{playing.error}</p>}
              {playing?.preparing && <p className="hint" role="status">Preparing the voice…</p>}
              <div className="row">
                {playing ? (
                  <button onClick={() => void run(() => api.delete("/demo/story"))}><Square aria-hidden />Stop</button>
                ) : (
                  <>
                    <button className="primary" onClick={() => start(name, false)}><Play aria-hidden />Start</button>
                    <button onClick={() => start(name, true)}><Clapperboard aria-hidden />Video mode</button>
                  </>
                )}
              </div>
            </article>
          );
        })}
      </div>
      <p className="hint">In the video mode, the scene is the same each time. Any answer continues it, and all speech is prepared first.</p>
      <h2>Single events</h2>
      <ul className="events" lang={language}>
        {EVENTS.map(({ action, title, text }) => (
          <li key={action}>
            <button onClick={() => void run(() => api.post(`/demo/${action}?language=${language}`))}>
              <span><b>{title[language]}</b><small>{text[language]}</small></span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

export function DebugPage() {
  const { snapshot } = useApp();
  const live = useLive();
  return (
    <section>
      <h1>Debug</h1>
      <p>The Bridge records each call of the phone. The files stay in <code>software/.redphone-debug</code> on the Mac.</p>
      {snapshot.station.virtual && <><h2>Virtual handset</h2><VirtualHandset /></>}
      <h2>Microphone</h2>
      <Level live={live} />
      <Demos />
      <Calls count={live.events} />
    </section>
  );
}
