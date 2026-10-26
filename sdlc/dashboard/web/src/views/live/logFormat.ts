/** Turns one line of an agent run log into a short readable entry; Claude and Codex print JSON events (stream-json, exec --json). */
export interface LogEntry { kind: "text" | "tool" | "result" | "system" | "error" | "raw"; label: string; text: string }

const MAX_TEXT = 400;

const clip = (s: string, n = MAX_TEXT) => {
  const one = s.replace(/\s+/g, " ").trim();
  return one.length > n ? `${one.slice(0, n)}…` : one;
};

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown) => (typeof v === "string" ? v : "");

function toolInput(input: unknown): string {
  if (!isObj(input)) return "";
  for (const k of ["command", "file_path", "path", "pattern", "url", "query", "description", "prompt"]) {
    if (typeof input[k] === "string") return input[k] as string;
  }
  return JSON.stringify(input);
}

function contentText(content: unknown): string {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) return content.map((c) => (isObj(c) ? str(c.text) || str(c.content) : String(c))).filter(Boolean).join(" ");
  return "";
}

/** Entries of one Claude message: each content block (text, tool_use, tool_result) becomes a separate entry. */
function messageEntries(type: string, message: Json): LogEntry[] {
  const content = message.content;
  if (typeof content === "string") return [{ kind: "text", label: type, text: clip(content) }];
  if (!Array.isArray(content)) return [];
  const out: LogEntry[] = [];
  for (const block of content) {
    if (!isObj(block)) continue;
    if (block.type === "text") out.push({ kind: "text", label: type, text: clip(str(block.text)) });
    else if (block.type === "thinking") out.push({ kind: "system", label: "thinking", text: clip(str(block.thinking), 160) });
    else if (block.type === "tool_use") out.push({ kind: "tool", label: str(block.name) || "tool", text: clip(toolInput(block.input), 200) });
    else if (block.type === "tool_result") {
      out.push({ kind: block.is_error ? "error" : "result", label: "tool result", text: clip(contentText(block.content), 200) });
    }
  }
  return out;
}

export function formatLogLine(line: string): LogEntry[] {
  const s = line.trim();
  if (!s) return [];
  if (!s.startsWith("{")) return [{ kind: "raw", label: "", text: line }];
  let data: unknown;
  try {
    data = JSON.parse(s);
  } catch {
    return [{ kind: "raw", label: "", text: line }];
  }
  if (!isObj(data)) return [{ kind: "raw", label: "", text: line }];
  const type = str(data.type) || "event";
  if (isObj(data.message) && (type === "assistant" || type === "user")) {
    const entries = messageEntries(type, data.message);
    return entries.length ? entries : [{ kind: "system", label: type, text: "" }];
  }
  if (type === "system") {
    const model = str(data.model);
    return [{ kind: "system", label: `system${data.subtype ? `.${str(data.subtype)}` : ""}`, text: model ? `model ${model}` : "" }];
  }
  if (type === "result") {
    const cost = typeof data.total_cost_usd === "number" ? ` ($${data.total_cost_usd.toFixed(2)})` : "";
    return [{ kind: data.is_error ? "error" : "result", label: `result${data.subtype ? `.${str(data.subtype)}` : ""}${cost}`, text: clip(str(data.result)) }];
  }
  // Codex exec --json: {"type":"item.completed","item":{"type":"agent_message","text":"…"}}
  if (isObj(data.item)) {
    const item = data.item;
    const itemType = str(item.type);
    const text = str(item.text) || str(item.command) || str(item.aggregated_output);
    return [{ kind: itemType === "command_execution" ? "tool" : itemType === "error" ? "error" : "text", label: `${type} · ${itemType}`, text: clip(text) }];
  }
  if (type.includes("error") || isObj(data.error)) {
    return [{ kind: "error", label: type, text: clip(str(data.message) || (isObj(data.error) ? str(data.error.message) : "") || s) }];
  }
  const text = str(data.text) || str(data.message) || str(data.note) || str(data.result);
  return [{ kind: "system", label: type, text: clip(text, 200) }];
}

/** Appends a log chunk to the kept lines; `partial` is the unterminated tail of the previous chunk. */
export function appendChunk(lines: string[], partial: string, chunk: string, max: number): { lines: string[]; partial: string } {
  const parts = (partial + chunk).split(/\r?\n/);
  const rest = parts.pop() ?? "";
  const next = parts.length ? lines.concat(parts) : lines;
  return { lines: next.length > max ? next.slice(next.length - max) : next, partial: rest };
}

/** 12345 -> 12.3k */
export const compact = (n: number | null | undefined) =>
  n == null ? "—" : n >= 1e6 ? `${(n / 1e6).toFixed(2)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : String(n);

export const usd = (n: number | null | undefined) => (n == null ? "—" : `$${n.toFixed(n < 10 ? 2 : 0)}`);

export function elapsed(startIso: string, endIso: string | null | undefined, now: number): string {
  const end = endIso ? new Date(endIso).getTime() : now;
  const sec = Math.max(0, Math.floor((end - new Date(startIso).getTime()) / 1000));
  if (Number.isNaN(sec)) return "—";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const pad = (x: number) => String(x).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}
