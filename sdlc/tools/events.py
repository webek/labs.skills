#!/usr/bin/env python3
"""Append-only log of agent activity in .sdlc/events/<YYYY-MM>.jsonl (stdlib only).

  events.py emit --type task.start --role developer --task TASK-12 --ids UC-007
  events.py tail [-n 20] [--since 2026-10-01T00:00:00+00:00] [--type gate.ready]
  events.py hook                    read a hook payload from stdin (Claude Code, Factory Droid, and
                                    Copilot's Claude-compatible format; never fails)

The dashboard reads the same files. One JSON object per line; files merge with `merge=union`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import SDLC_DIR  # noqa: E402  (events go to the main checkout, also from worktrees)

EVENTS_DIR = SDLC_DIR / "events"
STATE = SDLC_DIR / "state.json"
EVENT_TYPES = [
    "session.start", "session.end", "phase.change", "subagent.start", "subagent.end",
    "task.start", "task.done", "gate.ready", "gate.decided", "decision.requested", "decision.answered",
    "checkpoint.ready", "checkpoint.reviewed", "artifact.written", "feedback.created", "feedback.fixed",
    "feedback.updated", "context.added", "task.created", "task.updated", "note",
]
FIELDS = ["session", "agent", "role", "phase", "task", "ids", "by", "platform", "note"]
HOOK_TYPES = {"SessionStart": "session.start", "SessionEnd": "session.end",
              "SubagentStart": "subagent.start", "SubagentStop": "subagent.end"}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def current_phase() -> str:
    try:
        return json.loads(STATE.read_text(encoding="utf-8")).get("phase", "")
    except (OSError, ValueError):
        return ""


def detect_platform() -> str:
    if os.environ.get("SDLC_PLATFORM"):
        return os.environ["SDLC_PLATFORM"]
    if os.environ.get("FACTORY_PROJECT_DIR"):
        return "factory"
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_PROJECT_DIR"):
        return "claude-code"
    return "unknown"


def recently_logged(event_type: str, session: str, agent: str | None, seconds: int = 5) -> bool:
    """True when the same hook event was just logged. Copilot CLI runs the hooks of
    .github/hooks/ and of .claude/settings.json, so one lifecycle event can arrive twice."""
    files = sorted(EVENTS_DIR.glob("*.jsonl")) if EVENTS_DIR.exists() else []
    if not files:
        return False
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=seconds)).replace(microsecond=0).isoformat()
    for line in files[-1].read_text(encoding="utf-8").splitlines()[-20:]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if (e.get("type") == event_type and e.get("session", "") == session and e.get("agent") == agent
                and e.get("ts", "") >= cutoff):
            return True
    return False


def emit_event(event_type: str, **fields: str | list[str] | None) -> dict:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event type {event_type}; allowed: {', '.join(EVENT_TYPES)}")
    event: dict = {"ts": now(), "type": event_type}
    for key in FIELDS:
        value = fields.get(key)
        if key == "ids" and isinstance(value, str):
            value = [v.strip() for v in value.split(",") if v.strip()]
        if value:
            event[key] = value
    event.setdefault("phase", current_phase() or None)
    event.setdefault("platform", detect_platform())
    event = {k: v for k, v in event.items() if v}
    EVENTS_DIR.mkdir(parents=True, exist_ok=True)
    path = EVENTS_DIR / f"{event['ts'][:7]}.jsonl"
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def read_events(since: str | None = None, event_type: str | None = None) -> list[dict]:
    if not EVENTS_DIR.exists():
        return []
    events: list[dict] = []
    for path in sorted(EVENTS_DIR.glob("*.jsonl")):
        if since and path.stem < since[:7]:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict) or (since and e.get("ts", "") <= since):
                continue
            if event_type and e.get("type") != event_type:
                continue
            events.append(e)
    events.sort(key=lambda e: e.get("ts", ""))
    return events


def from_hook(payload: dict) -> dict | None:
    """SubagentStart and SubagentStop carry the same agent_id, so the dashboard pairs start and end."""
    name = payload.get("hook_event_name", "")
    if name not in HOOK_TYPES:
        return None
    session = str(payload.get("session_id", ""))[:12]
    agent = payload.get("agent_id")
    if recently_logged(HOOK_TYPES[name], session, agent):
        return None
    note = payload.get("source") or payload.get("reason") or payload.get("description")
    return emit_event(HOOK_TYPES[name], session=session, role=payload.get("agent_type"),
                      agent=agent, note=str(note)[:200] if note else None, platform=detect_platform())


def cmd_emit(a: argparse.Namespace) -> None:
    try:
        event = emit_event(a.type, **{k: getattr(a, k) for k in FIELDS})
    except ValueError as e:
        sys.exit(f"error: {e}")
    print(json.dumps(event, ensure_ascii=False))


def cmd_tail(a: argparse.Namespace) -> None:
    for e in read_events(a.since, a.type)[-a.n:]:
        print(json.dumps(e, ensure_ascii=False))


def cmd_hook(_: argparse.Namespace) -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if isinstance(payload, dict):
            from_hook(payload)
    except Exception:  # noqa: BLE001 - a logging hook must never block the agent
        pass


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("emit")
    sp.add_argument("--type", required=True, choices=EVENT_TYPES)
    for key in FIELDS:
        sp.add_argument(f"--{key}", help="comma-separated IDs" if key == "ids" else None)
    sp.set_defaults(fn=cmd_emit)
    sp = sub.add_parser("tail")
    sp.add_argument("-n", type=int, default=20)
    sp.add_argument("--since")
    sp.add_argument("--type", choices=EVENT_TYPES)
    sp.set_defaults(fn=cmd_tail)
    sub.add_parser("hook").set_defaults(fn=cmd_hook)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
