import { useSend } from "../../api/client";

export interface TaskChange { status?: string; priority?: string; comment?: string }

/** PATCH /api/backlog/tasks/{id}; the server applies it through the Backlog.md CLI. */
export function useTaskChange() {
  return useSend<{ id: string; change: TaskChange }>(
    "patch",
    (b) => `/api/backlog/tasks/${encodeURIComponent(b.id)}`,
    ["backlog", "overview"],
    (b) => b.change,
  );
}
