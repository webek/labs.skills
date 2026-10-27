import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ViewProps } from "../App";
import { api, useApi, useSend, type ApiError } from "../api/client";
import type { FactoryEvent, LiveResponse, Presence, RunLog, RunRecord, RunStatus } from "../api/types";
import { harnessLabel } from "../components/Harness";
import { Async, Badge, Card, Empty, ErrorBox, type Tone, relativeTime } from "../components/ui";
import { useDateFormat, useLang, useT, type Dict } from "../i18n";
import { navigate } from "../router";
import { appendChunk, compact, elapsed, formatLogLine, usd } from "./live/logFormat";

const dict: Dict = {
  pl: {
    now: "Pracuje teraz", no_presence: "Żadne narzędzie agentów nie zgłasza teraz pracy.", stale: "brak sygnału",
    since: "od {when}", heartbeat: "sygnał {when}", preferred: "Preferowane narzędzie", auto: "automatycznie (kolejność autopilota)",
    preferred_note: "Autopilot uruchomi następne zadanie w wybranym narzędziu; trwające uruchomienia nie są przerywane.",
    running: "Uruchomione zadania", no_runs: "Nic teraz nie działa.", task: "Zadanie", title: "Tytuł", role: "Rola",
    harness: "Narzędzie", model: "Model / poziom", elapsed: "Czas", calls: "Wywołania", tokens: "Tokeny (we/wy/cache)", cost: "Koszt",
    recent: "Ostatnie uruchomienia", no_recent: "Brak zakończonych uruchomień.", per_task: "Suma na zadanie", runs_n: "Uruchomienia",
    events: "Aktywność", no_events: "Brak zdarzeń.", detail: "Uruchomienie {id}", close_detail: "Zamknij",
    log: "Dziennik na żywo", autoscroll: "przewijaj automatycznie", raw: "surowy", log_empty: "Dziennik jest pusty.",
    log_kept: "Pokazuje ostatnie {n} linii.", last_message: "Ostatnia wiadomość", started: "Start", ended: "Koniec", exit: "Kod wyjścia",
    pid: "PID", cwd: "Katalog", log_file: "Plik dziennika", status: "Status", input: "wejście", output: "wyjście", cache_read: "odczyt cache", cache_write: "zapis cache",
    "st.running": "trwa", "st.ok": "ok", "st.error": "błąd", "st.limit": "limit", "st.timeout": "przekroczony czas", "st.killed": "przerwane",
    switch_failed: "Nie udało się zmienić narzędzia",
  },
  en: {
    now: "Working now", no_presence: "No agent harness reports work right now.", stale: "no signal",
    since: "since {when}", heartbeat: "heartbeat {when}", preferred: "Preferred harness", auto: "automatic (autopilot order)",
    preferred_note: "Autopilot starts the next task in the chosen harness; running tasks are not interrupted.",
    running: "Running tasks", no_runs: "Nothing is running right now.", task: "Task", title: "Title", role: "Role",
    harness: "Harness", model: "Model / tier", elapsed: "Elapsed", calls: "Calls", tokens: "Tokens (in/out/cache)", cost: "Cost",
    recent: "Recent runs", no_recent: "No finished runs yet.", per_task: "Total per task", runs_n: "Runs",
    events: "Activity", no_events: "No events yet.", detail: "Run {id}", close_detail: "Close",
    log: "Live log", autoscroll: "auto-scroll", raw: "raw", log_empty: "The log is empty.",
    log_kept: "Showing the last {n} lines.", last_message: "Last message", started: "Started", ended: "Ended", exit: "Exit code",
    pid: "PID", cwd: "Directory", log_file: "Log file", status: "Status", input: "input", output: "output", cache_read: "cache read", cache_write: "cache write",
    "st.running": "running", "st.ok": "ok", "st.error": "error", "st.limit": "limit", "st.timeout": "timed out", "st.killed": "killed",
    switch_failed: "Could not change the harness",
  },
};

