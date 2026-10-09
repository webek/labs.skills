import type { Task } from "../../api/types";

export type Source = "" | "human" | "other";

export interface TaskFilter { text: string; covers: string; phase: string; role: string; source: Source; milestone: string }

export const EMPTY_FILTER: TaskFilter = { text: "", covers: "", phase: "", role: "", source: "", milestone: "" };

/** Label added by the server to tasks created in the dashboard (routes/backlog.py). */
export const HUMAN_LABEL = "source:human";

function asList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String);
  return typeof value === "string" && value ? [value] : [];
}

/** Front matter lists with a single value may arrive as plain strings. */
export function normalizeTask(task: Task): Task {
  return { ...task, labels: asList(task.labels), assignees: asList(task.assignees), dependencies: asList(task.dependencies), covers: asList(task.covers) };
}

export function labelValue(task: Task, prefix: string): string {
  return task.labels.find((l) => l.startsWith(`${prefix}:`))?.slice(prefix.length + 1) ?? "";
}

/** `milestones` holds the accepted milestone values (ID and title) when a milestone filter is set. */
export function matches(task: Task, f: TaskFilter, milestones: string[] = []): boolean {
  const text = f.text.trim().toLowerCase();
  if (text && !`${task.id} ${task.title} ${task.description}`.toLowerCase().includes(text)) return false;
  const covers = f.covers.trim().toUpperCase();
  if (covers && !task.covers.some((c) => c.includes(covers))) return false;
  if (f.phase && labelValue(task, "phase") !== f.phase) return false;
  if (f.role && labelValue(task, "role") !== f.role) return false;
  const human = task.labels.includes(HUMAN_LABEL);
  if (f.source === "human" && !human) return false;
  if (f.source === "other" && human) return false;
  return !f.milestone || milestones.some((m) => m.toLowerCase() === task.milestone.toLowerCase());
}

/** Board order: ordinal first, then priority, then ID. */
export function compareTasks(priorities: string[]) {
  const rank = (p: string) => {
    const i = priorities.indexOf(p);
    return i < 0 ? priorities.length : i;
  };
  return (a: Task, b: Task) =>
    (a.ordinal ?? Number.MAX_SAFE_INTEGER) - (b.ordinal ?? Number.MAX_SAFE_INTEGER)
    || rank(a.priority) - rank(b.priority)
    || a.id.localeCompare(b.id, undefined, { numeric: true });
}
