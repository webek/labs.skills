"""Agent activity from .sdlc/events/: sessions, running subagents, timeline, charts, harness switches."""
from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from pathlib import Path

from fastapi import APIRouter, Depends

from ..common import read_json, settings, tool
from ..config import Settings

router = APIRouter(prefix="/api/events", tags=["events"])
NO_SIGNAL_AFTER = dt.timedelta(minutes=30)
STALE_AFTER = dt.timedelta(hours=4)
AUTOPILOT_FRESH = dt.timedelta(hours=3)


def parse_ts(ts: str) -> dt.datetime:
    try:
        return dt.datetime.fromisoformat(ts)
    except ValueError:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def read(root: Path, since: str | None = None) -> list[dict]:
    return tool(root, "events").read_events(since)


def harness(root: Path) -> dict:
    """The harness working now or last and the switches between harnesses. Autopilot, when it runs, is the more
    precise source for who works now; without it the events tell (manual switches, Droid, Codex, Copilot)."""
    events = tool(root, "events")
    log, malformed = events.scan_events()
    try:
        handoff = tool(root, "handoff").status()
    except Exception:  # noqa: BLE001 - older projects have no handoff tool
        handoff = {}
    data = events.harness_activity(log, handoff)
    pilot = read_json(root / ".sdlc" / "usage" / "autopilot.json")
    pilot = pilot if isinstance(pilot, dict) else {}
    name = events.normalize_platform(pilot.get("harness"))
    running = pilot.get("state") == "running" and name in events.HARNESSES
    if running and parse_ts(pilot.get("ts", "")) > dt.datetime.now(dt.timezone.utc) - AUTOPILOT_FRESH:
        current = data["current"] or {"since": pilot["ts"]}
        data["current"] = {**current, "platform": name, "label": events.HARNESS_LABELS[name], "state": "working",
                           "last": max(pilot["ts"], current.get("last", "")), "source": "autopilot"}
    return data | {"malformed": malformed, "handoff": handoff}


def activity(events: list[dict], now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    sessions: dict[str, dict] = {}
    open_agents: list[dict] = []
    open_tasks: dict[str, dict] = {}
    bars: list[dict] = []
    for e in events:
        ts, kind, sid = e.get("ts", ""), e.get("type", ""), e.get("session", "")
        if sid:
            s = sessions.setdefault(sid, {"id": sid, "start": ts, "platform": e.get("platform", ""),
                                          "roles": [], "by": e.get("by", ""), "ended": False})
            s["last"] = ts
            s["ended"] = s["ended"] or kind == "session.end"
            if e.get("role") and e["role"] not in s["roles"]:
                s["roles"].append(e["role"])
        if kind == "subagent.start":
            open_agents.append({"session": sid, "role": e.get("role", "?"), "start": ts, "note": e.get("note", ""),
                                "task": e.get("task", ""), "phase": e.get("phase", ""), "by": e.get("by", ""),
                                "platform": e.get("platform", "")})
        elif kind == "subagent.end":
            match = next((a for a in reversed(open_agents) if a["session"] == sid
                          and (not e.get("role") or a["role"] == e.get("role"))), None)
            if match:
                open_agents.remove(match)
                bars.append({"kind": "subagent", "label": match["role"], "role": match["role"],
                             "start": match["start"], "end": ts, "note": match["note"]})
        elif kind == "task.start" and e.get("task"):
            open_tasks[e["task"]] = e
        elif kind == "task.done" and e.get("task") in open_tasks:
            start = open_tasks.pop(e["task"])
            bars.append({"kind": "task", "label": e["task"], "role": start.get("role", ""),
                         "start": start["ts"], "end": ts, "note": ", ".join(start.get("ids", []))})
    for s in sessions.values():
        idle = now - parse_ts(s["last"])
        s["status"] = "ended" if s["ended"] else ("active" if idle < NO_SIGNAL_AFTER else "no-signal")
    for a in open_agents:
        age = now - parse_ts(a["start"])
        a["status"] = "running" if age < STALE_AFTER else "no-signal"
        bars.append({"kind": "subagent", "label": a["role"], "role": a["role"], "start": a["start"], "end": None,
                     "note": a["note"]})
    for task, e in open_tasks.items():
        bars.append({"kind": "task", "label": task, "role": e.get("role", ""), "start": e["ts"], "end": None,
                     "note": ", ".join(e.get("ids", []))})
    return {"sessions": sorted(sessions.values(), key=lambda s: s["last"], reverse=True),
            "agents": open_agents,
            "tasks": [{"task": t, "role": e.get("role", ""), "start": e["ts"], "ids": e.get("ids", [])}
                      for t, e in open_tasks.items()],
            "timeline": sorted(bars, key=lambda b: b["start"])}


def stats(events: list[dict], days: int = 30) -> dict:
    cutoff = (dt.date.today() - dt.timedelta(days=days - 1)).isoformat()
    per_day: dict[str, Counter] = defaultdict(Counter)
    per_role: dict[str, Counter] = defaultdict(Counter)
    phases: list[dict] = []
    for e in events:
        day = e.get("ts", "")[:10]
        if day >= cutoff:
            per_day[day][e.get("type", "")] += 1
        if e.get("role"):
            per_role[e["role"]][e.get("type", "")] += 1
        if e.get("type") == "phase.change":
            phases.append({"ts": e["ts"], "phase": e.get("phase", "")})
    supervisors = sorted({e["by"] for e in events if e.get("by")})
    return {"per_day": {d: dict(c) for d, c in sorted(per_day.items())},
            "per_role": {r: dict(c) for r, c in sorted(per_role.items())},
            "phase_changes": phases, "supervisors": supervisors, "total": len(events)}


@router.get("")
def list_events(since: str | None = None, limit: int = 200, s: Settings = Depends(settings)) -> list[dict]:
    return read(s.root, since)[-max(1, min(limit, 5000)):]


@router.get("/activity")
def get_activity(s: Settings = Depends(settings)) -> dict:
    return activity(read(s.root))


@router.get("/stats")
def get_stats(days: int = 30, s: Settings = Depends(settings)) -> dict:
    log, malformed = tool(s.root, "events").scan_events()
    return stats(log, max(1, min(days, 365))) | {"malformed": malformed}


@router.get("/harness")
def get_harness(s: Settings = Depends(settings)) -> dict:
    return harness(s.root)
