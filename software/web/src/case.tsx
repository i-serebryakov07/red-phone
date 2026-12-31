import { Bell, BellOff, Phone, PhoneOff, Plus, SquareTerminal } from "lucide-react";
import { api } from "./api";
import type { Kind, Session, Snapshot } from "./types";
import { go, openTerminal, useApp } from "./ui";

const NEEDS: Record<Kind, string> = { question: "Has a question", approval: "Needs permission", result: "Has a result" };
const STATE = { starting: "Starting", working: "Working", idle: "Ready for a task" };

/** The two rows of the display, like the LCD of the station. */
function displayRows(snapshot: Snapshot): [string, string] {
  const { line, ringing, session, current, queue, sessions } = snapshot;
  if (snapshot.external) return ["Mac audio", snapshot.station.handset_up ? "Another app talks" : "Lift the handset"];
  if (line === "ringing" && ringing) return ["Incoming call", ringing.label];
  if (line === "off_hook") {
    if (!session) return ["Line open", "Nobody is calling"];
    return [current ? { question: "Question", approval: "Permission", result: "Result" }[current.kind] : STATE[session.state],
      session.label];
  }
  const missed = queue.filter((event) => event.missed).length;
  if (missed) return ["Missed", `${missed} ${missed === 1 ? "call" : "calls"}`];
  if (snapshot.do_not_disturb) return ["Do not disturb", "Calls go to missed"];
  return ["Ready", sessions.length ? `${sessions.length} on the line` : "No agents"];
}

function LineKey({ session }: { session: Session }) {
  const { snapshot, pickup, run } = useApp();
  const active = snapshot.session?.id === session.id;
  const ringing = snapshot.ringing?.session_id === session.id;
  const event = active ? snapshot.current : snapshot.queue.find((item) => item.session_id === session.id);
  const lamp = ringing ? "ringing" : event && (session.rings || event.kind !== "result") ? "waiting" : session.state;
  return (
    <li className="line-key" data-active={active}>
      <button onClick={() => { go("/"); if (!active) void pickup(session.id); }}
        aria-label={`${active ? "On the line" : "Call"}: ${session.label}`}>
        <i className="lamp" data-lamp={lamp} aria-hidden />
        <span>
          <b>{session.label}</b>
          <small>{event ? NEEDS[event.kind] : STATE[session.state]}</small>
        </span>
      </button>
      <button className="icon" aria-pressed={session.rings} aria-label={`Ring for ${session.label}`}
        title={session.rings ? "This agent rings" : "This agent does not ring"}
        onClick={() => void run(() => api.patch(`/sessions/${session.id}`, { rings: !session.rings }))}>
        {session.rings ? <Bell aria-hidden /> : <BellOff aria-hidden />}
      </button>
      {(session.terminal || session.can_open) && (
        <button className="icon" aria-label={`Open the terminal of ${session.label}`}
          onClick={() => void run(() => openTerminal(session))}>
          <SquareTerminal aria-hidden />
        </button>
      )}
    </li>
  );
}

export function Case() {
  const { snapshot, pickup, hangup, startAgent } = useApp();
  const [first, second] = displayRows(snapshot);
  const offHook = snapshot.line === "off_hook";
  const known = new Set(snapshot.sessions.map((session) => session.terminal));
  const loose = snapshot.terminals.filter((terminal) => !known.has(terminal.id));
  return (
    <aside className="case" data-line={snapshot.line}>
      <div className="lcd" role="status">
        <span>{first}</span>
        <span>{second}</span>
      </div>
      <button className="handset" data-up={offHook} disabled={snapshot.external}
        onClick={() => { go("/"); void (offHook ? hangup() : pickup()); }}>
        {offHook ? <PhoneOff aria-hidden /> : <Phone aria-hidden />}
        {offHook ? "Hang up" : "Pick up"}
      </button>
      <ul className="lines" aria-label="Agents">
        {snapshot.sessions.map((session) => <LineKey key={session.id} session={session} />)}
        {loose.map((terminal) => (
          <li className="line-key" key={terminal.id}>
            <a className="wide" href={`#/terminal/${terminal.id}`}>
              <i className="lamp" data-lamp={terminal.exit_code === null ? "starting" : "ended"} aria-hidden />
              <span>
                <b>{terminal.agent === "codex" ? "Codex" : "Claude"} · {terminal.project}</b>
                <small>{terminal.exit_code === null ? "Starting. Open the terminal" : "Ended"}</small>
              </span>
            </a>
          </li>
        ))}
      </ul>
      <button className="new-agent" onClick={() => startAgent()}><Plus aria-hidden />Start an agent</button>
      <div className="ribs" aria-hidden />
    </aside>
  );
}
