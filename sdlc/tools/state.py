#!/usr/bin/env python3
"""Manage the factory project state in .sdlc/state.json (stdlib only)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

from events import emit_event

ROOT = Path(__file__).resolve().parents[2]
SDLC_DIR = ROOT / ".sdlc"
STATE = SDLC_DIR / "state.json"

PHASES = [
    "intake", "discovery", "requirements", "use-cases", "architecture", "ux",
    "implementation", "verification", "documentation", "acceptance", "deployment",
]
GATES = {"G1": "ux", "G2": "acceptance", "G3": "deployment"}
GATE_STATUSES = ["pending", "approved", "approved-with-changes", "rejected"]
PREFIXES = {"ASM": 3, "REQ": 3, "NFR": 3, "UC": 3, "ADR": 4, "RISK": 3, "CP": 3,
            "MTS": 3, "CR": 3, "BUG": 3, "Q": 3, "FB": 3}
CP_STATUSES = ["ready-for-review", "accepted", "rejected"]


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def load() -> dict:
    if not STATE.exists():
        sys.exit(f"error: {STATE.relative_to(ROOT)} not found; run: python sdlc/tools/state.py init --name <app> --client <client>")
    return json.loads(STATE.read_text(encoding="utf-8"))


def save(state: dict) -> None:
    state["updated"] = now()
    validate(state)
    STATE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def validate(state: dict) -> None:
    errors = []
    if state.get("phase") not in PHASES:
        errors.append(f"unknown phase: {state.get('phase')}")
    for gate, info in state.get("gates", {}).items():
        if gate not in GATES or info.get("status") not in GATE_STATUSES:
            errors.append(f"invalid gate entry: {gate}")
    for prefix in state.get("next_ids", {}):
        if prefix not in PREFIXES:
            errors.append(f"unknown ID prefix: {prefix}")
    for cp in state.get("checkpoints", []):
        if cp.get("status") not in CP_STATUSES:
            errors.append(f"invalid checkpoint status: {cp}")
    if errors:
        sys.exit("state invalid:\n  " + "\n  ".join(errors))


def cmd_init(a: argparse.Namespace) -> None:
    if STATE.exists() and not a.force:
        sys.exit("state already exists; use --force to overwrite")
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
    if not a.skip_backlog:
        setup = subprocess.run([sys.executable, str(Path(__file__).with_name("backlog_setup.py")), "setup",
                                "--name", a.name], cwd=ROOT, check=False)
        if setup.returncode != 0:
            sys.exit("error: Backlog.md setup failed; the factory keeps its task board in backlog/")
    save(state)
    pending = SDLC_DIR / "decisions-pending.md"
    if not pending.exists():
        pending.write_text("# Decisions waiting for a human\n\nFormat: sdlc/standards/decisions.md\n", encoding="utf-8")
    print(f"initialized {STATE.relative_to(ROOT)}")


def cmd_status(_: argparse.Namespace) -> None:
    s = load()
    p = s["project"]
    print(f"Project: {p['name']} ({p['client']}) | docs language: {p['docs_language']} | mode: {s['mode']}")
    print(f"Phase:   {s['phase']}")
    print("Phases:  " + ", ".join(f"{k}={v['status']}" for k, v in s["phases"].items()))
    print("Gates:   " + ", ".join(f"{k}={v['status']}" for k, v in s["gates"].items()))
    open_cps = [c["id"] for c in s["checkpoints"] if c["status"] == "ready-for-review"]
    print(f"Checkpoints awaiting review: {', '.join(open_cps) or 'none'}")
    for i, b in enumerate(s["blockers"]):
        print(f"Blocker [{i}]: {b['text']} (since {b['since']})")


def cmd_set_phase(a: argparse.Namespace) -> None:
    s = load()
    target = PHASES.index(a.phase)
    for gate, after in GATES.items():
        if target > PHASES.index(after) and s["gates"][gate]["status"] not in ("approved", "approved-with-changes"):
            sys.exit(f"cannot enter '{a.phase}': gate {gate} (after '{after}') is {s['gates'][gate]['status']}")
    previous = s["phase"]
    s["phase"] = a.phase
    entry = s["phases"][a.phase]
    if entry["status"] != "done":
        entry.update(status="in-progress", started=entry.get("started", now()))
    save(s)
    emit_event("phase.change", phase=a.phase, note=f"{previous} -> {a.phase}")
    print(f"phase -> {a.phase}")


def cmd_complete_phase(a: argparse.Namespace) -> None:
    s = load()
    s["phases"][a.phase].update(status="done", finished=now())
    save(s)
    print(f"phase {a.phase} done")


def cmd_next_id(a: argparse.Namespace) -> None:
    s = load()
    prefix = a.prefix.upper()
    if prefix not in PREFIXES:
        sys.exit(f"unknown prefix {prefix}; allowed: {', '.join(PREFIXES)}")
    n = s["next_ids"].get(prefix, 1)
    s["next_ids"][prefix] = n + 1
    save(s)
    print(f"{prefix}-{n:0{PREFIXES[prefix]}d}")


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


def cmd_gate(a: argparse.Namespace) -> None:
    s = load()
    s["gates"][a.gate] = {"status": a.status, "by": a.by, "date": now(), "notes": a.notes}
    save(s)
    emit_event("gate.decided", ids=[a.gate], by=a.by, note=a.status)
    print(f"gate {a.gate} -> {a.status}")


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
    sp.add_argument("--force", action="store_true")
    sp.add_argument("--skip-backlog", action="store_true", help="tests only: do not set up Backlog.md")
    sp.set_defaults(fn=cmd_init)

    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("validate").set_defaults(fn=cmd_validate)

    sp = sub.add_parser("set-phase")
    sp.add_argument("phase", choices=PHASES)
    sp.set_defaults(fn=cmd_set_phase)

    sp = sub.add_parser("complete-phase")
    sp.add_argument("phase", choices=PHASES)
    sp.set_defaults(fn=cmd_complete_phase)

    sp = sub.add_parser("next-id")
    sp.add_argument("prefix")
    sp.set_defaults(fn=cmd_next_id)

    sp = sub.add_parser("project", help="update project settings")
    sp.add_argument("--docs-language")
    sp.add_argument("--app-types", help="comma-separated: web,mobile,desktop,api,cli,worker")
    sp.add_argument("--mode", choices=["auto", "supervised"])
    sp.set_defaults(fn=cmd_project)

    sp = sub.add_parser("gate")
    sp.add_argument("gate", choices=list(GATES))
    sp.add_argument("status", choices=GATE_STATUSES)
    sp.add_argument("--by", required=True, help="name of the approving person")
    sp.add_argument("--notes", default="")
    sp.set_defaults(fn=cmd_gate)

    sp = sub.add_parser("checkpoint")
    sp.add_argument("action", choices=["add", "set"])
    sp.add_argument("id")
    sp.add_argument("--title")
    sp.add_argument("--covers", help="comma-separated IDs, e.g. UC-001,UC-002")
    sp.add_argument("--status", choices=CP_STATUSES)
    sp.add_argument("--notes")
    sp.set_defaults(fn=cmd_checkpoint)

    sp = sub.add_parser("blocker")
    sp.add_argument("action", choices=["add", "clear"])
    sp.add_argument("text", help="blocker text (add) or index (clear)")
    sp.set_defaults(fn=cmd_blocker)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
