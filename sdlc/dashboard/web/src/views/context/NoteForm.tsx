import { useState, type FormEvent } from "react";
import { useSend } from "../../api/client";
import { Card, ErrorBox, Field } from "../../components/ui";
import { useT, type Dict } from "../../i18n";

type Kind = "note" | "finding";

const dict: Dict = {
  pl: {
    heading: "Notatka zespołu", body: "Treść", kind: "Rodzaj", "kind.note": "Notatka", "kind.finding": "Ustalenie",
    "title.short": "Tytuł musi mieć co najmniej 3 znaki.", done: "Zapisano: {path}", hint: "Zapisywana w context/team/ jako Markdown.",
  },
  en: {
    heading: "Team note", body: "Body", kind: "Kind", "kind.note": "Note", "kind.finding": "Finding",
    "title.short": "The title needs at least 3 characters.", done: "Saved: {path}", hint: "Saved in context/team/ as Markdown.",
  },
};

/** Team note or finding saved as Markdown in context/team (POST /api/context/note). */
export function NoteForm() {
  const t = useT(dict);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [kind, setKind] = useState<Kind>("note");
  const send = useSend<{ title: string; body: string; kind: Kind }, { saved: string }>(
    "post", () => "/api/context/note", ["context", "overview"],
  );
  const tooShort = title.trim().length < 3;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (tooShort || !body.trim()) return;
    send.mutate({ title: title.trim(), body: body.trim(), kind }, {
      onSuccess: () => {
        setTitle("");
        setBody("");
      },
    });
  };

  return (
    <Card title={t("heading")}>
      <form className="stack" onSubmit={submit}>
        <Field label={t("title")} hint={title && tooShort ? t("title.short") : undefined}>
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} required />
        </Field>
        <Field label={t("kind")}>
          <select value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
            <option value="note">{t("kind.note")}</option>
            <option value="finding">{t("kind.finding")}</option>
          </select>
        </Field>
        <Field label={t("body")} hint={t("hint")}>
          <textarea value={body} onChange={(e) => setBody(e.target.value)} maxLength={100000} required />
        </Field>
        <ErrorBox error={send.error} />
        {send.isSuccess && <p className="notice">{t("done", { path: send.data.saved })}</p>}
        <div className="row">
          <button type="submit" className="primary" disabled={tooShort || !body.trim() || send.isPending}>{t("save")}</button>
        </div>
      </form>
    </Card>
  );
}
