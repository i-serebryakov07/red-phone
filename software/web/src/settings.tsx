import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { AgentFields } from "./projects";
import { holdMusic, play, stopSpeech, useDeviceSwitch } from "./sound";
import type { Language, Settings, SpeechModel } from "./types";
import { formatDay, Switch, useApp } from "./ui";

interface Devices { url: string | null; devices: { id: number; name: string; created: number }[] }

function PairedDevices() {
  const { local, run } = useApp();
  const [data, setData] = useState<Devices | null>(null);
  const [code, setCode] = useState<{ code: string; expires: number } | null>(null);
  const [left, setLeft] = useState(0);
  const load = useCallback(() => api.get<Devices>("/devices").then(setData).catch(() => {}), []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!code) return;
    const known = data?.devices.length;
    const tick = async () => {
      const rest = Math.ceil(code.expires - Date.now() / 1000);
      setLeft(rest);
      const next = await api.get<Devices>("/devices").catch(() => null);
      if (next) setData(next);
      if (rest <= 0 || (next && next.devices.length !== known)) setCode(null);
    };
    void tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [code]);
  if (!data) return null;
  return (
    <>
      <h2>Phones and tablets</h2>
      {data.url ? (
        <p>Open <code>{data.url}</code> on a device in your Tailscale network. Then enter a code from this page.</p>
      ) : (
        <p>Only this Mac can open RedPhone now. To use your iPhone, start the Bridge with <code>redphone serve --tailscale</code>.</p>
      )}
      {code && (
        <div className="pairing-code" role="status">
          <output>{code.code.slice(0, 3)} {code.code.slice(3)}</output>
          <small>Valid for {Math.floor(left / 60)}:{String(Math.max(0, left % 60)).padStart(2, "0")}</small>
        </div>
      )}
      <ul className="devices">
        {data.devices.map((device) => (
          <li key={device.id}>
            <span><b>{device.name}</b><small>Added: {formatDay(device.created)}</small></span>
            {local && <button className="quiet" onClick={() => {
              if (confirm(`Remove ${device.name}? It needs a new code to connect.`)) {
                void run(() => api.delete(`/devices/${device.id}`)).then(load);
              }
            }}>Remove</button>}
          </li>
        ))}
      </ul>
      {local && data.url && !code && (
        <button onClick={() => void run(async () => setCode(await api.post("/pairing-code")))}>Get a code</button>
      )}
      {!local && <p className="hint">You can add and remove devices on the Mac.</p>}
    </>
  );
}

