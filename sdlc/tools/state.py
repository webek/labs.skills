#!/usr/bin/env python3
"""Manage the factory project state in .sdlc/state.json (stdlib only).

The state lives in the main checkout (sdlc/tools/paths.py), also when a tool runs in a subagent's
worktree. Writes take a lock file and replace the file atomically, so parallel commands cannot
hand out the same ID twice.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from backlog_setup import read_tasks
from events import emit_event
from paths import SDLC_DIR, STATE_ROOT as ROOT

STATE = SDLC_DIR / "state.json"
LOCK = SDLC_DIR / ".state.lock"
REPAIR = "a person repairs it in .sdlc/state.json"

PHASES = [
    "intake", "discovery", "requirements", "use-cases", "architecture", "ux",
    "implementation", "verification", "documentation", "acceptance", "deployment",
]
GATES = {"G1": "ux", "G2": "acceptance", "G3": "deployment"}
GATE_STATUSES = ["pending", "approved", "approved-with-changes", "rejected"]
PREFIXES = {"ASM": 3, "REQ": 3, "NFR": 3, "UC": 3, "ADR": 4, "RISK": 3, "CP": 3,
            "MTS": 3, "CR": 3, "BUG": 3, "Q": 3, "FB": 3}
CP_STATUSES = ["ready-for-review", "accepted", "rejected"]
APPROVED = ("approved", "approved-with-changes")
REOPENED = "reopened"  # gate status that only enter() sets: closed, and its old report is not up for a decision
RELEASE_GATES = ("G2", "G3")  # decisions about one release; G1 is about the design, which a CR-### changes


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


@contextlib.contextmanager
def locked(timeout: float = 15.0) -> Iterator[None]:
    """Exclusive lock for read-modify-write; a lock older than 60 s is treated as stale."""
    SDLC_DIR.mkdir(exist_ok=True)
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - LOCK.stat().st_mtime > 60:
                    LOCK.unlink()
                    continue
            if time.monotonic() > deadline:
                sys.exit(f"error: {LOCK.name} is held by another command; try again")
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            LOCK.unlink()


def mutating(fn: Callable[[argparse.Namespace], None]) -> Callable[[argparse.Namespace], None]:
    def wrapper(a: argparse.Namespace) -> None:
        with locked():
            fn(a)
    return wrapper


def load() -> dict:
    if not STATE.exists():
        sys.exit(f"error: {STATE.relative_to(ROOT)} not found; run: python sdlc/tools/state.py init "
                 "--name <app> --client <client> --collaboration team|solo")
    state = json.loads(STATE.read_text(encoding="utf-8"))
    # an entry that is missing or empty was never decided or started: a gate stays closed
    for key, names, status in (("gates", GATES, "pending"), ("phases", PHASES, "not-started")):
        if not isinstance(state.get(key) or {}, dict):
            sys.exit(f"state invalid:\n  `{key}` is no object; {REPAIR}")
        entries = dict.fromkeys(names) | (state.get(key) or {})
        state[key] = {name: entry or {"status": status} for name, entry in entries.items()}
    return state


def save(state: dict) -> None:
    state["updated"] = now()
    validate(state)
    tmp = STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, STATE)


def validate(state: dict) -> None:
    errors = []
    if state.get("phase") not in PHASES:
        errors.append(f"unknown phase: {state.get('phase')}; a person sets `phase` in .sdlc/state.json to one of: "
                      + ", ".join(PHASES))
    for gate, info in state.get("gates", {}).items():
        if gate not in GATES or not isinstance(info, dict) or info.get("status") not in (*GATE_STATUSES, REOPENED):
            errors.append(f"invalid gate entry: {gate}; {REPAIR}")
    errors += [f"invalid phase entry: {phase}; {REPAIR}" for phase, info in state.get("phases", {}).items()
               if not isinstance(info, dict) or "status" not in info]
    for prefix in state.get("next_ids", {}):
        if prefix not in PREFIXES:
            errors.append(f"unknown ID prefix: {prefix}")
    for cp in state.get("checkpoints", []):
        if cp.get("status") not in CP_STATUSES:
            errors.append(f"invalid checkpoint status: {cp}")
    if errors:
        sys.exit("state invalid:\n  " + "\n  ".join(errors))


def reached(state: dict, phase: str) -> bool:
    return state.get("phase") in PHASES and PHASES.index(state["phase"]) >= PHASES.index(phase)


def unfinished(phase: str) -> list[str]:
    """Tasks that keep a phase from being complete. In Review counts only in implementation (its Definition of Done
    needs the merge); in other phases the next one is stacked while a person reviews (sdlc/process.md). The board of
    the main checkout counts, like the state: a linked worktree has an old copy."""
    finished = {"Done"} if phase == "implementation" else {"Done", "In Review"}
    own = re.compile(rf"Phase {PHASES.index(phase):02d}\b")  # the phase task: its PR merges after the phase is complete
    return [f"{t['id']} ({t['status']}" + (", spec)" if (ROOT / "tasks" / f"{t['id']}.yaml").exists() else ")")
            for t in read_tasks(ROOT)
            if f"phase:{phase}" in t["labels"] and t["status"] not in finished and not own.match(t["title"])]


def blocking_gate(state: dict, passed: int) -> str | None:
    """The first gate after one of the first `passed` phases that is not approved; None when the way is free."""
    return next((g for g, after in GATES.items()
                 if PHASES.index(after) < passed and state["gates"][g]["status"] not in APPROVED), None)


def set_gate(state: dict, gate: str, entry: dict) -> None:
    """Replace the entry of a gate. A decision that it held stays in the list `earlier`."""
    old = state["gates"][gate] if isinstance(state["gates"][gate], dict) else {}
    earlier = old.pop("earlier", []) + ([old] if old.get("status") in (*APPROVED, "rejected") else [])
    state["gates"][gate] = {**entry, "earlier": earlier} if earlier else entry


def enter(state: dict, phase: str) -> None:
    """Make `phase` the current one and log the change. A released project that leaves deployment starts a new release,
    so its release gates open again, once; a project that left before this rule existed gets it here too. Rework opens
    a finished phase again: the project goes back to it, or its gate was rejected or opened again."""
    previous, state["phase"] = state["phase"], phase
    released = state["phases"]["deployment"]["status"] == "done" and state["gates"]["G3"]["status"] != REOPENED
    if released and (previous, phase) != ("deployment", "deployment"):
        for gate in RELEASE_GATES:
            set_gate(state, gate, {"status": REOPENED, "date": now()})
        print(f"a new release: gates {' and '.join(RELEASE_GATES)} are open again; a person decides both")
    entry = state["phases"][phase]
    redo = any(after == phase and state["gates"][g]["status"] in ("rejected", REOPENED) for g, after in GATES.items())
    if entry["status"] != "done" or redo or PHASES.index(phase) < PHASES.index(previous):
        entry.update(status="in-progress", started=entry.get("started", now()))
    save(state)
    if previous != phase:
        emit_event("phase.change", phase=phase, note=f"{previous} -> {phase}")
    print(f"phase -> {phase}")


def collaboration() -> str:
    try:
        return json.loads((SDLC_DIR / "flow.json").read_text(encoding="utf-8")).get("collaboration", "?")
    except (OSError, ValueError):
        return "solo (default)"


@mutating
def cmd_init(a: argparse.Namespace) -> None:
    if STATE.exists():  # it holds the decisions of people, so no option replaces it
        sys.exit("state already exists; to start over, a person deletes .sdlc/state.json first")
    SDLC_DIR.mkdir(exist_ok=True)
    state = {
        "schema": 1,
        "project": {"name": a.name, "client": a.client, "docs_language": a.lang,
                    "app_types": [], "created": now()},
        "mode": "auto",
        "phase": "intake",
        "phases": {p: {"status": "not-started"} for p in PHASES},
        "gates": {g: {"status": "pending"} for g in GATES},
        "next_ids": {p: 1 for p in PREFIXES},
        "checkpoints": [],
        "blockers": [],
    }
    state["phases"]["intake"] = {"status": "in-progress", "started": now()}
    flow = subprocess.run([sys.executable, str(Path(__file__).with_name("flow.py")), "init",
                           "--collaboration", a.collaboration], cwd=ROOT, capture_output=True, text=True, check=False)
    if flow.returncode != 0:
        if "already exists" not in flow.stderr + flow.stdout:
            sys.exit(f"error: {(flow.stderr or flow.stdout).strip()}")
        if collaboration() != a.collaboration:
            sys.exit(f"error: .sdlc/flow.json already sets collaboration '{collaboration()}', not "
                     f"'{a.collaboration}'; a human changes it with: python sdlc/tools/flow.py set "
                     f"--collaboration {a.collaboration}")
    if not a.skip_backlog:
        setup = subprocess.run([sys.executable, str(Path(__file__).with_name("backlog_setup.py")), "setup",
                                "--name", a.name], cwd=ROOT, check=False)
        if setup.returncode != 0:
            sys.exit("error: Backlog.md setup failed; the factory keeps its task board in backlog/")
    save(state)
    pending = SDLC_DIR / "decisions-pending.md"
    if not pending.exists():
        pending.write_text("# Decisions waiting for a human\n\nFormat: sdlc/standards/decisions.md\n", encoding="utf-8")
    print(f"initialized {STATE.relative_to(ROOT)} (collaboration: {collaboration()})")


def cmd_status(_: argparse.Namespace) -> None:
    s = load()
    p = s["project"]
    print(f"Project: {p['name']} ({p['client']}) | docs language: {p['docs_language']} | mode: {s['mode']} "
          f"| collaboration: {collaboration()}")
    print(f"Phase:   {s.get('phase')}")
    for title, key in (("Phases:  ", "phases"), ("Gates:   ", "gates")):
        print(title + ", ".join(f"{name}={entry.get('status', 'invalid') if isinstance(entry, dict) else 'invalid'}"
                                for name, entry in s[key].items()))
    open_cps = [c["id"] for c in s["checkpoints"] if c["status"] == "ready-for-review"]
    print(f"Checkpoints awaiting review: {', '.join(open_cps) or 'none'}")
    for i, b in enumerate(s["blockers"]):
        print(f"Blocker [{i}]: {b['text']} (since {b['since']})")


@mutating
def cmd_set_phase(a: argparse.Namespace) -> None:
    s = load()
    validate(s)
    gate = blocking_gate(s, PHASES.index(a.phase))
    if gate:
        sys.exit(f"cannot enter '{a.phase}': gate {gate} (after '{GATES[gate]}') is {s['gates'][gate]['status']}")
    passed = PHASES[PHASES.index(s["phase"]):PHASES.index(a.phase)]  # empty when the project goes back
    left = [p for p in passed if s["phases"][p]["status"] != "done"]
    if left:
        sys.exit(f"cannot enter '{a.phase}': not complete: {', '.join(left)}. Run state.py complete-phase {s['phase']}; "
                 "it enters the next phase by itself")
    enter(s, a.phase)


@mutating
def cmd_complete_phase(a: argparse.Namespace) -> None:
    s = load()
    validate(s)
    if not reached(s, a.phase):
        sys.exit(f"cannot complete '{a.phase}': the project is in '{s['phase']}'")
    tasks = unfinished(a.phase)
    if tasks:
        sys.exit(f"cannot complete '{a.phase}': {len(tasks)} task(s) are not finished: {', '.join(tasks[:10])}"
                 + (f" and {len(tasks) - 10} more" if len(tasks) > 10 else "")
                 + ". Finish them, or give a task that belongs to a later phase the label of that phase.")
    passed = PHASES.index(a.phase) + 1
    gate = blocking_gate(s, passed)
    if gate and passed == len(PHASES):  # the last phase is done when the release is approved and verified
        sys.exit(f"cannot complete '{a.phase}': gate {gate} is {s['gates'][gate]['status']} (sdlc-gate-review); "
                 "a person decides, then the release is verified (sdlc-deployment)")
    s["phases"][a.phase].update(status="done", finished=now())
    save(s)
    print(f"phase {a.phase} done")
    if gate:
        print(f"next: gate {gate} is {s['gates'][gate]['status']} (sdlc-gate-review); a person decides")
    elif passed == len(PHASES):
        print("next: the project is released; defects and patch releases go through sdlc-maintenance")
    elif a.phase == s["phase"]:
        enter(s, PHASES[passed])


@mutating
def cmd_next_id(a: argparse.Namespace) -> None:
    s = load()
    prefix = a.prefix.upper()
    if prefix not in PREFIXES:
        sys.exit(f"unknown prefix {prefix}; allowed: {', '.join(PREFIXES)}")
    first = s["next_ids"].get(prefix, 1)
    s["next_ids"][prefix] = first + a.count
    save(s)
    for n in range(first, first + a.count):
        print(f"{prefix}-{n:0{PREFIXES[prefix]}d}")


@mutating
def cmd_project(a: argparse.Namespace) -> None:
    s = load()
    if a.docs_language:
        s["project"]["docs_language"] = a.docs_language
    if a.app_types:
        s["project"]["app_types"] = [t.strip() for t in a.app_types.split(",") if t.strip()]
    if a.mode:
        s["mode"] = a.mode
    save(s)
    print(json.dumps(s["project"], ensure_ascii=False))


@mutating
def cmd_gate(a: argparse.Namespace) -> None:
    s = load()
    old = s["gates"][a.gate]
    reopened = isinstance(old, dict) and old.get("status") == REOPENED  # its new report comes in its phase
    if (reopened or a.status != "pending") and not reached(s, GATES[a.gate]):
        hint = "; it is open again: write its new report in that phase, then set it to pending" if reopened else ""
        sys.exit(f"cannot decide {a.gate}: it follows '{GATES[a.gate]}' and the project is in '{s.get('phase')}'"
                 + (hint if s.get("phase") in PHASES else "; `state.py validate` says what a person has to repair"))
    set_gate(s, a.gate, {"status": a.status, "by": a.by, "date": now(), "notes": a.notes})
    save(s)
    if a.status != "pending":  # a ready package is reported with its report path (sdlc-gate-review)
        emit_event("gate.decided", ids=[a.gate], by=a.by, note=a.status)
    print(f"gate {a.gate} -> {a.status}")


@mutating
def cmd_checkpoint(a: argparse.Namespace) -> None:
    s = load()
    cps = {c["id"]: c for c in s["checkpoints"]}
    if a.action == "add":
        if a.id in cps:
            sys.exit(f"{a.id} already exists")
        s["checkpoints"].append({"id": a.id, "title": a.title or "", "covers": a.covers or "",
                                 "status": "ready-for-review", "created": now()})
    else:
        if a.id not in cps:
            sys.exit(f"{a.id} not found")
        cps[a.id].update(status=a.status or "ready-for-review", reviewed=now(), notes=a.notes or "")
    save(s)
    emit_event("checkpoint.ready" if a.action == "add" else "checkpoint.reviewed",
               ids=[a.id] + [c.strip() for c in (a.covers or "").split(",") if c.strip()],
               note=a.title if a.action == "add" else a.status)
    print(f"{a.id} {a.action} ok")


@mutating
def cmd_blocker(a: argparse.Namespace) -> None:
    s = load()
    if a.action == "add":
        s["blockers"].append({"text": a.text, "since": now()})
    else:
        try:
            s["blockers"].pop(int(a.text))
        except (ValueError, IndexError):
            sys.exit("clear expects the blocker index shown by 'status'")
    save(s)
    print(f"blocker {a.action} ok")


def cmd_validate(_: argparse.Namespace) -> None:
    validate(load())
    print("state ok")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("init", help="create .sdlc/state.json")
    sp.add_argument("--name", required=True)
    sp.add_argument("--client", required=True)
    sp.add_argument("--lang", default="en", help="client documentation language (ISO 639-1)")
    sp.add_argument("--collaboration", required=True, choices=["team", "solo"],
                    help="team: a different person reviews and approves; solo: you approve yourself "
                         "(sdlc/standards/git.md). Ask the human; never assume.")
    sp.add_argument("--skip-backlog", action="store_true", help="tests only: do not set up Backlog.md")
    sp.set_defaults(fn=cmd_init)

    sub.add_parser("status", help="phase, gates, checkpoints, blockers, collaboration").set_defaults(fn=cmd_status)
    sub.add_parser("validate", help="check state.json against the schema (CI)").set_defaults(fn=cmd_validate)

    sp = sub.add_parser("set-phase", help="enter a phase (refused past an unapproved gate or an unfinished phase)")
    sp.add_argument("phase", choices=PHASES)
    sp.set_defaults(fn=cmd_set_phase)

    sp = sub.add_parser("complete-phase", help="mark a finished phase done and enter the next one")
    sp.add_argument("phase", choices=PHASES)
    sp.set_defaults(fn=cmd_complete_phase)

    sp = sub.add_parser("next-id", help="allocate the next factory ID, e.g. UC -> UC-007")
    sp.add_argument("prefix")
    sp.add_argument("--count", type=int, default=1, help="allocate a block of IDs (one per line)")
    sp.set_defaults(fn=cmd_next_id)

    sp = sub.add_parser("project", help="update project settings")
    sp.add_argument("--docs-language")
    sp.add_argument("--app-types", help="comma-separated: web,mobile,desktop,api,cli,worker")
    sp.add_argument("--mode", choices=["auto", "supervised"],
                    help="supervised: the Stop hook never forces the session to continue")
    sp.set_defaults(fn=cmd_project)

    sp = sub.add_parser("gate", help="pending: package ready; other statuses are recorded for humans only")
    sp.add_argument("gate", choices=list(GATES))
    sp.add_argument("status", choices=GATE_STATUSES)
    sp.add_argument("--by", required=True, help="name of the approving person")
    sp.add_argument("--notes", default="")
    sp.set_defaults(fn=cmd_gate)

    sp = sub.add_parser("checkpoint", help="add a CP-### or record its review")
    sp.add_argument("action", choices=["add", "set"])
    sp.add_argument("id")
    sp.add_argument("--title")
    sp.add_argument("--covers", help="comma-separated IDs, e.g. UC-001,UC-002")
    sp.add_argument("--status", choices=CP_STATUSES)
    sp.add_argument("--notes")
    sp.set_defaults(fn=cmd_checkpoint)

    sp = sub.add_parser("blocker", help="add a blocker or clear one by index")
    sp.add_argument("action", choices=["add", "clear"])
    sp.add_argument("text", help="blocker text (add) or index (clear)")
    sp.set_defaults(fn=cmd_blocker)

    args = p.parse_args()
    if args.cmd == "next-id" and args.count < 1:
        sys.exit("--count must be at least 1")
    args.fn(args)


if __name__ == "__main__":
    main()
