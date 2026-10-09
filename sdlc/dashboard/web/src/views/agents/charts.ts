import type { CustomSeriesRenderItem, EChartsOption } from "echarts";
import type { TimelineBar } from "../../api/types";

const KIND_COLOR: Record<TimelineBar["kind"], string> = { subagent: "#6366f1", task: "#10b981" };

const renderBar: CustomSeriesRenderItem = (_params, api) => {
  const row = api.value(2);
  const start = api.coord([api.value(0), row]);
  const end = api.coord([api.value(1), row]);
  const size = api.size?.([0, 1]);
  const height = (Array.isArray(size) ? size[1] : 20) * 0.6;
  return {
    type: "rect",
    shape: { x: start[0], y: start[1] - height / 2, width: Math.max(3, end[0] - start[0]), height, r: 3 },
    style: { fill: api.visual("color"), opacity: api.value(3) ? 0.55 : 1 },
  };
};

/** Gantt chart of subagent and task bars; open bars (no end) extend to `now`. */
export function ganttOption(bars: TimelineBar[], now: number, roleLabel: (role: string) => string): EChartsOption {
  const rows = [...new Set(bars.map((b) => b.label))];
  const data = bars.map((b) => ({
    name: `${b.label} · ${roleLabel(b.role)}${b.note ? ` — ${b.note}` : ""}`,
    value: [new Date(b.start).getTime(), b.end ? new Date(b.end).getTime() : now, rows.indexOf(b.label), b.end ? 0 : 1],
    itemStyle: { color: KIND_COLOR[b.kind] },
  }));
  return {
    tooltip: {
      formatter: (p: unknown) => {
        const item = p as { name: string; value: number[] };
        const [start, end] = item.value;
        const fmt = (ms: number) => new Date(ms).toLocaleString();
        return `${escape(item.name)}<br/>${fmt(start)} → ${fmt(end)}`;
      },
    },
    grid: { left: 140, right: 24, top: 16, bottom: 56 },
    dataZoom: [{ type: "slider", xAxisIndex: 0, height: 18, bottom: 8 }, { type: "inside", xAxisIndex: 0 }],
    xAxis: { type: "time" },
    yAxis: { type: "category", data: rows, inverse: true, axisLabel: { width: 130, overflow: "truncate" } },
    series: [{ type: "custom", renderItem: renderBar, encode: { x: [0, 1], y: 2 }, data }],
  };
}

/** Stacked bar chart of event counts per role (inner keys of `per_role`, e.g. event types). */
export function roleOption(perRole: Record<string, Record<string, number>>, roleLabel: (role: string) => string): EChartsOption {
  const roles = Object.keys(perRole);
  const keys = [...new Set(roles.flatMap((r) => Object.keys(perRole[r])))];
  return {
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    legend: { type: "scroll", bottom: 0 },
    grid: { left: 150, right: 24, top: 16, bottom: 40 },
    xAxis: { type: "value", minInterval: 1 },
    yAxis: { type: "category", data: roles.map(roleLabel), inverse: true },
    series: keys.map((k) => ({ type: "bar" as const, stack: "total", name: k, data: roles.map((r) => perRole[r][k] ?? 0) })),
  };
}

function escape(text: string): string {
  return text.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] ?? c);
}
