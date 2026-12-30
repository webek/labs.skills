#!/usr/bin/env python3
"""Set up and check Backlog.md (task board) with the factory standard (stdlib only).

  backlog_setup.py setup --name "<project>"   backlog init + standard config + phase milestones
  backlog_setup.py check                      config matches the standard (statuses, labels, DoD...)
  backlog_setup.py config                     print the standard config (YAML)
  backlog_setup.py version                    installed CLI version against the tested one

Conventions: sdlc/standards/backlog.md. Requires the CLI: npm i -g backlog.md@<TESTED_VERSION>
`backlog init` runs with --agent-instructions none: the task rules live in
sdlc/standards/backlog.md and `backlog instructions ...`, so AGENTS.md stays small.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKLOG = ROOT / "backlog"
CONFIG = BACKLOG / "config.yml"
TESTED_VERSION = "1.50.1"
MIN_VERSION = (1, 50, 0)
INSTALL_HINT = f"install Backlog.md: npm i -g backlog.md@{TESTED_VERSION}"

PHASES = ["intake", "discovery", "requirements", "use-cases", "architecture", "ux",
          "implementation", "verification", "documentation", "acceptance", "deployment"]
GATE_AFTER = {"ux": "G1", "acceptance": "G2", "deployment": "G3"}
ROLES = ["orchestrator", "business-analyst", "solution-architect", "ux-designer", "developer",
         "code-reviewer", "qa-engineer", "security-auditor", "technical-writer", "devops-engineer"]
STATUSES = ["To Do", "In Progress", "In Review", "Done"]
PRIORITIES = ["Critical", "High", "Medium", "Low"]
TYPES = ["feature", "bug", "change-request", "feedback", "docs", "test", "infra", "security", "spike", "chore"]
LABELS = ([f"phase:{p}" for p in PHASES] + [f"role:{r}" for r in ROLES]
          + ["source:agent", "source:human", "source:client", "blocked", "needs-decision", "checkpoint"])
DEFINITION_OF_DONE = [
    "All acceptance criteria checked",
    "Automated tests added or updated and passing (./run.sh test); n/a only for docs-only tasks",
    "Lint and type checks pass (./run.sh lint)",
    "python sdlc/tools/trace_check.py passes for the current phase",
    "Affected documents updated (docs/, ADR for decisions, user guide for behavior)",
    "Reviewed by a different role; request-changes findings resolved",
    "Branch, commits, and PR follow sdlc/standards/git.md",
    "Final summary lists changed files, IDs, and follow-ups",
]


def milestone_title(phase: str) -> str:
    gate = f" + {GATE_AFTER[phase]}" if phase in GATE_AFTER else ""
    return f"{PHASES.index(phase):02d} {phase}{gate}"


def backlog_cmd() -> str | None:
    return shutil.which("backlog")


def version() -> tuple[int, ...] | None:
    exe = backlog_cmd()
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out)
    return tuple(int(x) for x in m.groups()) if m else None


def require_version() -> None:
    found = version()
    if found is None:
        sys.exit(f"error: Backlog.md CLI not found; {INSTALL_HINT}")
    if found < MIN_VERSION:
        sys.exit(f"error: Backlog.md {'.'.join(map(str, found))} is older than "
                 f"{'.'.join(map(str, MIN_VERSION))}; {INSTALL_HINT}")


BLOCK_SCALAR = re.compile(r"^([|>])([+-]?)\d?\s*(?:#.*)?$")


def block_scalar(style: str, chomp: str, lines: list[str]) -> str:
    """Value of a YAML literal (|) or folded (>) block scalar. Keep (+) keeps the trailing line breaks; strip (-)
    and clip drop them, since a frontmatter value (a title) is used as one piece of text."""
    indent = min((len(line) - len(line.lstrip()) for line in lines if line.strip()), default=0)
    body = [line[indent:] if line.strip() else "" for line in lines]
    if style == "|":
        value = "\n".join(body)
    else:
        value, previous = "", None
        for line in body:
            if previous is None:
                value = line
            elif line == "":
                value += "\n"
            elif previous == "" or line.startswith(" ") or previous.startswith(" "):
                value += line
            else:
                value += " " + line
            previous = line
    return value + "\n" if chomp == "+" else value.rstrip("\n")


def frontmatter(text: str) -> dict:
    """Minimal YAML frontmatter reader for Backlog.md task files (scalars, block scalars, and string lists)."""
    meta: dict = {}
    if not text.startswith("---"):
        return meta
    key = None
    lines = text.split("\n---", 2)[0].splitlines()[1:]
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        block = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        scalar = BLOCK_SCALAR.match(block[2].strip()) if block else None
        if block and scalar:
            body = []
            while i < len(lines) and (not lines[i].strip() or lines[i][:1] in (" ", "\t")):
                body.append(lines[i])
                i += 1
            key = block[1]
            meta[key] = block_scalar(scalar[1], scalar[2], body)
            continue
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item and key:
            if not isinstance(meta.get(key), list):
                meta[key] = []
            meta[key].append(item[1].strip().strip("'\""))
            continue
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if not m:
            continue
        key, raw = m[1], m[2].strip()
        if raw.startswith("[") and raw.endswith("]"):
            meta[key] = [v.strip().strip("'\"") for v in raw[1:-1].split(",") if v.strip()]
        else:
            meta[key] = raw.strip("'\"")
    return meta


def read_tasks(root: Path = ROOT) -> list[dict]:
    """Task files of the board: id, title, status, labels, the `Covers:` line, and the file path."""
    tasks = []
    for folder in ("tasks", "completed"):
        for path in sorted((root / "backlog" / folder).glob("*.md")):
            text = path.read_text(encoding="utf-8-sig")  # an editor may have put a byte order mark first
            meta = frontmatter(text)
            if not meta.get("id"):
                continue
            covers = re.search(r"^\s*(?:[-*]\s+)?\**Covers\**\s*:\s*(.*)$", text, re.M)
            labels = meta.get("labels") or []
            tasks.append({"id": str(meta["id"]).upper(), "title": meta.get("title", path.stem),
                          "status": "Done" if folder == "completed" else meta.get("status", "To Do"),
                          "labels": labels if isinstance(labels, list) else [labels],
                          "covers": covers[1].strip() if covers else "", "file": path})
    return tasks


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    exe = backlog_cmd()
    if not exe:
        sys.exit(f"error: Backlog.md CLI not found; {INSTALL_HINT}")
    return subprocess.run([exe, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=check)


def has_remote() -> bool:
    try:
        out = subprocess.run(["git", "remote"], cwd=ROOT, capture_output=True, text=True, check=False).stdout
    except OSError:
        return False
    return bool(out.strip())


def standard_config(name: str, remote: bool) -> dict:
    return {
        "project_name": name, "default_status": STATUSES[0], "statuses": STATUSES,
        "priorities": PRIORITIES, "types": TYPES, "labels": LABELS,
        "definition_of_done": DEFINITION_OF_DONE, "date_format": "yyyy-mm-dd hh:mm",
        "max_column_width": 24, "auto_open_browser": False, "default_port": 6420,
        "remote_operations": remote, "auto_commit": False, "filesystem_only": False,
        "zero_padded_ids": 3, "bypass_git_hooks": False, "check_active_branches": True,
        "active_branch_days": 30, "task_prefix": "task",
    }


def to_yaml(cfg: dict) -> str:
    return "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in cfg.items())


def read_config() -> dict:
    cfg: dict = {}
    for line in CONFIG.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([a-z_]+):\s*(.*)$", line)
        if not m:
            continue
        raw = m[2].strip()
        try:
            cfg[m[1]] = json.loads(raw)
        except ValueError:
            cfg[m[1]] = raw.strip("'\"")
    return cfg


def cmd_setup(a: argparse.Namespace) -> None:
    require_version()
    if not CONFIG.exists():
        run("init", a.name, "--defaults", "--integration-mode", "cli", "--agent-instructions", "none",
            "--backlog-dir", "backlog", "--config-location", "folder", "--task-prefix", "task")
    current = read_config()
    cfg = standard_config(current.get("project_name") or a.name, has_remote())
    cfg["task_prefix"] = current.get("task_prefix", "task")
    CONFIG.write_text(to_yaml(cfg), encoding="utf-8")
    existing = run("milestone", "list", "--plain", check=False).stdout
    for phase in PHASES[1:]:
        title = milestone_title(phase)
        if title not in existing:
            run("milestone", "add", title, "--description", f"Factory phase '{phase}' (sdlc/process.md)")
    print(f"backlog ready: {CONFIG.relative_to(ROOT).as_posix()} ({len(PHASES) - 1} phase milestones)")


def problems() -> list[str]:
    if not CONFIG.exists():
        return [f"missing {CONFIG.relative_to(ROOT).as_posix()}; run: python sdlc/tools/backlog_setup.py setup --name <app>"]
    cfg, errors = read_config(), []
    for key, expected in [("statuses", STATUSES), ("priorities", PRIORITIES), ("types", TYPES)]:
        if cfg.get(key) != expected:
            errors.append(f"{key} must be {expected}")
    for key, items in [("labels", LABELS), ("definition_of_done", DEFINITION_OF_DONE)]:
        missing = [i for i in items if i not in (cfg.get(key) or [])]
        if missing:
            errors.append(f"{key} missing: {', '.join(missing)}")
    if cfg.get("auto_commit") is not False:
        errors.append("auto_commit must be false (commit messages follow sdlc/standards/git.md)")
    return errors


def cmd_check(_: argparse.Namespace) -> None:
    errors = problems()
    if errors:
        sys.exit("backlog config:\n  " + "\n  ".join(errors))
    print("backlog config ok")


def cmd_version(_: argparse.Namespace) -> None:
    found = version()
    if found is None:
        sys.exit(f"Backlog.md CLI not found; {INSTALL_HINT}")
    text = ".".join(map(str, found))
    note = "" if text == TESTED_VERSION else f" (factory tested with {TESTED_VERSION})"
    print(f"backlog {text}{note}")
    if found < MIN_VERSION:
        sys.exit(1)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("setup")
    sp.add_argument("--name", default=ROOT.name)
    sp.set_defaults(fn=cmd_setup)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    sub.add_parser("version").set_defaults(fn=cmd_version)
    sub.add_parser("config").set_defaults(fn=lambda _: print(to_yaml(standard_config("<project>", True)), end=""))
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
