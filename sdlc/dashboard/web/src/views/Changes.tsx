import type { ViewProps } from "../App";
import { useApi } from "../api/client";
import type { GitStatus } from "../api/types";
import { Async, Badge, Card, CopyButton, Empty } from "../components/ui";
import { useT, type Dict } from "../i18n";

const dict: Dict = {
  pl: {
    heading: "Zmiany w repozytorium", branch: "Gałąź", onMain: "gałąź main — przełącz się na gałąź roboczą",
    changed: "Zmienione pliki", code: "Kod", staged: "W indeksie", path: "Ścieżka", yes: "tak", no: "nie",
    message: "Proponowany opis commita", noChanges: "Brak zmian w drzewie roboczym.",
    notRepo: "Katalog projektu nie jest repozytorium git. Zainicjuj repozytorium (git init), aby śledzić zmiany.",
    manual: "Panel nigdy nie wykonuje commita ani push. Skopiuj opis i wykonaj commit oraz push samodzielnie.",
  },
  en: {
    heading: "Repository changes", branch: "Branch", onMain: "main branch — switch to a working branch",
    changed: "Changed files", code: "Code", staged: "Staged", path: "Path", yes: "yes", no: "no",
    message: "Proposed commit message", noChanges: "No changes in the working tree.",
    notRepo: "The project folder is not a git repository. Initialize one (git init) to track changes.",
    manual: "The panel never commits or pushes. Copy the message and commit and push yourself.",
  },
};

/** Working tree status and a proposed commit message; committing is left to the developer. */
export default function Changes(_props: ViewProps) {
  const t = useT(dict);
  const query = useApi<GitStatus>("git", "/api/git/status");
  return (
    <Async query={query}>
      {(git) => !git.is_repo ? <p className="notice">{t("notRepo")}</p> : (
        <div className="stack">
          <h2>{t("heading")}</h2>
          <div className="row">
            <span>{t("branch")}: <code>{git.branch || "—"}</code></span>
            {git.on_main && <Badge tone="warn">{t("onMain")}</Badge>}
            <span className="muted">· {t("user")}: {git.user || "—"}</span>
          </div>
          <p className="notice">{t("manual")}</p>
          <Card title={`${t("changed")} (${git.files.length})`}>
            {git.files.length === 0 ? <Empty>{t("noChanges")}</Empty> : (
              <table>
                <thead><tr><th>{t("code")}</th><th>{t("staged")}</th><th>{t("path")}</th></tr></thead>
                <tbody>
                  {git.files.map((f) => (
                    <tr key={f.path}>
                      <td><code>{f.status}</code></td>
                      <td>{f.staged ? <Badge tone="ok">{t("yes")}</Badge> : <span className="muted">{t("no")}</span>}</td>
                      <td><code>{f.path}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
          {git.commit_message && (
            <Card title={t("message")} actions={<CopyButton text={git.commit_message} />}>
              <pre>{git.commit_message}</pre>
            </Card>
          )}
        </div>
      )}
    </Async>
  );
}