/** The TTS model, its voice, and the STT model. A new model starts to download when the user selects it. */
function SpeechModels({ settings, change }: { settings: Settings; change: (part: Partial<Settings>) => Promise<boolean> }) {
  const { run } = useApp();
  const [models, setModels] = useState<Record<"tts" | "stt", SpeechModel[]> | null>(null);
  const [speaking, setSpeaking] = useState(false);
  const load = useCallback(() => run(async () => setModels(await api.get("/speech/models"))), []);
  useEffect(() => { void load(); }, [load]);
  const loading = models && [...models.tts, ...models.stt].some((model) => model.state === "loading");
  useEffect(() => {
    if (!loading) return;
    const timer = setInterval(() => void load(), 2000);
    return () => clearInterval(timer);
  }, [loading, load]);
  if (!models) return null;
  const listen = () => {
    setSpeaking(true);
    void run(async () => {
      const text = settings.phone_language === "ru" ? "Тесты прошли. Что делать дальше?" : "The tests passed. What should I do next?";
      await play(URL.createObjectURL(await api.audio("/speech", { text, voice: settings.voice })));
    }).finally(() => setSpeaking(false));
  };
  const picker = (kind: "tts" | "stt", label: string) => {
    const model = models[kind].find((item) => item.id === settings[kind]);
    return (
      <div className="field">
        <label htmlFor={kind}>{label}</label>
        <div className="row">
          <select id={kind} value={settings[kind]} onChange={(event) => void change({ [kind]: event.target.value })}>
            {models[kind].map((item) => (
              <option key={item.id} value={item.id}>{item.name}{item.state === "ready" ? "" : ` (${item.megabytes} MB to download)`}</option>
            ))}
          </select>
          {model && model.state !== "ready" && (
            <button disabled={model.state === "loading"}
              onClick={() => void run(() => api.post(`/speech/models/${kind}/${model.id}`)).then(load)}>
              {model.state === "loading" ? "Downloading…" : "Download"}
            </button>
          )}
        </div>
        {model && !["ready", "missing", "loading"].includes(model.state) && <p className="hint" role="alert">{model.state}</p>}
      </div>
    );
  };
  const voices = models.tts.find((item) => item.id === settings.tts)?.voices ?? [];
  return (
    <>
      <h2>Speech</h2>
      {picker("tts", "Model that speaks")}
      <div className="field">
        <label htmlFor="voice">Voice</label>
        <div className="row">
          <select id="voice" value={settings.voice} onChange={(event) => void change({ voice: event.target.value })}>
            {voices.map((voice) => <option key={voice} value={voice}>{voice.replace("_", " ")}</option>)}
          </select>
          <button disabled={speaking} onClick={listen}>{speaking ? "Preparing…" : "Listen"}</button>
        </div>
      </div>
      <Speed value={settings.speech_speed} change={change} />
      {picker("stt", "Model that recognizes your speech")}
      <LanguageField id="phone-language" label="Language of the phone" value={settings.phone_language}
        hint="The phone says its own messages in this language. Agents answer in the language that they use."
        onChange={(phone_language) => void change({ phone_language })} />
      <LanguageField id="language" label="Language that you speak" value={settings.language}
        onChange={(language) => void change({ language })} />
      <Switch label="Detect the other language" on={settings.detect_language}
        hint={`The phone uses ${settings.language === "ru" ? "English" : "Russian"} only if the model is sure.`}
        onChange={(detect_language) => void change({ detect_language })} />
      <Phrases key={`${settings.tts}/${settings.voice}/${settings.speech_speed}/${settings.phone_language}`} />
      <Recording settings={settings} change={change} />
    </>
  );
}

/** The tempo of the voice. The phone also shortens the pauses. */
function Speed({ value, change }: { value: number; change: (part: Partial<Settings>) => Promise<boolean> }) {
  const [speed, setSpeed] = useState(value);
  const save = () => { if (speed !== value) void change({ speech_speed: speed }); };
  return (
    <div className="field">
      <label htmlFor="speed">Speed of the voice <output>×{speed.toFixed(2)}</output></label>
      <input id="speed" type="range" min={1} max={1.6} step={0.05} value={speed}
        onChange={(event) => setSpeed(Number(event.target.value))} onPointerUp={save} onKeyUp={save} onBlur={save} />
      <p className="hint">The phone also shortens long pauses. After a change, it makes its fixed phrases again.</p>
    </div>
  );
}

interface PhraseState { id: string; text: string; ready: boolean; failed: boolean }

