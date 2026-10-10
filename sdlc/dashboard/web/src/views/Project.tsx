import { useState, type FormEvent } from "react";
import type { ViewProps } from "../App";
import { useApi, useSend } from "../api/client";
import type { FileContent, ProjectInfo } from "../api/types";
import { Markdown } from "../components/Markdown";
import { Async, Badge, Card, Empty, ErrorBox, Field } from "../components/ui";
import { useDateFormat, useT, type Dict } from "../i18n";

const dict: Dict = {
  pl: {
    heading: "Projekt", name: "Nazwa", client: "Klient", created: "Utworzony", mode: "Tryb", supervisors: "Osoby nadzorujące",
    currentUser: "Bieżący użytkownik", blockers: "Blokery", noBlockers: "Brak blokerów.", brief: "Brief",
    noBrief: "Brief jeszcze nie powstał (docs/00-discovery/brief.md).", settings: "Ustawienia",
    docsLanguage: "Język dokumentacji", docsLanguageHint: "dwuliterowy kod, np. pl, en", appTypes: "Typy aplikacji",
    "mode.auto": "automatyczny", "mode.supervised": "nadzorowany", since: "od", noChange: "Brak zmian do zapisania.",
    appTypesRequired: "Wybierz co najmniej jeden typ aplikacji.",
    collaboration: "Współpraca", approvals: "zatwierdzenia", checks: "wymagane checki",
    "collaboration.team": "zespół (inny reviewer)", "collaboration.solo": "solo (zatwierdzasz sam)",
    collaborationHint: "Zmienia człowiek: python sdlc/tools/flow.py set …, potem github_setup.py apply",
  },
  en: {
    heading: "Project", name: "Name", client: "Client", created: "Created", mode: "Mode", supervisors: "Supervisors",
    currentUser: "Current user", blockers: "Blockers", noBlockers: "No blockers.", brief: "Brief",
    noBrief: "The brief does not exist yet (docs/00-discovery/brief.md).", settings: "Settings",
    docsLanguage: "Documentation language", docsLanguageHint: "two-letter code, e.g. pl, en", appTypes: "Application types",
    "mode.auto": "automatic", "mode.supervised": "supervised", since: "since", noChange: "Nothing to save.",
    appTypesRequired: "Select at least one application type.",
    collaboration: "Collaboration", approvals: "approvals", checks: "required checks",
    "collaboration.team": "team (another reviewer)", "collaboration.solo": "solo (you approve)",
    collaborationHint: "Changed by a human: python sdlc/tools/flow.py set …, then github_setup.py apply",
  },
};

type Mode = "auto" | "supervised";
interface ProjectChange { docs_language?: string; app_types?: string[]; mode?: Mode }

const sameSet = (a: string[], b: string[]) => [...a].sort().join(",") === [...b].sort().join(",");

