import { useMemo, useState, type DragEvent } from "react";
import type { ViewProps } from "../App";
import { useApi } from "../api/client";
import type { Backlog as BacklogData, Task } from "../api/types";
import { Async, Badge, ErrorBox, Field, statusTone } from "../components/ui";
import { useT, type Dict } from "../i18n";
import { href } from "../router";
import { compareTasks, EMPTY_FILTER, matches, normalizeTask, type Source, type TaskFilter } from "./backlog/filter";
import { NewTaskForm } from "./backlog/NewTaskForm";
import { TaskDetails } from "./backlog/TaskDetails";
import { useTaskChange } from "./backlog/useTaskChange";

const dict: Dict = {
  pl: {
    heading: "Backlog", "add.task": "Dodaj zadanie dla agentów", covers: "Pokrywa ID", source: "Źródło",
    "source.human": "Człowiek (source:human)", "source.other": "Agent / inne", milestone: "Kamień milowy",
    "no.cli": "Brak CLI Backlog.md — zapis wyłączony (przeciąganie, priorytet, komentarze, nowe zadania). Zainstaluj: npm i -g backlog.md",
    "not.configured": "Backlog.md nie jest skonfigurowany. Uruchom: python sdlc/tools/backlog_setup.py setup",
    shown: "Widoczne: {n} z {total}", "drop.hint": "Przeciągnij kartę do innej kolumny, aby zmienić status.", reset: "Wyczyść filtry",
  },
  en: {
    heading: "Backlog", "add.task": "Add task for agents", covers: "Covers ID", source: "Source",
    "source.human": "Human (source:human)", "source.other": "Agent / other", milestone: "Milestone",
    "no.cli": "Backlog.md CLI missing — writes disabled (drag and drop, priority, comments, new tasks). Install: npm i -g backlog.md",
    "not.configured": "Backlog.md is not configured. Run: python sdlc/tools/backlog_setup.py setup",
    shown: "Shown: {n} of {total}", "drop.hint": "Drag a card to another column to change its status.", reset: "Clear filters",
  },
};

function TaskCard({ task, draggable, onOpen }: { task: Task; draggable: boolean; onOpen: () => void }) {
  return (
    <article className="task-card" draggable={draggable} tabIndex={0}
      onDragStart={(e) => { e.dataTransfer.setData("text/plain", task.id); e.dataTransfer.effectAllowed = "move"; }}
      onClick={onOpen} onKeyDown={(e) => e.key === "Enter" && onOpen()}>
      <div className="row">
        <strong>{task.id}</strong>
        {task.priority && <Badge tone={statusTone[task.priority]}>{task.priority}</Badge>}
      </div>
      <span>{task.title}</span>
      {task.labels.length > 0 && <div className="row">{task.labels.map((l) => <Badge key={l}>{l}</Badge>)}</div>}
      {task.covers.length > 0 && (
        <div className="row">
          {task.covers.map((id) => <a key={id} href={href("spec", { id })} onClick={(e) => e.stopPropagation()}>{id}</a>)}
        </div>
      )}
      <div className="row muted">
        {task.acceptance.total > 0 && <span title="Acceptance">AC {task.acceptance.done}/{task.acceptance.total}</span>}
        {task.dod.total > 0 && <span title="Definition of Done">DoD {task.dod.done}/{task.dod.total}</span>}
        {task.assignees.length > 0 && <span>{task.assignees.join(", ")}</span>}
      </div>
    </article>
  );
}

