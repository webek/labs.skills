import { useApi } from "../../api/client";
import type { Activity, Backlog, DocEntry, Task } from "../../api/types";
import { Async, Badge, Card, Empty, duration, statusTone } from "../../components/ui";
import { useT, type Dict } from "../../i18n";
import { href } from "../../router";
import { PHASE_FOLDER, PHASE_ROLES } from "./graph";

const dict: Dict = {
  pl: { hint: "Kliknij węzeł, aby zobaczyć zadania i pliki.", tasks: "Zadania", docs: "Pliki", agents: "Pracujący subagenci", roles: "Role" },
  en: { hint: "Click a node to see its tasks and files.", tasks: "Tasks", docs: "Files", agents: "Running subagents", roles: "Roles" },
};

function TaskList({ label }: { label: string }) {
  const t = useT(dict);
  const query = useApi<Backlog>("backlog", "/api/backlog");
  return (
    <section className="stack">
      <h3>{t("tasks")}</h3>
      <Async query={query}>
        {(data) => {
          const tasks = data.tasks.filter((x: Task) => x.labels.includes(label));
          return tasks.length === 0 ? <Empty /> : (
            <ul className="list">
              {tasks.map((x) => (
                <li key={x.id} className="row">
                  <a href={href("backlog")}><code>{x.id}</code></a> {x.title}
                  <Badge tone={statusTone[x.status] ?? "neutral"}>{x.status}</Badge>
                </li>
              ))}
            </ul>
          );
        }}
      </Async>
    </section>
  );
}

function DocList({ folders }: { folders: string[] }) {
  const t = useT(dict);
  const query = useApi<DocEntry[]>("docs", "/api/docs/tree");
  return (
    <section className="stack">
      <h3>{t("docs")} <span className="muted">{folders.join(", ")}</span></h3>
      <Async query={query}>
        {(data) => {
          const files = data.filter((d) => folders.some((f) => d.path.startsWith(f)));
          return files.length === 0 ? <Empty /> : (
            <ul className="list">
              {files.map((d) => <li key={d.path}><a href={href("spec", { path: d.path })}>{d.path}</a></li>)}
            </ul>
          );
        }}
      </Async>
    </section>
  );
}

function RoleAgents({ role, activity }: { role: string; activity?: Activity }) {
  const t = useT(dict);
  const agents = activity?.agents.filter((a) => a.role === role) ?? [];
  return (
    <section className="stack">
      <h3>{t("agents")}</h3>
      {agents.length === 0 ? <Empty /> : (
        <ul className="list">
          {agents.map((a) => (
            <li key={`${a.session}-${a.start}`} className="row">
              <Badge tone={statusTone[a.status]}>{a.status}</Badge>
              {a.task && <code>{a.task}</code>}
              <span>{a.note}</span>
              <span className="muted">{duration(a.start)}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Side panel for the node selected in the flow diagram (`phase:<p>`, `role:<r>` or `folder:<path>`). */
export function Details({ selected, activity }: { selected: string | null; activity?: Activity }) {
  const t = useT(dict);
  if (!selected) return <Card><p className="muted">{t("hint")}</p></Card>;
  const [kind, key] = [selected.slice(0, selected.indexOf(":")), selected.slice(selected.indexOf(":") + 1)];
  if (kind === "phase") {
    return (
      <Card title={`${t("phase")}: ${t(`phase.${key}` as never)}`}>
        <div className="stack">
          <div className="row">
            <span className="muted">{t("roles")}:</span>
            {(PHASE_ROLES[key] ?? []).map((r) => <Badge key={r} tone="accent">{t(`role.${r}` as never)}</Badge>)}
          </div>
          <TaskList label={`phase:${key}`} />
          {PHASE_FOLDER[key] && <DocList folders={[PHASE_FOLDER[key]]} />}
        </div>
      </Card>
    );
  }
  if (kind === "role") {
    return (
      <Card title={`${t("role")}: ${t(`role.${key}` as never)}`}>
        <div className="stack">
          <RoleAgents role={key} activity={activity} />
          <TaskList label={`role:${key}`} />
        </div>
      </Card>
    );
  }
  return <Card title={key}><DocList folders={[key]} /></Card>;
}
