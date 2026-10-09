import { useState, type FormEvent } from "react";
import { useSend } from "../../api/client";
import type { Backlog } from "../../api/types";
import { ErrorBox, Field, Modal } from "../../components/ui";
import { useT, type Dict } from "../../i18n";

const dict: Dict = {
  pl: {
    heading: "Nowe zadanie dla agentów", covers: "Pokrywa ID", "covers.hint": "Np. UC-007, REQ-012 — po przecinku lub w osobnych liniach",
    acceptance: "Kryteria akceptacji", "acceptance.hint": "Jedno kryterium w linii; obserwowalne i testowalne", type: "Typ",
    "source.note": "Zadanie dostanie etykietę source:human; orkiestrator podejmie je przy /sdlc-factory continue.",
    "title.short": "Tytuł musi mieć co najmniej 3 znaki.", create: "Utwórz zadanie",
  },
  en: {
    heading: "New task for agents", covers: "Covers IDs", "covers.hint": "E.g. UC-007, REQ-012 — comma separated or one per line",
    acceptance: "Acceptance criteria", "acceptance.hint": "One criterion per line; observable and testable", type: "Type",
    "source.note": "The task gets the source:human label; the orchestrator picks it up on /sdlc-factory continue.",
    "title.short": "The title needs at least 3 characters.", create: "Create task",
  },
};

export interface NewTask {
  title: string; description: string; covers: string[]; phase: string; role: string; priority: string; type: string;
  acceptance: string[];
}

function pick(options: string[], preferred: string | undefined): string {
  return preferred && options.includes(preferred) ? preferred : options[0] ?? "";
}

/** Form creating a Backlog.md task labelled source:human (POST /api/backlog/tasks). */
export function NewTaskForm({ backlog, phase, onClose }: { backlog: Backlog; phase?: string; onClose: () => void }) {
  const t = useT(dict);
  const create = useSend<NewTask, { id: string }>("post", () => "/api/backlog/tasks", ["backlog", "overview"]);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [covers, setCovers] = useState("");
  const [acceptance, setAcceptance] = useState("");
  const [taskPhase, setTaskPhase] = useState(() => pick(backlog.phases, phase));
  const [role, setRole] = useState(() => pick(backlog.roles, "developer"));
  const [priority, setPriority] = useState(() => pick(backlog.priorities, "Medium"));
  const [type, setType] = useState(() => pick(backlog.types, "feature"));
  const tooShort = title.trim().length < 3;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (tooShort) return;
    create.mutate({
      title: title.trim(), description: description.trim(), phase: taskPhase, role, priority, type,
      covers: covers.split(/[\s,;]+/).map((c) => c.trim().toUpperCase()).filter(Boolean),
      acceptance: acceptance.split("\n").map((a) => a.trim()).filter(Boolean),
    }, { onSuccess: onClose });
  };

  return (
    <Modal title={t("heading")} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <Field label={t("title")} hint={title && tooShort ? t("title.short") : undefined}>
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required autoFocus />
        </Field>
        <Field label={t("description")}>
          <textarea value={description} onChange={(e) => setDescription(e.target.value)} maxLength={20000} />
        </Field>
        <Field label={t("covers")} hint={t("covers.hint")}>
          <input value={covers} onChange={(e) => setCovers(e.target.value)} />
        </Field>
        <div className="grid">
          <Field label={t("phase")}>
            <select value={taskPhase} onChange={(e) => setTaskPhase(e.target.value)}>
              {backlog.phases.map((p) => <option key={p} value={p}>{t(`phase.${p}`)}</option>)}
            </select>
          </Field>
          <Field label={t("role")}>
            <select value={role} onChange={(e) => setRole(e.target.value)}>
              {backlog.roles.map((r) => <option key={r} value={r}>{t(`role.${r}`)}</option>)}
            </select>
          </Field>
          <Field label={t("priority")}>
            <select value={priority} onChange={(e) => setPriority(e.target.value)}>
              {backlog.priorities.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </Field>
          <Field label={t("type")}>
            <select value={type} onChange={(e) => setType(e.target.value)}>
              {backlog.types.map((v) => <option key={v} value={v}>{v}</option>)}
            </select>
          </Field>
        </div>
        <Field label={t("acceptance")} hint={t("acceptance.hint")}>
          <textarea value={acceptance} onChange={(e) => setAcceptance(e.target.value)} />
        </Field>
        <p className="muted">{t("source.note")}</p>
        <ErrorBox error={create.error} />
        <div className="row">
          <button type="submit" className="primary" disabled={tooShort || create.isPending}>{t("create")}</button>
          <button type="button" onClick={onClose}>{t("cancel")}</button>
        </div>
      </form>
    </Modal>
  );
}