const HARNESSES = ["claude-code", "codex", "factory", "copilot"] as const;
const STALE_MS = 120_000;
const MAX_LINES = 2000;
const LOG_POLL_MS = 5000;

const runTone: Record<RunStatus, Tone> = { running: "info", ok: "ok", error: "danger", limit: "warn", timeout: "warn", killed: "neutral" };

/** Current time that re-renders the caller every `ms`, for ticking elapsed times and heartbeat ages. */
function useNow(ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(id);
  }, [ms]);
  return now;
}

const harnessClass = (h: string | undefined) => `harness-${(h ?? "").replace(/[^a-z0-9-]/gi, "")}`;
const shortModel = (m: string | null) => (m ? m.replace(/^claude-/, "") : "—");

function HarnessTag({ name }: { name: string }) {
  return <span className={`harness-tag ${harnessClass(name)}`}>{harnessLabel(name)}</span>;
}

function TokenCell({ run }: { run: RunRecord }) {
  const t = useT(dict);
  const k = run.tokens;
  return (
    <span title={`${t("input")} ${k.input} · ${t("output")} ${k.output} · ${t("cache_read")} ${k.cache_read} · ${t("cache_write")} ${k.cache_write}`}>
      {compact(k.input)} / {compact(k.output)} / {compact(k.cache_read)}
    </span>
  );
}

function PresenceCard({ p, now }: { p: Presence; now: number }) {
  const t = useT(dict);
  const { lang } = useLang();
  const stale = now - new Date(p.heartbeat).getTime() > STALE_MS;
  return (
    <div className={`presence-card ${harnessClass(p.harness)}${stale ? " stale" : ""}`}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <strong>{stale ? "○" : "●"} {harnessLabel(p.harness)}</strong>
        {stale && <Badge tone="neutral">{t("stale")}</Badge>}
      </div>
      <div className="row">
        {p.role && <span>{t(`role.${p.role}` as never)}</span>}
        {p.task && <code>{p.task}</code>}
      </div>
      <span className="muted">{t("since", { when: relativeTime(p.since, lang) })} · {t("heartbeat", { when: relativeTime(p.heartbeat, lang) })}</span>
      {(p.host || p.pid) && <span className="muted">{[p.host, p.pid && `pid ${p.pid}`, p.source].filter(Boolean).join(" · ")}</span>}
    </div>
  );
}

function NowWorking({ data, now }: { data: LiveResponse; now: number }) {
  const t = useT(dict);
  const send = useSend<{ harness: string | null }>("post", () => "/api/presence/preferred", ["live"]);
  return (
    <Card title={t("now")} actions={
      <label className="row">
        <span className="muted">{t("preferred")}</span>
        <select value={data.preferred ?? "auto"} disabled={send.isPending} aria-label={t("preferred")}
          onChange={(e) => send.mutate({ harness: e.target.value === "auto" ? null : e.target.value })}>
          <option value="auto">{t("auto")}</option>
          {HARNESSES.map((h) => <option key={h} value={h}>{harnessLabel(h)}</option>)}
        </select>
      </label>
    }>
      <div className="stack">
        {data.presence.length === 0 ? <Empty>{t("no_presence")}</Empty> : (
          <div className="presence-strip">
            {data.presence.map((p) => <PresenceCard key={`${p.harness}-${p.session}`} p={p} now={now} />)}
          </div>
        )}
        <span className="muted">{t("preferred_note")}</span>
        {send.isError && <p className="error" role="alert">{t("switch_failed")}: {send.error.message}</p>}
      </div>
    </Card>
  );
}

