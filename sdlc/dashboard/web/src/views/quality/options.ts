import type { EChartsOption } from "echarts";
import type { Checkpoint, EventStats, Task, Trace } from "../../api/types";

const DAY_MS = 86_400_000;

/** Local calendar days (YYYY-MM-DD) from `count - 1` days ago until today. */
export function lastDays(count: number, now = new Date()): string[] {
  const out: string[] = [];
  for (let i = count - 1; i >= 0; i--) {
    const d = new Date(now.getTime() - i * DAY_MS);
    out.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`);
  }
  return out;
}

const dayOf = (value: string) => value.slice(0, 10);

/** Open and done task counts per day: open = created by that day and not finished by that day. */
export function burndown(tasks: Task[], days: string[]): { open: number[]; done: number[] } {
  const open: number[] = [];
  const done: number[] = [];
  for (const day of days) {
    let o = 0;
    let d = 0;
    for (const task of tasks) {
      if (!task.created || dayOf(task.created) > day) continue;
      const finished = task.status === "Done" && dayOf(task.updated || task.created) <= day;
      if (finished) d++;
      else o++;
    }
    open.push(o);
    done.push(d);
  }
  return { open, done };
}

export function burndownOption(days: string[], data: { open: number[]; done: number[] }, labels: { open: string; done: string }): EChartsOption {
  return {
    tooltip: { trigger: "axis" },
    legend: { data: [labels.open, labels.done] },
    grid: { left: 40, right: 16, bottom: 30, top: 36 },
    xAxis: { type: "category", data: days.map((d) => d.slice(5)) },
    yAxis: { type: "value", minInterval: 1 },
    series: [
      { name: labels.open, type: "line", data: data.open, areaStyle: { opacity: 0.15 }, smooth: true },
      { name: labels.done, type: "line", data: data.done, smooth: true },
    ],
  };
}

export function phaseOption(changes: EventStats["phase_changes"], phases: string[], phaseLabel: (p: string) => string): EChartsOption {
  const points: [string, number][] = changes
    .map((c): [string, number] => [c.ts, phases.indexOf(c.phase)])
    .filter(([, index]) => index >= 0);
  if (points.length > 0) points.push([new Date().toISOString(), points[points.length - 1][1]]);
  return {
    tooltip: { trigger: "axis", valueFormatter: (v) => phaseLabel(phases[Number(v)] ?? "") },
    grid: { left: 120, right: 16, bottom: 30, top: 16 },
    xAxis: { type: "time" },
    yAxis: {
      type: "value", min: 0, max: Math.max(0, phases.length - 1), interval: 1,
      axisLabel: { formatter: (v: number) => phaseLabel(phases[v] ?? "") },
    },
    series: [{ type: "line", step: "end", data: points, symbolSize: 6 }],
  };
}

export function eventsOption(perDay: EventStats["per_day"], days: string[]): EChartsOption {
  const types = [...new Set(Object.values(perDay).flatMap((c) => Object.keys(c)))].sort();
  return {
    tooltip: { trigger: "axis" },
    legend: { type: "scroll", data: types },
    grid: { left: 40, right: 16, bottom: 30, top: 36 },
    xAxis: { type: "category", data: days.map((d) => d.slice(5)) },
    yAxis: { type: "value", minInterval: 1 },
    series: types.map((type) => ({ name: type, type: "bar" as const, stack: "events", data: days.map((d) => perDay[d]?.[type] ?? 0) })),
  };
}

export function gapsOption(trace: Trace): EChartsOption {
  const perType: Record<string, number> = {};
  for (const node of trace.nodes) {
    if (node.gaps.length > 0) perType[node.type] = (perType[node.type] ?? 0) + 1;
  }
  const types = Object.keys(perType).sort();
  return {
    tooltip: { trigger: "axis" },
    grid: { left: 40, right: 16, bottom: 30, top: 16 },
    xAxis: { type: "category", data: types },
    yAxis: { type: "value", minInterval: 1 },
    series: [{ type: "bar", data: types.map((t) => perType[t]), itemStyle: { color: "#b45309" } }],
  };
}

export function checkpointsOption(checkpoints: Checkpoint[], statusLabel: (s: string) => string): EChartsOption {
  const counts: Record<string, number> = {};
  for (const cp of checkpoints) counts[cp.status] = (counts[cp.status] ?? 0) + 1;
  return {
    tooltip: { trigger: "item" },
    legend: { bottom: 0 },
    series: [{
      type: "pie", radius: ["40%", "70%"],
      data: Object.entries(counts).map(([status, value]) => ({ name: statusLabel(status), value })),
    }],
  };
}

export function countsOption(counts: Record<string, number>, keys: string[]): EChartsOption {
  return {
    tooltip: { trigger: "axis" },
    grid: { left: 40, right: 16, bottom: 30, top: 16 },
    xAxis: { type: "category", data: keys },
    yAxis: { type: "value", minInterval: 1 },
    series: [{ type: "bar", data: keys.map((k) => counts[k] ?? 0) }],
  };
}
