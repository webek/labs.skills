import { useState, type FormEvent } from "react";
import { useSend } from "../../api/client";
import type { FeedbackItem, FeedbackStatus } from "../../api/types";
import { Markdown } from "../../components/Markdown";
import { Badge, ErrorBox, Field, Modal, statusTone } from "../../components/ui";
import { useDateFormat, useT } from "../../i18n";
import { href } from "../../router";
import { dict } from "./dict";

interface FeedbackChange { id: string; status?: FeedbackStatus; reply: string }

/** Details of a feedback item with status change and reply. */
export function FeedbackDetails({ item, statuses, onClose }: { item: FeedbackItem; statuses: FeedbackStatus[]; onClose: () => void }) {
  const t = useT(dict);
  const date = useDateFormat();
  const [status, setStatus] = useState<FeedbackStatus>(item.status);
  const [reply, setReply] = useState("");
  const send = useSend<FeedbackChange, FeedbackItem>(
    "patch", (b) => `/api/feedback/${encodeURIComponent(b.id)}`, ["feedback", "overview"],
    ({ status: s, reply: r }) => ({ status: s, reply: r }),
  );
  const changed = status !== item.status || reply.trim() !== "";

  const submit = (e: FormEvent) => {
    e.preventDefault();
    send.mutate(
      { id: item.id, status: status !== item.status ? status : undefined, reply: reply.trim() },
      { onSuccess: () => setReply("") },
    );
  };

  return (
    <Modal title={`${item.id} — ${item.title}`} onClose={onClose}>
      <div className="row">
        <Badge tone={statusTone[item.status]}>{t(`st.${item.status}`)}</Badge>
        <span className="muted">{t("author")}: {item.author || "—"} · {t("created")}: {date(item.created, false)}</span>
      </div>
      <div className="row">
        <span className="muted">{t("covers")}:</span>
        {item.covers.length === 0 ? "—" : item.covers.map((id) => <a key={id} href={href("spec", { id })}>{id}</a>)}
      </div>
      <div className="row">
        <span className="muted">{t("file")}:</span>
        <a href={href("spec", { path: item.file })}><code>{item.file}</code></a>
      </div>
      <section>
        <h3>{t("comment")}</h3>
        <Markdown text={item.comment} path={item.file} />
      </section>
      {item.resolution && (
        <section>
          <h3>{t("resolution")}</h3>
          <Markdown text={item.resolution} path={item.file} />
        </section>
      )}
      <form className="stack" onSubmit={submit}>
        <Field label={t("status")}>
          <select value={status} onChange={(e) => setStatus(e.target.value as FeedbackStatus)}>
            {statuses.map((s) => <option key={s} value={s}>{t(`st.${s}`)}</option>)}
          </select>
        </Field>
        <Field label={t("reply")}>
          <textarea value={reply} onChange={(e) => setReply(e.target.value)} maxLength={10000} />
        </Field>
        <ErrorBox error={send.error} />
        <div className="row">
          <button type="submit" className="primary" disabled={!changed || send.isPending}>{t("update")}</button>
          <button type="button" onClick={onClose}>{t("close")}</button>
        </div>
      </form>
    </Modal>
  );
}
