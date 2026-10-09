import { Background, Controls, MiniMap, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo } from "react";
import type { Trace, TraceNode } from "../../api/types";
import { Badge, Card, Empty } from "../../components/ui";
import { useT, type Dict } from "../../i18n";
import { navigate } from "../../router";

const dict: Dict = {
  pl: { errors: "Błędy śledzenia ({n})", "no.errors": "Brak błędów śledzenia.", legend: "Czerwona ramka = luka, wyszarzony = wycofany. Kliknij węzeł, aby zobaczyć szczegóły." },
  en: { errors: "Trace errors ({n})", "no.errors": "No trace errors.", legend: "Red border = gap, greyed out = withdrawn. Click a node for details." },
};

/** Layer per node type: REQ/NFR → UC → TASK → TEST → MTS, other types (ADR, RISK, CR, FB) last. */
const COLUMN: Record<string, number> = { REQ: 0, NFR: 0, UC: 1, TASK: 2, TEST: 3, MTS: 4 };
const OTHER_COLUMN = 5;
const COL_WIDTH = 260;
const ROW_HEIGHT = 70;

function nodeStyle(n: TraceNode) {
  return {
    width: 220, fontSize: 12, textAlign: "left" as const, background: "var(--panel)", color: "var(--text)",
    border: `${n.gaps.length > 0 ? 2 : 1}px solid ${n.gaps.length > 0 ? "var(--danger)" : "var(--border)"}`,
    opacity: n.withdrawn ? 0.45 : 1,
  };
}

function layout(trace: Trace): { nodes: Node[]; edges: Edge[] } {
  const rows = new Map<number, number>();
  const sorted = [...trace.nodes].sort((a, b) => a.id.localeCompare(b.id, undefined, { numeric: true }));
  const nodes: Node[] = sorted.map((n) => {
    const col = COLUMN[n.type] ?? OTHER_COLUMN;
    const row = rows.get(col) ?? 0;
    rows.set(col, row + 1);
    const gaps = n.gaps.length > 0 ? ` (${n.gaps.join(", ")})` : "";
    return {
      id: n.id, position: { x: col * COL_WIDTH, y: row * ROW_HEIGHT }, style: nodeStyle(n),
      data: { label: `${`${n.id} · ${n.title}`.slice(0, 80)}${gaps}` },
    };
  });
  const ids = new Set(trace.nodes.map((n) => n.id));
  const edges: Edge[] = trace.edges
    .filter((e) => ids.has(e.source) && ids.has(e.target))
    .map((e) => ({ id: `${e.source}->${e.target}`, source: e.target, target: e.source }));
  return { nodes, edges };
}

/** Layered trace graph (React Flow); clicking a node opens its details in the documents tab. */
export function TraceGraph({ trace }: { trace: Trace }) {
  const t = useT(dict);
  const { nodes, edges } = useMemo(() => layout(trace), [trace]);
  return (
    <div className="stack">
      <p className="muted">{t("legend")}</p>
      {nodes.length === 0 ? <Empty /> : (
        <div className="timeline-flow">
          <ReactFlow nodes={nodes} edges={edges} fitView nodesConnectable={false} nodesDraggable={false}
            onNodeClick={(_, node) => navigate("spec", { id: node.id })} proOptions={{ hideAttribution: true }}>
            <Background />
            <Controls showInteractive={false} />
            <MiniMap pannable zoomable />
          </ReactFlow>
        </div>
      )}
      <Card title={t("errors", { n: trace.errors.length })} actions={<Badge tone={trace.errors.length ? "danger" : "ok"}>{trace.phase}</Badge>}>
        {trace.errors.length === 0 ? <p className="muted">{t("no.errors")}</p> : (
          <ul className="list">{trace.errors.map((e, i) => <li key={i} className="error">{e}</li>)}</ul>
        )}
      </Card>
    </div>
  );
}
