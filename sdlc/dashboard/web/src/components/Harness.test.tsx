import { render } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { LangProvider } from "../i18n";
import { MalformedNotice, SwitchTable, harnessLabel } from "./Harness";

const switches = [
  { ts: "2026-10-19T17:21:13+00:00", from: "claude-code", to: "factory", after: "2026-10-19T15:16:09+00:00", reason: "Claude usage limit until 2026-10-20 06:00" },
  { ts: "2026-10-20T13:33:07+00:00", from: "factory", to: "claude-code", after: "2026-10-20T13:25:23+00:00", reason: "" },
];

const view = (node: React.ReactNode) => render(<LangProvider>{node}</LangProvider>);

describe("Harness components", () => {
  beforeEach(() => localStorage.setItem("lang", "en"));

  it("names the harnesses", () => {
    expect(harnessLabel("factory")).toBe("Factory Droid");
    expect(harnessLabel("claude-code")).toBe("Claude Code");
    expect(harnessLabel("something-new")).toBe("something-new");
  });

  it("lists the switches newest first with their reason", () => {
    const { container } = view(<SwitchTable switches={switches} />);
    const rows = [...container.querySelectorAll("tbody tr")];
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("Factory Droid");
    expect(rows[0].textContent).toContain("Claude Code");
    expect(rows[1].textContent).toContain("Claude usage limit until 2026-10-20 06:00");
    expect(rows[1].textContent).toContain("2 h 5 min");
  });

  it("limits the rows and explains an empty list", () => {
    expect(view(<SwitchTable switches={switches} limit={1} />).container.querySelectorAll("tbody tr")).toHaveLength(1);
    expect(view(<SwitchTable switches={[]} />).container.textContent).toContain("No switches");
  });

  it("reports unreadable log lines only when there are some", () => {
    expect(view(<MalformedNotice count={0} />).container.textContent).toBe("");
    expect(view(<MalformedNotice count={2} />).container.textContent).toContain("Skipped 2 unreadable lines");
  });
});
