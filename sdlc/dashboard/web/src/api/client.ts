import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useEffect, useState } from "react";

// Query keys are SSE topics (server/watch.py), so a file change refreshes exactly the affected views.
export type Topic =
  | "state" | "overview" | "events" | "docs" | "trace" | "context" | "backlog" | "decisions" | "feedback"
  | "git" | "project" | "prototype" | "questions" | "usage" | "live" | "runs";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, credentials: "same-origin", headers: {} };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* body is not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, body),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body),
  delete: <T>(path: string, _body?: unknown) => request<T>("DELETE", path),
};

export function useApi<T>(topic: Topic, path: string, extraKey: unknown[] = [], enabled = true) {
  return useQuery<T, ApiError>({ queryKey: [topic, path, ...extraKey] as QueryKey, queryFn: () => api.get<T>(path), enabled });
}

/** Mutation that refreshes the given topics afterwards (the SSE event usually arrives too). */
export function useSend<TBody, TResult = unknown>(
  method: "post" | "patch" | "put" | "delete",
  path: (body: TBody) => string,
  topics: Topic[],
  payload: (body: TBody) => unknown = (b) => b,
) {
  const qc = useQueryClient();
  return useMutation<TResult, ApiError, TBody>({
    mutationFn: (body) => api[method]<TResult>(path(body), payload(body)),
    onSuccess: () => topics.forEach((t) => qc.invalidateQueries({ queryKey: [t] })),
  });
}

export type LiveStatus = "connecting" | "live" | "offline";

export function useLiveUpdates(): LiveStatus {
  const qc = useQueryClient();
  const [status, setStatus] = useState<LiveStatus>("connecting");
  useEffect(() => {
    const source = new EventSource("/api/stream");
    source.onopen = () => setStatus("live");
    source.onerror = () => setStatus("offline");
    source.addEventListener("change", (e) => {
      const topics = JSON.parse((e as MessageEvent<string>).data) as Topic[];
      topics.forEach((t) => qc.invalidateQueries({ queryKey: [t] }));
      if (topics.includes("state")) qc.invalidateQueries({ queryKey: ["project"] });
    });
    return () => source.close();
  }, [qc]);
  return status;
}

/** Refreshes a topic on a timer, for data the file watcher cannot see (Claude Code transcripts in ~/.claude). */
export function usePolling(topic: Topic, ms: number): void {
  const qc = useQueryClient();
  useEffect(() => {
    const id = window.setInterval(() => qc.invalidateQueries({ queryKey: [topic] }), ms);
    return () => window.clearInterval(id);
  }, [qc, topic, ms]);
}
