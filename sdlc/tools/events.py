#!/usr/bin/env python3
"""Append-only log of agent activity in .sdlc/events/<YYYY-MM>.jsonl (stdlib only).

  events.py emit --type task.start --role developer --task TASK-12 --ids UC-007
  events.py tail [-n 20] [--since 2026-10-01T00:00:00+00:00] [--type gate.ready]
  events.py hook                    read a hook payload from stdin (Claude Code, Codex, and
                                    Copilot's Claude-compatible format; never fails)
  events.py harness                 which harness works now or worked last, and the harness switches
  events.py compact [--dry-run]     drop orphan or repeated subagent.end and repeated limit/handoff/switch
                                    events from the month files (a .bak copy is written first)

The dashboard reads the same files. One JSON object per line; files merge with `merge=union`. Readers skip
lines that are not a JSON object (a torn concurrent write) and count them instead of failing.
Claude Code fires SubagentStop every time a background or resumed subagent finishes a turn, so the hook logs
`subagent.end` only for an agent with an open `subagent.start` (.sdlc/usage/open-agents.json, with a bounded
scan of the log as fallback).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import SDLC_DIR  # noqa: E402  (events go to the main checkout, also from worktrees)

EVENTS_DIR = SDLC_DIR / "events"
STATE = SDLC_DIR / "state.json"
OPEN_AGENTS = SDLC_DIR / "usage" / "open-agents.json"
EVENT_TYPES = [
    "session.start", "session.end", "phase.change", "subagent.start", "subagent.end",
    "task.start", "task.done", "gate.ready", "gate.decided", "decision.requested", "decision.answered",
    "checkpoint.ready", "checkpoint.reviewed", "artifact.written", "feedback.created", "feedback.fixed",
    "feedback.updated", "context.added", "task.created", "task.updated", "usage.limit", "usage.resumed", "model.fallback", "harness.switch",
    "handoff.written", "note", "run.start", "run.end", "run.step", "intent.classified", "presence.claim",
    "presence.release", "harness.preferred",
]
FIELDS = ["session", "agent", "role", "phase", "task", "ids", "by", "platform", "note", "run", "harness", "model",
          "tokens", "cost"]
HOOK_TYPES = {"SessionStart": "session.start", "SessionEnd": "session.end",
              "SubagentStart": "subagent.start", "SubagentStop": "subagent.end"}
DEDUPE_TYPES = ("usage.limit", "handoff.written", "harness.switch")
DEDUPE_WINDOW = dt.timedelta(minutes=10)
TAIL_BYTES = 512 * 1024  # how far back the hook looks for a start or a repeated event
OPEN_AGENT_MAX_AGE = dt.timedelta(days=2)
OPEN_AGENT_MAX = 500


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def current_phase() -> str:
    try:
        return json.loads(STATE.read_text(encoding="utf-8")).get("phase", "")
    except (OSError, ValueError):
        return ""


# The harnesses that can work on the factory. Factory Droid (`factory`) is retired: its label and aliases below stay
# only so that old event logs still render.
HARNESSES = ("claude-code", "codex", "copilot")
HARNESS_LABELS = {"claude-code": "Claude Code", "codex": "Codex", "factory": "Factory Droid", "copilot": "Copilot"}
# sessions open and close, and harnesses check in, without doing work
BOOKKEEPING = ("session.start", "session.end", "presence.claim", "presence.release", "harness.preferred")
PLATFORM_ALIASES = {
    "claude": "claude-code", "claude-code": "claude-code", "claude_code": "claude-code", "claudecode": "claude-code",
    "codex": "codex", "codex-cli": "codex", "openai-codex": "codex",
    "factory": "factory", "factory-droid": "factory", "factory_droid": "factory", "droid": "factory",
    "droid-exec": "factory", "factory-ai": "factory",
    "copilot": "copilot", "github-copilot": "copilot", "copilot-cli": "copilot", "gh-copilot": "copilot",
}


def normalize_platform(name: object) -> str:
    """Canonical platform name: aliases of a harness map to it, any other label (dashboard, unknown) stays."""
    text = str(name or "").strip().lower()
    return PLATFORM_ALIASES.get(text, text)


def known_harness(name: object) -> str:
    """Name of the harness that works now; "unknown" for a name that is none of HARNESSES, such as a retired alias
    that normalize_platform only knows for old logs."""
    harness = normalize_platform(name)
    return harness if harness in HARNESSES else "unknown"


def detect_platform() -> str:
    """The harness of the current process. SDLC_PLATFORM wins (hook commands and autopilot set it)."""
    env = os.environ
    if env.get("SDLC_PLATFORM"):
        return known_harness(env["SDLC_PLATFORM"])
    if env.get("CLAUDECODE") or env.get("CLAUDE_PROJECT_DIR") or env.get("CLAUDE_CODE_SESSION_ID"):
        return "claude-code"
    if env.get("CODEX_THREAD_ID") or env.get("CODEX_SANDBOX"):
        return "codex"
    return known_harness(env.get("AI_AGENT"))  # the AI_AGENT convention some harnesses follow


def copilot_payload(payload: dict) -> bool:
    """True for a hook payload that GitHub Copilot CLI sent. Copilot puts `timestamp` into the payload of every
    event the factory hooks use, in its camelCase and in its Claude-compatible snake_case form
    (docs.github.com/en/copilot/reference/hooks-reference); Claude Code never sends `timestamp` and always sends
    `transcript_path` (code.claude.com/docs/en/hooks, common input fields). A payload with both, such as
    Copilot's SubagentStop, counts as Claude Code's: a hook that runs twice is a smaller fault than a muted one."""
    return "timestamp" in payload and "transcript_path" not in payload


def duplicate_hook(payload: dict) -> bool:
    """True when GitHub Copilot CLI runs a hook of .claude/settings.json: its commands set SDLC_HOOK_SOURCE=claude
    (claude_hook_command in sync_adapters.py), and Copilot runs the same hook from .github/hooks/sdlc.json with
    SDLC_PLATFORM=copilot. That copy alone records: one presence claim, one decision record, one Stop check, no
    intent check through the Claude CLI. The guard never asks this: it decides in every source."""
    return os.environ.get("SDLC_HOOK_SOURCE") == "claude" and copilot_payload(payload)


def tail_events(max_bytes: int = TAIL_BYTES, contains: str | None = None) -> list[dict]:
    """The events of the last max_bytes of the newest month file, oldest first. `contains` filters raw lines
    before they are parsed, so a hook scanning for one agent id stays cheap."""
    files = sorted(EVENTS_DIR.glob("*.jsonl")) if EVENTS_DIR.exists() else []
    if not files:
        return []
    try:
        with files[-1].open("rb") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except OSError:
        return []
    lines = data.split(b"\n")
    if len(data) >= max_bytes:
        lines = lines[1:]  # the first line is probably cut
    out = []
    needle = contains.encode("utf-8") if contains else None
    for raw in lines:
        if not raw.strip() or (needle and needle not in raw):
            continue
        try:
            e = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def recently_logged(event_type: str, session: str, agent: str | None, seconds: int = 5) -> bool:
    """True when the same hook event was just logged. Copilot CLI runs the hooks of
    .github/hooks/ and of .claude/settings.json, so one lifecycle event can arrive twice."""
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=seconds)).replace(microsecond=0).isoformat()
    for e in tail_events(64 * 1024, contains=event_type)[-20:]:
        if (e.get("type") == event_type and e.get("session", "") == session and e.get("agent") == agent
                and e.get("ts", "") >= cutoff):
            return True
    return False


def repeated(event: dict, window: dt.timedelta = DEDUPE_WINDOW) -> dict | None:
    """The same event (type, session, note) logged within the window, if any."""
    cutoff = (_parse(event["ts"]) - window).isoformat()
    for e in reversed(tail_events(contains=event["type"])):
        if e.get("ts", "") < cutoff:
            break
        if (e.get("type") == event["type"] and e.get("session", "") == event.get("session", "")
                and e.get("note", "") == event.get("note", "")):
            return e
    return None


def _clean(key: str, value: object) -> object:
    if key == "ids" and isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if key == "tokens" and isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    if key == "cost" and isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return value


def emit_event(event_type: str, **fields: object) -> dict:
    """Append one event. A usage.limit, handoff.written, or harness.switch that repeats one logged within ten
    minutes (same session and note) is not written again; the earlier event is returned instead."""
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event type {event_type}; allowed: {', '.join(EVENT_TYPES)}")
    event: dict = {"ts": now(), "type": event_type}
    for key in FIELDS:
        value = _clean(key, fields.get(key))
        if value:
            event[key] = value
    event.setdefault("phase", current_phase() or None)
    event["platform"] = normalize_platform(event.get("platform") or detect_platform())
    event = {k: v for k, v in event.items() if v}
    if event_type in DEDUPE_TYPES:
        earlier = repeated(event)
        if earlier:
            return earlier
    EVENTS_DIR.mkdir(parents=True, exist_ok=True)
    path = EVENTS_DIR / f"{event['ts'][:7]}.jsonl"
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


# ---------- reading ----------

_cache_lock = threading.Lock()
_cache: dict[str, dict] = {}


def read_events_since_offset(path: Path, offset: int = 0) -> tuple[list[dict], int, int]:
    """Events of the complete lines after byte offset, the offset after the last complete line, and the number
    of malformed lines. A half-written last line is left for the next call."""
    try:
        with Path(path).open("rb") as f:
            size = f.seek(0, os.SEEK_END)
            if offset > size:
                offset = 0  # the file was rewritten (compact) or truncated
            f.seek(offset)
            data = f.read()
    except OSError:
        return [], offset, 0
    end = data.rfind(b"\n") + 1
    events: list[dict] = []
    malformed = 0
    for raw in data[:end].split(b"\n"):
        if not raw.strip():
            continue
        try:
            e = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            e = None
        if not isinstance(e, dict) or not isinstance(e.get("ts", ""), str):
            malformed += 1
            continue
        if e.get("platform"):
            e["platform"] = normalize_platform(e["platform"])
        events.append(e)
    return events, offset + end, malformed


def _file_events(path: Path) -> tuple[list[dict], int]:
    """All events of a month file, cached per process: a grown file reads only its new bytes."""
    key = str(path)
    try:
        stat = path.stat()
    except OSError:
        return [], 0
    with _cache_lock:
        entry = _cache.get(key)
        if entry and cache_stale(entry, stat):
            entry = None
        if entry is None:
            entry = {"offset": 0, "mtime": 0, "identity": file_identity(stat), "events": [], "malformed": 0}
        if stat.st_size != entry["offset"]:
            new, offset, bad = read_events_since_offset(path, entry["offset"])
            entry = {"offset": offset, "mtime": stat.st_mtime_ns, "identity": file_identity(stat),
                     "events": entry["events"] + new, "malformed": entry["malformed"] + bad}
        else:
            entry["mtime"] = stat.st_mtime_ns
        _cache[key] = entry
        return entry["events"], entry["malformed"]


def file_identity(stat: os.stat_result) -> tuple:
    """Which file this is: inode (NTFS file index on Windows) and creation time. os.replace (compact) makes a
    new file, so both change. POSIX st_ctime is not used: every append changes it."""
    birth = getattr(stat, "st_birthtime_ns", None)
    if birth is None and os.name == "nt":
        birth = stat.st_ctime_ns  # creation time on Windows
    return (stat.st_ino, birth)


def cache_stale(entry: dict, stat: os.stat_result) -> bool:
    """True when the cached prefix may not be the file's prefix any more: the file shrank, was replaced by
    another file, or changed while its size stayed at (or went below) the cached offset."""
    if stat.st_size < entry["offset"]:
        return True
    if entry.get("identity") is not None and entry["identity"] != file_identity(stat):
        return True
    changed = stat.st_mtime_ns != entry["mtime"]
    return changed and (stat.st_mtime_ns < entry["mtime"] or stat.st_size <= entry["offset"])


def scan_events(since: str | None = None, event_type: str | None = None) -> tuple[list[dict], int]:
    """Events oldest first with platform aliases merged, and the number of unreadable lines that were skipped."""
    if not EVENTS_DIR.exists():
        return [], 0
    events: list[dict] = []
    malformed = 0
    for path in sorted(EVENTS_DIR.glob("*.jsonl")):
        if since and path.stem < since[:7]:
            continue
        found, bad = _file_events(path)
        malformed += bad
        for e in found:
            if since and e.get("ts", "") <= since:
                continue
            if event_type and e.get("type") != event_type:
                continue
            events.append(dict(e))
    events.sort(key=lambda e: e.get("ts", ""))
    return events, malformed


def read_events(since: str | None = None, event_type: str | None = None) -> list[dict]:
    return scan_events(since, event_type)[0]


def _parse(ts: str) -> dt.datetime:
    try:
        parsed = dt.datetime.fromisoformat(ts)
    except ValueError:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def _switch_reason(prev: dict, cur: dict, events: list[dict], handoff: dict) -> str:
    """Why the work moved from prev to cur: the handoff the previous harness wrote, else its usage limit,
    else the note of the takeover event."""
    def inside(ts: str) -> bool:
        return prev["start"] <= ts <= cur["start"]
    written = [e for e in events if e.get("type") == "handoff.written" and e.get("platform") == prev["platform"]
               and inside(e.get("ts", ""))]
    if written and written[-1].get("note"):
        return str(written[-1]["note"])
    if (handoff.get("ts") and normalize_platform(handoff.get("from")) == prev["platform"]
            and inside(handoff["ts"]) and handoff.get("reason")):
        return str(handoff["reason"])
    limits = [e for e in events if e.get("type") == "usage.limit" and e.get("platform") == prev["platform"]
              and inside(e.get("ts", ""))]
    if limits and limits[-1].get("note"):
        return str(limits[-1]["note"])
    takeover = next((e for e in events if e.get("type") == "harness.switch" and e.get("platform") == cur["platform"]
                     and cur["start"] <= e.get("ts", "") <= cur["end"]), None)
    return str(takeover.get("note", "")) if takeover else ""


def harness_activity(events: list[dict], handoff: dict | None = None, now: dt.datetime | None = None,
                     working_within: dt.timedelta = dt.timedelta(minutes=30), limit: int = 100) -> dict:
    """Which harness works now (or worked last) and how the work moved between harnesses.

    Events of one harness in a row form a segment; events with another label (dashboard, unknown, none) belong
    to no harness and are skipped. Session bookkeeping (`session.start`/`session.end`, presence) is skipped too: a
    person who opens or resumes another harness while one works has not taken the work over. A switch is the start of a segment that follows a segment of another harness.
    Needs no autopilot: the hooks and commands of every platform log the events.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    handoff = handoff or {}
    segments: list[dict] = []
    for e in events:
        platform = e.get("platform", "")
        if platform not in HARNESS_LABELS or e.get("type") in BOOKKEEPING:
            continue
        ts = e.get("ts", "")
        if segments and segments[-1]["platform"] == platform:
            segments[-1]["end"] = ts
            segments[-1]["events"] += 1
        else:
            segments.append({"platform": platform, "start": ts, "end": ts, "events": 1})
    switches = [{"ts": cur["start"], "from": prev["platform"], "to": cur["platform"], "after": prev["end"],
                 "reason": _switch_reason(prev, cur, events, handoff)}
                for prev, cur in zip(segments, segments[1:])]
    current = None
    if segments:
        last = segments[-1]
        current = {"platform": last["platform"], "label": HARNESS_LABELS[last["platform"]], "since": last["start"],
                   "last": last["end"],
                   "state": "working" if now - _parse(last["end"]) < working_within else "idle"}
    totals: dict[str, int] = {}
    for seg in segments:
        totals[seg["platform"]] = totals.get(seg["platform"], 0) + seg["events"]
    return {"current": current, "segments": segments[-limit:], "switches": switches[-limit:],
            "switch_count": len(switches), "events": totals}


