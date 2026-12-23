import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useApi } from "../api/client";
import type { HarnessActivity, HarnessSwitch } from "../api/types";
import { useDateFormat, useLang, useT, type Dict } from "../i18n";
import { href } from "../router";
import { Badge, Card, Empty, duration, relativeTime } from "./ui";

const dict: Dict = {
  pl: {
    h_title: "Narzędzie agentów", h_now: "pracuje teraz", h_last: "ostatnio pracowało {when}", h_since: "od {when}",
    h_none: "Brak zdarzeń z żadnego narzędzia agentów.", h_switches: "Przełączenia narzędzi",
    h_when: "Kiedy", h_switch: "Przejście", h_gap: "Przerwa", h_reason: "Powód",
    h_no_switches: "Brak przełączeń: całą pracę wykonało jedno narzędzie.", h_events: "zdarzeń",
    h_handoff_open: "Przekazanie od {from} czeka na przejęcie.", h_autopilot: "wg autopilota",
    h_malformed: "Pominięto {n} uszkodzonych linii w dzienniku zdarzeń (.sdlc/events/); dziennik nie jest edytowany.",
    h_all: "Wszystkie przełączenia: widok Zużycie i limity.",
  },
  en: {
    h_title: "Agent harness", h_now: "working now", h_last: "worked last {when}", h_since: "since {when}",
    h_none: "No events from any agent harness yet.", h_switches: "Harness switches",
    h_when: "When", h_switch: "Switch", h_gap: "Gap", h_reason: "Reason",
    h_no_switches: "No switches: one harness did all the work.", h_events: "events",
    h_handoff_open: "The handoff from {from} is waiting to be taken over.", h_autopilot: "per autopilot",
    h_malformed: "Skipped {n} unreadable lines in the event log (.sdlc/events/); the log is not edited.",
    h_all: "All switches: view Usage & limits.",
  },
};

// `factory` is retired: its label stays so that old event logs still render.
const LABELS: Record<string, string> = { "claude-code": "Claude Code", factory: "Factory Droid", codex: "Codex", copilot: "Copilot" };
export const harnessLabel = (name: string) => LABELS[name] ?? name;

const HARNESS_PATH = "/api/events/harness";

export function useHarness() {
  return useApi<HarnessActivity>("events", HARNESS_PATH);
}

/** "Working now" is a function of time, not of a file change: refresh only the harness query, from one place. */
function useHarnessPolling(ms: number) {
  const qc = useQueryClient();
  useEffect(() => {
    const id = window.setInterval(() => qc.invalidateQueries({ queryKey: ["events", HARNESS_PATH] }), ms);
    return () => window.clearInterval(id);
  }, [qc, ms]);
}

/** Top bar: the harness that works now (green) or worked last (grey), also without autopilot. */
export function HarnessBadge() {
  const t = useT(dict);
  const { lang } = useLang();
  useHarnessPolling(60_000); // the badge sits in the top bar, which is always mounted
  const cur = useHarness().data?.current;
  if (!cur) return null;
  const working = cur.state === "working";
  return (
    <a href={href("usage")} className="harness-badge" aria-label={t("h_title")}
      title={`${t("h_title")}: ${harnessLabel(cur.platform)}, ${t("h_since", { when: relativeTime(cur.since, lang) })}`}>
      <Badge tone={working ? "ok" : "neutral"}>{working ? "●" : "○"} {harnessLabel(cur.platform)}</Badge>
      <span className="muted">{working ? t("h_now") : t("h_last", { when: relativeTime(cur.last, lang) })}</span>
    </a>
  );
}

export function MalformedNotice({ count }: { count: number }) {
  const t = useT(dict);
  if (!count) return null;
  return <p className="notice" role="status">{t("h_malformed", { n: count })}</p>;
}

/** Newest first: `claude-code -> factory -> claude-code` with dates, the gap between them, and the reason. */
export function SwitchTable({ switches, limit }: { switches: HarnessSwitch[]; limit?: number }) {
  const t = useT(dict);
  const fmt = useDateFormat();
  if (switches.length === 0) return <Empty>{t("h_no_switches")}</Empty>;
  const rows = switches.slice().reverse().slice(0, limit);
  return (
    <table>
      <thead><tr><th>{t("h_when")}</th><th>{t("h_switch")}</th><th>{t("h_gap")}</th><th>{t("h_reason")}</th></tr></thead>
      <tbody>
        {rows.map((s) => (
          <tr key={`${s.ts}-${s.to}`}>
            <td>{fmt(s.ts)}</td>
            <td><Badge>{harnessLabel(s.from)}</Badge> → <Badge tone="accent">{harnessLabel(s.to)}</Badge></td>
            <td className="num">{duration(s.after, s.ts)}</td>
            <td className="muted">{s.reason || "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function HarnessSwitches({ data }: { data: HarnessActivity }) {
  const t = useT(dict);
  return (
    <Card title={`${t("h_switches")} (${data.switch_count})`}>
      <div className="stack">
        <div className="row">
          {Object.entries(data.events).map(([name, n]) => <Badge key={name} tone="info">{harnessLabel(name)}: {n} {t("h_events")}</Badge>)}
        </div>
        <SwitchTable switches={data.switches} />
        <MalformedNotice count={data.malformed} />
      </div>
    </Card>
  );
}

/** Overview card: who works now, the last switches, a handoff that nobody took. */
export function HarnessCard() {
  const t = useT(dict);
  const { lang } = useLang();
  const data = useHarness().data;
  if (!data) return null;
  const cur = data.current;
  const h = data.handoff;
  const open = !!h?.ts && !h.taken_by;
  return (
    <Card title={t("h_title")} actions={<a href={href("usage")}>{t("h_all")}</a>}>
      <div className="stack">
        {cur ? (
          <div className="row">
            <Badge tone={cur.state === "working" ? "ok" : "neutral"}>{cur.state === "working" ? "●" : "○"} {harnessLabel(cur.platform)}</Badge>
            <span>{cur.state === "working" ? t("h_now") : t("h_last", { when: relativeTime(cur.last, lang) })}</span>
            <span className="muted">{t("h_since", { when: relativeTime(cur.since, lang) })}{cur.source === "autopilot" ? ` · ${t("h_autopilot")}` : ""}</span>
          </div>
        ) : <Empty>{t("h_none")}</Empty>}
        {open && <p className="notice" role="status">{t("h_handoff_open", { from: harnessLabel(h.from ?? "?") })}</p>}
        {data.switches.length > 0 && <SwitchTable switches={data.switches} limit={3} />}
        <MalformedNotice count={data.malformed} />
      </div>
    </Card>
  );
}
