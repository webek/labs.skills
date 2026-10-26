import { useState } from "react";
import { useApi, useSend } from "../api/client";
import type { OpenQuestion, Questions as QuestionsData } from "../api/types";
import { Async, Badge, Card, Empty, ErrorBox, Field, relativeTime } from "../components/ui";
import { useLang, useT, type Dict } from "../i18n";
import { href } from "../router";

const dict: Dict = {
  pl: {
    intro: "Pytania od agentów: decyzje (Q-###) i wywiad z klientem (IQ-n.m). Zapisz odpowiedzi, a potem przekaż je agentom. Orkiestrator czekający na odpowiedzi wznowi pracę sam (questions.py wait); w przeciwnym razie odbierze je przy najbliższym /sdlc-factory continue.",
    unanswered: "Bez odpowiedzi: {n}", drafts: "Zapisane, nieprzekazane: {n}", waiting_agents: "Przekazane, czekają na agentów: {n}",
    decisions: "Decyzje do podjęcia", interview: "Wywiad z klientem", answer: "Odpowiedź", notes: "Uwagi (opcjonalnie)",
    other: "Inna odpowiedź (opisz w uwagach)", recommended: "rekomendacja", recommendation: "Rekomendacja",
    blocks: "Blokuje", asked: "Zadane", default: "Proponowana odpowiedź", accept_default: "Przyjmij proponowaną",
    save: "Zapisz odpowiedź", saved: "Zapisano {when}", edit: "Zmień", discard: "Usuń szkic",
    submit: "Przekaż odpowiedzi agentom ({n})", auto: "Przekaż automatycznie, gdy wszystkie pytania mają odpowiedź",
    submitted_ok: "Przekazano: {ids}", handed: "Przekazane — czekają na zastosowanie przez agentów", applied: "Zastosowane",
    none_open: "Nie ma otwartych pytań.", by: "przez", file: "plik", priority: "priorytet",
    all_answered: "Wszystkie pytania mają odpowiedź — przekaż je agentom.",
  },
  en: {
    intro: "Questions from the agents: decisions (Q-###) and the client interview (IQ-n.m). Save your answers, then hand them to the agents. An orchestrator waiting for answers resumes by itself (questions.py wait); otherwise it picks them up at the next /sdlc-factory continue.",
    unanswered: "Unanswered: {n}", drafts: "Saved, not handed over: {n}", waiting_agents: "Handed over, waiting for agents: {n}",
    decisions: "Decisions to make", interview: "Client interview", answer: "Answer", notes: "Notes (optional)",
    other: "Other answer (describe in notes)", recommended: "recommended", recommendation: "Recommendation",
    blocks: "Blocks", asked: "Asked", default: "Proposed answer", accept_default: "Accept proposed",
    save: "Save answer", saved: "Saved {when}", edit: "Change", discard: "Discard draft",
    submit: "Hand answers to the agents ({n})", auto: "Hand over automatically when every question has an answer",
    submitted_ok: "Handed over: {ids}", handed: "Handed over — waiting for the agents to apply them", applied: "Applied",
    none_open: "No open questions.", by: "by", file: "file", priority: "priority",
    all_answered: "Every question has an answer — hand them to the agents.",
  },
};

const OTHER = "__other";
const AUTO_KEY = "questions.autoSubmit";

function readAuto(): boolean {
  try {
    return localStorage.getItem(AUTO_KEY) !== "false";
  } catch {
    return true;
  }
}

function writeAuto(value: boolean): void {
  try {
    localStorage.setItem(AUTO_KEY, String(value));
  } catch {
    /* storage unavailable: the choice lasts for this page only */
  }
}

const isRecommended = (q: OpenQuestion, key: string) => new RegExp(`^\\s*${key}\\b`).test(q.recommendation);

function initialOption(q: OpenQuestion): string {
  const draft = q.draft?.answer ?? "";
  const fromDraft = q.options.find((o) => draft.startsWith(`${o.key})`));
  if (fromDraft) return fromDraft.key;
  if (draft) return OTHER;
  return q.options.find((o) => isRecommended(q, o.key))?.key ?? "";
}

