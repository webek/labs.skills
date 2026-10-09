import { useState } from "react";
import type { Backlog, Checklist, Task } from "../../api/types";
import { Markdown } from "../../components/Markdown";
import { Badge, Empty, ErrorBox, Field, Modal, statusTone } from "../../components/ui";
import { useDateFormat, useT, type Dict } from "../../i18n";
import { href } from "../../router";
import { useTaskChange } from "./useTaskChange";

const dict: Dict = {
  pl: {
    acceptance: "Kryteria akceptacji", dod: "Definition of Done", comment: "Komentarz", covers: "Pokrywa",
    assignees: "Przypisani", dependencies: "Zależności", milestone: "Kamień milowy", created: "Utworzono",
    updated: "Zmieniono", "comment.placeholder": "Komentarz dla agenta lub zespołu…", "no.cli": "Zapis wyłączony (brak CLI Backlog.md).",
  },
  en: {
    acceptance: "Acceptance criteria", dod: "Definition of Done", comment: "Comment", covers: "Covers",
    assignees: "Assignees", dependencies: "Dependencies", milestone: "Milestone", created: "Created",
    updated: "Updated", "comment.placeholder": "Comment for the agent or the team…", "no.cli": "Writes disabled (Backlog.md CLI missing).",
  },
};

function ChecklistView({ title, list }: { title: string; list: Checklist }) {
  return (
    <div className="stack">
      <strong>{title} <span className="muted">{list.done}/{list.total}</span></strong>
      {list.total === 0 ? <Empty /> : (
        <ul className="list">
          {list.items.map((item, i) => (
            <li key={i}><label className="row"><input type="checkbox" checked={item.done} readOnly disabled style={{ width: "auto" }} />{item.text}</label></li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Task details with priority change and comment (writes go through the Backlog.md CLI). */
export function TaskDetails({ task, backlog, onClose }: { task: Task; backlog: Backlog; onClose: () => void }) {
  const t = useT(dict);
  const date = useDateFormat();
  const change = useTaskChange();
  const [comment, setComment] = useState("");
  const locked = !backlog.cli || change.isPending;
  return (
    <Modal title={`${task.id} · ${task.title}`} onClose={onClose}>
      <div className="row">
        <Badge tone={statusTone[task.status]}>{task.status}</Badge>
        {task.type && <Badge>{task.type}</Badge>}
        {task.milestone && <Badge tone="accent" title={t("milestone")}>{task.milestone}</Badge>}
        {task.labels.map((l) => <Badge key={l}>{l}</Badge>)}
        <a href={href("spec", { path: task.file })}>{task.file}</a>
      </div>
      <div className="row muted">
        <span>{t("created")}: {date(task.created)}</span>
        {task.updated && <span>{t("updated")}: {date(task.updated)}</span>}
        {task.assignees.length > 0 && <span>{t("assignees")}: {task.assignees.join(", ")}</span>}
      </div>
      {task.covers.length > 0 && (
        <div className="row"><span className="muted">{t("covers")}:</span>
          {task.covers.map((id) => <a key={id} href={href("spec", { id })}>{id}</a>)}
        </div>
      )}
      {task.dependencies.length > 0 && <div className="row"><span className="muted">{t("dependencies")}:</span>{task.dependencies.join(", ")}</div>}
      <Field label={t("priority")}>
        <select value={task.priority} disabled={locked}
          onChange={(e) => change.mutate({ id: task.id, change: { priority: e.target.value } })}>
          {!backlog.priorities.includes(task.priority) && <option value={task.priority}>—</option>}
          {backlog.priorities.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
      </Field>
      {task.description ? <Markdown text={task.description} path={task.file} /> : <Empty />}
      <ChecklistView title={t("acceptance")} list={task.acceptance} />
      <ChecklistView title={t("dod")} list={task.dod} />
      <Field label={t("comment")} hint={backlog.cli ? undefined : t("no.cli")}>
        <textarea value={comment} placeholder={t("comment.placeholder")} disabled={!backlog.cli}
          onChange={(e) => setComment(e.target.value)} maxLength={10000} />
      </Field>
      <div className="row">
        <button type="button" className="primary" disabled={locked || !comment.trim()}
          onClick={() => change.mutate({ id: task.id, change: { comment: comment.trim() } }, { onSuccess: () => setComment("") })}>
          {t("send")}
        </button>
      </div>
      <ErrorBox error={change.error} />
    </Modal>
  );
}
