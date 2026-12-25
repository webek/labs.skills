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
  - nothing open remains (tasks waiting for a person carry the `blocked` label);
  - the open tasks have a spec in tasks/<ID>.yaml and are In Progress (runner.py or a subagent executes them); a
    spec that is still To Do counts as open work;
  - this session finished its work item: `handoff.py next "<step>"` saved the next step for a fresh session. The
    stop that ends the session spends that note, so one note never ends two sessions. A runner session and a
    duplicate hook call (events.duplicate_hook) end without spending it; so do supervised mode and a missing
    state.json, unless the session already continues after a Stop hook (stop_hook_active);
  - it already sent this session back MAX_CONTINUATIONS times (a fresh session is cheaper than a long one;
    counted per session_id or sessionId, not applied when the payload has neither), or it cannot save that count;
  - the session is a runner task session (SDLC_RUNNER_TASK).
Answers that people handed over in the dashboard (questions.py pending) always send the session back first,
also at a gate, so they are applied before the session stops.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backlog_setup import GATE_AFTER, read_tasks  # noqa: E402
from questions import ID, pending  # noqa: E402
from paths import SDLC_DIR, TREE  # noqa: E402
from events import duplicate_hook  # noqa: E402
from handoff import take_finished  # noqa: E402

OPEN = {"To Do", "In Progress"}
WAITING_LABELS = {"blocked", "needs-decision"}
# Each forced continuation re-reads the whole, growing conversation; past this many the session should end
# and the next one (or the runner) starts with a fresh context.
MAX_CONTINUATIONS = 3
COUNTER = SDLC_DIR / "usage" / "stop-continuations.json"


def has_spec(task_id: str) -> bool:
    """Tasks with a spec in tasks/<ID>.yaml are executed in fresh sessions (runner.py or a subagent)."""
    return (TREE / "tasks" / f"{task_id}.yaml").exists()


def open_tasks(phase: str, unattended: bool = False) -> list[dict]:
    """Unblocked work of the phase. A spec that is In Progress is somebody else's run and does not keep this
    session; unattended (autopilot) it counts, because nobody looks after a run that died."""
    return [t for t in read_tasks(TREE) if f"phase:{phase}" in t["labels"] and t["status"] in OPEN
            and not WAITING_LABELS & set(t["labels"])
            and (unattended or t["status"] == "To Do" or not has_spec(t["id"]))]


def continuations(session: str) -> int:
    """Count this hook's continuations per session (kept for the last 20 sessions). A count that cannot be saved is over
    the limit: it would be 1 at every stop, and the session would never end."""
    try:
        data = json.loads(COUNTER.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    count = int(data.pop(session, 0)) + 1
    data[session] = count
    data = dict(list(data.items())[-20:])
    try:
        COUNTER.parent.mkdir(parents=True, exist_ok=True)
        COUNTER.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        return MAX_CONTINUATIONS + 1
    return count


def decide(payload: dict) -> dict | None:
    if os.environ.get("SDLC_RUNNER_TASK"):
        return None  # a runner session owns one task and ends when it is done; the note is not its own
    if payload.get("stop_hook_active"):
        take_finished()  # sent back, saved its next step, ends now
        return None
    try:
        state = json.loads((SDLC_DIR / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if state.get("mode") == "supervised":
        return None
    answers = pending()
    if any(ID.match(str(a.get("id", ""))) for a in answers):
        ids = ", ".join([a["id"] for a in answers if ID.match(str(a.get("id", "")))][:10])  # never free text
        return {"decision": "block",
                "reason": (f"People handed over answers to {ids} in the dashboard. Run "
                           "`python sdlc/tools/questions.py pending`, apply each answer (Q-###: as in the "
                           "orchestrator's Orient step; IQ-n.m: record it in docs/00-discovery/interview.md), then "
                           "`python sdlc/tools/questions.py applied <IDs>` and continue.")}
    phase = state.get("phase", "")
    finished = take_finished()  # also spent when the session ends at a gate or without open tasks
    gate = GATE_AFTER.get(phase)
    if gate and state.get("gates", {}).get(gate, {}).get("status") == "pending" \
            and (TREE / "docs" / "gates" / f"{gate}-report.md").exists():
        return None
    tasks = open_tasks(phase)
    if not tasks or finished:
        return None
    session = str(payload.get("session_id") or payload.get("sessionId") or "")[:36]
    # Without a session id every session would share one counter, so the cap would stop unrelated sessions.
    if session and continuations(session) > MAX_CONTINUATIONS:
        return None
    listed = ", ".join(f"{t['id']} ({t['status']})" for t in tasks[:8]) + (" …" if len(tasks) > 8 else "")
    return {"decision": "block",
            "reason": (f"Phase '{phase}' still has {len(tasks)} open task(s) without the 'blocked' label: {listed}. "
                       "Finish the current work item (AGENTS.md, Operating mode). When it is finished, save the next "
                       "step with `python sdlc/tools/handoff.py next \"<step>\"` and end the turn: a fresh session "
                       "takes it. If a task waits for a person, label it "
                       "'blocked' with a note; if it needs a one-way-door decision, record a Q-### and label it "
                       "'needs-decision'.")}


def main() -> None:
    try:
        # UTF-8 with a leading byte order mark dropped: Windows PowerShell 5.1 can put one first (hook.ps1)
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}")
        payload = payload if isinstance(payload, dict) else {}
        result = None if duplicate_hook(payload) else decide(payload)  # Copilot runs .github/hooks/sdlc.json too
    except Exception:  # noqa: BLE001 - a helper hook must never break the session
        result = None
    if result:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