/** The fixed phrases. The Bridge prepares them while nobody uses the phone. */
function Phrases() {
  const { run } = useApp();
  const [phrases, setPhrases] = useState<PhraseState[]>([]);
  const [making, setMaking] = useState("");
  const load = useCallback(() => api.get<PhraseState[]>("/speech/phrases").then(setPhrases).catch(() => {}), []);
  useEffect(() => { void load(); }, [load]);
  const open = phrases.filter((phrase) => !phrase.ready && !phrase.failed).length;
  useEffect(() => {
    if (!open) return;
    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [open > 0, load]);
  if (!phrases.length) return null;
  const ready = phrases.filter((phrase) => phrase.ready).length;
  const make = (id: string) => {
    setMaking(id);
    void run(() => api.post(`/speech/phrases/${id}`)).then(load).finally(() => setMaking(""));
  };
  return (
    <details className="phrases">
      <summary>Prepared phrases <output>{ready} of {phrases.length}</output></summary>
      <p className="hint">These phrases start at once. If one sounds wrong, make it again.</p>
      <ul>
        {phrases.map(({ id, text, ready: done, failed }) => (
          <li key={id}>
            <span>{text}{failed && <small>The model could not make it.</small>}</span>
            {done && <button onClick={() => void run(() => play(`/api/speech/phrases/${id}?${Date.now()}`))}>Listen</button>}
            <button disabled={making !== ""} onClick={() => make(id)}>{making === id ? "Making…" : done ? "Make again" : "Make"}</button>
          </li>
        ))}
      </ul>
    </details>
  );
}

function LanguageField({ id, label, value, hint, onChange }: {
  id: string; label: string; value: Language; hint?: string; onChange: (value: Language) => void;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={(event) => onChange(event.target.value as Language)}>
        <option value="ru">Russian</option>
        <option value="en">English</option>
      </select>
      {hint && <p className="hint">{hint}</p>}
    </div>
  );
}

/** How the phone finds your speech, and the words that help the model. */
function Recording({ settings, change }: { settings: Settings; change: (part: Partial<Settings>) => Promise<boolean> }) {
  const { snapshot } = useApp();
  const [pause, setPause] = useState(settings.end_seconds);
  const [threshold, setThreshold] = useState(settings.speech_threshold);
  const [words, setWords] = useState(settings.vocabulary);
  const savePause = () => { if (pause !== settings.end_seconds) void change({ end_seconds: pause }); };
  const saveThreshold = () => { if (threshold !== settings.speech_threshold) void change({ speech_threshold: threshold }); };
  return (
    <>
      <h2>Recording on the phone</h2>
      <div className="field">
        <label htmlFor="end-seconds">Pause that ends your answer <output>{pause.toFixed(1)} s</output></label>
        <input id="end-seconds" type="range" min={0.6} max={3} step={0.1} value={pause}
          onChange={(event) => setPause(Number(event.target.value))} onPointerUp={savePause} onKeyUp={savePause} onBlur={savePause} />
        <p className="hint">A short pause is faster. A long pause lets you think in the middle of a sentence.</p>
      </div>
      <div className="field">
        <label htmlFor="threshold">Level of speech <output>{threshold}</output></label>
        <input id="threshold" type="range" min={100} max={3000} step={50} value={threshold}
          onChange={(event) => setThreshold(Number(event.target.value))} onPointerUp={saveThreshold} onKeyUp={saveThreshold} onBlur={saveThreshold} />
        <p className="hint">Raise it if the recording does not end in a noisy room. Lower it if the phone does not hear you.
          {snapshot.debug && <> See the level now on the <a href="#/debug">debug page</a>.</>}</p>
      </div>
      <form className="field" onSubmit={(event) => { event.preventDefault(); void change({ vocabulary: words }); }}>
        <label htmlFor="vocabulary">Names and terms</label>
        <textarea id="vocabulary" rows={2} maxLength={600} value={words} placeholder="RedPhone, pull request, Tailscale"
          onChange={(event) => setWords(event.target.value)} />
        <div className="row"><button disabled={words === settings.vocabulary}>Save</button></div>
        <p className="hint">Whisper recognizes these words better. It also gets the names of your projects. TinyASR cannot use them.</p>
      </form>
    </>
  );
}

/** The skill that lets agents call the user. The Bridge adds or removes its links. */
function SkillSwitch() {
  const { run } = useApp();
  const [on, setOn] = useState<boolean | null>(null);
  useEffect(() => { void run(async () => setOn((await api.get<{ on: boolean }>("/skill")).on)); }, []);
  if (on === null) return null;
  return (
    <Switch label="Agents can call you" on={on}
      hint="Adds the skill call-user to Claude Code and Codex. An agent then decides when it needs you."
      onChange={(next) => void run(async () => setOn((await api.put<{ on: boolean }>("/skill", { on: next })).on))} />
  );
}

function OperatorSettings({ settings, change }: { settings: Settings; change: (part: Partial<Settings>) => Promise<boolean> }) {
  const { operator } = settings;
  const [number, setNumber] = useState(operator.number);
  useEffect(() => setNumber(operator.number), [operator.number]);
  return (
    <>
      <h2>Operator</h2>
      <p>A fast agent answers this number. It answers short questions, or it sends your task to the agent of a project.
        It cannot read your files.</p>
      <form className="field" onSubmit={(event) => { event.preventDefault(); void change({ operator: { ...operator, number } }); }}>
        <label htmlFor="operator-number">Phone number</label>
        <div className="row">
          <input id="operator-number" inputMode="numeric" maxLength={8} value={number}
            onChange={(event) => setNumber(event.target.value.replace(/\D/g, ""))} />
          <button disabled={number === operator.number}>Save</button>
        </div>
        {!operator.number && <p className="hint">Without a number, you cannot call the operator.</p>}
      </form>
      <AgentFields id="operator" value={operator} onChange={(value) => void change({ operator: { ...operator, ...value } })} />
    </>
  );
}

export function SettingsPage() {
  const { local, run, snapshot } = useApp();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [folder, setFolder] = useState("");
  const [seconds, setSeconds] = useState(30);
  const [listening, setListening] = useState(false);
  const [ringOn, setRingOn] = useDeviceSwitch("ring");
  const [speechOn, setSpeechOn] = useDeviceSwitch("speech");
  const show = (next: Settings) => { setSettings(next); setFolder(next.projects_dir); setSeconds(next.ring_seconds); };
  useEffect(() => { void run(async () => show(await api.get("/settings"))); }, [snapshot.do_not_disturb]);
  if (!settings) return null;
  const change = (part: Partial<Settings>) => run(async () => show(await api.patch("/settings", part)));
  const listen = () => {
    if (listening) stopSpeech(); else void run(async () => play(await holdMusic(settings.hold_sound), true));
    setListening(!listening);
  };
  const saveSeconds = () => { if (seconds !== settings.ring_seconds) void change({ ring_seconds: seconds }); };
  return (
    <section>
      <h1>Settings</h1>
      <h2>Calls</h2>
      <Switch label="Do not disturb" hint="The phone does not ring. Calls go directly to the missed calls."
        on={settings.do_not_disturb} onChange={(on) => void change({ do_not_disturb: on })} />
      <SkillSwitch />
      <div className="field">
        <label htmlFor="ring-seconds">Ring time <output>{seconds} s</output></label>
        <input id="ring-seconds" type="range" min={10} max={110} step={5} value={seconds}
          onChange={(event) => setSeconds(Number(event.target.value))} onPointerUp={saveSeconds} onKeyUp={saveSeconds} onBlur={saveSeconds} />
      </div>

      <div className="field">
        <label htmlFor="hold-sound">Sound while an agent works</label>
        <div className="row">
          <select id="hold-sound" value={settings.hold_sound} onChange={(event) => {
            stopSpeech();
            setListening(false);
            void change({ hold_sound: event.target.value as Settings["hold_sound"] });
          }}>
            <option value="canon">Pachelbel, Canon in D</option>
            <option value="elise">Beethoven, Für Elise</option>
            <option value="tone">Quiet tone</option>
          </select>
          <button onClick={listen}>{listening ? "Stop" : "Listen"}</button>
        </div>
      </div>

      <OperatorSettings settings={settings} change={change} />
      <SpeechModels settings={settings} change={change} />

      <h2>This browser</h2>
      <Switch label="Ring here" hint="The station phone rings in any case." on={ringOn} onChange={setRingOn} />
      <Switch label="Voice and music during a call" hint="Only if you pick up in this browser." on={speechOn} onChange={setSpeechOn} />

      <h2>Projects folder</h2>
      <form className="field" onSubmit={(event) => { event.preventDefault(); void change({ projects_dir: folder }); }}>
        <label htmlFor="projects-dir">Folder with your projects</label>
        <div className="row">
          <input id="projects-dir" value={folder} disabled={!local} spellCheck={false}
            onChange={(event) => setFolder(event.target.value)} />
          {local && <button disabled={!folder.trim() || folder === settings.projects_dir}>Save</button>}
        </div>
        <p className="hint">RedPhone can start agents only in the folders directly inside it.{!local && " You can change it on the Mac."}</p>
      </form>
      <PairedDevices />
    </section>
  );
}
