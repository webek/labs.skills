import { useRef, useState, type DragEvent, type FormEvent } from "react";
import { useSend } from "../../api/client";
import { Card, ErrorBox, Field } from "../../components/ui";
import { useT, type Dict } from "../../i18n";

/** Allowed upload categories (CATEGORIES in server/routes/context.py). */
export const CATEGORIES = ["client", "team", "reference"] as const;

const dict: Dict = {
  pl: {
    heading: "Dodaj pliki", category: "Kategoria", folder: "Podfolder (opcjonalnie)", "folder.hint": "Np. warsztat-2026-10",
    drop: "Upuść pliki tutaj albo wybierz z dysku", selected: "Wybrane pliki: {n}", upload: "Wyślij pliki",
    done: "Zapisano: {files}", "cat.client": "Klient", "cat.team": "Zespół", "cat.reference": "Materiały referencyjne",
    "secret.note": "Pliki z sekretami (klucze, tokeny, hasła) są odrzucane przez serwer.",
  },
  en: {
    heading: "Upload files", category: "Category", folder: "Subfolder (optional)", "folder.hint": "E.g. workshop-2026-10",
    drop: "Drop files here or pick them from disk", selected: "Selected files: {n}", upload: "Upload files",
    done: "Saved: {files}", "cat.client": "Client", "cat.team": "Team", "cat.reference": "Reference material",
    "secret.note": "Files containing secrets (keys, tokens, passwords) are rejected by the server.",
  },
};

/** Drag-and-drop upload into context/<category>/<folder> (POST /api/context/upload, multipart). */
export function Upload() {
  const t = useT(dict);
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [category, setCategory] = useState<string>(CATEGORIES[0]);
  const [folder, setFolder] = useState("");
  const [over, setOver] = useState(false);
  const send = useSend<FormData, { saved: string[] }>("post", () => "/api/context/upload", ["context", "overview"]);

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    setFiles((prev) => [...prev, ...Array.from(e.dataTransfer.files)]);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (files.length === 0) return;
    const form = new FormData();
    form.append("category", category);
    form.append("folder", folder.trim());
    files.forEach((f) => form.append("files", f, f.name));
    send.mutate(form, {
      onSuccess: () => {
        setFiles([]);
        if (input.current) input.current.value = "";
      },
    });
  };

  return (
    <Card title={t("heading")}>
      <form className="stack" onSubmit={submit}>
        <div className={`dropzone${over ? " over" : ""}`} role="button" tabIndex={0}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={onDrop}
          onClick={() => input.current?.click()} onKeyDown={(e) => e.key === "Enter" && input.current?.click()}>
          <p>{t("drop")}</p>
          <input ref={input} type="file" multiple hidden
            onChange={(e) => setFiles((prev) => [...prev, ...Array.from(e.target.files ?? [])])} />
        </div>
        {files.length > 0 && (
          <div className="row">
            <span className="muted">{t("selected", { n: files.length })}:</span>
            {files.map((f, i) => <code key={`${f.name}-${i}`}>{f.name}</code>)}
            <button type="button" className="ghost" onClick={() => setFiles([])}>{t("cancel")}</button>
          </div>
        )}
        <div className="grid">
          <Field label={t("category")}>
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map((c) => <option key={c} value={c}>{t(`cat.${c}`)}</option>)}
            </select>
          </Field>
          <Field label={t("folder")} hint={t("folder.hint")}>
            <input value={folder} onChange={(e) => setFolder(e.target.value)} />
          </Field>
        </div>
        <p className="muted">{t("secret.note")}</p>
        <ErrorBox error={send.error} />
        {send.isSuccess && <p className="notice">{t("done", { files: send.data.saved.join(", ") })}</p>}
        <div className="row">
          <button type="submit" className="primary" disabled={files.length === 0 || send.isPending}>{t("upload")}</button>
        </div>
      </form>
    </Card>
  );
}
