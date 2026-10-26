import { useRef, useState, type MouseEvent } from "react";
import type { ViewProps } from "../App";
import { useApi } from "../api/client";
import type { Feedback, FeedbackItem, FeedbackStatus, Screen } from "../api/types";
import { Async, Badge, Card, Empty, Field, statusTone } from "../components/ui";
import { useDateFormat, useT } from "../i18n";
import { dict } from "./mockups/dict";
import { useReportedHeight } from "./mockups/frameHeight";
import { FeedbackDetails } from "./mockups/FeedbackDetails";
import { NewFeedbackModal } from "./mockups/NewFeedbackModal";

const percent = (value: number) => Math.round(Math.min(100, Math.max(0, value)) * 10) / 10;
function ScreenFrame({ screen, url, items, onPin }: {
  screen: Screen; url: string; items: FeedbackItem[]; onPin: (id: string) => void;
}) {
  const t = useT(dict);
  const [commentMode, setCommentMode] = useState(false);
  const [draft, setDraft] = useState<{ x: number; y: number } | null>(null);
  const [fit, setFit] = useState(true);
  const frame = useRef<HTMLIFrameElement>(null);
  const src = url + screen.path.replace(/^prototype\//, "");
  const reported = useReportedHeight(frame, src);
  const height = fit && reported ? `${reported}px` : undefined;

  const place = (e: MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    setDraft({ x: percent(((e.clientX - rect.left) / rect.width) * 100), y: percent(((e.clientY - rect.top) / rect.height) * 100) });
  };

  return (
    <Card title={screen.title} actions={
      <>
        <a href={src} target="_blank" rel="noreferrer noopener">{t("openPrototype")}</a>
        <button type="button" aria-pressed={fit} className={fit ? "primary" : ""} disabled={!reported}
          title={reported ? undefined : t("fitUnavailable")} onClick={() => setFit((on) => !on)}>{t("fitContent")}</button>
        <button type="button" className={commentMode ? "primary" : ""} aria-pressed={commentMode}
          onClick={() => setCommentMode((on) => !on)}>{t("commentMode")}</button>
      </>
    }>
      {commentMode && <p className="muted">{t("commentOn")}</p>}
      <div className={`mockup-frame${height ? " mockup-fit" : ""}`}>
        <iframe ref={frame} title={screen.title} src={src} sandbox="allow-scripts" referrerPolicy="no-referrer" style={{ height }} />
        {commentMode && <div className="mockup-overlay" onClick={place} />}
        {items.map((item) => (
          <button key={item.id} type="button" className={`pin pin-${item.status}`} title={`${item.id} — ${item.title}`}
            style={{ left: `${item.x}%`, top: `${item.y}%` }} onClick={() => onPin(item.id)}>
            {item.id.replace(/^FB-/, "")}
          </button>
        ))}
      </div>
      {draft && <NewFeedbackModal screen={screen} x={draft.x} y={draft.y} onClose={() => setDraft(null)} />}
    </Card>
  );
}

function FeedbackList({ data, onOpen }: { data: Feedback; onOpen: (item: FeedbackItem) => void }) {
  const t = useT(dict);
  const date = useDateFormat();
  const [filter, setFilter] = useState<FeedbackStatus | "">("");
  const titles = new Map(data.screens.map((s) => [s.path, s.title]));
  const items = data.items.filter((i) => !filter || i.status === filter);
  return (
    <Card title={`${t("feedback")} (${items.length})`} actions={
      <Field label={t("status")}>
        <select value={filter} onChange={(e) => setFilter(e.target.value as FeedbackStatus | "")}>
          <option value="">{t("all")}</option>
          {data.statuses.map((s) => <option key={s} value={s}>{t(`st.${s}`)}</option>)}
        </select>
      </Field>
    }>
      {items.length === 0 ? <Empty>{t("noFeedback")}</Empty> : (
        <table>
          <thead>
            <tr><th>{t("id")}</th><th>{t("title")}</th><th>{t("screen")}</th><th>{t("status")}</th><th>{t("author")}</th><th>{t("created")}</th></tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id}>
                <td><button type="button" className="ghost" onClick={() => onOpen(item)}>{item.id}</button></td>
                <td>{item.title}</td>
                <td>{titles.get(item.screen) ?? item.screen}</td>
                <td><Badge tone={statusTone[item.status]}>{t(`st.${item.status}`)}</Badge></td>
                <td>{item.author || "—"}</td>
                <td>{date(item.created, false)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function MockupsBody({ data }: { data: Feedback }) {
  const t = useT(dict);
  const [selected, setSelected] = useState<string | undefined>(data.screens[0]?.path);
  const [openId, setOpenId] = useState<string | null>(null);
  const screen = data.screens.find((s) => s.path === selected);
  const openItem = data.items.find((i) => i.id === openId);
  const countFor = (path: string) => data.items.filter((i) => i.screen === path && (i.status === "open" || i.status === "in-progress")).length;

  return (
    <div className="stack">
      <h2>{t("heading")}</h2>
      {data.screens.length === 0 ? <p className="notice">{t("noScreens")}</p> : (
        <div className="mockups-layout">
          <Card title={t("screens")} className="mockup-list">
            <ul className="list">
              {data.screens.map((s) => (
                <li key={s.path}>
                  <button type="button" className={`item${s.path === selected ? " active" : ""}`} onClick={() => setSelected(s.path)}>
                    {s.title} {countFor(s.path) > 0 && <Badge tone="warn">{countFor(s.path)}</Badge>}
                  </button>
                  <small className="muted"><code>{s.path}</code></small>
                </li>
              ))}
            </ul>
          </Card>
          {screen ? (
            <ScreenFrame key={screen.path} screen={screen} url={data.prototype_url}
              items={data.items.filter((i) => i.screen === screen.path)} onPin={setOpenId} />
          ) : <p className="notice">{t("selectScreen")}</p>}
        </div>
      )}
      <FeedbackList data={data} onOpen={(item) => {
        if (data.screens.some((s) => s.path === item.screen)) setSelected(item.screen);
        setOpenId(item.id);
      }} />
      {openItem && <FeedbackDetails key={openItem.id} item={openItem} statuses={data.statuses} onClose={() => setOpenId(null)} />}
    </div>
  );
}

/** Prototype screens in an isolated frame with feedback pins and the feedback list. */
export default function Mockups(_props: ViewProps) {
  const query = useApi<Feedback>("feedback", "/api/feedback");
  return <Async query={query}>{(data) => <MockupsBody data={data} />}</Async>;
}