function QuestionCard({ q, auto }: { q: OpenQuestion; auto: boolean }) {
  const t = useT(dict);
  const { lang } = useLang();
  const [editing, setEditing] = useState(!q.draft);
  const [option, setOption] = useState(() => initialOption(q));
  const [text, setText] = useState(() => (q.source === "interview" ? q.draft?.answer ?? "" : ""));
  const [notes, setNotes] = useState(q.draft?.notes ?? "");
  const save = useSend<{ answer: string; notes: string }>("put", () => `/api/questions/${q.id}/draft?auto_submit=${auto}`, ["questions", "decisions", "overview", "events"]);
  const discard = useSend<void>("delete", () => `/api/questions/${q.id}/draft`, ["questions"]);

  const chosen = q.options.find((o) => o.key === option);
  const answer = q.source === "decision"
    ? (chosen ? `${chosen.key}) ${chosen.text}` : option === OTHER ? t("other") : "")
    : text.trim();
  const valid = q.source === "decision" ? !!option && (option !== OTHER || !!notes.trim()) : !!answer;
  const submit = () => save.mutate({ answer, notes }, { onSuccess: () => setEditing(false) });

  return (
    <Card className={`question ${q.draft ? "question-draft" : ""}`}
      title={<><code>{q.id}</code> <span>{q.title}</span></>}
      actions={<>
        {q.priority && <Badge tone={q.priority === "must" ? "warn" : "neutral"}>{q.priority}</Badge>}
        {q.draft && <Badge tone="info">{t("saved", { when: relativeTime(q.draft.ts, lang) })}</Badge>}
      </>}>
      <div className="stack">
        {(q.blocks || q.asked) && (
          <p className="muted">{q.blocks && <>{t("blocks")}: {q.blocks} · </>}{q.asked && <>{t("asked")}: {q.asked}</>}</p>
        )}
        {q.recommendation && <p className="notice"><strong>{t("recommendation")}:</strong> {q.recommendation}</p>}
        {!editing && q.draft ? (
          <div className="stack">
            <p><strong>{t("answer")}:</strong> {q.draft.answer}</p>
            {q.draft.notes && <p className="muted">{q.draft.notes}</p>}
            <div className="row">
              <button type="button" onClick={() => setEditing(true)}>{t("edit")}</button>
              <button type="button" className="ghost" disabled={discard.isPending} onClick={() => discard.mutate(undefined)}>{t("discard")}</button>
            </div>
          </div>
        ) : (
          <>
            {q.source === "decision" ? (
              <div className="stack" role="radiogroup" aria-label={q.title}>
                {q.options.map((o) => (
                  <label key={o.key} className="row">
                    <input type="radio" name={q.id} checked={option === o.key} onChange={() => setOption(o.key)} />
                    <strong>{o.key})</strong> <span>{o.text}</span>
                    {isRecommended(q, o.key) && <Badge tone="accent">{t("recommended")}</Badge>}
                  </label>
                ))}
                <label className="row">
                  <input type="radio" name={q.id} checked={option === OTHER} onChange={() => setOption(OTHER)} />
                  <span>{t("other")}</span>
                </label>
              </div>
            ) : (
              <>
                {q.default && (
                  <div className="row">
                    <span className="muted">{t("default")}: <strong>{q.default}</strong></span>
                    <button type="button" className="ghost" onClick={() => setText("OK")}>{t("accept_default")}</button>
                  </div>
                )}
                <Field label={t("answer")}>
                  <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} />
                </Field>
              </>
            )}
            <Field label={t("notes")}><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
            <ErrorBox error={save.error ?? discard.error} />
            <div className="row">
              <button type="button" className="primary" disabled={!valid || save.isPending} onClick={submit}>{t("save")}</button>
              {q.draft && <button type="button" className="ghost" onClick={() => setEditing(false)}>{t("cancel")}</button>}
            </div>
          </>
        )}
      </div>
    </Card>
  );
}

