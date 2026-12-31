import { createContext, useContext, type ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api } from "./api";
import type { Project, Session, Snapshot, TerminalInfo } from "./types";

export interface App {
  snapshot: Snapshot;
  local: boolean;
  /** True if this browser picked up the handset. */
  mine: boolean;
  notify: (message: string) => void;
  /** Run an action and show its error. Return true if it worked. */
  run: (action: () => Promise<unknown>) => Promise<boolean>;
  pickup: (sessionId?: string) => Promise<boolean>;
  hangup: () => Promise<boolean>;
  /** Open the start dialog. A project selects the agent and the folder. */
  startAgent: (preset?: Project) => void;
}

export const AGENT_NAMES = { claude: "Claude", codex: "Codex" };

export const AppContext = createContext<App | null>(null);

export function useApp(): App {
  const app = useContext(AppContext);
  if (!app) throw new Error("AppContext is missing.");
  return app;
}

export const go = (path: string) => { location.hash = path; };

/** Show the terminal of a session. The Bridge starts one if necessary. */
export async function openTerminal(session: Session) {
  const id = session.terminal || (await api.post<TerminalInfo>(`/sessions/${session.id}/terminal`)).id;
  go(`/terminal/${id}`);
}

const time = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });
const day = new Intl.DateTimeFormat(undefined, { weekday: "long", day: "numeric", month: "long" });
export const formatTime = (seconds: number) => time.format(seconds * 1000);

export function formatDay(seconds: number) {
  const date = new Date(seconds * 1000);
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return "Today";
  if (date.toDateString() === yesterday.toDateString()) return "Yesterday";
  return day.format(date);
}

/** Text from an agent. It cannot load images or run HTML. */
export function AgentText({ children }: { children: string }) {
  return (
    <div className="prose">
      <Markdown
        remarkPlugins={[remarkGfm]} disallowedElements={["img"]}
        components={{
          a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
          table: ({ children }) => <div className="scroll"><table>{children}</table></div>,
        }}
      >
        {children}
      </Markdown>
    </div>
  );
}

export function Diff({ children }: { children: string }) {
  return (
    <pre className="code diff">
      {children.split("\n").map((line, index) => (
        <span key={index} data-sign={/^[+-]/.test(line) ? line[0] : undefined}>{line + "\n"}</span>
      ))}
    </pre>
  );
}

export function Switch({ on, onChange, label, hint, disabled }: {
  on: boolean; onChange: (on: boolean) => void; label: string; hint?: ReactNode; disabled?: boolean;
}) {
  return (
    <label className="switch">
      <span><b>{label}</b>{hint && <small>{hint}</small>}</span>
      <input type="checkbox" role="switch" checked={on} disabled={disabled}
        onChange={(event) => onChange(event.target.checked)} />
    </label>
  );
}