# ---------- hook ----------

def _load_open_agents() -> dict:
    try:
        data = json.loads(OPEN_AGENTS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_open_agents(data: dict) -> None:
    cutoff = (dt.datetime.now(dt.timezone.utc) - OPEN_AGENT_MAX_AGE).isoformat()
    kept = sorted(((k, v) for k, v in data.items() if isinstance(v, dict) and v.get("ts", "") >= cutoff),
                  key=lambda kv: kv[1].get("ts", ""))[-OPEN_AGENT_MAX:]
    try:
        OPEN_AGENTS.parent.mkdir(parents=True, exist_ok=True)
        tmp = OPEN_AGENTS.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(dict(kept), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, OPEN_AGENTS)
    except OSError:
        pass


def open_in_log(agent: str) -> bool:
    """True when the recent log has a subagent.start of the agent with no subagent.end after it."""
    state = False
    for e in tail_events(contains=agent):
        if e.get("agent") != agent:
            continue
        if e.get("type") == "subagent.start":
            state = True
        elif e.get("type") == "subagent.end":
            state = False
    return state


def agent_opened(agent: str, session: str, role: object) -> None:
    data = _load_open_agents()
    data[agent] = {"ts": now(), "session": session, "role": role or ""}
    _save_open_agents(data)


def agent_closed(agent: str) -> bool:
    """True (and the agent is no longer open) when the agent had an open start; False for a repeated or orphan
    SubagentStop."""
    data = _load_open_agents()
    if agent in data:
        data.pop(agent)
        _save_open_agents(data)
        return True
    return open_in_log(agent)


def _presence(name: str, session: str) -> None:
    try:
        import presence  # noqa: PLC0415
        if name == "SessionStart":
            presence.claim(detect_platform(), session, source="hook", pid=os.getppid())
        elif name == "SessionEnd":
            presence.release(session)
        elif presence.heartbeat(session) is None:
            presence.claim(detect_platform(), session, source="hook", pid=os.getppid())
    except Exception:  # noqa: BLE001 - presence is a convenience; the hook must never fail
        pass


def from_hook(payload: dict) -> dict | None:
    """Write the event first and check in after it, also when there is no event: the check-in can wait for the lock of
    active.json, and a hook that the harness ends meanwhile keeps its line."""
    name = payload.get("hook_event_name", "")
    session = str(payload.get("session_id", ""))[:12]
    try:
        return log_hook(name, session, payload)
    finally:
        if session and name:
            _presence(name, session)


def log_hook(name: str, session: str, payload: dict) -> dict | None:
    """SubagentStart and SubagentStop carry the same agent_id, so the dashboard pairs start and end."""
    if name not in HOOK_TYPES:
        return None
    agent = payload.get("agent_id")
    if recently_logged(HOOK_TYPES[name], session, agent):
        return None
    if agent and name == "SubagentStop" and not agent_closed(str(agent)):
        return None
    note = payload.get("source") or payload.get("reason") or payload.get("description")
    event = emit_event(HOOK_TYPES[name], session=session, role=payload.get("agent_type"),
                       agent=agent, note=str(note)[:200] if note else None, platform=detect_platform())
    if agent and name == "SubagentStart":
        agent_opened(str(agent), session, payload.get("agent_type"))
    return event


# ---------- compaction ----------

def compact_lines(lines: list[str], open_agents: set[str] | None = None) -> tuple[list[str], dict]:
    """Lines without orphan or repeated subagent.end and without repeated limit/handoff/switch events.
    open_agents carries agents still open from an earlier month file (updated in place)."""
    open_agents = open_agents if open_agents is not None else set()
    recent: dict[tuple, dt.datetime] = {}
    kept: list[str] = []
    counts = {"orphan_subagent_end": 0, "duplicate": 0, "kept": 0}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            e = None
        if not isinstance(e, dict):
            kept.append(line)
            counts["kept"] += 1
            continue
        kind, agent = e.get("type"), e.get("agent")
        if kind == "subagent.start" and agent:
            open_agents.add(str(agent))
        elif kind == "subagent.end" and agent:
            if str(agent) not in open_agents:
                counts["orphan_subagent_end"] += 1
                continue
            open_agents.discard(str(agent))
        elif kind in DEDUPE_TYPES:
            key = (kind, e.get("session", ""), e.get("note", ""), normalize_platform(e.get("platform")))
            ts = _parse(e.get("ts", ""))
            last = recent.get(key)
            if last is not None and ts - last < DEDUPE_WINDOW:
                counts["duplicate"] += 1
                continue
            recent[key] = ts
        kept.append(line)
        counts["kept"] += 1
    return kept, counts


def compact(dry_run: bool = False) -> dict:
    """Rewrite every month file without the junk compact_lines finds; a `.bak` copy is written first. A file
    that grows while it is compacted is compacted again once; a locked file is reported, not rewritten."""
    report: dict = {"files": {}, "orphan_subagent_end": 0, "duplicate": 0, "kept": 0, "dry_run": dry_run}
    open_agents: set[str] = set()
    for path in sorted(EVENTS_DIR.glob("*.jsonl")) if EVENTS_DIR.exists() else []:
        carried = set(open_agents)
        for attempt in range(2):
            opened = set(carried)
            size = path.stat().st_size
            lines = [line for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
            kept, counts = compact_lines(lines, opened)
            counts.update(before=len(lines), bytes_before=size,
                          bytes_after=len(("\n".join(kept) + "\n").encode("utf-8")) if kept else 0)
            if dry_run or len(kept) == len(lines):
                break
            shutil.copy2(path, path.with_name(path.name + ".bak"))
            tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
            tmp.write_text("\n".join(kept) + "\n" if kept else "", encoding="utf-8", newline="\n")
            if path.stat().st_size != size:  # an event was appended meanwhile: start again from the new file
                tmp.unlink(missing_ok=True)
                if attempt == 1:
                    counts["error"] = "file changed during compaction twice; run compact again"
                continue
            try:
                os.replace(tmp, path)
            except PermissionError:
                tmp.unlink(missing_ok=True)
                counts["error"] = (f"{path.name} is locked by another process (dashboard, editor, or a running "
                                   "hook); close it and run compact again")
            break
        open_agents = opened
        report["files"][path.name] = counts
        for k in ("orphan_subagent_end", "duplicate", "kept"):
            report[k] += counts[k]
    return report

# ---------- commands ----------

def cmd_emit(a: argparse.Namespace) -> None:
    try:
        event = emit_event(a.type, **{k: getattr(a, k) for k in FIELDS})
    except ValueError as e:
        sys.exit(f"error: {e}")
    print(json.dumps(event, ensure_ascii=False))


def cmd_tail(a: argparse.Namespace) -> None:
    for e in read_events(a.since, a.type)[-a.n:]:
        print(json.dumps(e, ensure_ascii=False))


def cmd_harness(_: argparse.Namespace) -> None:
    events, malformed = scan_events()
    try:
        import handoff  # noqa: PLC0415
        meta = handoff.status()
    except Exception:  # noqa: BLE001 - the switch reasons also come from events
        meta = {}
    print(json.dumps(harness_activity(events, meta) | {"malformed": malformed}, ensure_ascii=False, indent=1))


def cmd_hook(_: argparse.Namespace) -> None:
    try:
        # UTF-8 with a leading byte order mark dropped: Windows PowerShell 5.1 can put one first (hook.ps1)
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}")
        if isinstance(payload, dict) and not duplicate_hook(payload):
            from_hook(payload)
    except Exception:  # noqa: BLE001 - a logging hook must never block the agent
        pass


def cmd_compact(a: argparse.Namespace) -> None:
    report = compact(a.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    errors = [f"{name}: {c['error']}" for name, c in report["files"].items() if c.get("error")]
    if errors:
        sys.exit("error: " + "; ".join(errors))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("emit")
    sp.add_argument("--type", required=True, choices=EVENT_TYPES)
    for key in FIELDS:
        helps = {"ids": "comma-separated IDs", "tokens": "a number or a JSON object", "cost": "USD"}
        sp.add_argument(f"--{key}", help=helps.get(key))
    sp.set_defaults(fn=cmd_emit)
    sp = sub.add_parser("tail")
    sp.add_argument("-n", type=int, default=20)
    sp.add_argument("--since")
    sp.add_argument("--type", choices=EVENT_TYPES)
    sp.set_defaults(fn=cmd_tail)
    sub.add_parser("hook").set_defaults(fn=cmd_hook)
    sub.add_parser("harness").set_defaults(fn=cmd_harness)
    sp = sub.add_parser("compact")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(fn=cmd_compact)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
