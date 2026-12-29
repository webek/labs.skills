// Shapes returned by sdlc/dashboard/server/routes/*.py

export interface PhaseInfo { status: "not-started" | "in-progress" | "done"; started?: string; finished?: string }
export interface GateInfo { status: "pending" | "approved" | "approved-with-changes" | "rejected" | "reopened"; by?: string; date?: string; notes?: string }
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
  decisions_waiting: number; questions_open: number; context: Record<string, number>; agents_running: number; sessions_active: number;
  blockers: Blocker[]; recent: FactoryEvent[];
}

export interface Session { id: string; start: string; last: string; platform: string; roles: string[]; by: string; status: "active" | "ended" | "no-signal" }
export interface RunningAgent { session: string; role: string; start: string; note: string; task: string; phase: string; by: string; platform: string; status: "running" | "no-signal" }
export interface TimelineBar { kind: "subagent" | "task"; label: string; role: string; start: string; end: string | null; note: string }
export interface Activity { sessions: Session[]; agents: RunningAgent[]; tasks: { task: string; role: string; start: string; ids: string[] }[]; timeline: TimelineBar[] }
export interface EventStats { per_day: Record<string, Record<string, number>>; per_role: Record<string, Record<string, number>>; phase_changes: { ts: string; phase: string }[]; supervisors: string[]; total: number; malformed: number }

// sdlc/tools/events.py harness_activity() via routes/events.py: who works now and the harness switches
export interface HarnessCurrent { platform: string; label: string; since: string; last: string; state: "working" | "idle"; source?: "autopilot" }
export interface HarnessSegment { platform: string; start: string; end: string; events: number }
export interface HarnessSwitch { ts: string; from: string; to: string; after: string; reason: string }
export interface HarnessActivity {
  current: HarnessCurrent | null; segments: HarnessSegment[]; switches: HarnessSwitch[]; switch_count: number;
  events: Record<string, number>; malformed: number; handoff: HandoffStatus;
}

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

// sdlc/tools/questions.py via routes/questions.py
export interface AnswerDraft { answer: string; notes: string; by: string; ts: string }
export interface HandedOver extends AnswerDraft { submitted_at: string; submitted_by: string; file: string; applied: string | null }
export interface OpenQuestion {
  id: string; source: "decision" | "interview"; title: string; group: string; blocks: string;
  options: { key: string; text: string }[]; recommendation: string; default: string; priority: string; asked: string;
  status: "open" | "submitted" | "answered"; answer_file: string | null; file: string; recorded_answer?: string;
  draft: AnswerDraft | null; submitted: HandedOver | null;
}
export interface Questions {
  items: OpenQuestion[];
  counts: { open: number; drafts: number; unanswered: number; submitted: number; pending: number };
  last_submit: string | null;
}

// sdlc/tools/usage.py via routes/usage.py
export interface TokenTotals { input: number; output: number; cache_read: number; cache_write: number; calls: number; cost: number }
export interface UsageRow extends TokenTotals { models: Record<string, number>; model: string }
export interface AgentUsage extends UsageRow { session: string; agent: string; role: string; harness: string; first: string; last: string }
export interface SessionUsage extends UsageRow { session: string; title: string; harness: string; first: string; last: string; agents: number }
export interface RoleUsage extends UsageRow { role: string; configured: string; effort: string; tier: string }
export interface LimitWindow { used_percentage: number | null; resets_at: number | null; expired?: boolean }
export interface LiveSession { ts: string; model: string; model_name: string; cost_usd: number | null; context_pct: number | null; name: string; agent: string }
export interface Autopilot { ts: string; state: "running" | "paused-limit" | "waiting-people" | "done" | "stopped" | "error" | "billing"; round: number; harness?: string; session: string | null; waiting?: string[]; until?: number }
export interface Harness { name: string; status: "ready" | "limited" | "error" | "billing" | "missing" | "disabled"; until: number | null; session: string | null; rounds: number; last_run: string | null; reason: string; command: string }
export interface ModelChoice { role: string; tier: string; platform: string; model: string; effort: string }
export interface ModelPolicy {
  tiers: Record<string, { use: string; claude: { model: string; effort?: string }; codex: { model: string; effort?: string } }>;
  roles: { role: string; tier: string; claude: ModelChoice; codex: ModelChoice }[];
}
export interface HandoffStatus { ts: string | null; from: string | null; reason: string | null; session: string | null; taken_by: string | null; taken_at: string | null; notes: number; file: string | null }
export interface CodexLimits { updated: string; primary?: LimitWindow & { window_minutes?: number }; secondary?: LimitWindow & { window_minutes?: number } }
export interface Limits {
  five_hour: LimitWindow | null; seven_day: LimitWindow | null;
  spend_limit: { used_percentage?: number; resets_at?: number; used_usd?: number; limit_usd?: number; period?: string } | null;
  updated: string | null; available: boolean; sessions: Record<string, LiveSession>;
  paused: { since: string; error: string; message: string; resets_at: number | null; session: string } | null;
  billing?: { since: string; error: string; session: string } | null;
  autopilot: Autopilot | null; harnesses?: Harness[];
}
// routes/live.py: who works now (presence), agent runs started by autopilot or the factory, their logs
export type HarnessName = "claude-code" | "codex" | "copilot";
export interface Presence {
  harness: string; session: string; role: string | null; task: string | null; pid: number | null; host: string | null;
  since: string; heartbeat: string; source: string | null;
}
export type RunStatus = "running" | "ok" | "error" | "limit" | "timeout" | "killed";
export interface RunTokens { input: number; output: number; cache_read: number; cache_write: number }
export interface RunRecord {
  id: string; task: string | null; title: string | null; role: string | null; harness: string; model: string | null; tier: string | null;
  status: RunStatus; start: string; end: string | null; pid: number | null; cwd: string | null; exit: number | null;
  tokens: RunTokens; cost_usd: number | null; calls: number | null; last_message: string | null; log: string | null;
}
export interface LiveResponse {
  presence: Presence[]; preferred: string | null; runs: RunRecord[]; recent_runs: RunRecord[]; events: FactoryEvent[];
}
export interface RunLog { offset: number; text: string; done: boolean }

export interface Usage {
  days: number; since: string; totals: TokenTotals; windows: Record<string, TokenTotals & { since: string }>;
  sessions: SessionUsage[]; agents: AgentUsage[]; roles: RoleUsage[]; models: (TokenTotals & { model: string })[];
  per_day: Record<string, TokenTotals>; limit_hits: { ts: string; kind: string; message: string; session: string }[];
  limits: Limits; source: string[]; autopilot: Autopilot | null;
  harnesses: Harness[]; policy: ModelPolicy | null; handoff: HandoffStatus; codex_limits: CodexLimits | null;
}
