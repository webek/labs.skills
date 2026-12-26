import type { EChartsOption } from "echarts";
import { useMemo, useState } from "react";
import { useApi, usePolling } from "../api/client";
import type { Harness, LimitWindow, Usage as UsageData } from "../api/types";
import { Chart } from "../components/Chart";
import { HarnessSwitches, useHarness } from "../components/Harness";
import { Meter, useResetFormat } from "../components/Limits";
import { Async, Badge, Card, Empty, Stat, Tabs, relativeTime } from "../components/ui";
import { useLang, useT, type Dict } from "../i18n";

const dict: Dict = {
  pl: {
    account: "Konto Claude — stan na żywo", five_hour: "Limit sesji (5 h)", seven_day: "Limit tygodniowy (7 dni)",
    used: "wykorzystano", left: "zostało", resets: "Odnowienie", in: "za {d}", updated: "Odczyt z linii statusu {when}",
    no_limits: "Brak danych o limitach. Claude Code przekazuje je linii statusu tylko w sesji terminalowej (plan Pro lub Max). Uruchom `claude` w terminalu w tym projekcie — linia statusu fabryki zapisze odczyt, a panel go pokaże. Aplikacja desktop nie uruchamia linii statusu.",
    paused: "Praca wstrzymana limitem użycia od {since}. Odnowienie: {when}.",
    paused_how: "Sesja interaktywna Claude Code wznowi zadanie sama po odnowieniu limitu 5 h (ustawienie autoContinueAtUsageLimit). Po limicie tygodniowym albo przy pracy bez nadzoru użyj: python sdlc/tools/autopilot.py run",
    spend: "Limit wydatków", balance: "Saldo konta", balance_note: "Saldo kredytów i dodatkowego użycia nie jest udostępniane przez Claude Code — sprawdź /usage w sesji Claude Code albo ustawienia konta na claude.ai.",
    autopilot: "Autopilot", "ap.running": "pracuje", "ap.paused-limit": "czeka na odnowienie limitu", "ap.waiting-people": "czeka na odpowiedzi ludzi", "ap.done": "zakończył", "ap.error": "zatrzymany po błędach", "ap.stopped": "zatrzymany", "ap.billing": "zatrzymany: rozliczenia",
    billing: "Praca zatrzymana błędem rozliczeń od {since}. Sprawdź plan, kredyty albo limit wydatków na koncie Claude.",
    live: "Sesje teraz", model: "Model", cost: "Koszt sesji", context: "Kontekst",
    window_tokens: "Ten projekt w bieżącym oknie", project: "Ten projekt — ostatnie {d} dni",
    calls: "Wywołania API", input: "Wejście", output: "Wyjście", cache_read: "Odczyt z cache", cache_write: "Zapis do cache", est: "Szac. koszt API",
    est_note: "Koszt szacowany po cenniku API Anthropic z rzeczywistych tokenów z transkryptów Claude Code. W planie subskrypcyjnym to wartość pracy, nie rachunek.",
    roles: "Agenci i modele", configured: "Ustawiony model", actual: "Użyty model", effort: "Wysiłek",
    sessions: "Sesje", title: "Tytuł", agents: "Subagenci", last: "Ostatnio", runs: "Uruchomienia subagentów", session: "Sesja",
    models: "Modele", per_day: "Koszt dziennie (szac.)", hits: "Osiągnięte limity", days: "Okres", inherit: "dziedziczy",
    harnesses: "Narzędzia agentów (kolejność przejmowania pracy)", "h.ready": "gotowe", "h.limited": "limit", "h.error": "błąd", "h.billing": "rozliczenia",
    "h.missing": "nie zainstalowane", "h.disabled": "wyłączone", rounds: "Rundy", working: "pracuje teraz", reason: "Powód",
    harness_note: "Gdy narzędzie trafi na limit, autopilot przekazuje pracę następnemu (plik .sdlc/handoff.md) i wraca do wcześniejszego po odnowieniu limitu. Kolejność i komendy: sdlc/harnesses.json. Start: python sdlc/tools/autopilot.py run",
    handoff: "Ostatnie przekazanie", handoff_from: "od {from} · {when}", handoff_taken: "przejął: {by}", handoff_open: "czeka na przejęcie",
    codex_limits: "Limity Codex", primary: "Okno krótkie", secondary: "Okno tygodniowe",
    policy: "Polityka modeli (sdlc/models.json)", tier: "Poziom", "tier.frontier": "frontier", "tier.deep": "głęboki", "tier.standard": "standard", "tier.light": "lekki", "tier.fast": "szybki",
    policy_note: "Rola ma domyślny poziom i wysiłek. Dla pojedynczego trudniejszego lub prostszego zlecenia orkiestrator zmienia najpierw wysiłek, a poziom tylko wtedy, gdy potrzebny jest inny model. Zmiana: edytuj sdlc/models.json, potem models.py apply i sync_adapters.py.",
    orchestrator_mismatch: "Główna sesja (orkiestrator) używa {used}, a polityka zakłada {want}. W Claude Code zmień model sesji: /model {want}.",
    harness: "Narzędzie",
  },
  en: {
    account: "Claude account — live", five_hour: "Session limit (5 h)", seven_day: "Weekly limit (7 days)",
    used: "used", left: "left", resets: "Resets", in: "in {d}", updated: "Read from the status line {when}",
    no_limits: "No limit data yet. Claude Code passes limits to the status line only in a terminal session (Pro or Max plan). Run `claude` in a terminal in this project — the factory status line saves the reading and the dashboard shows it. The desktop app does not run the status line.",
    paused: "Work paused by a usage limit since {since}. Resets: {when}.",
    paused_how: "An interactive Claude Code session continues the task by itself after a 5-hour reset (setting autoContinueAtUsageLimit). After a weekly limit or for unattended work use: python sdlc/tools/autopilot.py run",
    spend: "Spend limit", balance: "Account balance", balance_note: "Credit and extra-usage balance is not exposed by Claude Code — check /usage in a Claude Code session or your account settings on claude.ai.",
    autopilot: "Autopilot", "ap.running": "running", "ap.paused-limit": "waiting for the limit reset", "ap.waiting-people": "waiting for people's answers", "ap.done": "finished", "ap.error": "stopped after errors", "ap.stopped": "stopped", "ap.billing": "stopped: billing",
    billing: "Work stopped by a billing error since {since}. Check the plan, credits, or spend limit of the Claude account.",
    live: "Sessions now", model: "Model", cost: "Session cost", context: "Context",
    window_tokens: "This project in the current window", project: "This project — last {d} days",
    calls: "API calls", input: "Input", output: "Output", cache_read: "Cache read", cache_write: "Cache write", est: "Est. API cost",
    est_note: "Cost estimated at Anthropic API list prices from the real tokens in Claude Code transcripts. On a subscription it is the value of the work, not a bill.",
    roles: "Agents and models", configured: "Configured model", actual: "Used model", effort: "Effort",
    sessions: "Sessions", title: "Title", agents: "Subagents", last: "Last", runs: "Subagent runs", session: "Session",
    models: "Models", per_day: "Cost per day (est.)", hits: "Limits reached", days: "Period", inherit: "inherits",
    harnesses: "Agent harnesses (takeover order)", "h.ready": "ready", "h.limited": "limited", "h.error": "error", "h.billing": "billing",
    "h.missing": "not installed", "h.disabled": "disabled", rounds: "Rounds", working: "working now", reason: "Reason",
    harness_note: "When a harness hits a limit, autopilot hands the work to the next one (.sdlc/handoff.md) and returns to the earlier one after its reset. Order and commands: sdlc/harnesses.json. Start: python sdlc/tools/autopilot.py run",
    handoff: "Last handoff", handoff_from: "from {from} · {when}", handoff_taken: "taken by {by}", handoff_open: "waiting to be taken over",
    codex_limits: "Codex limits", primary: "Short window", secondary: "Weekly window",
    policy: "Model policy (sdlc/models.json)", tier: "Tier", "tier.frontier": "frontier", "tier.deep": "deep", "tier.standard": "standard", "tier.light": "light", "tier.fast": "fast",
    policy_note: "Each role has a default tier and effort. For a single harder or simpler delegation the orchestrator changes the effort first, and the tier only when another model is needed. To change: edit sdlc/models.json, then models.py apply and sync_adapters.py.",
    orchestrator_mismatch: "The main session (orchestrator) uses {used} while the policy expects {want}. In Claude Code switch the session model: /model {want}.",
    harness: "Harness",
  },
};

