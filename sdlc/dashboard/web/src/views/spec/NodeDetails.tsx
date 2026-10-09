import type { Trace, TraceNode } from "../../api/types";
import { Badge, Card, statusTone } from "../../components/ui";
import { useT, type Dict } from "../../i18n";
import { href } from "../../router";

const dict: Dict = {
  pl: {
    type: "Typ", source: "Źródło", gaps: "Luki", incoming: "Pokrywany przez", outgoing: "Pokrywa", withdrawn: "wycofany",
    "not.found": "Nie znaleziono {id} w modelu śledzenia (trace_check.py).", none: "brak",
  },
  en: {
    type: "Type", source: "Source", gaps: "Gaps", incoming: "Covered by", outgoing: "Covers", withdrawn: "withdrawn",
    "not.found": "{id} was not found in the trace model (trace_check.py).", none: "none",
  },
};

function IdLinks({ ids }: { ids: string[] }) {
  const t = useT(dict);
  if (ids.length === 0) return <span className="muted">{t("none")}</span>;
  return <>{ids.map((id) => <a key={id} href={href("spec", { id })}>{id}</a>)}</>;
}

/** Trace node card: type, status, source file, gaps, test files, and covering links in both directions. */
export function NodeDetails({ id, trace }: { id: string; trace: Trace }) {
  const t = useT(dict);
  const node: TraceNode | undefined = trace.nodes.find((n) => n.id === id);
  if (!node) return <p className="notice">{t("not.found", { id })}</p>;
  const incoming = trace.edges.filter((e) => e.target === id).map((e) => e.source);
  const outgoing = trace.edges.filter((e) => e.source === id).map((e) => e.target);
  return (
    <Card title={`${node.id} · ${node.title}`}>
      <div className="stack">
        <div className="row">
          <Badge tone="accent">{t("type")}: {node.type}</Badge>
          {node.status && <Badge tone={statusTone[node.status.toLowerCase()]}>{node.status}</Badge>}
          {node.withdrawn && <Badge>{t("withdrawn")}</Badge>}
          {node.gaps.map((g) => <Badge key={g} tone="danger">{g}</Badge>)}
        </div>
        {node.source && (
          <div className="row"><span className="muted">{t("source")}:</span>
            <a href={href("spec", { id, path: node.source })}><code>{node.source}</code></a>
          </div>
        )}
        {node.files && node.files.length > 0 && (
          <div className="row"><span className="muted">{t("files")}:</span>
            {node.files.map((f) => <a key={f} href={href("spec", { id, path: f })}><code>{f}</code></a>)}
          </div>
        )}
        {node.gaps.length > 0 && <div className="row"><span className="muted">{t("gaps")}:</span><span className="error">{node.gaps.join(", ")}</span></div>}
        <div className="row"><span className="muted">{t("incoming")}:</span><IdLinks ids={incoming} /></div>
        <div className="row"><span className="muted">{t("outgoing")}:</span><IdLinks ids={outgoing} /></div>
      </div>
    </Card>
  );
}
