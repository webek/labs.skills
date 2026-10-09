import type { ReactNode } from "react";
import type { ViewProps } from "../App";
import { useApi } from "../api/client";
import type { Trace } from "../api/types";
import { Async, Tabs } from "../components/ui";
import { useT, type Dict } from "../i18n";
import { navigate } from "../router";
import { Documents } from "./spec/Documents";
import { Matrix } from "./spec/Matrix";
import { TraceGraph } from "./spec/TraceGraph";

const dict: Dict = {
  pl: { heading: "Specyfikacja", docs: "Dokumenty", graph: "Graf śledzenia", matrix: "Macierz" },
  en: { heading: "Specification", docs: "Documents", graph: "Trace graph", matrix: "Matrix" },
};

type Tab = "docs" | "graph" | "matrix";
const TABS: Tab[] = ["docs", "graph", "matrix"];

function TraceTab({ render }: { render: (trace: Trace) => ReactNode }) {
  const trace = useApi<Trace>("trace", "/api/trace");
  return <Async query={trace}>{render}</Async>;
}

export default function Spec({ route }: ViewProps) {
  const t = useT(dict);
  const id = route.params.get("id") ?? "";
  const path = route.params.get("path") ?? "";
  const requested = route.params.get("tab") as Tab | null;
  const tab: Tab = requested && TABS.includes(requested) ? requested : "docs";
  const change = (next: Tab) => {
    const params: Record<string, string> = Object.fromEntries(route.params);
    if (next === "docs") delete params.tab;
    else params.tab = next;
    navigate("spec", params);
  };
  return (
    <>
      <h2>{t("heading")}</h2>
      <Tabs tabs={TABS.map((key) => ({ key, label: t(key) }))} value={tab} onChange={change} />
      {tab === "docs" && <Documents path={path} id={id} />}
      {tab === "graph" && <TraceTab render={(trace) => <TraceGraph trace={trace} />} />}
      {tab === "matrix" && <TraceTab render={(trace) => <Matrix trace={trace} />} />}
    </>
  );
}
