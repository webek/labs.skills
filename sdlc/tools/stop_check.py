#!/usr/bin/env python3
"""Claude Code Stop hook: keep the orchestrator working while the phase has open, unblocked tasks.

AGENTS.md "Operating mode: autonomous" says a text-only end of turn is a report, not a stop.
This hook enforces it: when the main session tries to stop and the current phase still has
Backlog tasks in "To Do" or "In Progress" without the `blocked` or `needs-decision` label, it
answers {"decision": "block", "reason": ...} so the session continues with them.

It never blocks when:
  - the session is already continuing because of this hook (`stop_hook_active`), so it cannot loop;
  - there is no project state, or the project mode is `supervised` (state.py project --mode);
  - the current phase ends with a gate whose package is ready and waits for a human;
  - nothing open remains (tasks waiting for a person carry the `blocked` label).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backlog_setup import GATE_AFTER, read_tasks  # noqa: E402
from paths import SDLC_DIR, TREE  # noqa: E402

OPEN = {"To Do", "In Progress"}
WAITING_LABELS = {"blocked", "needs-decision"}


def open_tasks(phase: str) -> list[dict]:
    return [t for t in read_tasks(TREE) if f"phase:{phase}" in t["labels"] and t["status"] in OPEN
            and not WAITING_LABELS & set(t["labels"])]


def decide(payload: dict) -> dict | None:
    if payload.get("stop_hook_active"):
        return None
    try:
        state = json.loads((SDLC_DIR / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if state.get("mode") == "supervised":
        return None
    phase = state.get("phase", "")
    gate = GATE_AFTER.get(phase)
    if gate and state.get("gates", {}).get(gate, {}).get("status") == "pending" \
            and (TREE / "docs" / "gates" / f"{gate}-report.md").exists():
        return None
    tasks = open_tasks(phase)
    if not tasks:
        return None
    listed = ", ".join(f"{t['id']} ({t['status']})" for t in tasks[:8]) + (" …" if len(tasks) > 8 else "")
    return {"decision": "block",
            "reason": (f"Phase '{phase}' still has {len(tasks)} open task(s) without the 'blocked' label: {listed}. "
                       "Continue with them (AGENTS.md, autonomous mode). If a task waits for a person, label it "
                       "'blocked' with a note; if it needs a one-way-door decision, record a Q-### and label it "
                       "'needs-decision'.")}


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        result = decide(payload if isinstance(payload, dict) else {})
    except Exception:  # noqa: BLE001 - a helper hook must never break the session
        result = None
    if result:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
