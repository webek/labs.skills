import DOMPurify from "dompurify";
import { useEffect, useId, useState } from "react";

let ready: Promise<typeof import("mermaid").default> | null = null;

function loadMermaid() {
  ready ??= import("mermaid").then(({ default: mermaid }) => {
    const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    mermaid.initialize({
      startOnLoad: false, securityLevel: "strict", theme: dark ? "dark" : "default",
      flowchart: { htmlLabels: false }, fontFamily: "inherit",
    });
    return mermaid;
  });
  return ready;
}

export function Mermaid({ code }: { code: string }) {
  const id = `m${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const [svg, setSvg] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    loadMermaid()
      .then((m) => m.render(id, code))
      .then(({ svg: out }) => {
        if (alive) setSvg(DOMPurify.sanitize(out, { USE_PROFILES: { svg: true, svgFilters: true } }));
      })
      .catch((e: unknown) => alive && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, [id, code]);
  if (error) return <pre className="error">{error}</pre>;
  return <div className="mermaid" dangerouslySetInnerHTML={{ __html: svg }} />;
}
