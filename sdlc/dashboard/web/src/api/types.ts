// Shapes returned by sdlc/dashboard/server/routes/*.py

export interface PhaseInfo { status: "not-started" | "in-progress" | "done"; started?: string; finished?: string }
export interface GateInfo { status: "pending" | "approved" | "approved-with-changes" | "rejected"; by?: string; date?: string; notes?: string }
export interface Checkpoint { id: string; title: string; covers: string; status: "ready-for-review" | "accepted" | "rejected"; created: string; reviewed?: string; notes?: string; decision_file?: string | null }
export interface Blocker { text: string; since: string }

export interface ProjectState {
  project: { name: string; client: string; docs_language: string; app_types: string[]; created: string };
  mode: "auto" | "supervised";
  phase: string;
  phases: Record<string, PhaseInfo>;
  gates: Record<string, GateInfo>;
  next_ids: Record<string, number>;
  checkpoints: Checkpoint[];
  blockers: Blocker[];
  updated?: string;
}

export interface StateResponse { initialized: boolean; state: ProjectState | null; phases: string[]; gates: Record<string, string>; user: string; root: string }

export interface FactoryEvent {
  ts: string; type: string; session?: string; agent?: string; role?: string; phase?: string; task?: string;
  ids?: string[]; by?: string; platform?: string; note?: string;
}

export interface Overview {
  phase: string | null; phases: Record<string, PhaseInfo>; gates: Record<string, GateInfo>;
  counts: Record<string, number>; trace_errors: number; tasks: Record<string, number>; feedback_open: number;
  decisions_waiting: number; context: Record<string, number>; agents_running: number; sessions_active: number;
  blockers: Blocker[]; recent: FactoryEvent[];
}

export interface Session { id: string; start: string; last: string; platform: string; roles: string[]; by: string; status: "active" | "ended" | "no-signal" }
export interface RunningAgent { session: string; role: string; start: string; note: string; task: string; phase: string; by: string; platform: string; status: "running" | "no-signal" }
export interface TimelineBar { kind: "subagent" | "task"; label: string; role: string; start: string; end: string | null; note: string }
export interface Activity { sessions: Session[]; agents: RunningAgent[]; tasks: { task: string; role: string; start: string; ids: string[] }[]; timeline: TimelineBar[] }
export interface EventStats { per_day: Record<string, Record<string, number>>; per_role: Record<string, Record<string, number>>; phase_changes: { ts: string; phase: string }[]; supervisors: string[]; total: number }

export type FileKind = "markdown" | "mermaid" | "html" | "image" | "pdf" | "text" | "binary";
export interface DocEntry { path: string; kind: FileKind }
export interface FileContent { path: string; kind: FileKind; size: number; mtime: number; content?: string }

export interface TraceNode { id: string; type: string; title: string; source: string; status: string; withdrawn: boolean; gaps: string[]; files?: string[] }
export interface TraceRow { uc: string; title: string; covers: string[]; tasks: string[]; tests: string[]; mts: string[] }
export interface Trace { phase: string; errors: string[]; nodes: TraceNode[]; edges: { source: string; target: string }[]; matrix: TraceRow[]; counts: Record<string, number> }

export interface ContextFile {
  path: string; category: string; size: number; mtime: number; status: "new" | "changed" | "processed";
  needs_export: boolean; unsorted: boolean; used_in: string; note: string; processed: string; phase: string;
}
export interface ContextList { files: ContextFile[]; removed: string[]; counts: Record<string, number> }

export interface Checklist { done: number; total: number; items: { text: string; done: boolean }[] }
export interface Task {
  id: string; title: string; status: string; priority: string; type: string; labels: string[]; assignees: string[];
  milestone: string; dependencies: string[]; ordinal: number | null; created: string; updated: string;
  description: string; covers: string[]; acceptance: Checklist; dod: Checklist; file: string;
}
export interface Backlog {
  tasks: Task[]; milestones: { id: string; title: string }[]; cli: boolean; statuses: string[]; priorities: string[];
  types: string[]; labels: string[]; phases: string[]; roles: string[]; configured: boolean;
}

export interface Question {
  id: string; title: string; category: string; blocks: string; options: { key: string; text: string }[];
  recommendation: string; asked: string; status: string; answer_file: string | null;
}
export interface Gate extends GateInfo { id: string; after: string; decision_file: string | null; report: string | null; ready: boolean }
export interface Decisions { questions: Question[]; gates: Gate[]; checkpoints: Checkpoint[]; waiting: number }

export type FeedbackStatus = "open" | "in-progress" | "fixed" | "rejected" | "closed";
export interface FeedbackItem {
  id: string; title: string; screen: string; x: number; y: number; covers: string[]; status: FeedbackStatus;
  author: string; created: string; comment: string; resolution: string; file: string;
}
export interface Screen { path: string; title: string; ucs: string[] }
export interface Feedback { items: FeedbackItem[]; screens: Screen[]; prototype_url: string; statuses: FeedbackStatus[] }

export interface GitFile { path: string; status: string; staged: boolean }
export interface GitStatus { branch: string; user: string; files: GitFile[]; commit_message: string; on_main: boolean; is_repo: boolean }

export interface ProjectInfo {
  project: Partial<ProjectState["project"]>; mode: string | null; phase: string | null; brief: string | null;
  supervisors: string[]; user: string; app_types: string[]; blockers: Blocker[];
  collaboration?: Collaboration;
}

/** Collaboration profile from .sdlc/flow.json (sdlc/standards/git.md); changed only with flow.py set. */
export interface Collaboration {
  collaboration: "team" | "solo"; configured: boolean; regulated: boolean;
  approvals: { main: number; release: number }; required_checks: string[];
}
