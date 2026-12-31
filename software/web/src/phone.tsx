import { ArrowRight, Check, Phone, RotateCcw, SquareTerminal, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, deliveryProblem } from "./api";
import { EntryRow, useHistory } from "./history";
import { canRecord, RecordButton } from "./recorder";
import { useProjects } from "./projects";
import { eventAudio, play } from "./sound";
import type { Approval, CallEvent, Kind, Session } from "./types";
import { AGENT_NAMES, AgentText, Diff, openTerminal, useApp } from "./ui";

const CALL_TITLE: Record<Kind, string> = {
  question: "has a question", approval: "asks for permission", result: "finished a task",
};

// Unsent text stays here when the user opens another page.
const drafts = new Map<string, string>();

function useDraft(key: string): [string, (text: string) => void] {
  const [text, setText] = useState(drafts.get(key) ?? "");
  return [text, (next) => {
    setText(next);
    if (next) drafts.set(key, next); else drafts.delete(key);
  }];
}

function Composer({ id, label, placeholder, action, onSend }: {
  id: string; label: string; placeholder: string; action: string; onSend: (text: string) => Promise<boolean> | void;
}) {
  const { notify } = useApp();
  const [text, setText] = useDraft(id);
  const [sending, setSending] = useState(false);
  const send = async (content = text) => {
    if (!content.trim() || sending) return;
    setSending(true);
    if ((await onSend(content.trim())) !== false) setText("");
    setSending(false);
  };
  return (
    <form className="composer" onSubmit={(event) => { event.preventDefault(); void send(); }}>
      <label htmlFor={`text-${id}`}>{label}</label>
      <textarea id={`text-${id}`} rows={3} maxLength={4000} value={text} placeholder={placeholder}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); void send(); }
        }} />
      <div className="row">
        {canRecord && (
          <RecordButton onError={notify} onText={(spoken) => {
            const before = (drafts.get(id) ?? "").trim();
            const complete = before ? `${before} ${spoken}` : spoken;
            setText(complete); // It stays here if the delivery fails.
            void send(complete);
          }} />
        )}
        <button className="primary" disabled={!text.trim() || sending}>{action}</button>
      </div>
    </form>
  );
}

