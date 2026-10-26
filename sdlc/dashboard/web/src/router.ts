import { useEffect, useState } from "react";

export const VIEWS = [
  "overview", "live", "flow", "agents", "usage", "questions", "decisions", "backlog", "spec", "context", "mockups", "quality", "project", "changes",
] as const;
export type View = (typeof VIEWS)[number];

export interface Route { view: View; params: URLSearchParams }

function parse(): Route {
  const [path, query = ""] = window.location.hash.replace(/^#\/?/, "").split("?");
  const view = (VIEWS as readonly string[]).includes(path) ? (path as View) : "overview";
  return { view, params: new URLSearchParams(query) };
}

export function href(view: View, params: Record<string, string> = {}): string {
  const q = new URLSearchParams(params).toString();
  return `#/${view}${q ? `?${q}` : ""}`;
}

export function navigate(view: View, params: Record<string, string> = {}): void {
  window.location.hash = href(view, params);
}

export function useRoute(): Route {
  const [route, setRoute] = useState(parse);
  useEffect(() => {
    const onChange = () => setRoute(parse());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

/** Factory IDs (sdlc/standards/traceability.md) that become links to the specification. */
export const ID_PATTERN = /\b(?:REQ|NFR|UC|ADR|RISK|MTS|CR|BUG|FB|Q|CP|ASM)-\d{3,4}\b|\bTASK-\d+\b/g;
