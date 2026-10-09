import { useState } from "react";
import type { ViewProps } from "../App";
import { useApi } from "../api/client";
import type { ContextFile, ContextList } from "../api/types";
import { Async, Badge, Card, Empty, Stat, statusTone } from "../components/ui";
import { useDateFormat, useT, type Dict } from "../i18n";
import { href, ID_PATTERN } from "../router";
import { NoteForm } from "./context/NoteForm";
import { Upload } from "./context/Upload";
import { FilePreview, formatSize } from "./spec/FilePreview";

const dict: Dict = {
  pl: {
    heading: "Context", intro: "Materiały wejściowe projektu (context/). Agent przetwarza nowe i zmienione pliki przy /sdlc-factory continue.",
    "status.new": "nowy", "status.changed": "zmieniony", "status.processed": "przetworzony", needs_export: "wymaga eksportu",
    unsorted: "nieposortowany", used_in: "Użyty w", removed: "Usunięte od ostatniego przetworzenia", total: "Plików",
    "count.new": "Nowe", "count.changed": "Zmienione", "count.export": "Do eksportu", preview: "Podgląd", pick: "Kliknij plik, aby zobaczyć podgląd.",
  },
  en: {
    heading: "Context", intro: "Project input material (context/). The agent processes new and changed files on /sdlc-factory continue.",
    "status.new": "new", "status.changed": "changed", "status.processed": "processed", needs_export: "needs export",
    unsorted: "unsorted", used_in: "Used in", removed: "Removed since last processing", total: "Files",
    "count.new": "New", "count.changed": "Changed", "count.export": "To export", preview: "Preview", pick: "Click a file to preview it.",
  },
};

const ID_ONLY = new RegExp(`^(?:${ID_PATTERN.source})$`);

function UsedIn({ text }: { text: string }) {
  return (
    <>
      {text.split(/[\s,;]+/).filter(Boolean).map((token, i) => {
        if (ID_ONLY.test(token)) return <a key={i} href={href("spec", { id: token })}>{token}</a>;
        if (token.includes("/")) return <a key={i} href={href("spec", { path: token })}><code>{token}</code></a>;
        return <span key={i}>{token}</span>;
      })}
    </>
  );
}

function group(files: ContextFile[]): [string, [string, ContextFile[]][]][] {
  const byCategory = new Map<string, Map<string, ContextFile[]>>();
  for (const f of [...files].sort((a, b) => a.path.localeCompare(b.path, undefined, { numeric: true }))) {
    const folder = f.path.slice(0, Math.max(0, f.path.lastIndexOf("/")));
    const folders = byCategory.get(f.category) ?? new Map<string, ContextFile[]>();
    folders.set(folder, [...(folders.get(folder) ?? []), f]);
    byCategory.set(f.category, folders);
  }
  return [...byCategory.entries()].map(([category, folders]) => [category, [...folders.entries()]]);
}

function FileRow({ file, active, onPick }: { file: ContextFile; active: boolean; onPick: () => void }) {
  const t = useT(dict);
  const date = useDateFormat();
  return (
    <li>
      <div className="row">
        <button type="button" className={`item${active ? " active" : ""}`} style={{ width: "auto" }} onClick={onPick}>
          {file.path.slice(file.path.lastIndexOf("/") + 1)}
        </button>
        <Badge tone={statusTone[file.status]}>{t(`status.${file.status}`)}</Badge>
        {file.needs_export && <Badge tone="warn">{t("needs_export")}</Badge>}
        {file.unsorted && <Badge tone="danger">{t("unsorted")}</Badge>}
        <span className="muted">{formatSize(file.size)} · {date(file.mtime)}</span>
      </div>
      {file.used_in && <div className="row"><span className="muted">{t("used_in")}:</span><UsedIn text={file.used_in} /></div>}
      {file.note && <div className="muted">{file.note}</div>}
    </li>
  );
}

function Inbox({ data }: { data: ContextList }) {
  const t = useT(dict);
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <>
      <div className="stats">
        <Stat label={t("total")} value={data.files.length} />
        <Stat label={t("count.new")} value={data.counts.new ?? 0} tone={data.counts.new ? "info" : "neutral"} />
        <Stat label={t("count.changed")} value={data.counts.changed ?? 0} tone={data.counts.changed ? "warn" : "neutral"} />
        <Stat label={t("count.export")} value={data.counts.export ?? 0} tone={data.counts.export ? "warn" : "neutral"} />
      </div>
      <div className="grid-2">
        <Card title={t("files")}>
          {data.files.length === 0 ? <Empty /> : (
            <div className="stack">
              {group(data.files).map(([category, folders]) => (
                <div key={category} className="stack">
                  <h3>{category}</h3>
                  {folders.map(([folder, files]) => (
                    <div key={folder}>
                      <strong className="muted"><code>{folder}</code></strong>
                      <ul className="list">
                        {files.map((f) => <FileRow key={f.path} file={f} active={f.path === selected} onPick={() => setSelected(f.path)} />)}
                      </ul>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          )}
          {data.removed.length > 0 && (
            <div className="stack">
              <h3>{t("removed")}</h3>
              <ul className="list">{data.removed.map((p) => <li key={p}><code className="muted">{p}</code></li>)}</ul>
            </div>
          )}
        </Card>
        <div className="stack">
          {selected ? <FilePreview path={selected} topic="context" /> : <p className="notice">{t("pick")}</p>}
        </div>
      </div>
    </>
  );
}

export default function Context(_: ViewProps) {
  const t = useT(dict);
  const query = useApi<ContextList>("context", "/api/context");
  return (
    <>
      <h2>{t("heading")}</h2>
      <p className="muted">{t("intro")}</p>
      <Async query={query}>{(data) => <Inbox data={data} />}</Async>
      <div className="grid">
        <Upload />
        <NoteForm />
      </div>
    </>
  );
}
