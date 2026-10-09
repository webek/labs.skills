import { Position, type Edge, type Node } from "@xyflow/react";
import type { CSSProperties } from "react";
import type { PhaseInfo } from "../../api/types";

/** Subagent roles that work in each phase. */
export const PHASE_ROLES: Record<string, string[]> = {
  intake: ["business-analyst"], discovery: ["business-analyst"], requirements: ["business-analyst"],
  "use-cases": ["business-analyst"], architecture: ["solution-architect"], ux: ["ux-designer"],
  implementation: ["developer", "code-reviewer"], verification: ["qa-engineer", "security-auditor"],
  documentation: ["technical-writer"], acceptance: ["business-analyst"], deployment: ["devops-engineer"],
};

/** Artifact folder written in each phase (sdlc/standards/documentation.md). */
export const PHASE_FOLDER: Record<string, string> = {
  intake: "context/", discovery: "docs/00-discovery/", requirements: "docs/01-requirements/",
  "use-cases": "docs/02-use-cases/", architecture: "docs/03-architecture/", ux: "docs/04-ux/",
  implementation: "docs/05-implementation/", verification: "docs/06-quality/", documentation: "docs/user-guide/",
  acceptance: "docs/07-manual-testing/", deployment: "docs/08-deployment/",
};

export const ORCHESTRATOR = "orchestrator";
export type FlowNode = Node<{ label: string }>;

const ROW = 64;
const COL = 280;

function nodeStyle(active: boolean, done = false): CSSProperties {
  return {
    width: 200, borderRadius: 8, fontSize: 12, color: "var(--text)",
    border: `${active ? 2 : 1}px solid ${active ? "var(--accent)" : done ? "var(--ok)" : "var(--border)"}`,
    background: active ? "color-mix(in srgb, var(--accent) 16%, var(--panel))" : "var(--panel)",
  };
}

/** Builds the phases → roles → folders diagram; the current phase and active roles are highlighted. */
export function buildGraph(opts: {
  phases: string[]; info: Record<string, PhaseInfo>; current: string | null; activeRoles: Set<string>;
  label: (kind: "phase" | "role", key: string) => string;
}): { nodes: FlowNode[]; edges: Edge[] } {
  const { phases, info, current, activeRoles, label } = opts;
  const roles = [...new Set(phases.flatMap((p) => PHASE_ROLES[p] ?? []))];
  const folders = [...new Set(phases.map((p) => PHASE_FOLDER[p]).filter(Boolean))];
  const height = phases.length * ROW;
  const center = (n: number, i: number) => i * ROW + (height - n * ROW) / 2;
  const raw: FlowNode[] = [
    { id: `role:${ORCHESTRATOR}`, position: { x: 0, y: height / 2 - ROW / 2 }, data: { label: label("role", ORCHESTRATOR) },
      style: nodeStyle(activeRoles.has(ORCHESTRATOR)) },
    ...phases.map((p, i): FlowNode => ({
      id: `phase:${p}`, position: { x: COL, y: i * ROW }, data: { label: label("phase", p) },
      style: nodeStyle(p === current, info[p]?.status === "done"),
    })),
    ...roles.map((r, i): FlowNode => ({
      id: `role:${r}`, position: { x: COL * 2, y: center(roles.length, i) }, data: { label: label("role", r) },
      style: nodeStyle(activeRoles.has(r)),
    })),
    ...folders.map((f, i): FlowNode => ({
      id: `folder:${f}`, position: { x: COL * 3, y: center(folders.length, i) }, data: { label: f },
      style: { ...nodeStyle(false), fontFamily: "ui-monospace, Consolas, monospace" },
    })),
  ];
  const nodes = raw.map((n) => ({ ...n, sourcePosition: Position.Right, targetPosition: Position.Left }));
  const edges = new Map<string, Edge>();
  const add = (source: string, target: string, hot: boolean) => {
    const id = `${source}->${target}`;
    const animated = hot || !!edges.get(id)?.animated;
    edges.set(id, { id, source, target, animated, style: animated ? { stroke: "var(--accent)", strokeWidth: 2 } : undefined });
  };
  for (const p of phases) {
    const isCurrent = p === current;
    add(`role:${ORCHESTRATOR}`, `phase:${p}`, isCurrent);
    for (const r of PHASE_ROLES[p] ?? []) {
      add(`phase:${p}`, `role:${r}`, isCurrent);
      if (PHASE_FOLDER[p]) add(`role:${r}`, `folder:${PHASE_FOLDER[p]}`, isCurrent || activeRoles.has(r));
    }
  }
  return { nodes, edges: [...edges.values()] };
}
