import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import type { Gate } from "../../api/types";
import { LangProvider } from "../../i18n";
import { GateCard } from "./Reviews";

const file = "context/team/2026-12-01-decision-G2.md";
const card = (info: Partial<Gate>) => {
  const gate: Gate = { id: "G2", after: "acceptance", status: "pending", date: "2026-12-29T10:00:00+00:00", decision_file: file, report: null, ready: false, ...info };
  return render(<QueryClientProvider client={new QueryClient()}><LangProvider><GateCard gate={gate} /></LangProvider></QueryClientProvider>).container;
};

describe("GateCard", () => {
  beforeEach(() => localStorage.setItem("lang", "en"));

  it("shows who decided and the decision file", () => {
    const { textContent } = card({ status: "approved", by: "Jan" });
    expect(textContent).toContain("Decided by: Jan");
    expect(textContent).toContain(file);
  });

  it("shows who rejected a gate, the notes, and the decision file", () => {
    const { textContent } = card({ status: "rejected", by: "Jan", notes: "Fix the export first" });
    expect(textContent).toContain("Decided by: Jan");
    expect(textContent).toContain("Fix the export first");
    expect(textContent).toContain(file);
  });

  it("shows no decision and no buttons for a gate that is open again", () => {
    const view = card({ status: "reopened" });
    expect(view.textContent).toContain("reopened");
    expect(view.textContent).not.toContain("Decided by");
    expect(view.textContent).not.toContain(file);
    expect(view.querySelectorAll("button")).toHaveLength(0);
  });

  it("does not offer the old decision with the new report", () => {
    const view = card({ status: "pending", by: "orchestrator", ready: true });
    expect(view.textContent).not.toContain("Decided by");
    expect(view.textContent).not.toContain(file);
    expect(view.querySelectorAll("button:not([disabled])")).toHaveLength(3);
  });
});
