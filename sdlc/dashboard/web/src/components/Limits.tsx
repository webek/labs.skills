import { useApi, usePolling } from "../api/client";
import type { LimitWindow, Limits } from "../api/types";
import { useLang, useT } from "../i18n";
import { href } from "../router";

export function Meter({ pct, label }: { pct: number | null | undefined; label: string }) {
  const value = Math.max(0, Math.min(100, pct ?? 0));
  const tone = value >= 90 ? " meter-danger" : value >= 70 ? " meter-warn" : "";
  return (
    <div className={`meter${tone}`} role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value)}>
      <span style={{ width: `${value}%` }} />
    </div>
  );
}

/** "15:45" today, "Fri 10:00" later this week, a date otherwise; epoch seconds in. */
export function useResetFormat() {
  const { lang } = useLang();
  const locale = lang === "pl" ? "pl-PL" : "en-GB";
  return (epoch: number | null | undefined) => {
    if (!epoch) return "—";
    const d = new Date(epoch * 1000);
    const now = new Date();
    const days = (d.getTime() - now.getTime()) / 86_400_000;
    if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
    if (days < 6) return d.toLocaleString(locale, { weekday: "short", hour: "2-digit", minute: "2-digit" });
    return d.toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
  };
}

function Window({ w, label }: { w: LimitWindow | null; label: string }) {
  const t = useT();
  const fmt = useResetFormat();
  if (!w) return null;
  return (
    <span className="row" title={t("limit.reset", { when: fmt(w.resets_at) })}>
      <span className="muted">{label}</span>
      <Meter pct={w.used_percentage} label={label} />
      <span className="num">{Math.round(w.used_percentage ?? 0)}%</span>
      <span className="muted">↻ {fmt(w.resets_at)}</span>
    </span>
  );
}

/** Account limits in the top bar: 5-hour and weekly windows, or the pause after a usage limit. */
export function LimitsBar() {
  const t = useT();
  const fmt = useResetFormat();
  const query = useApi<Limits>("usage", "/api/usage/limits");
  usePolling("usage", 60_000);
  const data = query.data;
  if (!data) return null;
  return (
    <a href={href("usage")} className="limits" aria-label={t("nav.usage")}>
      {data.paused ? (
        <span className="limit-paused">⏸ {t("limit.paused", { when: fmt(data.paused.resets_at) })}</span>
      ) : data.available ? (
        <>
          <Window w={data.five_hour} label={t("limit.5h")} />
          <Window w={data.seven_day} label={t("limit.7d")} />
        </>
      ) : (
        <span className="muted">{t("limit.none")}</span>
      )}
    </a>
  );
}
