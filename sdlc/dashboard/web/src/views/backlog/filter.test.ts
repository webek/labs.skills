import { describe, expect, it } from "vitest";
import type { Task } from "../../api/types";
import { EMPTY_FILTER, HUMAN_LABEL, compareTasks, matches, normalizeTask } from "./filter";

const checklist = { done: 0, total: 0, items: [] };

function task(over: Partial<Task>): Task {
  return {
    id: "TASK-001", title: "Implement login", status: "To Do", priority: "Medium", type: "feature",
    labels: ["phase:implementation", "role:developer"], assignees: [], milestone: "06 implementation",
    dependencies: [], ordinal: null, created: "", updated: "", description: "Covers: UC-001", covers: ["UC-001"],
    acceptance: checklist, dod: checklist, file: "backlog/tasks/task-001.md", ...over,
  };
}

describe("normalizeTask", () => {
  it("turns single front matter values into lists", () => {
    const raw = { ...task({}), labels: "blocked", covers: "UC-002" } as unknown as Task;
    const t = normalizeTask(raw);
    expect(t.labels).toEqual(["blocked"]);
    expect(t.covers).toEqual(["UC-002"]);
  });
});

describe("matches", () => {
  it("filters by text, covered ID, phase, role, and source", () => {
    const t = task({});
    expect(matches(t, EMPTY_FILTER)).toBe(true);
    expect(matches(t, { ...EMPTY_FILTER, text: "LOGIN" })).toBe(true);
    expect(matches(t, { ...EMPTY_FILTER, covers: "uc-001" })).toBe(true);
    expect(matches(t, { ...EMPTY_FILTER, covers: "UC-002" })).toBe(false);
    expect(matches(t, { ...EMPTY_FILTER, phase: "ux" })).toBe(false);
    expect(matches(t, { ...EMPTY_FILTER, role: "developer" })).toBe(true);
    expect(matches(t, { ...EMPTY_FILTER, source: "human" })).toBe(false);
    expect(matches(task({ labels: [HUMAN_LABEL] }), { ...EMPTY_FILTER, source: "human" })).toBe(true);
  });

  it("matches milestones by ID or title, ignoring case", () => {
    const f = { ...EMPTY_FILTER, milestone: "m-6" };
    expect(matches(task({}), f, ["m-6", "06 Implementation"])).toBe(true);
    expect(matches(task({}), f, ["m-5", "05 ux + G1"])).toBe(false);
  });
});

describe("compareTasks", () => {
  it("orders by ordinal, then priority, then numeric ID", () => {
    const order = compareTasks(["Critical", "High", "Medium", "Low"]);
    const tasks = [
      task({ id: "TASK-10", priority: "Low" }),
      task({ id: "TASK-2", priority: "Low" }),
      task({ id: "TASK-3", priority: "High" }),
      task({ id: "TASK-4", priority: "Low", ordinal: 0 }),
    ];
    expect(tasks.sort(order).map((t) => t.id)).toEqual(["TASK-4", "TASK-3", "TASK-2", "TASK-10"]);
  });
});
