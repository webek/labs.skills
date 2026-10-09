import { useMemo } from "react";
import type { ViewProps } from "../App";
import { useApi } from "../api/client";
import type { Backlog, Checkpoint, EventStats, Overview, Trace } from "../api/types";
import { Chart } from "../components/Chart";
import { Async, Card, Empty, Stat } from "../components/ui";
import { useT, type Dict } from "../i18n";
import { burndown, burndownOption, checkpointsOption, countsOption, eventsOption, gapsOption, lastDays, phaseOption } from "./quality/options";

const dict: Dict = {
  pl: {
    heading: "Jakość", traceErrors: "Błędy powiązań", openTasks: "Otwarte zadania", doneTasks: "Ukończone zadania",
    openFeedback: "Otwarte uwagi", burndown: "Spalanie backlogu (30 dni)", open: "otwarte", done: "ukończone",
    phases: "Przebieg faz", events: "Zdarzenia dziennie", gaps: "Węzły z lukami w powiązaniach",
    errors: "Błędy powiązań", noErrors: "Brak błędów powiązań.", checkpoints: "Checkpointy", changes: "CR i BUG",
    noPhases: "Brak zmian faz w dzienniku zdarzeń.", noGaps: "Brak luk w powiązaniach.", noCheckpoints: "Brak checkpointów.",
    "cp.ready-for-review": "do przeglądu", "cp.accepted": "zaakceptowane", "cp.rejected": "odrzucone",
  },
  en: {
    heading: "Quality", traceErrors: "Trace errors", openTasks: "Open tasks", doneTasks: "Done tasks",
    openFeedback: "Open feedback", burndown: "Backlog burndown (30 days)", open: "open", done: "done",
    phases: "Phase progress", events: "Events per day", gaps: "Nodes with traceability gaps",
    errors: "Traceability errors", noErrors: "No traceability errors.", checkpoints: "Checkpoints", changes: "CR and BUG",
    noPhases: "No phase changes in the event log.", noGaps: "No traceability gaps.", noCheckpoints: "No checkpoints.",
    "cp.ready-for-review": "ready for review", "cp.accepted": "accepted", "cp.rejected": "rejected",
  },
};

const DAYS = 30;
const NO_CHECKPOINTS: Checkpoint[] = [];

function BurndownChart({ backlog }: { backlog: Backlog }) {
  const t = useT(dict);
  const option = useMemo(() => {
    const days = lastDays(DAYS);
    return burndownOption(days, burndown(backlog.tasks, days), { open: t("open"), done: t("done") });
  }, [backlog, t]);
  return <Chart option={option} />;
}

function PhaseChart({ stats, phases }: { stats: EventStats; phases: string[] }) {
  const t = useT(dict);
  const option = useMemo(() => phaseOption(stats.phase_changes, phases, (p) => t(`phase.${p}`)), [stats, phases, t]);
  return stats.phase_changes.length === 0 ? <Empty>{t("noPhases")}</Empty> : <Chart option={option} />;
}

function EventsChart({ stats }: { stats: EventStats }) {
  const option = useMemo(() => eventsOption(stats.per_day, lastDays(DAYS)), [stats]);
  return <Chart option={option} />;
}

function TraceCharts({ trace }: { trace: Trace }) {
  const t = useT(dict);
  const option = useMemo(() => gapsOption(trace), [trace]);
  const hasGaps = trace.nodes.some((n) => n.gaps.length > 0);
  return (
    <>
      <Card title={t("gaps")}>{hasGaps ? <Chart option={option} /> : <Empty>{t("noGaps")}</Empty>}</Card>
      <Card title={`${t("errors")} (${trace.errors.length})`}>
        {trace.errors.length === 0 ? <Empty>{t("noErrors")}</Empty> : (
          <ul className="list">{trace.errors.map((e, i) => <li key={i} className="error">{e}</li>)}</ul>
        )}
      </Card>
    </>
  );
}

function CheckpointsChart({ checkpoints }: { checkpoints: Checkpoint[] }) {
  const t = useT(dict);
  const option = useMemo(() => checkpointsOption(checkpoints, (s) => t(`cp.${s}`)), [checkpoints, t]);
  return checkpoints.length === 0 ? <Empty>{t("noCheckpoints")}</Empty> : <Chart option={option} />;
}

function ChangesChart({ counts }: { counts: Record<string, number> }) {
  const option = useMemo(() => countsOption(counts, ["CR", "BUG"]), [counts]);
  return <Chart option={option} height={200} />;
}

/** Charts derived from the backlog, event log, traceability check and project state. */
export default function Quality({ state }: ViewProps) {
  const t = useT(dict);
  const backlog = useApi<Backlog>("backlog", "/api/backlog");
  const stats = useApi<EventStats>("events", "/api/events/stats");
  const trace = useApi<Trace>("trace", "/api/trace");
  const overview = useApi<Overview>("overview", "/api/overview");
  const tasks = backlog.data?.tasks;
  const done = tasks?.filter((task) => task.status === "Done").length;
  const errors = trace.data?.errors.length;
  return (
    <div className="stack">
      <h2>{t("heading")}</h2>
      <div className="stats">
        <Stat label={t("traceErrors")} value={errors ?? "—"} tone={errors ? "danger" : "ok"} />
        <Stat label={t("openTasks")} value={tasks && done !== undefined ? tasks.length - done : "—"} tone="info" />
        <Stat label={t("doneTasks")} value={done ?? "—"} tone="ok" />
        <Stat label={t("openFeedback")} value={overview.data?.feedback_open ?? "—"} tone={overview.data?.feedback_open ? "warn" : "neutral"} />
      </div>
      <div className="grid">
        <Card title={t("burndown")}><Async query={backlog}>{(b) => <BurndownChart backlog={b} />}</Async></Card>
        <Card title={t("phases")}><Async query={stats}>{(s) => <PhaseChart stats={s} phases={state.phases} />}</Async></Card>
        <Card title={t("events")}><Async query={stats}>{(s) => <EventsChart stats={s} />}</Async></Card>
        <Async query={trace}>{(tr) => <TraceCharts trace={tr} />}</Async>
        <Card title={t("checkpoints")}><CheckpointsChart checkpoints={state.state?.checkpoints ?? NO_CHECKPOINTS} /></Card>
        <Card title={t("changes")}><Async query={trace}>{(tr) => <ChangesChart counts={tr.counts} />}</Async></Card>
      </div>
    </div>
  );
}
