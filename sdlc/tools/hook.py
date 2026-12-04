#!/usr/bin/env python3
"""Runs a factory hook with Python alone, for platforms whose hook shell is not always POSIX sh.

Factory Droid runs hook commands with cmd.exe on Windows and sh elsewhere, so its generated hooks
(.factory/hooks.json, sync_adapters.py) start this file through `python -P -c` instead of hook.sh. Every hook
script starts with -P (Python 3.11+), so a module planted next to it or in the working directory never replaces
the standard library.
Same contract as hook.sh:
  hook.py guard [--only-write <prefix>...]   PreToolUse: fails CLOSED (exit 2)
  hook.py events | stop | prompt | usage     fail OPEN, never block the agent
"""
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = {"guard": ("guard_command.py", None), "events": ("events.py", ["hook"]), "stop": ("stop_check.py", None),
           "prompt": ("human_input.py", None), "usage": ("usage.py", ["hook"])}


def main(argv: list) -> int:
    kind, rest = (argv[0] if argv else ""), argv[1:]
    if kind not in SCRIPTS:
        print(f"hook.py: unknown hook {kind!r}", file=sys.stderr)
        return 0
    if sys.version_info < (3, 11):
        if kind != "guard":
            return 0
        print("Blocked by factory guard: Python 3.11+ not found, so the command cannot be checked.", file=sys.stderr)
        return 2
    payload = sys.stdin.buffer.read()
    if kind == "guard" and not payload.strip():
        # The generated Factory command falls through to the next interpreter when the guard blocks (exit 2);
        # that one finds stdin already read. Stay blocked without suggesting the hook is broken.
        print("Blocked by factory guard (see the reason above).", file=sys.stderr)
        return 2
    script, fixed = SCRIPTS[kind]
    cmd = [sys.executable, "-P", str(Path(__file__).resolve().with_name(script)), *(rest if fixed is None else fixed)]
    try:
        # stdout (a decision as JSON) passes straight through to the platform.
        rc = subprocess.run(cmd, input=payload, env={**os.environ, "PYTHONUTF8": "1"}, check=False).returncode
    except OSError as e:
        print(f"hook.py: {e}", file=sys.stderr)
        rc = 1
    if kind != "guard" or rc == 0:
        return 0
    if rc != 2:
        print(f"Blocked by factory guard: the guard failed (exit {rc}).", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
