import { useCallback, useMemo, useState } from "react";
import { useApi } from "../api/client";
import type { Activity, EventStats } from "../api/types";
import { Chart } from "../components/Chart";
import { MalformedNotice } from "../components/Harness";
import { Async, Badge, Card, Empty, Field, duration, relativeTime, statusTone } from "../components/ui";
import { useLang, useT, type Dict } from "../i18n";
import { ganttOption, roleOption } from "./agents/charts";

const dict: Dict = {
  pl: {
    running: "Pracujący subagenci", sessions: "Sesje", timeline: "Oś czasu", per_role: "Aktywność ról",
    task: "Zadanie", note: "Notatka", time: "Czas", by: "Nadzoruje", platform: "Platforma", person: "Osoba",
    session: "Sesja", started: "Start", last: "Ostatni sygnał", roles: "Role", total: "Zdarzeń łącznie",
  },
  en: {
    running: "Running subagents", sessions: "Sessions", timeline: "Timeline", per_role: "Role activity",
    task: "Task", note: "Note", time: "Duration", by: "Supervisor", platform: "Platform", person: "Person",
    session: "Session", started: "Start", last: "Last signal", roles: "Roles", total: "Total events",
  },
};

interface Filters { phase: string; role: string; person: string }

function Select({ label, value, options, onChange, render }: {
  label: string; value: string; options: string[]; onChange: (v: string) => void; render?: (v: string) => string;
}) {
  const t = useT(dict);
  return (
    <Field label={label}>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("all")}</option>
        {options.map((o) => <option key={o} value={o}>{render ? render(o) : o}</option>)}
      </select>
    </Field>
  );
}

function Body({ activity, stats }: { activity: Activity; stats: EventStats }) {
  const t = useT(dict);
  const { lang } = useLang();
  const [f, setF] = useState<Filters>({ phase: "", role: "", person: "" });
  const roleLabel = useCallback((r: string) => t(`role.${r}`), [t]);
  const uniq = (xs: string[]) => [...new Set(xs.filter(Boolean))].sort();
  const phases = uniq(activity.agents.map((a) => a.phase));
  const roles = uniq([...activity.agents.map((a) => a.role), ...activity.timeline.map((b) => b.role), ...activity.sessions.flatMap((s) => s.roles)]);
  const people = uniq([...activity.agents.map((a) => a.by), ...activity.sessions.map((s) => s.by), ...stats.supervisors]);

  const agents = activity.agents.filter((a) => (!f.phase || a.phase === f.phase) && (!f.role || a.role === f.role) && (!f.person || a.by === f.person));
  const sessions = activity.sessions.filter((s) => (!f.role || s.roles.includes(f.role)) && (!f.person || s.by === f.person));
  const bars = useMemo(() => activity.timeline.filter((b) => !f.role || b.role === f.role), [activity.timeline, f.role]);
  const gantt = useMemo(() => ganttOption(bars, Date.now(), roleLabel), [bars, roleLabel]);
  const perRole = useMemo(() => roleOption(stats.per_role, roleLabel), [stats.per_role, roleLabel]);

  return (
    <>
      <MalformedNotice count={stats.malformed} />
      <Card>
        <div className="row">
          <Select label={t("phase")} value={f.phase} options={phases} onChange={(phase) => setF({ ...f, phase })} render={(p) => t(`phase.${p}`)} />
          <Select label={t("role")} value={f.role} options={roles} onChange={(role) => setF({ ...f, role })} render={roleLabel} />
          <Select label={t("person")} value={f.person} options={people} onChange={(person) => setF({ ...f, person })} />
        </div>
      </Card>
      <Card title={`${t("running")} (${agents.length})`}>
        {agents.length === 0 ? <Empty /> : (
          <table>
            <thead><tr><th>{t("role")}</th><th>{t("task")}</th><th>{t("phase")}</th><th>{t("note")}</th><th>{t("time")}</th><th>{t("by")}</th><th>{t("platform")}</th><th>{t("status")}</th></tr></thead>
            <tbody>
              {agents.map((a) => (
                <tr key={`${a.session}-${a.role}-${a.start}`}>
                  <td>{roleLabel(a.role)}</td><td>{a.task ? <code>{a.task}</code> : "—"}</td>
                  <td>{a.phase ? t(`phase.${a.phase}`) : "—"}</td><td>{a.note}</td><td>{duration(a.start)}</td>
                  <td>{a.by}</td><td>{a.platform}</td><td><Badge tone={statusTone[a.status]}>{a.status}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title={`${t("sessions")} (${sessions.length})`}>
        {sessions.length === 0 ? <Empty /> : (
          <table>
            <thead><tr><th>{t("session")}</th><th>{t("started")}</th><th>{t("last")}</th><th>{t("roles")}</th><th>{t("by")}</th><th>{t("platform")}</th><th>{t("status")}</th></tr></thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id}>
                  <td><code>{s.id}</code></td><td>{relativeTime(s.start, lang)}</td><td>{relativeTime(s.last, lang)}</td>
                  <td>{s.roles.map((r) => <Badge key={r}>{roleLabel(r)}</Badge>)}</td>
                  <td>{s.by}</td><td>{s.platform}</td><td><Badge tone={statusTone[s.status]}>{s.status}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title={t("timeline")}>
        {bars.length === 0 ? <Empty /> : <Chart option={gantt} height={Math.max(220, new Set(bars.map((b) => b.label)).size * 28 + 90)} />}
      </Card>
      <Card title={t("per_role")} actions={<span className="muted">{t("total")}: {stats.total}</span>}>
        {Object.keys(stats.per_role).length === 0 ? <Empty /> : <Chart option={perRole} height={Math.max(220, Object.keys(stats.per_role).length * 32 + 80)} />}
      </Card>
    </>
  );
}

export default function Agents() {
  const activity = useApi<Activity>("events", "/api/events/activity");
  const stats = useApi<EventStats>("events", "/api/events/stats");
  return (
    <Async query={activity}>
      {(a) => <Async query={stats}>{(s) => <Body activity={a} stats={s} />}</Async>}
    </Async>
  );
}
