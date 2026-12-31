import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { AgentName, Choice, Model, Project, ProjectList } from "./types";
import { AGENT_NAMES, useApp } from "./ui";

export function useProjects() {
  const { run } = useApp();
  const [data, setData] = useState<ProjectList | null>(null);
  const load = useCallback(() => run(async () => setData(await api.get("/projects"))), []);
  useEffect(() => { void load(); }, [load]);
  const loading = data?.projects.some((project) => project.summary_state === "loading");
  useEffect(() => {
    if (!loading) return;
    const timer = setInterval(() => void api.get<ProjectList>("/projects").then(setData).catch(() => {}), 1500);
    return () => clearInterval(timer);
  }, [loading]);
  return { data, load };
}

const selectable = (values: { id: string; name: string }[], current: string) =>
  current && !values.some((value) => value.id === current) ? [...values, { id: current, name: current }] : values;

/** The agent, its model, and its effort. An empty value is the default of the CLI. */
export function AgentFields({ id, value, onChange }: { id: string; value: Choice; onChange: (value: Choice) => void }) {
  const [models, setModels] = useState<Record<AgentName, Model[]>>({ claude: [], codex: [] });
  useEffect(() => { api.get<Record<AgentName, Model[]>>("/agents/models").then(setModels).catch(() => {}); }, []);
  const list = models[value.agent];
  const model = list.find((item) => item.id === value.model);
  const efforts = model?.efforts ?? [...new Set(list.flatMap((item) => item.efforts))];
  return (
    <div className="agent-fields">
      <div className="field">
        <label htmlFor={`${id}-agent`}>Agent</label>
        <select id={`${id}-agent`} value={value.agent}
          onChange={(event) => onChange({ agent: event.target.value as AgentName, model: "", effort: "" })}>
          {Object.entries(AGENT_NAMES).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-model`}>Model</label>
        <select id={`${id}-model`} value={value.model}
          onChange={(event) => {
            const next = list.find((item) => item.id === event.target.value);
            const keep = !next || next.efforts.includes(value.effort);
            onChange({ ...value, model: event.target.value, effort: keep ? value.effort : "" });
          }}>
          <option value="">Default</option>
          {selectable(list, value.model).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </div>
      <div className="field">
        <label htmlFor={`${id}-effort`}>Effort</label>
        <select id={`${id}-effort`} value={value.effort} onChange={(event) => onChange({ ...value, effort: event.target.value })}>
          <option value="">Default</option>
          {selectable(efforts.map((name) => ({ id: name, name })), value.effort).map((item) =>
            <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </div>
    </div>
  );
}

const NEW = { name: "", folder: "", number: "", summary: "", agent: "claude" as AgentName, model: "", effort: "" };

function ProjectDialog({ project, folders, onClose }: { project?: Project; folders: string[]; onClose: (changed: boolean) => void }) {
  const { run } = useApp();
  const dialog = useRef<HTMLDialogElement>(null);
  const [value, setValue] = useState({ ...NEW, ...project });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { dialog.current?.showModal(); }, []);
  const set = (part: Partial<typeof value>) => { setValue({ ...value, ...part }); setError(""); };
  const save = async () => {
    setBusy(true);
    try {
      const { name, folder, number, summary, agent, model, effort } = value;
      const body = { name: name.trim(), folder, number, summary: summary.trim(), agent, model, effort };
      await (project ? api.put(`/projects/${project.id}`, body) : api.post("/projects", body));
      onClose(true);
    } catch (problem) {
      setError((problem as Error).message);  // A toast would be behind the dialog.
      setBusy(false);
    }
  };
  return (
    <dialog ref={dialog} onClose={() => onClose(false)}>
      <form onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <h1>{project ? project.name : "Add a project"}</h1>
        <div className="field">
          <label htmlFor="project-folder">Folder</label>
          <select id="project-folder" value={value.folder} onChange={(event) => {
            const folder = event.target.value;
            set({ folder, name: !value.name || value.name === value.folder ? folder : value.name });
          }}>
            <option value="" disabled>Select a folder</option>
            {selectable(folders.map((name) => ({ id: name, name })), value.folder).map((item) =>
              <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="project-name">Name</label>
          <input id="project-name" value={value.name} maxLength={60} onChange={(event) => set({ name: event.target.value })} />
          <p className="hint">Say this name to the operator.</p>
        </div>
        <div className="field">
          <label htmlFor="project-number">Phone number (optional)</label>
          <input id="project-number" inputMode="numeric" maxLength={8} value={value.number}
            onChange={(event) => set({ number: event.target.value.replace(/\D/g, "") })} />
        </div>
        <AgentFields id="project" value={value} onChange={set} />
        <div className="field">
          <label htmlFor="project-summary">Summary for the operator</label>
          <textarea id="project-summary" rows={5} maxLength={4000} value={value.summary}
            placeholder={project ? "" : "Leave this empty. The operator model reads the project and writes it."}
            onChange={(event) => set({ summary: event.target.value })} />
        </div>
        {error && <p role="alert">{error}</p>}
        <div className="row spread">
          {project && <button type="button" className="quiet" onClick={() => {
            if (confirm(`Remove ${project.name} from the phone? The folder does not change.`)) {
              void run(() => api.delete(`/projects/${project.id}`)).then(() => onClose(true));
            }
          }}>Remove</button>}
          <button type="button" onClick={() => onClose(false)}>Cancel</button>
          <button className="primary" disabled={busy || !value.folder || !value.name.trim()}>{project ? "Save" : "Add"}</button>
        </div>
      </form>
    </dialog>
  );
}

export function ProjectsPage() {
  const { run, startAgent } = useApp();
  const { data, load } = useProjects();
  const [editing, setEditing] = useState<{ project?: Project } | null>(null);
  if (!data) return null;
  return (
    <section>
      <h1>Projects</h1>
      <p>Dial the number of a project, or call the operator and say its name.</p>
      <ul className="projects">
        {data.projects.map((project) => (
          <li key={project.id}>
            <header>
              {project.number && <kbd>{project.number}</kbd>}
              <span>
                <b>{project.name}</b>
                <small>{[AGENT_NAMES[project.agent], project.model, project.effort, project.folder !== project.name && project.folder]
                  .filter(Boolean).join(" · ")}</small>
              </span>
              <button onClick={() => startAgent(project)}>Start</button>
              <button onClick={() => setEditing({ project })}>Edit</button>
            </header>
            {project.summary && <p>{project.summary}</p>}
            {project.summary_state === "loading" ? <p className="hint" role="status">The operator model reads the project…</p> : (
              <>
                {project.summary_state && <p className="hint" role="alert">{project.summary_state}</p>}
                <button className="quiet" onClick={() => void run(() => api.post(`/projects/${project.id}/summary`)).then(load)}>
                  {project.summary ? "Write the summary again" : "Write a summary"}
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      <button className="primary" onClick={() => setEditing({})}>Add a project</button>
      {editing && <ProjectDialog project={editing.project} folders={data.folders}
        onClose={(changed) => { setEditing(null); if (changed) void load(); }} />}
    </section>
  );
}