function HandedList({ title, items, tone }: { title: string; items: OpenQuestion[]; tone: "info" | "ok" }) {
  const t = useT(dict);
  const { lang } = useLang();
  if (items.length === 0) return null;
  return (
    <Card title={`${title} (${items.length})`}>
      <ul className="list stack">
        {items.map((q) => (
          <li key={q.id} className="row">
            <Badge tone={tone}><code>{q.id}</code></Badge>
            <span>{q.title}</span>
            {q.submitted && <span className="muted">→ {q.submitted.answer} · {t("by")} {q.submitted.submitted_by} · {relativeTime(q.submitted.submitted_at, lang)}</span>}
            {!q.submitted && q.recorded_answer && <span className="muted">→ {q.recorded_answer}</span>}
            {(q.submitted?.file || q.answer_file) && <a href={href("spec", { path: (q.submitted?.file || q.answer_file)! })}>{t("file")}</a>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Body({ data }: { data: QuestionsData }) {
  const t = useT(dict);
  const [auto, setAuto] = useState(readAuto);
  const [result, setResult] = useState<string | null>(null);
  const handOver = useSend<void, { ids: string[] }>("post", () => "/api/questions/submit", ["questions", "decisions", "overview", "events"]);
  const open = data.items.filter((q) => q.status === "open");
  const groups = new Map<string, OpenQuestion[]>();
  for (const q of open) {
    const key = q.source === "decision" ? t("decisions") : `${t("interview")} · ${q.group}`;
    groups.set(key, [...(groups.get(key) ?? []), q]);
  }
  const handed = data.items.filter((q) => q.status === "submitted");
  const applied = data.items.filter((q) => q.status === "answered" && (q.submitted || q.answer_file));
  const c = data.counts;

  return (
    <div className="stack">
      <p className="muted">{t("intro")}</p>
      <div className="row">
        <Badge tone={c.unanswered ? "warn" : "ok"}>{t("unanswered", { n: c.unanswered })}</Badge>
        <Badge tone={c.drafts ? "info" : "neutral"}>{t("drafts", { n: c.drafts })}</Badge>
        <Badge tone={c.pending ? "accent" : "neutral"}>{t("waiting_agents", { n: c.pending })}</Badge>
      </div>
      {open.length === 0 ? <Empty>{t("none_open")}</Empty> : [...groups.entries()].map(([group, items]) => (
        <section key={group} className="stack">
          <h2>{group}</h2>
          {items.map((q) => <QuestionCard key={`${q.id}-${q.draft?.ts ?? ""}`} q={q} auto={auto} />)}
        </section>
      ))}
      {(c.drafts > 0 || open.length > 0) && (
        <div className="sticky-bar">
          <label className="row">
            <input type="checkbox" checked={auto} onChange={(e) => { setAuto(e.target.checked); writeAuto(e.target.checked); }} />
            <span>{t("auto")}</span>
          </label>
          <div className="row">
            {c.drafts > 0 && c.unanswered === 0 && <span className="muted">{t("all_answered")}</span>}
            <button type="button" className="primary" disabled={c.drafts === 0 || handOver.isPending}
              onClick={() => handOver.mutate(undefined, { onSuccess: (r) => setResult(r.ids.join(", ")) })}>
              {t("submit", { n: c.drafts })}
            </button>
          </div>
        </div>
      )}
      <ErrorBox error={handOver.error} />
      {result && <p className="notice" role="status">{t("submitted_ok", { ids: result })}</p>}
      <HandedList title={t("handed")} items={handed} tone="info" />
      <HandedList title={t("applied")} items={applied} tone="ok" />
    </div>
  );
}

export default function Questions() {
  const query = useApi<QuestionsData>("questions", "/api/questions");
  return <Async query={query}>{(data) => <Body data={data} />}</Async>;
}
