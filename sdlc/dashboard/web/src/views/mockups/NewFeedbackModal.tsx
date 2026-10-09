import { useState, type FormEvent } from "react";
import { useSend } from "../../api/client";
import type { Screen } from "../../api/types";
import { ErrorBox, Field, Modal } from "../../components/ui";
import { useT } from "../../i18n";
import { dict } from "./dict";

interface NewFeedback { screen: string; x: number; y: number; comment: string; title: string; covers: string[] }

/** Form for a feedback pin placed at x/y percent of the given prototype screen. */
export function NewFeedbackModal({ screen, x, y, onClose }: { screen: Screen; x: number; y: number; onClose: () => void }) {
  const t = useT(dict);
  const [title, setTitle] = useState("");
  const [comment, setComment] = useState("");
  const [covers, setCovers] = useState(screen.ucs.join(", "));
  const send = useSend<NewFeedback, { id: string; file: string }>("post", () => "/api/feedback", ["feedback", "overview"]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    send.mutate({
      screen: screen.path, x, y, comment: comment.trim(), title: title.trim(),
      covers: covers.split(/[,\s]+/).map((c) => c.trim().toUpperCase()).filter(Boolean),
    }, { onSuccess: onClose });
  };

  return (
    <Modal title={t("newFeedback")} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <p className="muted">{screen.title} · {t("anchor")}: {x.toFixed(1)}%, {y.toFixed(1)}%</p>
        <Field label={t("title")}>
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} />
        </Field>
        <Field label={t("comment")}>
          <textarea value={comment} onChange={(e) => setComment(e.target.value)} minLength={3} maxLength={10000} required autoFocus />
        </Field>
        <Field label={t("covers")} hint={t("coversHint")}>
          <input value={covers} onChange={(e) => setCovers(e.target.value)} />
        </Field>
        <ErrorBox error={send.error} />
        <div className="row">
          <button type="submit" className="primary" disabled={send.isPending || comment.trim().length < 3}>{t("send")}</button>
          <button type="button" onClick={onClose}>{t("cancel")}</button>
        </div>
      </form>
    </Modal>
  );
}