export const tokens = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(2)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : String(n));
const usd = (n: number | null | undefined) => (n == null ? "—" : `$${n.toFixed(n < 10 ? 2 : 0)}`);
/** Cost of a row: Codex (GPT) prices are not in the table, so its rows show a dash. */
const rowCost = (r: { cost: number; models: Record<string, number> }) => (Object.keys(r.models).some((m) => m.startsWith("claude")) ? usd(r.cost) : "—");
const shortModel = (m: string) => m.replace(/^claude-/, "");

function until(epoch: number | null): string {
  if (!epoch) return "—";
  const min = Math.max(0, Math.round((epoch * 1000 - Date.now()) / 60000));
  return min < 60 ? `${min} min` : min < 1440 ? `${Math.floor(min / 60)} h ${min % 60} min` : `${Math.floor(min / 1440)} d ${Math.floor((min % 1440) / 60)} h`;
}

function LimitCard({ title, w }: { title: string; w: LimitWindow | null }) {
  const t = useT(dict);
  const fmt = useResetFormat();
  if (!w) return null;
  const pct = w.used_percentage ?? 0;
  return (
    <Card title={title}>
      <div className="stack">
        <Meter pct={pct} label={title} />
        <div className="row" style={{ justifyContent: "space-between" }}>
          <span><strong>{Math.round(pct)}%</strong> {t("used")} · {Math.max(0, 100 - Math.round(pct))}% {t("left")}</span>
          <span>{t("resets")}: <strong>{fmt(w.resets_at)}</strong> <span className="muted">({t("in", { d: until(w.resets_at) })})</span></span>
        </div>
      </div>
    </Card>
  );
}

