// The Bridge protocol. See docs/protocol.md.

export type Agent = "codex" | "claude" | "demo";
export type Kind = "question" | "approval" | "result";

export interface Session {
  id: string;
  agent: Agent;
  project: string;
  label: string;
  terminal: string;
  state: "starting" | "working" | "idle";
  rings: boolean;
  can_open: boolean;
}

export interface Question {
  text: string;
  header: string;
  options: string[];
}

export interface Approval {
  title: string;
  subject: string;
  detail: string;
  reason: string;
  decidable: boolean;
}

export interface CallEvent {
  id: string;
  session_id: string;
  label: string;
  kind: Kind;
  text: string;
  missed: boolean;
  questions: Question[];
  approval: Approval | null;
  speech_state: "idle" | "loading" | "ready" | "error";
  speech_error: string | null;
}

export interface Waiting {
  id: string;
  session_id: string;
  label: string;
  kind: Kind;
  preview: string;
  missed: boolean;
  rings: boolean;
}

export interface TerminalInfo {
  id: string;
  agent: Agent;
  project: string;
  created: number;
  exit_code: number | null;
  attached: boolean;
}

export interface Snapshot {
  line: "on_hook" | "ringing" | "off_hook";
  external: boolean;
  session: Session | null;
  ringing: { event_id: string; session_id: string; label: string; kind: Kind; remaining_seconds: number } | null;
  current: CallEvent | null;
  queue: Waiting[];
  others_waiting: number;
  sessions: Session[];
  last: { id: number; action: "answered" | "allowed" | "denied" | "task"; label: string; status: string } | null;
  do_not_disturb: boolean;
  station: { enabled: boolean; connected: boolean; handset_up: boolean; virtual: boolean; mac_audio: boolean };
  /** True with `redphone serve --debug`. */
  debug: boolean;
  story: { story: string; language: Language; video: boolean; step: number; preparing: boolean; error: string } | null;
  terminals: TerminalInfo[];
}

export interface HistoryEntry {
  id: number;
  created: number;
  closed: number | null;
  agent: Agent;
  project: string;
  label: string;
  kind: Kind | "task";
  outcome: string | null;
  status: string | null;
  missed: boolean;
  content: { text?: string; questions?: Question[] } & Partial<Approval>;
  reply: string[] | null;
}

export type AgentName = "claude" | "codex";

/** An agent and its model. An empty value is the default of the CLI. */
export interface Choice {
  agent: AgentName;
  model: string;
  effort: string;
}

export interface Model {
  id: string;
  name: string;
  efforts: string[];
}

export interface Project extends Choice {
  id: string;
  name: string;
  folder: string;
  number: string;
  summary: string;
  /** Empty, "loading", or an error. */
  summary_state: string;
}

export interface ProjectList {
  folder: string;
  folders: string[];
  projects: Project[];
}

export interface SpeechModel {
  id: string;
  name: string;
  megabytes: number;
  voices: string[];
  /** "ready", "missing", "loading", or an error. */
  state: string;
}

export type Language = "ru" | "en";

export interface Settings {
  tts: string;
  stt: string;
  voice: string;
  language: Language;
  detect_language: boolean;
  phone_language: Language;
  speech_speed: number;
  end_seconds: number;
  speech_threshold: number;
  vocabulary: string;
  ring_seconds: number;
  do_not_disturb: boolean;
  hold_sound: "canon" | "elise" | "tone";
  projects_dir: string;
  operator: Choice & { number: string };
}

export interface StationStatus {
  line: number;
  handset_up: number;
  key: string;
  key_count: number;
  uptime_ms: number;
  audio_packets: number;
  lost_packets: number;
  bad_packets: number;
  underruns: number;
  lost_adc_blocks: number;
}

/** One entry of the debug log. The other fields depend on the name. */
export interface LogEntry {
  time: number;
  call: string;
  source: "phone" | "software" | "speech";
  name: string;
  sound?: string;
  [field: string]: unknown;
}
