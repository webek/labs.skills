import { describe, expect, it } from "vitest";
import { linkIds, resolvePath } from "./Markdown";

describe("resolvePath", () => {
  it("resolves relative links against the document folder", () => {
    expect(resolvePath("docs/02-use-cases/UC-001.md", "../01-requirements/REQ-001.md")).toBe("docs/01-requirements/REQ-001.md");
    expect(resolvePath("docs/a.md", "./img/x.png#top")).toBe("docs/img/x.png");
  });
});

describe("linkIds", () => {
  it("links factory IDs outside code and existing links", () => {
    const out = linkIds("See UC-001 and `REQ-002` and [REQ-003](x.md) and TASK-12");
    expect(out).toContain("[UC-001](#/spec?id=UC-001)");
    expect(out).toContain("`REQ-002`");
    expect(out).toContain("[REQ-003](x.md)");
    expect(out).toContain("[TASK-12](#/spec?id=TASK-12)");
  });
});
