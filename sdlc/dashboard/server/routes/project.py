"""Project state, overview counters, project settings, live change stream."""
from __future__ import annotations

from collections import Counter
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..common import author, read_json, run_tool, settings, tool
from ..config import Settings
from . import backlog, context, decisions, docs, events, feedback, questions

router = APIRouter(prefix="/api", tags=["project"])
APP_TYPES = {"web", "mobile", "desktop", "api", "cli", "worker"}


class ProjectChange(BaseModel):
    docs_language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    app_types: list[str] | None = None
    mode: Literal["auto", "supervised"] | None = None


def load_state(s: Settings) -> dict | None:
    return read_json(s.root / ".sdlc" / "state.json")


@router.get("/state")
def get_state(s: Settings = Depends(settings)) -> dict:
    state = load_state(s)
    setup = tool(s.root, "backlog_setup")
    return {"initialized": state is not None, "state": state, "phases": setup.PHASES,
            "gates": {gate: phase for phase, gate in setup.GATE_AFTER.items()}, "user": author(s.root),
            "root": s.root.name}


@router.get("/overview")
def overview(s: Settings = Depends(settings)) -> dict:
    state = load_state(s) or {}
    trace = docs.trace(s.root)
    tasks = backlog.read_tasks(s.root)
    allocated = {k: v - 1 for k, v in state.get("next_ids", {}).items()}
    log = events.read(s.root)
    act = events.activity(log)
    fb = feedback.list_feedback(s)["items"]
    return {
        "phase": state.get("phase"), "phases": state.get("phases", {}), "gates": state.get("gates", {}),
        "counts": trace["counts"] | {"BUG": allocated.get("BUG", 0)},
        "trace_errors": len(trace["errors"]),
        "tasks": dict(Counter(t["status"] for t in tasks)),
        "feedback_open": sum(1 for f in fb if f["status"] in ("open", "in-progress")),
        "decisions_waiting": decisions.get_decisions(s)["waiting"],
        "questions_open": questions.list_questions(s)["counts"]["open"],
        "context": context.list_context(s)["counts"],
        "agents_running": sum(1 for a in act["agents"] if a["status"] == "running"),
        "sessions_active": sum(1 for x in act["sessions"] if x["status"] == "active"),
        "blockers": state.get("blockers", []),
        "recent": log[-15:][::-1],
    }


@router.get("/project")
def project(s: Settings = Depends(settings)) -> dict:
    state = load_state(s) or {}
    brief = s.root / "docs" / "00-discovery" / "brief.md"
    log = events.read(s.root)
    people = set(events.stats(log)["supervisors"])
    people |= {g.get("by") for g in state.get("gates", {}).values() if g.get("by") and g.get("by") != "orchestrator"}
    flow = tool(s.root, "flow").load()
    collaboration = {k: flow[k] for k in ("collaboration", "configured", "approvals", "required_checks", "regulated")}
    return {"project": state.get("project", {}), "mode": state.get("mode"), "phase": state.get("phase"),
            "collaboration": collaboration,
            "brief": brief.relative_to(s.root).as_posix() if brief.exists() else None,
            "supervisors": sorted(people - {"orchestrator"}), "user": author(s.root),
            "app_types": sorted(APP_TYPES), "blockers": state.get("blockers", [])}


@router.patch("/project")
def change_project(change: ProjectChange, s: Settings = Depends(settings)) -> dict:
    args = ["project"]
    if change.docs_language:
        args.append(f"--docs-language={change.docs_language}")
    if change.app_types is not None:
        unknown = set(change.app_types) - APP_TYPES
        if unknown or not change.app_types:
            raise HTTPException(400, f"app types must be from {', '.join(sorted(APP_TYPES))}")
        args.append(f"--app-types={','.join(change.app_types)}")
    if change.mode:
        args.append(f"--mode={change.mode}")
    if len(args) == 1:
        raise HTTPException(400, "nothing to change")
    run_tool(s.root, "state.py", *args)
    return project(s)


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    hub = request.app.state.hub
    return StreamingResponse(hub.subscribe(request.is_disconnected), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
