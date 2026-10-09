import { useApi } from "../../api/client";
import type { DocEntry, Trace } from "../../api/types";
import { Async, Card, Empty } from "../../components/ui";
import { useT, type Dict } from "../../i18n";
import { href } from "../../router";
import { FilePreview } from "./FilePreview";
import { NodeDetails } from "./NodeDetails";

const dict: Dict = {
  pl: { documents: "Dokumenty", pick: "Wybierz dokument z listy po lewej." },
  en: { documents: "Documents", pick: "Pick a document from the list on the left." },
};

function groupByFolder(entries: DocEntry[]): [string, DocEntry[]][] {
  const groups = new Map<string, DocEntry[]>();
  for (const entry of [...entries].sort((a, b) => a.path.localeCompare(b.path, undefined, { numeric: true }))) {
    const folder = entry.path.includes("/") ? entry.path.slice(0, entry.path.lastIndexOf("/")) : "";
    groups.set(folder, [...(groups.get(folder) ?? []), entry]);
  }
  return [...groups.entries()];
}

function Tree({ entries, current, id }: { entries: DocEntry[]; current: string; id: string }) {
  if (entries.length === 0) return <Empty />;
  return (
    <div className="stack">
      {groupByFolder(entries).map(([folder, items]) => (
        <div key={folder}>
          <strong className="muted"><code>{folder || "/"}</code></strong>
          <ul className="list">
            {items.map((entry) => {
              const active = entry.path === current;
              const params: Record<string, string> = id ? { id, path: entry.path } : { path: entry.path };
              return (
                <li key={entry.path}>
                  <a href={href("spec", params)} aria-current={active ? "page" : undefined}
                    style={{ fontWeight: active ? 600 : undefined }}>
                    {entry.path.slice(folder ? folder.length + 1 : 0)}
                  </a>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

function NodePanel({ id, path }: { id: string; path: string }) {
  const trace = useApi<Trace>("trace", "/api/trace");
  return (
    <Async query={trace}>
      {(data) => {
        const file = path || data.nodes.find((n) => n.id === id)?.source || "";
        return (
          <>
            <NodeDetails id={id} trace={data} />
            {file && <FilePreview path={file} />}
          </>
        );
      }}
    </Async>
  );
}

/** Documents tab: docs/ tree on the left, selected file or trace node on the right. */
export function Documents({ path, id }: { path: string; id: string }) {
  const t = useT(dict);
  const tree = useApi<DocEntry[]>("docs", "/api/docs/tree");
  let right;
  if (id) right = <NodePanel id={id} path={path} />;
  else if (path) right = <FilePreview path={path} />;
  else right = <p className="notice">{t("pick")}</p>;
  return (
    <div className="grid-2">
      <Card title={t("documents")}>
        <Async query={tree}>{(entries) => <Tree entries={entries} current={path} id={id} />}</Async>
      </Card>
      <div className="stack">{right}</div>
    </div>
  );
}
