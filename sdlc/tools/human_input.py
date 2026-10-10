#!/usr/bin/env python3
"""Claude Code UserPromptSubmit hook: record decisions that a human typed in the chat.

Agents cannot record gate approvals themselves (the guard blocks `state.py gate ... approved`).
A decision is valid only when it comes from a person, so this hook reads the human's own message
and records what it finds, before the model sees the message:

  G1 approved                         -> state.py gate G1 approved --by <git user.name>
  G2 approved-with-changes: <list>    -> state.py gate G2 approved-with-changes --notes <list>
  G3 rejected: <reason>               -> state.py gate G3 rejected --notes <reason>
  CP-004 accepted | CP-004 rejected: <what>   -> state.py checkpoint set ...
  Q-003: A [, comment]                -> decision file for the orchestrator

Each decision also gets a file context/team/<date>-decision-<ID>.md (same format as the dashboard),
and a short confirmation is added to the conversation. Text after the first line of a gate decision
is kept as notes. Other platforms record decisions through the dashboard or these files.
"""
from __future__ import annotations

import datetime as dt
import getpass
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import SDLC_DIR, STATE_ROOT  # noqa: E402

TOOLS = Path(__file__).resolve().parent
GATE = re.compile(r"^\s*(G[1-3])\s+(approved-with-changes|approved|rejected)\b\s*:?\s*(.*)$", re.I)
CHECKPOINT = re.compile(r"^\s*(CP-\d{3})\s*:?\s+(accepted|rejected)\b\s*:?\s*(.*)$", re.I)
QUESTION = re.compile(r"^\s*(Q-\d{3})\s*:\s*(.+)$", re.I)


def author() -> str:
    try:
        name = subprocess.run(["git", "config", "user.name"], cwd=STATE_ROOT, capture_output=True, text=True,
                              timeout=5, check=False).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        name = ""
    return name or getpass.getuser()


def write_decision(key: str, title: str, lines: dict[str, str], notes: str, who: str) -> str:
    today = dt.date.today().isoformat()
    path = STATE_ROOT / "context" / "team" / f"{today}-decision-{key}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"- {k}: {v}\n" for k, v in lines.items())
    path.write_text(f"# Decision {key} — {title}\n\n{body}- By: {who}\n- Date: {today}\n- Source: chat message\n\n"
                    f"## Notes\n\n{notes.strip() or '—'}\n", encoding="utf-8")
    return path.relative_to(STATE_ROOT).as_posix()


def state_tool(*args: str) -> tuple[bool, str]:
    p = subprocess.run([sys.executable, str(TOOLS / "state.py"), *args], cwd=STATE_ROOT, capture_output=True,
                       text=True, encoding="utf-8", check=False)
    lines = (p.stdout + p.stderr).strip().splitlines()
    return p.returncode == 0, lines[-1] if lines else ""


def record(prompt: str) -> list[str]:
    if not (SDLC_DIR / "state.json").exists():
        return []
    lines = prompt.strip().splitlines()
    who = author()
    out: list[str] = []
    for i, line in enumerate(lines):
        m = GATE.match(line)
        if m:
            gate, status = m[1].upper(), m[2].lower()
            notes = "\n".join([m[3], *lines[i + 1:]]).strip()
            ok, msg = state_tool("gate", gate, status, f"--by={who}", f"--notes={notes}")
            if ok:
                path = write_decision(gate, f"gate {gate}", {"Status": status}, notes, who)
                out.append(f"recorded {gate} {status} by {who} ({path})")
            else:
                out.append(f"could not record {gate}: {msg}")
            break  # the rest of the message belongs to this decision
        m = CHECKPOINT.match(line)
        if m:
            cp, status = m[1].upper(), m[2].lower()
            ok, msg = state_tool("checkpoint", "set", cp, f"--status={status}", f"--notes={m[3]}")
            if ok:
                path = write_decision(cp, f"checkpoint {cp}", {"Status": status}, m[3], who)
                out.append(f"recorded {cp} {status} by {who} ({path})")
            else:
                out.append(f"could not record {cp}: {msg}")
            continue
        m = QUESTION.match(line)
        if m:
            qid = m[1].upper()
            path = write_decision(qid, qid, {"Answer": m[2].strip()}, "", who)
            out.append(f"recorded answer to {qid} by {who} ({path})")
    return out


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        results = record(str(payload.get("prompt", ""))) if isinstance(payload, dict) else []
    except Exception:  # noqa: BLE001 - never block the human's message
        results = []
    if results:
        print("Factory recorded human decisions from this message (do not record them again; "
              "continue with the outcome steps):\n- " + "\n- ".join(results))


if __name__ == "__main__":
    main()
