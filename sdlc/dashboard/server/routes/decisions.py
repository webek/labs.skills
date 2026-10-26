"""Decisions for humans: Q-### (decisions-pending.md), gates G1-G3 and checkpoints CP-### (state.json)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..common import author, read_json, run_tool, settings, today, tool
from ..config import Settings

router = APIRouter(prefix="/api/decisions", tags=["decisions"])


class GateDecision(BaseModel):
    status: Literal["approved", "approved-with-changes", "rejected"]
    notes: str = Field(default="", max_length=10_000)


class CheckpointReview(BaseModel):
    status: Literal["accepted", "rejected"]
    notes: str = Field(default="", max_length=10_000)


def decision_files(root: Path) -> dict[str, str]:
    out = {}
    for path in sorted((root / "context" / "team").glob("*-decision-*.md")):
        m = re.search(r"-decision-((?:Q|CP)-\d{3}|G[1-3])", path.name)
        if m:
            out[m[1]] = path.relative_to(root).as_posix()
    return out


def questions(root: Path, answered: dict[str, str]) -> list[dict]:
    """Q-### from .sdlc/decisions-pending.md, parsed by sdlc/tools/questions.py (also used by the Questions view)."""
    return [{**q, "category": q["group"], "answer_file": answered.get(q["id"])}
            for q in tool(root, "questions").decision_questions(root)]


def write_decision(root: Path, key: str, title: str, lines: dict[str, str], notes: str) -> str:
    who = author(root)
    path = root / "context" / "team" / f"{today()}-decision-{key}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"- {k}: {v}\n" for k, v in lines.items())
    path.write_text(f"# Decision {key} — {title}\n\n{body}- By: {who}\n- Date: {today()}\n\n## Notes\n\n"
                    f"{notes.strip() or '—'}\n", encoding="utf-8")
    return path.relative_to(root).as_posix()


@router.get("")
def get_decisions(s: Settings = Depends(settings)) -> dict:
    state = read_json(s.root / ".sdlc" / "state.json", {}) or {}
    answered = decision_files(s.root)
    setup = tool(s.root, "backlog_setup")
    current = setup.PHASES.index(state["phase"]) if state.get("phase") in setup.PHASES else 0
    gates = []
    for phase, gate in setup.GATE_AFTER.items():
        info = state.get("gates", {}).get(gate, {"status": "pending"})
        report = s.root / "docs" / "gates" / f"{gate}-report.md"
        reached = current >= setup.PHASES.index(phase)
        gates.append({"id": gate, "after": phase, **info, "decision_file": answered.get(gate), "reached": reached,
                      "report": report.relative_to(s.root).as_posix() if report.exists() else None,
                      "ready": reached and report.exists() and info.get("status") == "pending"})
    checkpoints = [{**cp, "decision_file": answered.get(cp["id"])} for cp in state.get("checkpoints", [])]
    qs = questions(s.root, answered)
    waiting = (sum(1 for q in qs if q["status"] == "open" and not q["answer_file"])
               + sum(1 for g in gates if g["ready"])
               + sum(1 for c in checkpoints if c.get("status") == "ready-for-review"))
    return {"questions": qs, "gates": gates, "checkpoints": checkpoints, "waiting": waiting}


@router.post("/gates/{gate}")
def decide_gate(gate: Literal["G1", "G2", "G3"], decision: GateDecision, s: Settings = Depends(settings)) -> dict:
    who = author(s.root)
    run_tool(s.root, "state.py", "gate", gate, decision.status, f"--by={who}", f"--notes={decision.notes}")
    path = write_decision(s.root, gate, f"gate {gate}", {"Status": decision.status}, decision.notes)
    return {"file": path}


@router.post("/checkpoints/{cp}")
def review_checkpoint(cp: str, review: CheckpointReview, s: Settings = Depends(settings)) -> dict:
    if not re.fullmatch(r"CP-\d{3}", cp):
        raise HTTPException(400, "invalid checkpoint ID")
    run_tool(s.root, "state.py", "checkpoint", "set", cp, f"--status={review.status}", f"--notes={review.notes}")
    path = write_decision(s.root, cp, f"checkpoint {cp}", {"Status": review.status}, review.notes)
    return {"file": path}
