import { useApi, type Topic } from "../../api/client";
import type { FileContent } from "../../api/types";
import { Markdown } from "../../components/Markdown";
import { Mermaid } from "../../components/Mermaid";
import { Async, Card } from "../../components/ui";
import { useDateFormat, useT, type Dict } from "../../i18n";

const dict: Dict = {
  pl: { open: "Otwórz plik", "no.preview": "Podgląd niedostępny dla tego typu pliku.", "html.note": "Pliki HTML nie są renderowane w panelu (bezpieczeństwo)." },
  en: { open: "Open file", "no.preview": "No preview for this file type.", "html.note": "HTML files are not rendered in the dashboard (security)." },
};

export const rawUrl = (path: string) => `/api/files/raw?path=${encodeURIComponent(path)}`;

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function Body({ file }: { file: FileContent }) {
  const t = useT(dict);
  const content = file.content ?? "";
  switch (file.kind) {
    case "markdown":
      return <Markdown text={content} path={file.path} />;
    case "mermaid":
      return <Mermaid code={content} />;
    case "image":
      return <img src={rawUrl(file.path)} alt={file.path} style={{ maxWidth: "100%" }} />;
    case "text":
      return <pre>{content}</pre>;
    case "html":
      return <p className="muted">{t("html.note")}</p>;
    default:
      return <p className="muted">{t("no.preview")}</p>;
  }
}

/** Shows a repository file (GET /api/files) by kind; HTML and PDF are only linked, never rendered inline. */
export function FilePreview({ path, topic = "docs" }: { path: string; topic?: Topic }) {
  const t = useT(dict);
  const date = useDateFormat();
  const query = useApi<FileContent>(topic, `/api/files?path=${encodeURIComponent(path)}`);
  return (
    <Card title={<code>{path}</code>} actions={<a href={rawUrl(path)} target="_blank" rel="noreferrer">{t("open")}</a>}>
      <Async query={query}>
        {(file) => (
          <div className="stack">
            <span className="muted">{formatSize(file.size)} · {date(file.mtime)}</span>
            <Body file={file} />
          </div>
        )}
      </Async>
    </Card>
  );
}
