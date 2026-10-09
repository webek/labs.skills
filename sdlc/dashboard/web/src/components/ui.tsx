import type { UseQueryResult } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import type { ApiError } from "../api/client";
import { useT } from "../i18n";

export type Tone = "neutral" | "info" | "ok" | "warn" | "danger" | "accent";

export function Badge({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return <span className={`badge badge-${tone}`} title={title}>{children}</span>;
}

export function Card({ title, actions, children, className = "" }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && <header className="card-head"><h3>{title}</h3><div className="row">{actions}</div></header>}
      {children}
    </section>
  );
}

export function Stat({ label, value, tone = "neutral", onClick }: { label: string; value: ReactNode; tone?: Tone; onClick?: () => void }) {
  return (
    <button type="button" className={`stat stat-${tone}`} onClick={onClick} disabled={!onClick}>
      <span className="stat-value">{value}</span>
      <span className="stat-label">{label}</span>
    </button>
  );
}

export function Empty({ children }: { children?: ReactNode }) {
  const t = useT();
  return <p className="muted empty">{children ?? t("empty")}</p>;
}

export function ErrorBox({ error }: { error: { message: string } | null }) {
  const t = useT();
  return error ? <p className="error" role="alert">{t("error")}: {error.message}</p> : null;
}

/** Renders loading and error states of a query, then the children with the data. */
export function Async<T>({ query, children }: { query: UseQueryResult<T, ApiError>; children: (data: T) => ReactNode }) {
  const t = useT();
  if (query.isPending) return <p className="muted">{t("loading")}</p>;
  if (query.isError) return <ErrorBox error={query.error} />;
  return <>{children(query.data)}</>;
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const t = useT();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <header className="card-head"><h3>{title}</h3><button type="button" className="ghost" onClick={onClose} aria-label={t("close")}>✕</button></header>
        {children}
      </div>
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small className="muted">{hint}</small>}
    </label>
  );
}

export function Tabs<K extends string>({ tabs, value, onChange }: { tabs: { key: K; label: string }[]; value: K; onChange: (k: K) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((tab) => (
        <button key={tab.key} type="button" role="tab" aria-selected={value === tab.key}
          className={value === tab.key ? "active" : ""} onClick={() => onChange(tab.key)}>{tab.label}</button>
      ))}
    </div>
  );
}

export function CopyButton({ text }: { text: string }) {
  const t = useT();
  const [done, setDone] = useState(false);
  return (
    <button type="button" onClick={async () => {
      await navigator.clipboard.writeText(text);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    }}>{done ? t("copied") : t("copy")}</button>
  );
}

export function relativeTime(iso: string, lang: "pl" | "en"): string {
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
  if (Math.abs(diff) < 60) return rtf.format(-Math.round(diff), "second");
  if (Math.abs(diff) < 3600) return rtf.format(-Math.round(diff / 60), "minute");
  if (Math.abs(diff) < 86400) return rtf.format(-Math.round(diff / 3600), "hour");
  return rtf.format(-Math.round(diff / 86400), "day");
}

export function duration(startIso: string, endIso?: string | null): string {
  const ms = (endIso ? new Date(endIso).getTime() : Date.now()) - new Date(startIso).getTime();
  const min = Math.max(0, Math.round(ms / 60000));
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${min % 60} min`;
}

export const statusTone: Record<string, Tone> = {
  "not-started": "neutral", "in-progress": "info", done: "ok", pending: "warn", approved: "ok",
  "approved-with-changes": "ok", rejected: "danger", "ready-for-review": "warn", accepted: "ok",
  open: "warn", fixed: "ok", closed: "neutral", new: "info", changed: "warn", processed: "ok",
  running: "info", active: "info", ended: "neutral", "no-signal": "danger",
  "To Do": "neutral", "In Progress": "info", "In Review": "accent", Done: "ok",
  Critical: "danger", High: "warn", Medium: "info", Low: "neutral",
};
