import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { useProjects } from "./projects";
import type { AgentName, Project, Session, TerminalInfo } from "./types";
import { AGENT_NAMES, go, useApp } from "./ui";

export function LaunchDialog({ preset, onClose }: { preset?: Project; onClose: () => void }) {
  const { run, notify } = useApp();
  const dialog = useRef<HTMLDialogElement>(null);
  const [agent, setAgent] = useState<AgentName>(preset?.agent ?? "claude");
  const { data } = useProjects();
  const [filter, setFilter] = useState("");
  // A registered project, or a folder without its own entry
  const [chosen, setChosen] = useState<{ folder: string; project?: Project } | null>(preset ? { folder: preset.folder, project: preset } : null);
  const [task, setTask] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { dialog.current?.showModal(); }, []);

  const entries = data ? [
    ...data.projects.map((project) => ({ key: project.id, name: project.name, folder: project.folder, project })),
    ...data.folders.filter((name) => !data.projects.some((project) => project.folder === name))
      .map((name) => ({ key: name, name, folder: name, project: undefined })),
  ] : [];
  const shown = entries.filter(({ name }) => name.toLowerCase().includes(filter.trim().toLowerCase()));
  const choose = (entry: { folder: string; project?: Project }) => {
    setChosen(entry);
    if (entry.project) setAgent(entry.project.agent);
  };
  const name = chosen?.project?.name ?? chosen?.folder;
  const start = async () => {
    if (!chosen) return;
    setBusy(true);
    await run(async () => {
      const project = chosen.folder;
      if (task.trim()) {
        const session = await api.post<Session>("/agents", {
          agent, project, task,
          // The model belongs to the default agent of the project.
          ...(chosen.project?.agent === agent && { model: chosen.project.model, effort: chosen.project.effort }),
        });
        onClose();
        notify(`${session.label} started. The phone rings when it needs you.`);
        go("/");
        return;
      }
      const terminal = await api.post<TerminalInfo>("/terminals", { agent, project });
      onClose();
      go(`/terminal/${terminal.id}`);
    });
    setBusy(false);
  };
  return (
    <dialog ref={dialog} onClose={onClose} onClick={(event) => { if (event.target === dialog.current) onClose(); }}>
      <form onSubmit={(event) => { event.preventDefault(); void start(); }}>
        <h1>Start an agent</h1>
        <fieldset className="segments">
          <legend>Agent</legend>
          {(["claude", "codex"] as const).map((name) => (
            <label key={name}>
              <input type="radio" name="agent" checked={agent === name} onChange={() => setAgent(name)} />
              {name === "claude" ? "Claude Code" : "Codex"}
            </label>
          ))}
        </fieldset>
        <fieldset className="folders">
          <legend>Project</legend>
          <input id="project-filter" type="search" value={filter} onChange={(event) => setFilter(event.target.value)}
            placeholder={data ? `Find a project or a folder in ${data.folder}` : "Loading…"} aria-label="Find a project"
            onKeyDown={(event) => {
              if (event.key !== "Enter") return;
              event.preventDefault();
              if (shown.length) choose(shown[0]);
            }} />
          <div className="folder-list">
            {shown.map((entry) => (
              <label key={entry.key}>
                <input type="radio" name="project" onChange={() => choose(entry)}
                  checked={chosen?.folder === entry.folder && chosen.project?.id === entry.project?.id} />
                <span>{entry.name}{entry.project && <small>{AGENT_NAMES[entry.project.agent]}</small>}</span>
              </label>
            ))}
            {data && !shown.length && <p className="hint">No folder matches. You can change the projects folder in the settings on the Mac.</p>}
          </div>
        </fieldset>
        <label htmlFor="first-task">First task (optional)</label>
        <textarea id="first-task" autoFocus={Boolean(preset)} rows={3} maxLength={4000} value={task} onChange={(event) => setTask(event.target.value)}
          placeholder="With a task, the agent works in the background. Without a task, its terminal opens." />
        <div className="row spread">
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={!chosen || busy}>{busy ? "Starting…" : name ? `Start in ${name}` : "Select a project"}</button>
        </div>
      </form>
    </dialog>
  );
}
