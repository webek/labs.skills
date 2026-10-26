import { useApi } from "../api/client";
import type { Decisions as DecisionsData } from "../api/types";
import { Async, Badge, Card, Empty } from "../components/ui";
import { useT, type Dict } from "../i18n";
import { href } from "../router";
import { CheckpointCard, GateCard } from "./decisions/Reviews";

const dict: Dict = {
  pl: {
    waiting: "Czeka na decyzję: {n}", questions: "Pytania", gates: "Bramki", checkpoints: "Punkty kontrolne",
    answered: "Rozstrzygnięte", recommended: "rekomendacja", recommendation: "Rekomendacja", blocks: "Blokuje",
    category: "Kategoria", asked: "Zadane", answer: "Odpowiedz", answer_file: "Odpowiedź", done: "rozstrzygnięte",
    other: "Inna odpowiedź (opisz w uwagach)",
    moved: "Otwarte pytania ({n}) odpowiadasz w zakładce Pytania.", go: "Przejdź do pytań →",
  },
  en: {
    waiting: "Awaiting decision: {n}", questions: "Questions", gates: "Gates", checkpoints: "Checkpoints",
    answered: "Answered", recommended: "recommended", recommendation: "Recommendation", blocks: "Blocks",
    category: "Category", asked: "Asked", answer: "Answer", answer_file: "Answer", done: "answered",
    other: "Other answer (describe in notes)",
    moved: "Answer the open questions ({n}) in the Questions view.", go: "Go to questions →",
  },
};

function Body({ data }: { data: DecisionsData }) {
  const t = useT(dict);
  const open = data.questions.filter((q) => q.status === "open" && !q.answer_file);
  const done = data.questions.filter((q) => !open.includes(q));
  return (
    <div className="stack">
      <p className={data.waiting ? "notice" : "muted"}>{t("waiting", { n: data.waiting })}</p>
      <h2>{t("questions")}</h2>
      {open.length === 0 ? <Empty /> : (
        <p className="notice">{t("moved", { n: open.length })} <a href={href("questions")}>{t("go")}</a></p>
      )}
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
