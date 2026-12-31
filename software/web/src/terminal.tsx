import "@xterm/xterm/css/xterm.css";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import { ArrowLeft, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, socketUrl } from "./api";
import { go, useApp } from "./ui";

// Touch keyboards do not have these keys.
const KEYS = [["Esc", "\x1b"], ["Tab", "\t"], ["Shift Tab", "\x1b[Z"], ["↑", "\x1b[A"], ["↓", "\x1b[B"], ["Enter", "\r"], ["Ctrl C", "\x03"]];

export function TerminalPage({ id }: { id: string }) {
  const { snapshot, run } = useApp();
  const box = useRef<HTMLDivElement>(null);
  const type = useRef<(data: string) => void>(() => {});
  const [lost, setLost] = useState(false);
  const info = snapshot.terminals.find((terminal) => terminal.id === id);
  const session = snapshot.sessions.find((item) => item.terminal === id);
  const exists = Boolean(info);

  useEffect(() => {
    if (!exists || !box.current) return;
    const terminal = new Terminal({
      fontFamily: '"JetBrains Mono Variable", ui-monospace, monospace',
      fontSize: innerWidth < 700 ? 11 : 13,
      cursorBlink: true, scrollback: 5000, macOptionIsMeta: true,
      theme: { background: "#141011", foreground: "#efe8e8", cursor: "#ff6b63", selectionBackground: "#5c3235" },
    });
    const fit = new FitAddon();
    terminal.loadAddon(fit);
    terminal.open(box.current);
    let socket: WebSocket | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    // The first block repeats old output. Its answers to old queries must not go to the agent.
    let replaying = true;

    const send = (message: object) => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message)); };
    const resize = () => {
      fit.fit();
      send({ type: "resize", columns: terminal.cols, rows: terminal.rows });
    };
    type.current = (data) => { send({ type: "input", data }); terminal.focus(); };
    terminal.onData((data) => { if (!replaying) send({ type: "input", data }); });

    const connect = () => {
      socket = new WebSocket(socketUrl(`/ws/terminals/${id}`));
      socket.binaryType = "arraybuffer";
      socket.onopen = () => { setLost(false); replaying = true; terminal.reset(); resize(); };
      socket.onmessage = (message) => {
        const first = replaying;
        terminal.write(new Uint8Array(message.data), () => { if (first) replaying = false; });
      };
      socket.onclose = (event) => {
        if (stopped || event.code === 1000 || event.code === 4404) return;
        setLost(true);
        timer = setTimeout(connect, 1500);
      };
    };
    const observer = new ResizeObserver(resize);
    // The cell size needs the final font.
    void document.fonts.load('13px "JetBrains Mono Variable"').finally(() => {
      if (stopped) return;
      observer.observe(box.current!);
      connect();
      terminal.focus();
    });
    return () => {
      stopped = true;
      clearTimeout(timer);
      observer.disconnect();
      socket?.close();
      terminal.dispose();
    };
  }, [id, exists]);

  if (!info) {
    return (
      <section>
        <h1>This terminal is closed</h1>
        <button onClick={() => go("/")}>Go to the phone</button>
      </section>
    );
  }
  const ended = info.exit_code !== null;
  return (
    <section className="terminal-page">
      <header className="call-header">
        <button onClick={() => go("/")}><ArrowLeft aria-hidden />Phone</button>
        <p><b>{session?.label ?? `${info.agent === "codex" ? "Codex" : "Claude"} · ${info.project}`}</b>
          {ended && <span className="hint"> Ended with code {info.exit_code}</span>}
          {lost && <span className="hint"> Connecting again…</span>}
        </p>
        <button className={ended ? "" : "quiet"} onClick={() => {
          if (!ended && !info.attached && !confirm("Stop this agent? Work that is not finished stops.")) return;
          void run(() => api.delete(`/terminals/${id}`)).then((done) => { if (done) go("/"); });
        }}>{ended || info.attached ? "Close" : <><Square aria-hidden />Stop</>}</button>
      </header>
      <div className="terminal"><div ref={box} /></div>
      <div className="terminal-keys" aria-label="Terminal keys">
        {KEYS.map(([label, data]) => (
          <button key={label} onPointerDown={(event) => event.preventDefault()} onClick={() => type.current(data)}>{label}</button>
        ))}
      </div>
    </section>
  );
}