function SettingsForm({ info }: { info: ProjectInfo }) {
  const t = useT(dict);
  const initialLang = info.project.docs_language ?? "";
  const initialTypes = info.project.app_types ?? [];
  const initialMode: Mode = info.mode === "supervised" ? "supervised" : "auto";
  const [lang, setLang] = useState(initialLang);
  const [types, setTypes] = useState<string[]>(initialTypes);
  const [mode, setMode] = useState<Mode>(initialMode);
  const [message, setMessage] = useState("");
  const send = useSend<ProjectChange, ProjectInfo>("patch", () => "/api/project", ["project", "state", "overview"]);
  const options = [...new Set([...info.app_types, ...initialTypes])].sort();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const change: ProjectChange = {};
    if (lang !== initialLang) change.docs_language = lang.trim().toLowerCase();
    if (!sameSet(types, initialTypes)) change.app_types = types;
    if (mode !== initialMode) change.mode = mode;
    if (types.length === 0) return setMessage(t("appTypesRequired"));
    if (Object.keys(change).length === 0) return setMessage(t("noChange"));
    setMessage("");
    send.mutate(change, { onSuccess: () => setMessage(t("saved")) });
  };
  const toggle = (type: string) => setTypes((cur) => (cur.includes(type) ? cur.filter((x) => x !== type) : [...cur, type]));

  return (
    <form className="stack" onSubmit={submit}>
      <Field label={t("docsLanguage")} hint={t("docsLanguageHint")}>
        <input value={lang} onChange={(e) => setLang(e.target.value)} pattern="[a-zA-Z]{2}" maxLength={2} required />
      </Field>
      <div className="field" role="group" aria-label={t("appTypes")}>
        <span>{t("appTypes")}</span>
        <div className="row">
          {options.map((type) => (
            <label key={type} className="row">
              <input type="checkbox" style={{ width: "auto" }} checked={types.includes(type)} onChange={() => toggle(type)} /> {type}
            </label>
          ))}
        </div>
      </div>
      <Field label={t("mode")}>
        <select value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
          <option value="auto">{t("mode.auto")}</option>
          <option value="supervised">{t("mode.supervised")}</option>
        </select>
      </Field>
      {info.collaboration && (
        <Field label={t("collaboration")} hint={t("collaborationHint")}>
          <span>
            {t(`collaboration.${info.collaboration.collaboration}`)} · {t("approvals")}: main {info.collaboration.approvals.main},
            release {info.collaboration.approvals.release} · {t("checks")}: {info.collaboration.required_checks.join(", ")}
          </span>
        </Field>
      )}
      <div className="row">
        <button type="submit" className="primary" disabled={send.isPending}>{t("save")}</button>
        {message && <span className="muted">{message}</span>}
      </div>
      <ErrorBox error={send.error} />
    </form>
  );
}

function Brief({ path }: { path: string }) {
  const query = useApi<FileContent>("docs", `/api/files?path=${encodeURIComponent(path)}`);
  return <Async query={query}>{(file) => <Markdown text={file.content ?? ""} path={file.path} />}</Async>;
}

/** Project and client data, brief and editable project settings. */
export default function Project(_props: ViewProps) {
  const t = useT(dict);
  const date = useDateFormat();
  const query = useApi<ProjectInfo>("project", "/api/project");
  return (
    <Async query={query}>
      {(info) => (
        <div className="stack">
          <h2>{t("heading")}: {info.project.name ?? "—"}</h2>
          <div className="grid">
            <Card title={t("details")}>
              <table>
                <tbody>
                  <tr><th>{t("name")}</th><td>{info.project.name ?? "—"}</td></tr>
                  <tr><th>{t("client")}</th><td>{info.project.client ?? "—"}</td></tr>
                  <tr><th>{t("created")}</th><td>{date(info.project.created, false)}</td></tr>
                  <tr><th>{t("phase")}</th><td>{info.phase ? t(`phase.${info.phase}`) : "—"}</td></tr>
                  <tr><th>{t("mode")}</th><td>{info.mode ? t(`mode.${info.mode}`) : "—"}</td></tr>
                  <tr><th>{t("docsLanguage")}</th><td>{info.project.docs_language ?? "—"}</td></tr>
                  <tr><th>{t("appTypes")}</th><td className="row">{(info.project.app_types ?? []).map((a) => <Badge key={a}>{a}</Badge>)}</td></tr>
                  <tr><th>{t("supervisors")}</th><td>{info.supervisors.join(", ") || "—"}</td></tr>
                  <tr><th>{t("currentUser")}</th><td>{info.user || "—"}</td></tr>
                </tbody>
              </table>
            </Card>
            <Card title={t("settings")}>
              <SettingsForm key={JSON.stringify([info.project, info.mode])} info={info} />
            </Card>
          </div>
          <Card title={t("blockers")}>
            {info.blockers.length === 0 ? <Empty>{t("noBlockers")}</Empty> : (
              <ul className="list">
                {info.blockers.map((b, i) => (
                  <li key={i}><Badge tone="danger">{t("since")} {date(b.since, false)}</Badge> {b.text}</li>
                ))}
              </ul>
            )}
          </Card>
          <Card title={t("brief")}>
            {info.brief ? <Brief path={info.brief} /> : <Empty>{t("noBrief")}</Empty>}
          </Card>
        </div>
      )}
    </Async>
  );
}
