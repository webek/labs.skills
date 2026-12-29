import { useState } from "react";
import { useSend, type Topic } from "../../api/client";
import type { Checkpoint, Gate, GateInfo } from "../../api/types";
import { Badge, Card, ErrorBox, Field, Modal, statusTone } from "../../components/ui";
import { useDateFormat, useT, type Dict } from "../../i18n";
import { href } from "../../router";

export const DECISION_TOPICS: Topic[] = ["decisions", "state", "overview"];

type GateStatus = Exclude<GateInfo["status"], "pending" | "reopened">;

const dict: Dict = {
  pl: {
    after: "po fazie", report: "Raport", no_report: "Raport bramki nie jest jeszcze gotowy.", ready: "gotowa do decyzji",
    approved: "Zatwierdź", "approved-with-changes": "Zatwierdź ze zmianami", rejected: "Odrzuć",
    confirm: "Potwierdź decyzję {decision} dla {id}", decision: "Plik decyzji", by: "Decyzja", covers: "Zakres",
    accept: "Akceptuj", reject: "Odrzuć", created: "Utworzony",
  },
  en: {
    after: "after", report: "Report", no_report: "The gate report is not ready yet.", ready: "ready for decision",
    approved: "Approve", "approved-with-changes": "Approve with changes", rejected: "Reject",
    confirm: "Confirm decision {decision} for {id}", decision: "Decision file", by: "Decided by", covers: "Covers",
    accept: "Accept", reject: "Reject", created: "Created",
  },
};

const GATE_ACTIONS: GateStatus[] = ["approved", "approved-with-changes", "rejected"];

/** Gate G1–G3 card with approve / approve-with-changes / reject actions confirmed in a modal. */
export function GateCard({ gate }: { gate: Gate }) {
  const t = useT(dict);
  const fmt = useDateFormat();
  const [pending, setPending] = useState<GateStatus | null>(null);
  const [notes, setNotes] = useState("");
  const send = useSend<{ status: GateStatus; notes: string }>("post", () => `/api/decisions/gates/${gate.id}`, DECISION_TOPICS);
  const decided = gate.status !== "pending" && gate.by; // otherwise the date and the file are not about this decision
  const submit = () => {
    if (!pending) return;
    send.mutate({ status: pending, notes }, { onSuccess: () => { setPending(null); setNotes(""); } });
  };
  return (
    <Card title={<>{gate.id} <span className="muted">· {t("after")} {t(`phase.${gate.after}`)}</span></>}
      actions={<>{gate.ready && <Badge tone="warn">{t("ready")}</Badge>}<Badge tone={statusTone[gate.status]}>{t(`gate.${gate.status}`)}</Badge></>}>
      <div className="stack">
        {gate.report ? <a href={href("spec", { path: gate.report })}>{t("report")}: {gate.report}</a> : <p className="muted">{t("no_report")}</p>}
        {decided && (
          <p className="muted">{t("by")}: {gate.by} · {fmt(gate.date, false)}{gate.notes ? ` · ${gate.notes}` : ""}</p>
        )}
        {decided && gate.decision_file && <a href={href("spec", { path: gate.decision_file })}>{t("decision")}: {gate.decision_file}</a>}
        {gate.status === "pending" && (
          <div className="row">
            {GATE_ACTIONS.map((s) => (
              <button key={s} type="button" className={s === "rejected" ? "danger" : s === "approved" ? "primary" : ""}
                disabled={!gate.ready} onClick={() => setPending(s)}>{t(s)}</button>
            ))}
          </div>
        )}
      </div>
      {pending && (
        <Modal title={t("confirm", { decision: t(pending), id: gate.id })} onClose={() => setPending(null)}>
          <div className="stack">
            <Field label={t("notes")}><textarea rows={4} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
            <ErrorBox error={send.error} />
            <div className="row">
              <button type="button" className={pending === "rejected" ? "danger" : "primary"} disabled={send.isPending} onClick={submit}>{t(pending)}</button>
              <button type="button" onClick={() => setPending(null)}>{t("cancel")}</button>
            </div>
          </div>
        </Modal>
      )}
    </Card>
  );
}

/** Checkpoint CP-### card; reviewable while `ready-for-review`. */
export function CheckpointCard({ cp }: { cp: Checkpoint }) {
  const t = useT(dict);
  const fmt = useDateFormat();
  const [notes, setNotes] = useState("");
  const send = useSend<{ status: "accepted" | "rejected"; notes: string }>("post", () => `/api/decisions/checkpoints/${cp.id}`, DECISION_TOPICS);
  const review = cp.status === "ready-for-review";
  return (
    <Card title={<>{cp.id} <span className="muted">· {cp.title}</span></>} actions={<Badge tone={statusTone[cp.status]}>{cp.status}</Badge>}>
      <div className="stack">
        <p className="muted">{t("covers")}: {cp.covers || "—"} · {t("created")}: {fmt(cp.created, false)}</p>
        {cp.notes && <p>{cp.notes}</p>}
        {cp.decision_file && <a href={href("spec", { path: cp.decision_file })}>{t("decision")}: {cp.decision_file}</a>}
        {review && (
          <>
            <Field label={t("notes")}><textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
            <ErrorBox error={send.error} />
            <div className="row">
              <button type="button" className="primary" disabled={send.isPending} onClick={() => send.mutate({ status: "accepted", notes })}>{t("accept")}</button>
              <button type="button" className="danger" disabled={send.isPending} onClick={() => send.mutate({ status: "rejected", notes })}>{t("reject")}</button>
            </div>
          </>
        )}
      </div>
    </Card>
  );
}
