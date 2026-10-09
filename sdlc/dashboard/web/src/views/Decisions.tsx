import { useState } from "react";
import { useApi, useSend } from "../api/client";
import type { Decisions as DecisionsData, Question } from "../api/types";
import { Async, Badge, Card, Empty, ErrorBox, Field } from "../components/ui";
import { useT, type Dict } from "../i18n";
import { href } from "../router";
import { CheckpointCard, DECISION_TOPICS, GateCard } from "./decisions/Reviews";

const dict: Dict = {
  pl: {
    waiting: "Czeka na decyzję: {n}", questions: "Pytania", gates: "Bramki", checkpoints: "Punkty kontrolne",
    answered: "Rozstrzygnięte", recommended: "rekomendacja", recommendation: "Rekomendacja", blocks: "Blokuje",
    category: "Kategoria", asked: "Zadane", answer: "Odpowiedz", answer_file: "Odpowiedź", done: "rozstrzygnięte",
    other: "Inna odpowiedź (opisz w uwagach)",
  },
  en: {
    waiting: "Awaiting decision: {n}", questions: "Questions", gates: "Gates", checkpoints: "Checkpoints",
    answered: "Answered", recommended: "recommended", recommendation: "Recommendation", blocks: "Blocks",
    category: "Category", asked: "Asked", answer: "Answer", answer_file: "Answer", done: "answered",
    other: "Other answer (describe in notes)",
  },
};

const OTHER = "other";

function isRecommended(q: Question, key: string): boolean {
  return new RegExp(`^\\s*${key}\\b`).test(q.recommendation);
}

function QuestionCard({ q }: { q: Question }) {
  const t = useT(dict);
  const [option, setOption] = useState(() => q.options.find((o) => isRecommended(q, o.key))?.key ?? "");
  const [notes, setNotes] = useState("");
  const send = useSend<{ option: string; notes: string }>("post", () => `/api/decisions/questions/${q.id}`, DECISION_TOPICS);
  const chosen = q.options.find((o) => o.key === option);
  const submit = () => send.mutate({ option: chosen ? `${chosen.key}) ${chosen.text}`.slice(0, 200) : t("other"), notes });
  return (
    <Card title={<>{q.id} <span className="muted">· {q.title}</span></>} actions={q.category && <Badge>{q.category}</Badge>}>
      <div className="stack">
        <p className="muted">
          {q.blocks && <>{t("blocks")}: {q.blocks} · </>}{t("asked")}: {q.asked || "—"}
        </p>
        {q.recommendation && <p className="notice"><strong>{t("recommendation")}:</strong> {q.recommendation}</p>}
        <div className="stack" role="radiogroup" aria-label={q.title}>
          {q.options.map((o) => (
            <label key={o.key} className="row">
              <input type="radio" name={q.id} value={o.key} checked={option === o.key} onChange={() => setOption(o.key)} />
              <strong>{o.key})</strong> <span>{o.text}</span>
              {isRecommended(q, o.key) && <Badge tone="accent">{t("recommended")}</Badge>}
            </label>
          ))}
          <label className="row">
            <input type="radio" name={q.id} value={OTHER} checked={option === OTHER} onChange={() => setOption(OTHER)} />
            <span>{t("other")}</span>
          </label>
        </div>
        <Field label={t("notes")}><textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
        <ErrorBox error={send.error} />
        <div className="row">
          <button type="button" className="primary" disabled={!option || (option === OTHER && !notes.trim()) || send.isPending} onClick={submit}>
            {t("answer")}
          </button>
        </div>
      </div>
    </Card>
  );
}

function Body({ data }: { data: DecisionsData }) {
  const t = useT(dict);
  const open = data.questions.filter((q) => q.status === "open" && !q.answer_file);
  const done = data.questions.filter((q) => !open.includes(q));
  return (
    <div className="stack">
      <p className={data.waiting ? "notice" : "muted"}>{t("waiting", { n: data.waiting })}</p>
      <h2>{t("questions")}</h2>
      {open.length === 0 ? <Empty /> : open.map((q) => <QuestionCard key={q.id} q={q} />)}
      <h2>{t("gates")}</h2>
      <div className="grid">{data.gates.map((g) => <GateCard key={g.id} gate={g} />)}</div>
      <h2>{t("checkpoints")}</h2>
      {data.checkpoints.length === 0 ? <Empty /> : (
        <div className="grid">{data.checkpoints.map((cp) => <CheckpointCard key={cp.id} cp={cp} />)}</div>
      )}
      {done.length > 0 && (
        <Card title={t("answered")}>
          <ul className="list">
            {done.map((q) => (
              <li key={q.id} className="row">
                <Badge tone="ok">{t("done")}</Badge>
                <code>{q.id}</code> <span>{q.title}</span>
                {q.answer_file && <a href={href("spec", { path: q.answer_file })}>{t("answer_file")}: {q.answer_file}</a>}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

export default function Decisions() {
  const query = useApi<DecisionsData>("decisions", "/api/decisions");
  return <Async query={query}>{(data) => <Body data={data} />}</Async>;
}
