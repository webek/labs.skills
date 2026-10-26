import { act, render } from "@testing-library/react";
import { useRef } from "react";
import { describe, expect, it } from "vitest";
import { MAX_HEIGHT, MIN_HEIGHT, useReportedHeight } from "./frameHeight";

function Probe() {
  const frame = useRef<HTMLIFrameElement>(null);
  const height = useReportedHeight(frame, "screen.html");
  return <><iframe ref={frame} title="screen" /><output>{height ?? "none"}</output></>;
}

function post(source: Window | null, data: unknown) {
  act(() => {
    window.dispatchEvent(new MessageEvent("message", { data, source }));
  });
}

describe("useReportedHeight", () => {
  it("takes the height reported by its own frame, clamped", () => {
    const { container } = render(<Probe />);
    const frame = container.querySelector("iframe")!.contentWindow;
    const out = () => container.querySelector("output")!.textContent;
    expect(out()).toBe("none");
    post(frame, { type: "sdlc-prototype-size", height: 1012.4 });
    expect(out()).toBe("1012");
    post(frame, { type: "sdlc-prototype-size", height: 10 });
    expect(out()).toBe(String(MIN_HEIGHT));
    post(frame, { type: "sdlc-prototype-size", height: 1e9 });
    expect(out()).toBe(String(MAX_HEIGHT));
  });

  it("ignores other windows and malformed messages", () => {
    const { container } = render(<Probe />);
    const frame = container.querySelector("iframe")!.contentWindow;
    const out = () => container.querySelector("output")!.textContent;
    post(window, { type: "sdlc-prototype-size", height: 900 });
    post(frame, { type: "other", height: 900 });
    post(frame, { type: "sdlc-prototype-size", height: "900" });
    post(frame, { type: "sdlc-prototype-size", height: Number.NaN });
    expect(out()).toBe("none");
  });
});
