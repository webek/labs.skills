import { describe, expect, it } from "vitest";
import { appendChunk, compact, elapsed, formatLogLine } from "./logFormat";

describe("formatLogLine", () => {
  it("keeps plain lines raw", () => {
    expect(formatLogLine("hello")).toEqual([{ kind: "raw", label: "", text: "hello" }]);
    expect(formatLogLine("   ")).toEqual([]);
    expect(formatLogLine("{not json")[0].kind).toBe("raw");
  });

  it("splits a Claude assistant message into text and tool entries", () => {
    const line = JSON.stringify({ type: "assistant", message: { content: [
      { type: "text", text: "Running the tests" },
      { type: "tool_use", name: "Bash", input: { command: "npm test" } },
    ] } });
    expect(formatLogLine(line)).toEqual([
      { kind: "text", label: "assistant", text: "Running the tests" },
      { kind: "tool", label: "Bash", text: "npm test" },
    ]);
  });

  it("shows the result with its cost", () => {
    const e = formatLogLine(JSON.stringify({ type: "result", subtype: "success", result: "Done", total_cost_usd: 1.5 }))[0];
    expect(e.kind).toBe("result");
    expect(e.label).toBe("result.success ($1.50)");
    expect(e.text).toBe("Done");
  });

  it("reads Codex items", () => {
    const e = formatLogLine(JSON.stringify({ type: "item.completed", item: { type: "agent_message", text: "ok" } }))[0];
    expect(e).toEqual({ kind: "text", label: "item.completed · agent_message", text: "ok" });
  });
});

describe("appendChunk", () => {
  it("joins partial lines across chunks and keeps at most max lines", () => {
    let s = appendChunk([], "", "a\nb", 3);
    expect(s).toEqual({ lines: ["a"], partial: "b" });
    s = appendChunk(s.lines, s.partial, "c\nd\ne\n", 3);
    expect(s).toEqual({ lines: ["bc", "d", "e"], partial: "" });
  });
});

describe("formatting", () => {
  it("compacts token counts and formats elapsed time", () => {
    expect(compact(12345)).toBe("12.3k");
    expect(compact(999)).toBe("999");
    expect(compact(null)).toBe("—");
    const start = "2026-01-01T00:00:00Z";
    expect(elapsed(start, "2026-01-01T00:01:05Z", 0)).toBe("1:05");
    expect(elapsed(start, "2026-01-01T02:00:09Z", 0)).toBe("2:00:09");
  });
});
