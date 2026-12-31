import { ChevronDown, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, deliveryProblem } from "./api";
import type { HistoryEntry } from "./types";
import { AgentText, Diff, formatDay, formatTime, useApp } from "./ui";

interface Page { entries: HistoryEntry[]; more: boolean }

/** Load the history. A new value of `version` loads it again. */
export function useHistory(search: string, missed: boolean, version: number) {
  const [page, setPage] = useState<Page>({ entries: [], more: false });
  const [loaded, setLoaded] = useState(false);
  const latest = useRef(0);
  const load = useCallback(async (before?: number) => {
    const ticket = ++latest.current;
    const query = new URLSearchParams({ search, missed: String(missed), ...(before && { before: String(before) }) });
    const next = await api.get<Page>(`/history?${query}`).catch(() => null);
    if (!next || ticket !== latest.current) return;
    setPage((old) => ({ entries: before ? [...old.entries, ...next.entries] : next.entries, more: next.more }));
    setLoaded(true);
  }, [search, missed]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), search ? 200 : 0);
    return () => clearTimeout(timer);
  }, [load, search, version]);
  return { ...page, loaded, load };
}

const KIND = { question: "Question", approval: "Permission", result: "Result", task: "Task" };

function outcome(entry: HistoryEntry) {
  if (entry.status && entry.status !== "delivered") return entry.status === "unknown" ? "Not confirmed" : "Not sent";
  const text: Record<string, string> = {
    answered: "Answered", allowed: "Allowed", denied: "Denied", heard: "Heard", replaced: "Not heard",
    terminal: "Closed in the terminal", closed: "Session ended", sent: "Sent",
  };
  const known = entry.outcome ? text[entry.outcome] : "Waiting";
  return entry.missed && !["answered", "allowed", "denied", "heard"].includes(entry.outcome ?? "") ? `Missed. ${known}` : known;
}

function title({ content }: HistoryEntry) {
  if (content.questions) return content.questions.map((question) => question.text).join(" ");
  return content.title ? `${content.title}: ${content.subject || content.reason || ""}` : content.text || "The round is complete.";
}

export function EntryRow({ entry, onDelete }: { entry: HistoryEntry; onDelete?: () => void }) {
  const { content, reply } = entry;
  const problem = entry.status ? deliveryProblem(entry.status) : "";
  return (
    <li>
      <details className="entry">
        <summary>
          <time dateTime={new Date(entry.created * 1000).toISOString()}>{formatTime(entry.created)}</time>
          <span className="entry-title">
            <b>{title(entry).slice(0, 220)}</b>
            <small>{entry.label} · {KIND[entry.kind]}</small>
          </span>
          <span className="outcome" data-missed={entry.missed} data-problem={Boolean(problem)}>{outcome(entry)}</span>
          <ChevronDown aria-hidden />
        </summary>
        <div className="entry-body">
          {content.questions?.map((question, index) => (
            <div key={index}>
              <p>{question.text}</p>
              {question.options.length > 0 && <p className="hint">Options: {question.options.join(", ")}</p>}
              {reply?.[index] && <p className="reply">{reply[index]}</p>}
            </div>
          ))}
          {content.title && (
            <>
              {content.reason && <p>{content.reason}</p>}
              {content.subject && <pre className="code">{content.subject}</pre>}
              {content.detail && <Diff>{content.detail}</Diff>}
            </>
          )}
          {content.text && (entry.kind === "task" ? <p className="reply">{content.text}</p> : <AgentText>{content.text}</AgentText>)}
          {problem && <p className="notice">{problem}</p>}
          {onDelete && <button className="quiet" onClick={onDelete}><Trash2 aria-hidden />Delete this entry</button>}
        </div>
      </details>
    </li>
  );
}

export function HistoryPage() {
  const { snapshot, run } = useApp();
  const [search, setSearch] = useState("");
  const [missed, setMissed] = useState(false);
  const { entries, more, loaded, load } = useHistory(search, missed, snapshot.queue.length + (snapshot.last?.id ?? 0));
  const remove = (path: string) => run(async () => { await api.delete(path); await load(); });
  const days = Object.entries(Object.groupBy(entries, (entry) => formatDay(entry.created)));
  return (
    <section>
      <h1>History</h1>
      <div className="filters">
        <input id="history-search" type="search" value={search} placeholder="Search questions, answers and results"
          aria-label="Search the history" onChange={(event) => setSearch(event.target.value)} />
        <button aria-pressed={missed} onClick={() => setMissed(!missed)}>Missed only</button>
      </div>
      {days.map(([name, list]) => (
        <div key={name}>
          <h2>{name}</h2>
          <ul className="entries">
            {list?.map((entry) => <EntryRow key={entry.id} entry={entry} onDelete={() => void remove(`/history/${entry.id}`)} />)}
          </ul>
        </div>
      ))}
      {loaded && !entries.length && (
        <p className="hint">{search || missed ? "Nothing matches." : "Calls appear here after an agent uses the phone."}</p>
      )}
      {(more || (entries.length > 0 && !search && !missed)) && (
        <div className="row spread">
          {more ? <button onClick={() => void load(entries.at(-1)?.id)}>Show older</button> : <span />}
          {!search && !missed && (
            <button className="quiet" onClick={() => {
              if (confirm("Delete the complete history? You cannot undo this.")) void remove("/history");
            }}><Trash2 aria-hidden />Delete all</button>
          )}
        </div>
      )}
    </section>
  );
}
