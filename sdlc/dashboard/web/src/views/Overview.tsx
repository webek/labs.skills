import { motion } from "motion/react";
import type { ViewProps } from "../App";
import { useApi } from "../api/client";
import type { FactoryEvent, Overview as OverviewData } from "../api/types";
import { HarnessCard } from "../components/Harness";
import { PhaseBar } from "../components/PhaseBar";
import { Async, Badge, Card, Empty, Stat, relativeTime, statusTone } from "../components/ui";
import { useDateFormat, useLang, useT, type Dict } from "../i18n";
import { navigate } from "../router";

const dict: Dict = {
  pl: {
    phases: "Fazy procesu", current: "Bieżąca faza", gates: "Bramki", counts: "Artefakty", work: "Praca",
    trace_errors: "Błędy powiązań", decisions: "Do decyzji", agents: "Aktywni subagenci", sessions: "Aktywne sesje",
    feedback: "Otwarte uwagi", context_new: "Nowe w context/", context_changed: "Zmienione w context/",
    tasks: "Zadania wg statusu", blockers: "Blokady", since: "od", recent: "Ostatnie zdarzenia", none: "brak",
    after: "po fazie",
  },
  en: {
    phases: "Process phases", current: "Current phase", gates: "Gates", counts: "Artifacts", work: "Work",
    trace_errors: "Trace errors", decisions: "Awaiting decision", agents: "Active subagents", sessions: "Active sessions",
    feedback: "Open feedback", context_new: "New in context/", context_changed: "Changed in context/",
    tasks: "Tasks by status", blockers: "Blockers", since: "since", recent: "Recent events", none: "none",
    after: "after",
  },
};

const COUNT_ORDER = ["REQ", "NFR", "UC", "ADR", "RISK", "TEST", "MTS", "CR", "BUG", "FB", "TASK"];

function CurrentPhase({ phase }: { phase: string | null }) {
  const t = useT(dict);
  if (!phase) return <span className="muted">{t("none")}</span>;
  return (
    <span className="row">
      <motion.span aria-hidden style={{ width: 10, height: 10, borderRadius: 999, background: "var(--accent)", display: "inline-block" }}
        animate={{ scale: [1, 1.35, 1], opacity: [1, 0.55, 1] }} transition={{ duration: 1.8, repeat: Infinity, ease: "easeInOut" }} />
      <span>{t("current")}: <strong>{t(`phase.${phase}` as never)}</strong></span>
    </span>
  );
}

function EventItem({ event }: { event: FactoryEvent }) {
  const t = useT(dict);
  const { lang } = useLang();
  const fmt = useDateFormat();
  return (
    <li className="row" style={{ justifyContent: "space-between" }}>
      <span className="row">
        <code>{event.type}</code>
        {event.role && <Badge tone="accent">{t(`role.${event.role}` as never)}</Badge>}
        {event.task && <Badge>{event.task}</Badge>}
        {event.ids?.map((id) => <Badge key={id} tone="info">{id}</Badge>)}
        {event.note && <span className="muted">{event.note}</span>}
      </span>
      <span className="muted" title={fmt(event.ts)}>{relativeTime(event.ts, lang)}</span>
    </li>
  );
}

function Body({ data, state }: { data: OverviewData; state: ViewProps["state"] }) {
  const t = useT(dict);
  const { lang } = useLang();
  const counts = [...COUNT_ORDER.filter((k) => k in data.counts), ...Object.keys(data.counts).filter((k) => !COUNT_ORDER.includes(k))];
  return (
    <>
      <Card title={t("phases")} actions={<CurrentPhase phase={data.phase} />}>
        <PhaseBar order={state.phases} phases={data.phases} gates={data.gates} gateAfter={state.gates} current={data.phase} />
        <div className="row" style={{ marginTop: ".75rem" }}>
          <span className="muted">{t("gates")}:</span>
          {Object.entries(state.gates).map(([gate, phase]) => {
            const status = data.gates[gate]?.status ?? "pending";
            return (
              <Badge key={gate} tone={statusTone[status]} title={`${t("after")} ${t(`phase.${phase}` as never)}`}>
                {gate}: {t(`gate.${status}` as never)}
              </Badge>
            );
          })}
        </div>
      </Card>
      <Card title={t("work")}>
        <div className="stats">
          <Stat label={t("decisions")} value={data.decisions_waiting} tone={data.decisions_waiting ? "warn" : "neutral"} onClick={() => navigate("decisions")} />
          <Stat label={t("agents")} value={data.agents_running} tone={data.agents_running ? "info" : "neutral"} onClick={() => navigate("agents")} />
          <Stat label={t("sessions")} value={data.sessions_active} onClick={() => navigate("agents")} />
          <Stat label={t("feedback")} value={data.feedback_open} tone={data.feedback_open ? "warn" : "neutral"} onClick={() => navigate("mockups")} />
          <Stat label={t("context_new")} value={data.context.new ?? 0} tone={data.context.new ? "info" : "neutral"} onClick={() => navigate("context")} />
          <Stat label={t("context_changed")} value={data.context.changed ?? 0} tone={data.context.changed ? "warn" : "neutral"} onClick={() => navigate("context")} />
          <Stat label={t("trace_errors")} value={data.trace_errors} tone={data.trace_errors ? "danger" : "ok"} onClick={() => navigate("spec")} />
        </div>
      </Card>
      <HarnessCard />
      <div className="grid">
        <Card title={t("counts")}>
          <div className="stats">
            {counts.map((k) => <Stat key={k} label={k} value={data.counts[k]} onClick={() => navigate("spec")} />)}
          </div>
        </Card>
        <Card title={t("tasks")}>
          {Object.keys(data.tasks).length === 0 ? <Empty /> : (
            <div className="stats">
              {Object.entries(data.tasks).map(([status, n]) => (
                <Stat key={status} label={status} value={n} tone={statusTone[status] ?? "neutral"} onClick={() => navigate("backlog")} />
              ))}
            </div>
          )}
        </Card>
        <Card title={t("blockers")}>
          {data.blockers.length === 0 ? <Empty>{t("none")}</Empty> : (
            <ul className="list">
              {data.blockers.map((b) => (
                <li key={`${b.since}-${b.text}`}><Badge tone="danger">!</Badge> {b.text} <span className="muted">· {t("since")} {relativeTime(b.since, lang)}</span></li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card title={t("recent")}>
        {data.recent.length === 0 ? <Empty /> : (
          <ul className="list">{data.recent.map((e, i) => <EventItem key={`${e.ts}-${i}`} event={e} />)}</ul>
        )}
      </Card>
    </>
  );
}

export default function Overview({ state }: ViewProps) {
  const query = useApi<OverviewData>("overview", "/api/overview");
  return <Async query={query}>{(data) => <Body data={data} state={state} />}</Async>;
}