function RunsTable({ runs, now, selected, finished }: { runs: RunRecord[]; now: number; selected?: string; finished?: boolean }) {
  const t = useT(dict);
  const fmt = useDateFormat();
  return (
    <table className="runs">
      <thead>
        <tr>
          <th>{t("task")}</th><th>{t("title")}</th><th>{t("role")}</th><th>{t("harness")}</th><th>{t("model")}</th>
          {finished && <th>{t("status")}</th>}
          <th className="num">{t("elapsed")}</th><th className="num">{t("calls")}</th><th className="num">{t("tokens")}</th><th className="num">{t("cost")}</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((r) => (
          <tr key={r.id} className={`clickable${r.id === selected ? " selected" : ""}`} tabIndex={0}
            onClick={() => navigate("live", { run: r.id })} onKeyDown={(e) => e.key === "Enter" && navigate("live", { run: r.id })}>
            <td><code>{r.task ?? "—"}</code></td>
            <td>{r.title ?? "—"}</td>
            <td>{r.role ? t(`role.${r.role}` as never) : "—"}</td>
            <td><HarnessTag name={r.harness} /></td>
            <td>{shortModel(r.model)}{r.tier && <span className="muted"> · {r.tier}</span>}</td>
            {finished && <td><Badge tone={runTone[r.status] ?? "neutral"}>{t(`st.${r.status}`)}</Badge> <span className="muted">{fmt(r.end ?? r.start)}</span></td>}
            <td className="num">{elapsed(r.start, r.end, now)}</td>
            <td className="num">{r.calls ?? "—"}</td>
            <td className="num"><TokenCell run={r} /></td>
            <td className="num">{usd(r.cost_usd)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Follows /api/runs/{id}/log from an offset; `refresh` changes when an SSE "runs" event refreshed the run. */
function useRunLog(id: string, follow: boolean, refresh: number) {
  const [log, setLog] = useState<{ lines: string[]; partial: string }>({ lines: [], partial: "" });
  const [error, setError] = useState<ApiError | null>(null);
  const [done, setDone] = useState(false);
  const offset = useRef(0);
  const busy = useRef(false);
  const generation = useRef(0);

  useEffect(() => {
    generation.current += 1;
    offset.current = 0;
    busy.current = false;
    setLog({ lines: [], partial: "" });
    setDone(false);
    setError(null);
  }, [id]);

  const pull = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    const gen = generation.current;
    try {
      // a large log arrives in several chunks; catch up without waiting for the next tick
      for (let i = 0; i < 10; i++) {
        const r = await api.get<RunLog>(`/api/runs/${encodeURIComponent(id)}/log?offset=${offset.current}`);
        if (gen !== generation.current) return;
        offset.current = r.offset;
        if (r.text) setLog((s) => appendChunk(s.lines, s.partial, r.text, MAX_LINES));
        setDone(r.done);
        setError(null);
        if (!r.text || r.done) break;
      }
    } catch (e) {
      if (gen === generation.current) setError(e as ApiError);
    } finally {
      if (gen === generation.current) busy.current = false;
    }
  }, [id]);

  useEffect(() => {
    void pull();
  }, [pull, refresh]);

  useEffect(() => {
    if (done && !follow) return;
    const timer = window.setInterval(() => void pull(), LOG_POLL_MS);
    return () => window.clearInterval(timer);
  }, [pull, done, follow]);

  const lines = log.partial ? log.lines.concat(log.partial) : log.lines;
  return { lines, error, done };
}

const entryTone: Record<string, string> = { tool: "log-tool", result: "log-result", error: "log-error", system: "log-system", text: "log-text", raw: "" };

function RunLogView({ run, refresh }: { run: RunRecord; refresh: number }) {
  const t = useT(dict);
  const [auto, setAuto] = useState(true);
  const [raw, setRaw] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const { lines, error } = useRunLog(run.id, run.status === "running", refresh);

  useEffect(() => {
    if (auto && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [lines, auto, raw]);

  return (
    <div className="stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <strong>{t("log")}</strong>
        <div className="row">
          <label className="row"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> {t("autoscroll")}</label>
          <label className="row"><input type="checkbox" checked={raw} onChange={(e) => setRaw(e.target.checked)} /> {t("raw")}</label>
        </div>
      </div>
      <ErrorBox error={error} />
      <div className="log-box" ref={box} role="log" aria-live="polite">
        {lines.length === 0 ? <span className="muted">{t("log_empty")}</span> : raw
          ? lines.map((l, i) => <div key={i} className="log-line">{l}</div>)
          : lines.flatMap((l, i) => formatLogLine(l).map((e, j) => (
            <div key={`${i}-${j}`} className={`log-line ${entryTone[e.kind]}`}>
              {e.label && <span className="log-label">{e.label}</span>}{e.text}
            </div>
          )))}
      </div>
      {lines.length >= MAX_LINES && <span className="muted">{t("log_kept", { n: MAX_LINES })}</span>}
    </div>
  );
}

function RunDetail({ id, now }: { id: string; now: number }) {
  const t = useT(dict);
  const fmt = useDateFormat();
  const query = useApi<RunRecord>("runs", `/api/runs/${encodeURIComponent(id)}`);
  return (
    <Card title={t("detail", { id })} className="run-detail"
      actions={<button type="button" className="ghost" onClick={() => navigate("live")} aria-label={t("close_detail")}>✕</button>}>
      <Async query={query}>{(r) => (
        <div className="stack">
          <dl className="meta">
            <dt>{t("status")}</dt><dd><Badge tone={runTone[r.status] ?? "neutral"}>{t(`st.${r.status}`)}</Badge></dd>
            <dt>{t("task")}</dt><dd><code>{r.task ?? "—"}</code> {r.title}</dd>
            <dt>{t("role")}</dt><dd>{r.role ? t(`role.${r.role}` as never) : "—"}</dd>
            <dt>{t("harness")}</dt><dd><HarnessTag name={r.harness} /></dd>
            <dt>{t("model")}</dt><dd>{shortModel(r.model)}{r.tier && ` · ${r.tier}`}</dd>
            <dt>{t("started")}</dt><dd>{fmt(r.start)}</dd>
            <dt>{t("ended")}</dt><dd>{r.end ? fmt(r.end) : "—"}</dd>
            <dt>{t("elapsed")}</dt><dd className="num" style={{ textAlign: "left" }}>{elapsed(r.start, r.end, now)}</dd>
            <dt>{t("calls")}</dt><dd>{r.calls ?? "—"}</dd>
            <dt>{t("tokens")}</dt><dd>{compact(r.tokens.input)} {t("input")} · {compact(r.tokens.output)} {t("output")} · {compact(r.tokens.cache_read)} {t("cache_read")} · {compact(r.tokens.cache_write)} {t("cache_write")}</dd>
            <dt>{t("cost")}</dt><dd>{usd(r.cost_usd)}</dd>
            <dt>{t("exit")}</dt><dd>{r.exit ?? "—"}</dd>
            <dt>{t("pid")}</dt><dd>{r.pid ?? "—"}</dd>
            {r.cwd && <><dt>{t("cwd")}</dt><dd><code>{r.cwd}</code></dd></>}
            {r.log && <><dt>{t("log_file")}</dt><dd><code>{r.log}</code></dd></>}
          </dl>
          {r.status !== "running" && r.last_message && (
            <div className="stack">
              <strong>{t("last_message")}</strong>
              <pre className="last-message">{r.last_message}</pre>
            </div>
          )}
          <RunLogView run={r} refresh={query.dataUpdatedAt} />
        </div>
      )}</Async>
    </Card>
  );
}

interface TaskTotal { task: string; runs: number; input: number; output: number; cache_read: number; cost: number | null }

function taskTotals(runs: RunRecord[]): TaskTotal[] {
  const by = new Map<string, TaskTotal>();
  for (const r of runs) {
    const key = r.task ?? "—";
    const cur = by.get(key) ?? { task: key, runs: 0, input: 0, output: 0, cache_read: 0, cost: null };
    cur.runs += 1;
    cur.input += r.tokens.input;
    cur.output += r.tokens.output;
    cur.cache_read += r.tokens.cache_read;
    if (r.cost_usd != null) cur.cost = (cur.cost ?? 0) + r.cost_usd;
    by.set(key, cur);
  }
  return [...by.values()].sort((a, b) => (b.cost ?? 0) - (a.cost ?? 0) || b.output - a.output);
}

function TaskTotals() {
  const t = useT(dict);
  const query = useApi<RunRecord[]>("runs", "/api/runs?limit=50");
  return (
    <Card title={t("per_task")}>
      <Async query={query}>{(runs) => {
        const rows = taskTotals(runs);
        return rows.length === 0 ? <Empty /> : (
          <table>
            <thead><tr><th>{t("task")}</th><th className="num">{t("runs_n")}</th><th className="num">{t("tokens")}</th><th className="num">{t("cost")}</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.task}>
                  <td><code>{r.task}</code></td><td className="num">{r.runs}</td>
                  <td className="num">{compact(r.input)} / {compact(r.output)} / {compact(r.cache_read)}</td><td className="num">{usd(r.cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        );
      }}</Async>
    </Card>
  );
}

const highlighted = (type: string) => type === "run.start" || type === "run.end" || type === "intent.classified" || type.startsWith("presence.");

function eventTone(type: string): Tone {
  if (type === "run.start") return "info";
  if (type === "run.end") return "ok";
  if (type === "intent.classified") return "accent";
  if (type.startsWith("presence.")) return "warn";
  return "neutral";
}

function ActivityFeed({ events }: { events: FactoryEvent[] }) {
  const t = useT(dict);
  const sorted = useMemo(() => events.slice().sort((a, b) => b.ts.localeCompare(a.ts)).slice(0, 50), [events]);
  const time = (iso: string) => {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  };
  return (
    <Card title={t("events")}>
      {sorted.length === 0 ? <Empty>{t("no_events")}</Empty> : (
        <ul className="list feed">
          {sorted.map((e, i) => (
            <li key={`${e.ts}-${i}`} className={highlighted(e.type) ? "feed-hl" : ""}>
              <span className="muted num">{time(e.ts)}</span>{" "}
              <Badge tone={eventTone(e.type)}>{e.type}</Badge>{" "}
              {e.platform && <HarnessTag name={e.platform} />}{" "}
              {e.role && <span>{t(`role.${e.role}` as never)}</span>}{" "}
              {e.task && <code>{e.task}</code>}{" "}
              {e.ids?.length ? <span className="muted">{e.ids.join(", ")}</span> : null}{" "}
              {e.note && <span className="muted">{e.note}</span>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function Live({ route }: ViewProps) {
  const t = useT(dict);
  const now = useNow(1000);
  const query = useApi<LiveResponse>("live", "/api/live");
  const selected = route.params.get("run") ?? undefined;
  return (
    <div className="stack">
      <Async query={query}>{(data) => (
        <>
          <NowWorking data={data} now={now} />
          <div className={selected ? "live-layout with-detail" : "live-layout"}>
            <div className="stack">
              <Card title={`${t("running")} (${data.runs.length})`}>
                {data.runs.length === 0 ? <Empty>{t("no_runs")}</Empty> : <RunsTable runs={data.runs} now={now} selected={selected} />}
              </Card>
              <Card title={t("recent")}>
                {data.recent_runs.length === 0 ? <Empty>{t("no_recent")}</Empty> : <RunsTable runs={data.recent_runs} now={now} selected={selected} finished />}
              </Card>
            </div>
            {selected && <RunDetail id={selected} now={now} />}
          </div>
          <div className="grid">
            <TaskTotals />
            <ActivityFeed events={data.events} />
          </div>
        </>
      )}</Async>
    </div>
  );
}