function Board({ data, phase }: { data: BacklogData; phase?: string }) {
  const t = useT(dict);
  const change = useTaskChange();
  const [filter, setFilter] = useState<TaskFilter>(EMPTY_FILTER);
  const [openId, setOpenId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [over, setOver] = useState<string | null>(null);
  const tasks = useMemo(() => data.tasks.map(normalizeTask), [data.tasks]);
  const milestone = data.milestones.find((m) => m.id === filter.milestone);
  const aliases = milestone ? [milestone.id, milestone.title] : [];
  const visible = tasks.filter((task) => matches(task, filter, aliases)).sort(compareTasks(data.priorities));
  const columns = [...data.statuses, ...new Set(tasks.map((task) => task.status).filter((s) => !data.statuses.includes(s)))];
  const open = tasks.find((task) => task.id === openId);
  const set = <K extends keyof TaskFilter>(key: K, value: TaskFilter[K]) => setFilter((f) => ({ ...f, [key]: value }));

  const drop = (status: string) => (e: DragEvent) => {
    e.preventDefault();
    setOver(null);
    const id = e.dataTransfer.getData("text/plain");
    const task = tasks.find((x) => x.id === id);
    if (data.cli && task && task.status !== status) change.mutate({ id, change: { status } });
  };

  return (
    <>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>{t("heading")}</h2>
        <button type="button" className="primary" disabled={!data.cli} onClick={() => setAdding(true)}>{t("add.task")}</button>
      </div>
      {!data.cli && <p className="notice">{t("no.cli")}</p>}
      {!data.configured && <p className="notice">{t("not.configured")}</p>}
      <div className="card grid">
        <Field label={t("search")}><input type="search" value={filter.text} onChange={(e) => set("text", e.target.value)} /></Field>
        <Field label={t("covers")}><input value={filter.covers} placeholder="UC-007" onChange={(e) => set("covers", e.target.value)} /></Field>
        <Field label={t("phase")}>
          <select value={filter.phase} onChange={(e) => set("phase", e.target.value)}>
            <option value="">{t("all")}</option>
            {data.phases.map((p) => <option key={p} value={p}>{t(`phase.${p}`)}</option>)}
          </select>
        </Field>
        <Field label={t("role")}>
          <select value={filter.role} onChange={(e) => set("role", e.target.value)}>
            <option value="">{t("all")}</option>
            {data.roles.map((r) => <option key={r} value={r}>{t(`role.${r}`)}</option>)}
          </select>
        </Field>
        <Field label={t("source")}>
          <select value={filter.source} onChange={(e) => set("source", e.target.value as Source)}>
            <option value="">{t("all")}</option>
            <option value="human">{t("source.human")}</option>
            <option value="other">{t("source.other")}</option>
          </select>
        </Field>
        {data.milestones.length > 0 && (
          <Field label={t("milestone")}>
            <select value={filter.milestone} onChange={(e) => set("milestone", e.target.value)}>
              <option value="">{t("all")}</option>
              {data.milestones.map((m) => <option key={m.id} value={m.id}>{m.title}</option>)}
            </select>
          </Field>
        )}
      </div>
      <div className="row muted">
        <span>{t("shown", { n: visible.length, total: tasks.length })}</span>
        <button type="button" className="ghost" onClick={() => setFilter(EMPTY_FILTER)}>{t("reset")}</button>
        {data.cli && <span>{t("drop.hint")}</span>}
      </div>
      <ErrorBox error={change.error} />
      <div className="kanban">
        {columns.map((status) => {
          const items = visible.filter((task) => task.status === status);
          return (
            <section key={status} className={`kanban-col${over === status ? " drop" : ""}`}
              onDragOver={(e) => { if (data.cli) { e.preventDefault(); setOver(status); } }}
              onDragLeave={() => setOver((o) => (o === status ? null : o))} onDrop={drop(status)}>
              <header className="row"><Badge tone={statusTone[status]}>{status}</Badge><span className="muted">{items.length}</span></header>
              {items.map((task) => <TaskCard key={task.id} task={task} draggable={data.cli && !change.isPending} onOpen={() => setOpenId(task.id)} />)}
            </section>
          );
        })}
      </div>
      {open && <TaskDetails task={open} backlog={data} onClose={() => setOpenId(null)} />}
      {adding && <NewTaskForm backlog={data} phase={phase} onClose={() => setAdding(false)} />}
    </>
  );
}

export default function Backlog({ state }: ViewProps) {
  const query = useApi<BacklogData>("backlog", "/api/backlog");
  return <Async query={query}>{(data) => <Board data={data} phase={state.state?.phase} />}</Async>;
}
