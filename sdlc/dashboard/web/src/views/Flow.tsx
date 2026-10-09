import { Background, Controls, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useMemo, useState } from "react";
import type { ViewProps } from "../App";
import { useApi } from "../api/client";
import type { Activity } from "../api/types";
import { Badge, Card, ErrorBox } from "../components/ui";
import { useT, type Dict } from "../i18n";
import { Details } from "./flow/Details";
import { buildGraph } from "./flow/graph";

const dict: Dict = {
  pl: { title: "Przepływ procesu", legend: "Fazy → role → foldery artefaktów", active: "Aktywne role", none: "brak" },
  en: { title: "Process flow", legend: "Phases → roles → artifact folders", active: "Active roles", none: "none" },
};

export default function Flow({ state }: ViewProps) {
  const t = useT(dict);
  const activity = useApi<Activity>("events", "/api/events/activity");
  const [selected, setSelected] = useState<string | null>(null);
  const activeRoles = useMemo(() => new Set(activity.data?.agents.map((a) => a.role) ?? []), [activity.data]);
  const current = state.state?.phase ?? null;
  const graph = useMemo(() => buildGraph({
    phases: state.phases, info: state.state?.phases ?? {}, current, activeRoles,
    label: (kind, key) => t(`${kind}.${key}`),
  }), [state.phases, state.state?.phases, current, activeRoles, t]);

  return (
    <div className="grid-2" style={{ gridTemplateColumns: "3fr minmax(280px, 1fr)" }}>
      <Card title={t("title")} actions={
        <>
          <span className="muted">{t("active")}:</span>
          {activeRoles.size === 0 ? <span className="muted">{t("none")}</span>
            : [...activeRoles].map((r) => <Badge key={r} tone="info">{t(`role.${r}`)}</Badge>)}
        </>
      }>
        <p className="muted">{t("legend")}</p>
        <ErrorBox error={activity.error} />
        <div className="timeline-flow">
          <ReactFlow nodes={graph.nodes} edges={graph.edges} fitView nodesDraggable={false} nodesConnectable={false}
            onNodeClick={(_, node) => setSelected(node.id)} onPaneClick={() => setSelected(null)} proOptions={{ hideAttribution: true }}>
            <Background />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      </Card>
      <Details selected={selected} activity={activity.data} />
    </div>
  );
}