function Account({ data }: { data: UsageData }) {
  const t = useT(dict);
  const { lang } = useLang();
  const fmt = useResetFormat();
  const l = data.limits;
  const sessions = Object.entries(l.sessions).slice(0, 5);
  const ap = data.autopilot;
  return (
    <div className="stack">
      <h2>{t("account")}</h2>
      {l.paused && (
        <p className="notice limit-paused" role="status">
          {t("paused", { since: relativeTime(l.paused.since, lang), when: `${fmt(l.paused.resets_at)} (${t("in", { d: until(l.paused.resets_at) })})` })}
          <br /><span className="muted">{t("paused_how")}</span>
        </p>
      )}
      {l.billing && (
        <p className="notice limit-paused" role="status">{t("billing", { since: relativeTime(l.billing.since, lang) })}</p>
      )}
      {l.available ? (
        <div className="grid">
          <LimitCard title={t("five_hour")} w={l.five_hour} />
          <LimitCard title={t("seven_day")} w={l.seven_day} />
          {l.spend_limit && (
            <Card title={t("spend")}>
              <div className="stack">
                <Meter pct={l.spend_limit.used_percentage} label={t("spend")} />
                <span>{usd(l.spend_limit.used_usd)} / {usd(l.spend_limit.limit_usd)} {l.spend_limit.period ?? ""} · {t("resets")}: {fmt(l.spend_limit.resets_at)}</span>
              </div>
            </Card>
          )}
        </div>
      ) : <p className="notice">{t("no_limits")}</p>}
      <div className="row">
        {l.updated && <span className="muted">{t("updated", { when: relativeTime(l.updated, lang) })}</span>}
        {ap && <Badge tone={ap.state === "done" ? "neutral" : ap.state === "running" ? "info" : "warn"}>{t("autopilot")}: {t(`ap.${ap.state}`)}{ap.waiting?.length ? ` (${ap.waiting.join(", ")})` : ""}</Badge>}
      </div>
      {!l.spend_limit && <p className="muted"><strong>{t("balance")}:</strong> {t("balance_note")}</p>}
      {sessions.length > 0 && (
        <Card title={t("live")}>
          <table>
            <thead><tr><th>{t("session")}</th><th>{t("model")}</th><th className="num">{t("cost")}</th><th className="num">{t("context")}</th><th>{t("last")}</th></tr></thead>
            <tbody>
              {sessions.map(([id, s]) => (
                <tr key={id}>
                  <td>{s.name || <code>{id.slice(0, 8)}</code>}</td><td>{s.model_name || shortModel(s.model)}</td>
                  <td className="num">{usd(s.cost_usd)}</td><td className="num">{s.context_pct == null ? "—" : `${Math.round(s.context_pct)}%`}</td>
                  <td>{relativeTime(s.ts, lang)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}

const harnessTone: Record<Harness["status"], "ok" | "warn" | "danger" | "neutral"> = {
  ready: "ok", limited: "warn", error: "danger", billing: "danger", missing: "neutral", disabled: "neutral",
};

function Switches() {
  const data = useHarness().data;
  return data ? <HarnessSwitches data={data} /> : null;
}

function Harnesses({ data }: { data: UsageData }) {
  const t = useT(dict);
  const { lang } = useLang();
  const fmt = useResetFormat();
  const now = useHarness().data?.current;
  // autopilot names Claude "claude", the activity log "claude-code"
  const active = now?.state === "working" ? now.platform : undefined;
  const isActive = (name: string) => active === (name === "claude" ? "claude-code" : name);
  const h = data.handoff;
  const codex = data.codex_limits;
  return (
    <div className="grid">
      <Card title={t("harnesses")}>
        <div className="stack">
          {data.harnesses.length === 0 ? <Empty /> : (
            <table>
              <thead><tr><th>{t("harness")}</th><th>{t("status")}</th><th>{t("resets")}</th><th className="num">{t("rounds")}</th><th>{t("reason")}</th></tr></thead>
              <tbody>
                {data.harnesses.map((x) => (
                  <tr key={x.name}>
                    <td><code>{x.name}</code> {isActive(x.name) && <Badge tone="info">{t("working")}</Badge>}</td>
                    <td><Badge tone={harnessTone[x.status]}>{t(`h.${x.status}`)}</Badge></td>
                    <td>{x.until ? `${fmt(x.until)} (${t("in", { d: until(x.until) })})` : "—"}</td>
                    <td className="num">{x.rounds}</td><td className="muted">{x.reason || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="muted">{t("harness_note")}</p>
          {h.ts && (
            <p>
              <strong>{t("handoff")}:</strong> {t("handoff_from", { from: h.from ?? "?", when: relativeTime(h.ts, lang) })}
              {h.reason && <span className="muted"> · {h.reason}</span>} ·{" "}
              {h.taken_by ? <Badge tone="ok">{t("handoff_taken", { by: h.taken_by })}</Badge> : <Badge tone="warn">{t("handoff_open")}</Badge>}
            </p>
          )}
        </div>
      </Card>
      {codex && (codex.primary || codex.secondary) && (
        <Card title={t("codex_limits")}>
          <div className="stack">
            {(["primary", "secondary"] as const).map((k) => codex[k] && (
              <div key={k} className="stack">
                <span>{t(k)}{codex[k]!.window_minutes ? ` (${Math.round(codex[k]!.window_minutes! / 60)} h)` : ""}: <strong>{Math.round(codex[k]!.used_percentage ?? 0)}%</strong> · {t("resets")}: {fmt(codex[k]!.resets_at)}</span>
                <Meter pct={codex[k]!.used_percentage} label={t(k)} />
              </div>
            ))}
            <span className="muted">{t("updated", { when: relativeTime(codex.updated, lang) })}</span>
          </div>
        </Card>
      )}
    </div>
  );
}

function Policy({ data }: { data: UsageData }) {
  const t = useT(dict);
  const p = data.policy;
  if (!p) return null;
  const roleLabel = (r: string) => t(`role.${r}` as never);
  const used = data.roles.find((r) => r.role === "orchestrator")?.model ?? "";
  const want = p.roles.find((r) => r.role === "orchestrator")?.claude.model ?? "";
  const mismatch = used && want && !used.includes(want);
  const tierTone = { frontier: "accent", deep: "accent", standard: "info", light: "ok", fast: "neutral" } as const;
  return (
    <Card title={t("policy")}>
      <div className="stack">
        {mismatch && <p className="notice">{t("orchestrator_mismatch", { used: shortModel(used), want })}</p>}
        <table>
          <thead><tr><th>{t("role")}</th><th>{t("tier")}</th><th>Claude</th><th>Codex</th></tr></thead>
          <tbody>
            {p.roles.map((r) => (
              <tr key={r.role}>
                <td>{roleLabel(r.role)}</td>
                <td><Badge tone={tierTone[r.tier as keyof typeof tierTone] ?? "neutral"}>{t(`tier.${r.tier}`)}</Badge></td>
                <td><code>{r.claude.model}</code>{r.claude.effort && <span className="muted"> · {r.claude.effort}</span>}</td>
                <td><code>{r.codex.model}</code>{r.codex.effort && <span className="muted"> · {r.codex.effort}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <ul className="list">
          {Object.entries(p.tiers).map(([tier, v]) => <li key={tier}><Badge tone={tierTone[tier as keyof typeof tierTone] ?? "neutral"}>{t(`tier.${tier}`)}</Badge> <span className="muted">{v.use}</span></li>)}
        </ul>
        <p className="muted">{t("policy_note")}</p>
      </div>
    </Card>
  );
}

function costOption(perDay: UsageData["per_day"], label: string): EChartsOption {
  const days = Object.keys(perDay).sort();
  return {
    tooltip: { trigger: "axis", valueFormatter: (v) => `$${Number(v).toFixed(2)}` },
    grid: { left: 50, right: 20, top: 20, bottom: 30 },
    xAxis: { type: "category", data: days },
    yAxis: { type: "value", name: "$" },
    series: [{ name: label, type: "bar", data: days.map((d) => Number(perDay[d].cost.toFixed(4))) }],
  };
}

function Project({ data }: { data: UsageData }) {
  const t = useT(dict);
  const { lang } = useLang();
  const roleLabel = (r: string) => t(`role.${r}` as never);
  const chart = useMemo(() => costOption(data.per_day, t("est")), [data.per_day, t]);
  const tt = data.totals;
  return (
    <div className="stack">
      <h2>{t("project", { d: data.days })}</h2>
      <div className="stats">
        <Stat label={t("calls")} value={tt.calls} />
        <Stat label={t("input")} value={tokens(tt.input)} />
        <Stat label={t("output")} value={tokens(tt.output)} />
        <Stat label={t("cache_read")} value={tokens(tt.cache_read)} />
        <Stat label={t("cache_write")} value={tokens(tt.cache_write)} />
        <Stat label={t("est")} value={usd(tt.cost)} tone="accent" />
      </div>
      {Object.keys(data.windows).length > 0 && (
        <p className="muted">
          {t("window_tokens")}: {Object.entries(data.windows).map(([name, w]) => `${name === "five_hour" ? t("five_hour") : t("seven_day")} — ${tokens(w.output)} ${t("output").toLowerCase()}, ${usd(w.cost)}`).join(" · ")}
        </p>
      )}
      <p className="muted">{t("est_note")}</p>
      <Card title={t("roles")}>
        <table>
          <thead><tr><th>{t("role")}</th><th>{t("tier")}</th><th>{t("configured")}</th><th>{t("actual")}</th><th className="num">{t("calls")}</th><th className="num">{t("input")}</th><th className="num">{t("output")}</th><th className="num">{t("cache_read")}</th><th className="num">{t("cache_write")}</th><th className="num">{t("est")}</th></tr></thead>
          <tbody>
            {data.roles.map((r) => (
              <tr key={r.role}>
                <td>{roleLabel(r.role)}</td>
                <td>{r.tier ? t(`tier.${r.tier}`) : "—"}</td>
                <td>{r.configured ? (r.configured === "inherit" ? <span className="muted">{t("inherit")}</span> : <code>{r.configured}</code>) : "—"}{r.effort && <span className="muted"> · {r.effort}</span>}</td>
                <td>{Object.keys(r.models).length ? Object.keys(r.models).map((m) => <Badge key={m} tone={m === r.model ? "accent" : "neutral"}>{shortModel(m)}</Badge>) : <span className="muted">—</span>}</td>
                <td className="num">{r.calls}</td><td className="num">{tokens(r.input)}</td><td className="num">{tokens(r.output)}</td>
                <td className="num">{tokens(r.cache_read)}</td><td className="num">{tokens(r.cache_write)}</td><td className="num">{usd(r.cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card title={t("per_day")}>{Object.keys(data.per_day).length ? <Chart option={chart} height={220} /> : <Empty />}</Card>
      <div className="grid">
        <Card title={t("models")}>
          {data.models.length === 0 ? <Empty /> : (
            <table>
              <thead><tr><th>{t("model")}</th><th className="num">{t("calls")}</th><th className="num">{t("output")}</th><th className="num">{t("est")}</th></tr></thead>
              <tbody>{data.models.map((m) => <tr key={m.model}><td><code>{shortModel(m.model)}</code></td><td className="num">{m.calls}</td><td className="num">{tokens(m.output)}</td><td className="num">{usd(m.cost)}</td></tr>)}</tbody>
            </table>
          )}
        </Card>
        <Card title={t("hits")}>
          {data.limit_hits.length === 0 ? <Empty /> : (
            <ul className="list stack">{data.limit_hits.slice().reverse().map((h) => <li key={h.ts}><Badge tone="danger">{h.kind}</Badge> {relativeTime(h.ts, lang)} <span className="muted">{h.message}</span></li>)}</ul>
          )}
        </Card>
      </div>
      <Card title={`${t("sessions")} (${data.sessions.length})`}>
        {data.sessions.length === 0 ? <Empty /> : (
          <table>
            <thead><tr><th>{t("title")}</th><th>{t("harness")}</th><th>{t("model")}</th><th className="num">{t("agents")}</th><th className="num">{t("calls")}</th><th className="num">{t("output")}</th><th className="num">{t("est")}</th><th>{t("last")}</th></tr></thead>
            <tbody>
              {data.sessions.map((s) => (
                <tr key={s.session}>
                  <td>{s.title || <code>{s.session.slice(0, 8)}</code>}</td><td>{s.harness}</td><td>{shortModel(s.model)}</td><td className="num">{s.agents}</td>
                  <td className="num">{s.calls}</td><td className="num">{tokens(s.output)}</td><td className="num">{rowCost(s)}</td><td>{relativeTime(s.last, lang)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Card title={`${t("runs")} (${data.agents.length})`}>
        {data.agents.length === 0 ? <Empty /> : (
          <table>
            <thead><tr><th>{t("role")}</th><th>{t("model")}</th><th>{t("session")}</th><th className="num">{t("calls")}</th><th className="num">{t("output")}</th><th className="num">{t("est")}</th><th>{t("last")}</th></tr></thead>
            <tbody>
              {data.agents.map((a) => (
                <tr key={`${a.session}-${a.agent}`}>
                  <td>{roleLabel(a.role)}</td><td>{shortModel(a.model)}</td><td><code>{a.session.slice(0, 8)}</code></td>
                  <td className="num">{a.calls}</td><td className="num">{tokens(a.output)}</td><td className="num">{usd(a.cost)}</td><td>{relativeTime(a.last, lang)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

type Range = "1" | "7" | "30";

export default function Usage() {
  const [days, setDays] = useState<Range>("7");
  const query = useApi<UsageData>("usage", `/api/usage?days=${days}`);
  usePolling("usage", 30_000);
  return (
    <div className="stack">
      <Async query={query}>{(data) => (
        <>
          <Account data={data} />
          <Switches />
          <Harnesses data={data} />
          <Policy data={data} />
          <Tabs tabs={[{ key: "1", label: "24 h" }, { key: "7", label: "7 d" }, { key: "30", label: "30 d" }]} value={days} onChange={setDays} />
          <Project data={data} />
        </>
      )}</Async>
    </div>
  );
}
