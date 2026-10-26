import { useEffect, useState, type RefObject } from "react";

export const MIN_HEIGHT = 480;
export const MAX_HEIGHT = 8000;

/** Height the prototype page reports through postMessage (device.js); null until it does. */
export function useReportedHeight(frame: RefObject<HTMLIFrameElement | null>, src: string): number | null {
  const [height, setHeight] = useState<number | null>(null);
  useEffect(() => {
    setHeight(null);
    const onMessage = (e: MessageEvent) => {
      // The prototype runs sandboxed on its own origin ("null"): trust only messages from this frame.
      if (e.source !== frame.current?.contentWindow) return;
      const data = e.data as { type?: string; height?: unknown } | null;
      if (data?.type !== "sdlc-prototype-size" || typeof data.height !== "number" || !Number.isFinite(data.height)) return;
      setHeight(Math.round(Math.min(MAX_HEIGHT, Math.max(MIN_HEIGHT, data.height))));
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [frame, src]);
  return height;
}