function QuestionForm({ event }: { event: CallEvent }) {
  const { run, notify } = useApp();
  const { questions } = event;
  const [answers, setAnswers] = useState<string[]>([]);
  const [step, setStep] = useState(0);
  const [sending, setSending] = useState(false);

  const send = async (all: string[]) => {
    setSending(true);
    const done = await run(async () => {
      const { status } = await api.post<{ status: string }>(`/events/${event.id}/answer`, { answers: all });
      if (deliveryProblem(status)) notify(deliveryProblem(status));
    });
    setSending(false);
    return done;
  };
  const answer = (text: string) => {
    const next = [...answers];
    next[step] = text;
    setAnswers(next);
    const open = questions.findIndex((_, index) => !next[index]);
    if (open < 0) return send(next);
    setStep(open);
  };

  const options = questions[step]?.options ?? [];
  useEffect(() => {
    const onKey = (key: KeyboardEvent) => {
      const target = key.target as HTMLElement;
      if (key.repeat || key.metaKey || key.ctrlKey || key.altKey || sending || target.closest("textarea, input, select, dialog")) return;
      const option = /^[1-8]$/.test(key.key) ? options[Number(key.key) - 1] : undefined;
      if (option) void answer(option);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  });

  const question = questions[step];
  return (
    <>
      {questions.length > 1 && (
        <div className="row">
          <p className="hint">Question {step + 1} of {questions.length}</p>
          {step > 0 && <button className="quiet" onClick={() => setStep(step - 1)}>Previous question</button>}
        </div>
      )}
      <h1>{question.text}</h1>
      {options.length > 0 && (
        <ol className="options">
          {options.map((option, index) => (
            <li key={option}>
              <button disabled={sending} data-chosen={answers[step] === option} onClick={() => void answer(option)}>
                <kbd>{index + 1}</kbd>{option}
              </button>
            </li>
          ))}
        </ol>
      )}
      <Composer key={step} id={`${event.id}-${step}`} label={options.length ? "Or answer in your own words" : "Your answer"}
        placeholder="Type your answer" action={questions.some((_, index) => index !== step && !answers[index]) ? "Next" : "Send answer"} onSend={answer} />
    </>
  );
}

function ApprovalForm({ event, approval, session }: { event: CallEvent; approval: Approval; session: Session }) {
  const { run, notify } = useApp();
  const [sending, setSending] = useState(false);
  const decide = async (allow: boolean) => {
    setSending(true);
    await run(async () => {
      const { status } = await api.post<{ status: string }>(`/events/${event.id}/decision`, { allow });
      if (deliveryProblem(status)) notify(deliveryProblem(status));
    });
    setSending(false);
  };
  const isDiff = /change/i.test(approval.title);
  return (
    <>
      <h1>{approval.title}?</h1>
      {approval.subject && <pre className="code subject">{approval.subject}</pre>}
      {approval.reason && <p>{approval.reason}</p>}
      {approval.detail && (isDiff ? <Diff>{approval.detail}</Diff> : <pre className="code">{approval.detail}</pre>)}
      {approval.decidable ? (
        <div className="row decision">
          <button className="allow" disabled={sending} onClick={() => void decide(true)}><Check aria-hidden />Allow once</button>
          <button className="deny" disabled={sending} onClick={() => void decide(false)}><X aria-hidden />Deny</button>
        </div>
      ) : (
        <p className="notice">
          This request needs more than yes or no. {session.terminal || session.can_open ? "Decide in the terminal." : "Decide in the terminal on the Mac."}
        </p>
      )}
    </>
  );
}

function CallHeader({ session, children }: { session: Session; children?: ReactNode }) {
  const { run } = useApp();
  return (
    <header className="call-header">
      <p><b>{session.label}</b></p>
      <div className="row">
        {children}
        {(session.terminal || session.can_open) && (
          <button onClick={() => void run(() => openTerminal(session))}><SquareTerminal aria-hidden />Terminal</button>
        )}
      </div>
    </header>
  );
}

function Call({ session }: { session: Session }) {
  const { snapshot, run } = useApp();
  const event = snapshot.current;
  const others = snapshot.others_waiting > 0;
  return (
    <section className="call">
      <CallHeader session={session}>
        {event?.speech_state === "ready" && (
          <button onClick={() => void run(() => play(eventAudio(event.id)))}><RotateCcw aria-hidden />Listen</button>
        )}
        {event?.speech_state === "loading" && <span className="hint">Preparing the voice…</span>}
        {(others || event?.kind === "result") && (
          <button onClick={() => void run(() => api.post("/line/skip"))}>
            {others ? "Next call" : "Close result"}<ArrowRight aria-hidden />
          </button>
        )}
      </CallHeader>
      {event?.speech_state === "error" && <p className="hint">No voice for this message. {event.speech_error}</p>}

      {event?.kind === "question" && <QuestionForm key={event.id} event={event} />}
      {event?.approval && <ApprovalForm key={event.id} event={event} approval={event.approval} session={session} />}
      {event?.kind === "result" && <AgentText>{event.text || "The round is complete."}</AgentText>}
      {!event && session.state === "working" && (
        <div className="working" role="status">
          <span className="pulse" aria-hidden><i /><i /><i /></span>
          <h1>{session.agent === "codex" ? "Codex" : "Claude"} is working</h1>
          <p>Stay on the line to get the next message here. {session.rings ? "If you hang up, the phone rings."
            : "This agent does not ring. Use the bell next to its name to change this."}</p>
        </div>
      )}
      {!event && session.state === "starting" && (
        <div className="working">
          <h1>The agent waits for its first task</h1>
          <p>Give the first task in the terminal. After that, you can use the phone.</p>
        </div>
      )}
      {!event && session.state === "idle" && <h1>What is next?</h1>}
      {event?.kind !== "question" && event?.kind !== "approval" && session.state === "idle" && (
        <Composer key={session.id} id={session.id} label="Next task" placeholder="Tell the agent what to do next"
          action="Send task" onSend={(text) => run(async () => {
            const { status } = await api.post<{ status: string }>(`/sessions/${session.id}/task`, { text });
            if (deliveryProblem(status)) throw new Error(deliveryProblem(status));
          })} />
      )}
    </section>
  );
}

/** The same projects as on the keypad of the VEF. */
function Projects() {
  const { startAgent } = useApp();
  const { data } = useProjects();
  if (!data?.projects.length) return null;
  return (
    <>
      <h2>Projects</h2>
      <ul className="numbers">
        {data.projects.map((project) => (
          <li key={project.id}>
            <button onClick={() => startAgent(project)}>
              {project.number && <kbd>{project.number}</kbd>}
              <span><b>{project.name}</b><small>{AGENT_NAMES[project.agent]}</small></span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

function Idle() {
  const { snapshot, pickup, startAgent } = useApp();
  const { entries } = useHistory("", false, snapshot.queue.length + snapshot.sessions.length + (snapshot.last?.id ?? 0));
  const calls = snapshot.queue.filter((event) => event.rings);
  return (
    <section className="idle">
      {calls.length > 0 && (
        <>
          <h1>{calls.length === 1 ? "One call is waiting" : `${calls.length} calls are waiting`}</h1>
          <ul className="queue">
            {calls.map((event) => (
              <li key={event.id}>
                <button onClick={() => void pickup(event.session_id)}>
                  <span><b>{event.label} {CALL_TITLE[event.kind]}</b><small>{event.preview}</small></span>
                  <Phone aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {calls.length === 0 && (
        <div className="empty">
          <h1>{snapshot.sessions.length ? "No calls" : "No agents on the line"}</h1>
          <p>
            {snapshot.sessions.length
              ? "The phone rings for each agent with its bell on. Select an agent to give it a task."
              : <>Start an agent here, or run <code>claude</code> or <code>codex</code> in a project folder.</>}
          </p>
          {!snapshot.sessions.length && <button className="primary" onClick={() => startAgent()}>Start an agent</button>}
        </div>
      )}
      <Projects />
      {entries.length > 0 && (
        <>
          <h2>Recent</h2>
          <ul className="entries">{entries.slice(0, 6).map((entry) => <EntryRow key={entry.id} entry={entry} />)}</ul>
        </>
      )}
    </section>
  );
}

export function PhonePage() {
  const { snapshot, pickup } = useApp();
  if (snapshot.line === "ringing" && snapshot.ringing) {
    const { label, kind } = snapshot.ringing;
    return (
      <section className="incoming">
        <div className="bell" aria-hidden><Phone /></div>
        <h1>{label}</h1>
        <p>{CALL_TITLE[kind].replace(/^./, (letter) => letter.toUpperCase())}</p>
        <button className="primary big" onClick={() => void pickup()}>Pick up</button>
      </section>
    );
  }
  if (snapshot.line === "off_hook" && snapshot.session) return <Call session={snapshot.session} />;
  return <Idle />;
}
