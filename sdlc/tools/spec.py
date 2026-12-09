#!/usr/bin/env python3
"""Task specs: one small, precisely described task per file, run in a fresh headless session (stdlib only).

  spec.py new <ID> --role R --branch B [--title T] [--covers UC-001 ...]   tasks/<ID>.yaml from the template
  spec.py validate [<ID> ...] [--strict]     schema, limits, paths, dependencies; exit 1 on errors
  spec.py list [--json]                      every spec with its Backlog status and readiness
  spec.py ready [--json]                     specs the runner may start now
  spec.py brief <ID> [--notes-file F]        the prompt for the task (F: review findings for a rework)

Format and rules: sdlc/standards/task-spec.md. Specs live in tasks/<BACKLOG-ID>.yaml of the main checkout and
are linked to the Backlog task by `id`. --strict turns the "task is too big" warnings into errors.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backlog_setup  # noqa: E402
import models  # noqa: E402
import yamlish  # noqa: E402
from paths import SDLC_DIR, STATE_ROOT  # noqa: E402

ROOT = STATE_ROOT
TASKS = ROOT / "tasks"
TEMPLATE = TASKS / "_template.yaml"
AGENTS = ROOT / ".claude" / "agents"
RUNS = SDLC_DIR / "runs"

FIELDS = ("id", "title", "covers", "role", "tier", "depends_on", "branch", "base", "goal", "context", "change",
          "contract", "steps", "acceptance", "out_of_scope", "limits", "review", "notes")
REQUIRED = ("id", "role", "branch", "goal")
LIMITS = {"max_changed_lines": 200, "max_files": 6, "max_turns": 40, "timeout_minutes": 30}
ACTIONS = ("create", "modify", "delete")
REVIEWS = ("none", "quick", "deep")
MAX_CONTEXT, MAX_CHANGE, MAX_STEPS, MAX_GOAL = 6, 6, 8, 200
ID_RE = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")
COVER_RE = re.compile(r"^(?:UC|REQ|NFR|BR|CR|BUG|ADR|RISK|MTS|FB|Q)-[\w.]+$")
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+){0,5}"
SENSITIVE = re.compile(r"\b(?:auth\w*|login|password|security|secrets?|tokens?|keycloak|oauth|oidc|jwt|"
                       r"migrations?|payments?|billing|personal[ -]data|pii|gdpr|rodo|encrypt\w*|permissions?)\b",
                       re.I)
DEFAULT_ROLE_LIMIT = 2048


def spec_path(task_id: str) -> Path:
    return TASKS / f"{task_id.upper()}.yaml"


def spec_files() -> list[Path]:
    return sorted(p for p in TASKS.glob("*.yaml") if not p.name.startswith("_")) if TASKS.is_dir() else []


def load(task_id: str) -> dict:
    return load_file(spec_path(task_id))


def load_file(path: Path) -> dict:
    try:
        data = yamlish.load(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ValueError(f"{path.name}: cannot read ({e.strerror or e})") from e
    except yamlish.YAMLError as e:
        raise ValueError(f"{path.name}: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: a spec is a mapping of fields")
    return data


def as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def normalized(data: dict) -> dict:
    """Spec with defaults filled in (tier from the role, base main, limits, review quick)."""
    spec = {k: data.get(k) for k in FIELDS}
    spec["id"] = str(spec["id"] or "").upper()
    spec["title"] = str(spec["title"] or "")
    for key in ("covers", "depends_on", "context", "change", "steps", "acceptance", "out_of_scope"):
        spec[key] = as_list(spec[key])
    spec["covers"] = [str(c) for c in spec["covers"]]
    spec["depends_on"] = [str(d).upper() for d in spec["depends_on"]]
    spec["base"] = str(spec["base"] or "main")
    spec["review"] = str(spec["review"] or "quick")
    spec["contract"] = "" if spec["contract"] is None else str(spec["contract"])
    spec["notes"] = "" if spec["notes"] is None else str(spec["notes"])
    if not spec["tier"] and spec["role"]:
        try:
            spec["tier"] = models.tier_of(str(spec["role"]))
        except (OSError, ValueError, KeyError):
            spec["tier"] = "standard"
    limits = data.get("limits") if isinstance(data.get("limits"), dict) else {}
    spec["limits"] = {k: limits.get(k, v) for k, v in LIMITS.items()}
    return spec


# ---------- Backlog and run records ----------

def backlog_tasks() -> dict[str, dict]:
    try:
        return {t["id"]: t for t in backlog_setup.read_tasks(ROOT)}
    except (OSError, ValueError):
        return {}


def pid_alive(pid: object) -> bool:
    try:
        pid = int(pid)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":  # os.kill(pid, 0) would terminate the process on Windows
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def run_records() -> list[dict]:
    """Run records of runner.py, oldest first."""
    out = []
    for path in sorted(RUNS.glob("*.json")) if RUNS.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("id") and data.get("kind") != "capture":  # run_capture.py
            out.append(data)
    return sorted(out, key=lambda r: str(r.get("start") or ""))


def is_running(record: dict) -> bool:
    """A record says running and its harness process is still alive (a crashed runner leaves a stale record)."""
    return record.get("status") == "running" and pid_alive(record.get("pid"))


def running_tasks() -> set[str]:
    return {str(r.get("task", "")).upper() for r in run_records() if is_running(r)}


# ---------- validation ----------

def branch_ok(branch: str) -> bool:
    try:
        import flow  # noqa: PLC0415
        ticket = flow.ticket_regex()
    except Exception:  # noqa: BLE001 - a broken flow.json must not stop validation
        ticket = r"[A-Z][A-Z0-9]*-\d+"
    return bool(re.match(rf"^(?:feature|fix|hotfix|chore)/(?:{ticket})-{SLUG}$", branch))


def _rel_path(value: object) -> str | None:
    text = str(value or "").strip().replace("\\", "/")
    if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text) or ".." in text.split("/"):
        return None
    return text


def check(data: dict, file: Path | None = None, specs: set[str] | None = None,
          backlog: dict[str, dict] | None = None) -> tuple[list[str], list[str]]:
    """(errors, warnings) of one spec. Warnings flag a task that is probably too big or risky."""
    errors: list[str] = []
    warnings: list[str] = []
    specs = specs if specs is not None else {p.stem.upper() for p in spec_files()}
    backlog = backlog if backlog is not None else backlog_tasks()
    unknown = [k for k in data if k not in FIELDS]
    if unknown:
        errors.append(f"unknown fields: {', '.join(map(str, unknown))} (allowed: {', '.join(FIELDS)})")
    for key in REQUIRED:
        if data.get(key) in (None, "", []):
            errors.append(f"{key} is required")
    spec = normalized(data)
    sid = spec["id"]
    if sid and not ID_RE.match(sid):
        errors.append(f"id {sid!r} is not a Backlog ID like TASK-123")
    if file is not None and sid and file.stem.upper() != sid:
        errors.append(f"file name {file.name} does not match id {sid} (expected {sid}.yaml)")
    for key in ("title", "role", "branch", "base", "goal", "tier", "review", "contract", "notes"):
        if data.get(key) is not None and not isinstance(data.get(key), str):
            errors.append(f"{key} must be text")
    role = str(spec["role"] or "")
    if role and not (AGENTS / f"{role}.md").is_file():
        errors.append(f"role {role!r}: no agent file .claude/agents/{role}.md")
    if spec["tier"] and spec["tier"] not in models.TIERS:
        errors.append(f"tier {spec['tier']!r} is not one of {', '.join(models.TIERS)}")
    branch = str(spec["branch"] or "")
    if branch:
        if not branch_ok(branch):
            errors.append(f"branch {branch!r} must be feature|fix|hotfix|chore/<ticket>-<slug> (sdlc/standards/git.md)")
        elif sid and sid not in branch.upper():
            warnings.append(f"branch {branch!r} does not contain the task ID {sid}")
        if branch.startswith("chore/"):
            warnings.append("git_lint.py accepts feature/, fix/, hotfix/ branches; chore/ may fail the branch check")
    if spec["base"].startswith(("-", "/")) or " " in spec["base"]:
        errors.append(f"base {spec['base']!r} is not a branch name")
    goal = str(spec["goal"] or "")
    if len(goal) > MAX_GOAL:
        errors.append(f"goal is {len(goal)} characters; at most {MAX_GOAL} (one sentence)")
    if goal.count(" and ") >= 2:
        warnings.append("goal contains ' and ' twice: probably more than one task; split it")
    if len(re.findall(r"[.!?](?:\s|$)", goal.strip())) > 1:
        warnings.append("goal has more than one sentence")
    for c in spec["covers"]:
        if not COVER_RE.match(c):
            errors.append(f"covers: {c!r} is not a traceability ID (UC-001, REQ-002, BR-..., CR-..., BUG-...)")
    ucs = [c for c in spec["covers"] if c.startswith("UC-")]
    if len(ucs) > 1:
        warnings.append(f"covers {len(ucs)} use cases ({', '.join(ucs)}): one use case per task")
    creates: set[str] = set()
    if not isinstance(data.get("change") or [], list):
        errors.append("change must be a list")
    else:
        if len(spec["change"]) > MAX_CHANGE:
            errors.append(f"change lists {len(spec['change'])} files; at most {MAX_CHANGE}")
        for n, item in enumerate(spec["change"], 1):
            if not isinstance(item, dict):
                errors.append(f"change[{n}] must be {{path, action, what}}")
                continue
            extra = [k for k in item if k not in ("path", "action", "what")]
            if extra:
                errors.append(f"change[{n}]: unknown keys {', '.join(extra)}")
            path = _rel_path(item.get("path"))
            action = item.get("action")
            if path is None:
                errors.append(f"change[{n}]: path must be relative to the repository root")
            if action not in ACTIONS:
                errors.append(f"change[{n}]: action must be one of {', '.join(ACTIONS)}")
            if not item.get("what"):
                errors.append(f"change[{n}]: what is required")
            if path and action in ("modify", "delete") and not (ROOT / path).exists():
                errors.append(f"change[{n}]: {path} does not exist (action {action})")
            if path and action == "create":
                creates.add(path)
                if (ROOT / path).exists():
                    warnings.append(f"change[{n}]: {path} already exists (action create)")
    if not isinstance(data.get("context") or [], list):
        errors.append("context must be a list")
    else:
        if len(spec["context"]) > MAX_CONTEXT:
            errors.append(f"context lists {len(spec['context'])} files; at most {MAX_CONTEXT}")
        for n, item in enumerate(spec["context"], 1):
            if not isinstance(item, dict):
                errors.append(f"context[{n}] must be {{path, why, lines?}}")
                continue
            extra = [k for k in item if k not in ("path", "why", "lines")]
            if extra:
                errors.append(f"context[{n}]: unknown keys {', '.join(extra)}")
            path = _rel_path(item.get("path"))
            if path is None:
                errors.append(f"context[{n}]: path must be relative to the repository root")
            elif path not in creates and not (ROOT / path).exists():
                errors.append(f"context[{n}]: {path} does not exist")
            if not item.get("why"):
                errors.append(f"context[{n}]: why is required")
            lines = item.get("lines")
            if lines is not None and not re.match(r"^\d+(?:\s*-\s*\d+)?$", str(lines)):
                errors.append(f"context[{n}]: lines must be N or N-M, not {lines!r}")
    if len(spec["steps"]) > MAX_STEPS:
        warnings.append(f"{len(spec['steps'])} steps; at most {MAX_STEPS}: split the task")
    for n, step in enumerate(spec["steps"], 1):
        if not isinstance(step, str):
            errors.append(f"steps[{n}] must be text")
        elif len(step) > 200:
            warnings.append(f"steps[{n}] is {len(step)} characters; keep steps short")
    if not spec["acceptance"]:
        errors.append("acceptance needs at least one {run, expect} or {check}")
    for n, item in enumerate(spec["acceptance"], 1):
        if not isinstance(item, dict) or not (item.get("check") or (item.get("run") and item.get("expect"))):
            errors.append(f"acceptance[{n}] must be {{run: <command>, expect: <text>}} or {{check: <text>}}")
        elif any(k not in ("run", "expect", "check") for k in item):
            errors.append(f"acceptance[{n}]: unknown keys {', '.join(k for k in item if k not in ('run', 'expect', 'check'))}")
    if any(not isinstance(x, str) for x in spec["out_of_scope"]):
        errors.append("out_of_scope must be a list of text")
    if data.get("limits") is not None and not isinstance(data.get("limits"), dict):
        errors.append("limits must be a mapping")
    elif isinstance(data.get("limits"), dict):
        extra = [k for k in data["limits"] if k not in LIMITS]
        if extra:
            errors.append(f"limits: unknown keys {', '.join(extra)} (allowed: {', '.join(LIMITS)})")
    for key, value in spec["limits"].items():
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            errors.append(f"limits.{key} must be a positive integer")
    files = spec["limits"]["max_files"]
    if isinstance(files, int) and files > 6:
        warnings.append(f"limits.max_files is {files}; more than 6 files: split the task")
    lines_limit = spec["limits"]["max_changed_lines"]
    if isinstance(lines_limit, int) and lines_limit > 400:
        warnings.append(f"limits.max_changed_lines is {lines_limit}; more than 400 lines: split the task")
    if spec["review"] not in REVIEWS:
        errors.append(f"review must be one of {', '.join(REVIEWS)}")
    deps = spec["depends_on"]
    for dep in deps:
        if dep == sid:
            errors.append("depends_on names the task itself")
        elif dep not in specs and dep not in backlog:
            errors.append(f"depends_on: {dep} is neither a spec in tasks/ nor a Backlog task")
    if sid:
        if not (ROOT / "backlog").is_dir():
            warnings.append("no backlog/ folder: cannot check that the Backlog task exists")
        elif sid not in backlog:
            errors.append(f"no Backlog task {sid} (create it first: backlog task create ...)")
        elif shutil.which("backlog") is None:
            warnings.append("backlog CLI not found; task status read from backlog/ files")
    labels = " ".join((backlog.get(sid) or {}).get("labels") or [])
    haystack = " ".join([spec["title"], goal, labels, " ".join(spec["covers"]),
                         " ".join(str((c or {}).get("path", "")) for c in spec["change"] if isinstance(c, dict))])
    if spec["review"] != "deep" and SENSITIVE.search(haystack):
        warnings.append(f"touches {SENSITIVE.search(haystack)[0]!r}: review should be deep "
                        "(auth, security, migrations, payments, personal data)")
    return errors, warnings


def cycles(all_specs: dict[str, dict]) -> list[str]:
    errors, state = [], {}

    def visit(node: str, trail: list[str]) -> None:
        if state.get(node) == 2:
            return
        if state.get(node) == 1:
            loop = trail[trail.index(node):] + [node]
            errors.append("dependency cycle: " + " -> ".join(loop))
            return
        state[node] = 1
        for dep in all_specs.get(node, {}).get("depends_on", []):
            if dep in all_specs:
                visit(dep, trail + [node])
        state[node] = 2

    for sid in sorted(all_specs):
        visit(sid, [])
    return sorted(set(errors))


def validate(ids: list[str] | None = None, strict: bool = False) -> dict[str, dict]:
    """{id: {errors, warnings, spec}} for the given IDs (default: every spec)."""
    files = [spec_path(i) for i in ids] if ids else spec_files()
    specs = {p.stem.upper() for p in spec_files()}
    backlog = backlog_tasks()
    loaded: dict[str, dict] = {}
    out: dict[str, dict] = {}
    for path in files:
        key = path.stem.upper()
        try:
            data = load_file(path)
        except ValueError as e:
            out[key] = {"errors": [str(e)], "warnings": [], "spec": None}
            continue
        errors, warnings = check(data, path, specs, backlog)
        if strict:
            errors, warnings = errors + [f"(strict) {w}" for w in warnings], []
        spec = normalized(data)
        loaded[key] = spec
        out[key] = {"errors": errors, "warnings": warnings, "spec": spec}
    if loaded:
        everything = dict(loaded)
        for path in spec_files():
            if path.stem.upper() not in everything:
                try:
                    everything[path.stem.upper()] = normalized(load_file(path))
                except ValueError:
                    pass
        for err in cycles(everything):
            for sid in loaded:
                if f" {sid} " in f" {err.replace('->', ' ')} ":
                    out[sid]["errors"].append(err)
    return out


# ---------- list, ready ----------

def finished_runs() -> dict[str, str]:
    """{task: 'run_id: status[/agent status]'} of the latest run that finished the task: status ok, or the
    agent reported done or blocked. Such a task is not started again without `runner.py run --retry`."""
    out: dict[str, str] = {}
    for r in run_records():
        agent = str((r.get("result") or {}).get("status") or "")
        if r.get("status") == "ok" or agent in ("done", "blocked"):
            out[str(r.get("task", "")).upper()] = f"{r.get('id')}: {r.get('status')}" + (f"/{agent}" if agent else "")
    return out


def overview(retry: set[str] | frozenset[str] = frozenset()) -> list[dict]:
    """Every spec with its readiness. Tasks in `retry` skip the Backlog status and the finished-run checks."""
    results = validate()
    backlog = backlog_tasks()
    running = running_tasks()
    finished = finished_runs()
    rows = []
    for sid, r in sorted(results.items()):
        spec = r["spec"] or {}
        status = (backlog.get(sid) or {}).get("status", "missing")
        deps = spec.get("depends_on", [])
        waiting = [d for d in deps if (backlog.get(d) or {}).get("status") != "Done"]
        why = []
        if r["errors"]:
            why.append("invalid")
        if sid not in retry and status != "To Do":
            why.append(f"status {status}")
        if sid not in retry and sid in finished:
            why.append(f"ran before ({finished[sid]}; runner.py run --retry --tasks {sid})")
        if waiting:
            why.append("waits for " + ", ".join(waiting))
        if sid in running:
            why.append("running")
        rows.append({"id": sid, "title": spec.get("title") or (backlog.get(sid) or {}).get("title", ""),
                     "role": spec.get("role"), "tier": spec.get("tier"), "status": status,
                     "depends_on": deps, "deps_done": not waiting, "valid": not r["errors"],
                     "running": sid in running, "ready": not why, "why": "; ".join(why),
                     "errors": r["errors"], "warnings": r["warnings"]})
    return rows


def ready() -> list[dict]:
    """Specs whose Backlog task is To Do, whose dependencies are Done, that are valid, not running, and not
    finished by an earlier run."""
    return [row for row in overview() if row["ready"]]


# ---------- brief ----------

def role_body(role: str, limit: int = DEFAULT_ROLE_LIMIT) -> str:
    try:
        text = (AGENTS / f"{role}.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    except OSError:
        return ""
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        text = text[end + 4:] if end >= 0 else text
    body = text.strip()
    if len(body.encode("utf-8")) <= limit:
        return body
    section = re.split(r"\n(?=#{1,3} )", body)[0]
    if len(section.encode("utf-8")) > limit:
        kept: list[str] = []
        size = 0
        for block in re.split(r"\n(?=\S)", section):
            block_size = len(block.encode("utf-8")) + 1
            if size + block_size > limit:
                break
            kept.append(block)
            size += block_size
        section = "\n".join(kept)
    return section.rstrip() + f"\n(Role text shortened; full text: .claude/agents/{role}.md, read only if needed.)"


def _context_line(item: dict) -> str:
    lines = item.get("lines")
    where = f"{item.get('path')}" + (f" (lines {lines})" if lines not in (None, "") else "")
    return f"- {where}: {item.get('why', '')}"


def render_spec(spec: dict) -> str:
    out = [f"# Task {spec['id']}: {spec['title']}".rstrip(": "), f"Goal: {spec['goal']}"]
    meta = [f"Role: {spec['role']}", f"Tier: {spec['tier']}", f"Review: {spec['review']}"]
    if spec["covers"]:
        meta.insert(0, "Covers: " + ", ".join(spec["covers"]))
    out.append(" | ".join(meta))
    out.append(f"Branch: {spec['branch']} (switch to it if it exists, otherwise create it from origin/{spec['base']})")
    if spec["depends_on"]:
        out.append("Depends on (already done): " + ", ".join(spec["depends_on"]))
    lim = spec["limits"]
    out.append(f"Limits: at most {lim['max_changed_lines']} changed lines in {lim['max_files']} files, "
               f"{lim['max_turns']} turns, {lim['timeout_minutes']} minutes.")
    if spec["context"]:
        out += ["", "## Context (read only these)"] + [_context_line(c) for c in spec["context"] if isinstance(c, dict)]
    if spec["change"]:
        out += ["", "## Change"] + [f"- {c.get('action')} {c.get('path')}: {c.get('what')}"
                                    for c in spec["change"] if isinstance(c, dict)]
    if spec["contract"].strip():
        out += ["", "## Contract", "```", spec["contract"].rstrip(), "```"]
    if spec["steps"]:
        out += ["", "## Steps"] + [f"{n}. {s}" for n, s in enumerate(spec["steps"], 1)]
    out += ["", "## Acceptance"]
    for item in spec["acceptance"]:
        if isinstance(item, dict) and item.get("run"):
            out.append(f"- run `{item['run']}`, expect: {item.get('expect', '')}")
        elif isinstance(item, dict):
            out.append(f"- check: {item.get('check', '')}")
    if spec["out_of_scope"]:
        out += ["", "## Out of scope"] + [f"- {x}" for x in spec["out_of_scope"]]
    if spec["notes"].strip():
        out += ["", "## Notes", spec["notes"].strip()]
    return "\n".join(out)


RULES = """## Execution rules
1. Work only on task {id}. Ignore other factory work, pending answers, and prompts to continue the factory; do not start /sdlc-factory. Do not run the backlog CLI (not even `backlog instructions`) and do not edit backlog/: the orchestrator moves the task after reading your result.{runner}
2. Read only the context files above, by line range (Read with offset/limit, `grep -n -m 20`). Never cat whole large files or print whole diffs (`git diff --stat`, then one file at a time). Run tests, lint, builds, and every `acceptance` command through `python sdlc/tools/run_capture.py --id {id}-<name> -- <command>` and read the JSON file it prints; open its log only on failure, around the `error_excerpt` line numbers. Cut other long output to its last 40 lines (`| tail -n 40`, PowerShell `| Select-Object -Last 40`).
3. You do the git work: `git fetch origin {base}`; if {branch} exists (local or on origin) `git switch {branch}` and continue its work, otherwise `git switch -c {branch} origin/{base}`; commits that name {id} (sdlc/standards/git.md; pass a message in single quotes, `git commit -m '...'`, or in a file with `-F`: the guard checks text in double quotes like a command), push, then open the PR (`gh pr create --base {base} --title ... --body-file ...`, body from .github/pull_request_template.md).
4. Do not poll CI and do not sleep in loops. Enable auto-merge (`gh pr merge <n> --squash --auto --delete-branch`) only when `python sdlc/tools/github_setup.py check` passes; then finish.
5. Report activity: `python sdlc/tools/events.py emit --type task.start --role {role} --task {id}{ids}` at the start, `--type task.done` with the same fields at the end.
6. If the spec is wrong, incomplete, or needs more than the limits, stop and report status blocked instead of widening the scope.
7. End your final message with exactly one JSON line:
{{"task": "{id}", "status": "done|blocked|failed", "pr": "<PR URL or null>", "branch": "{branch}", "notes": "<one sentence>"}}"""


RUNNER_NOTE = (" This is a headless runner session (SDLC_RUNNER_TASK is set): nobody answers questions, so report "
               "blocked instead of asking.")
NOTES_LIMIT = 6000


def brief(spec: dict, role_limit: int = DEFAULT_ROLE_LIMIT, runner: bool = False, notes: str = "") -> str:
    """The prompt for one spec. runner: the session is started by runner.py. notes: review findings of an
    earlier attempt, appended for the rework session."""
    ids = (" --ids " + ",".join(spec["covers"])) if spec["covers"] else ""
    parts = [role_body(str(spec["role"]), role_limit), render_spec(spec)]
    notes = (notes or "").strip()
    if notes:
        if len(notes) > NOTES_LIMIT:
            notes = notes[:NOTES_LIMIT].rstrip() + "\n(findings cut; the full text is in the review)"
        parts.append("## Review findings to fix\n" + notes)
    parts.append(RULES.format(id=spec["id"], base=spec["base"], branch=spec["branch"], role=spec["role"], ids=ids,
                              runner=RUNNER_NOTE if runner else ""))
    return "\n\n".join(p for p in parts if p).strip() + "\n"


def read_notes(path: str | None) -> str:
    if not path:
        return ""
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise ValueError(f"cannot read --notes-file {path}: {e.strerror or e}") from e


# ---------- commands ----------

def cmd_new(a: argparse.Namespace) -> None:
    sid = a.id.upper()
    if not ID_RE.match(sid):
        sys.exit(f"error: {a.id!r} is not a Backlog ID like TASK-123")
    target = spec_path(sid)
    if target.exists():
        sys.exit(f"error: {target.relative_to(ROOT).as_posix()} exists; edit it instead")
    if not TEMPLATE.is_file():
        sys.exit(f"error: template {TEMPLATE.relative_to(ROOT).as_posix()} not found")
    text = TEMPLATE.read_text(encoding="utf-8")

    def setline(key: str, value: str, src: str) -> str:
        return re.sub(rf"^{key}:[^\n]*", lambda _: f"{key}: {value}", src, count=1, flags=re.M)

    quote = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731 - a JSON string is a valid YAML scalar
    text = setline("id", sid, text)
    text = setline("role", a.role, text)
    text = setline("branch", a.branch, text)
    text = setline("title", quote(a.title or "TODO"), text)
    text = setline("covers", "[" + ", ".join(a.covers or []) + "]", text)
    if a.tier:
        text = re.sub(r"^# tier:[^\n]*", f"tier: {a.tier}", text, count=1, flags=re.M)
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("id:"))
    TASKS.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines[start:]) + "\n", encoding="utf-8")
    print(f"created {target.relative_to(ROOT).as_posix()}; fill in goal, context, change, steps, acceptance, "
          f"then: python sdlc/tools/spec.py validate {sid}")


def cmd_validate(a: argparse.Namespace) -> None:
    ids = [i.upper() for i in a.ids]
    missing = [i for i in ids if not spec_path(i).exists()]
    if missing:
        sys.exit(f"error: no spec for {', '.join(missing)} (tasks/<ID>.yaml)")
    results = validate(ids or None, a.strict)
    if not results:
        print("no specs in tasks/")
        return
    bad = 0
    for sid, r in sorted(results.items()):
        status = "error" if r["errors"] else "warn" if r["warnings"] else "ok"
        print(f"{sid}: {status}")
        for e in r["errors"]:
            print(f"  error: {e}")
        for w in r["warnings"]:
            print(f"  warning: {w}")
        bad += bool(r["errors"])
    if bad:
        sys.exit(1)


def _print_rows(rows: list[dict], as_json: bool) -> None:
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    if not rows:
        print("no specs")
        return
    for r in rows:
        state = "ready" if r["ready"] else r["why"]
        print(f"{r['id']:<10} {r['status']:<12} {str(r['role']):<18} {str(r['tier']):<9} {state:<30} {r['title'][:60]}")


def cmd_list(a: argparse.Namespace) -> None:
    _print_rows(overview(), a.json)


def cmd_ready(a: argparse.Namespace) -> None:
    _print_rows(ready(), a.json)


def cmd_brief(a: argparse.Namespace) -> None:
    sid = a.id.upper()
    if not spec_path(sid).exists():
        sys.exit(f"error: no spec tasks/{sid}.yaml")
    text = brief(normalized(load(sid)), notes=read_notes(a.notes_file))
    print(text, end="")
    if a.size:
        print(f"\n[brief: {len(text.encode('utf-8'))} bytes]", file=sys.stderr)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("new")
    sp.add_argument("id")
    sp.add_argument("--role", required=True)
    sp.add_argument("--branch", required=True)
    sp.add_argument("--title")
    sp.add_argument("--tier", choices=models.TIERS)
    sp.add_argument("--covers", nargs="*")
    sp.set_defaults(fn=cmd_new)
    sp = sub.add_parser("validate")
    sp.add_argument("ids", nargs="*")
    sp.add_argument("--strict", action="store_true")
    sp.set_defaults(fn=cmd_validate)
    for name, fn in (("list", cmd_list), ("ready", cmd_ready)):
        sp = sub.add_parser(name)
        sp.add_argument("--json", action="store_true")
        sp.set_defaults(fn=fn)
    sp = sub.add_parser("brief")
    sp.add_argument("id")
    sp.add_argument("--size", action="store_true", help="print the brief size to stderr")
    sp.add_argument("--notes-file", help="review findings to append under 'Review findings to fix'")
    sp.set_defaults(fn=cmd_brief)
    args = p.parse_args()
    try:
        args.fn(args)
    except ValueError as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
