#!/usr/bin/env python3
"""Model benchmark of the factory: the same mini application built by several model combinations in Claude Code.

  python sdlc/bench/bench.py run [--name NAME] [--variants a,b] [--reps N] [--parallel N] [--no-judge]
  python sdlc/bench/bench.py report [NAME [NAME2 ...]]     one name: report; several: comparison of the runs
  python sdlc/bench/bench.py status [NAME]                 what is finished, running, missing
  python sdlc/bench/bench.py rescore NAME VARIANT REP      score a finished repetition again (no model calls)
  python sdlc/bench/bench.py selftest                      checks the hidden acceptance suite (no model calls)

`run` builds every enabled variant of sdlc/bench/bench.json `reps` times, each in its own folder
<out_dir>/<name>/<variant>/rep-<n>/ (workspace, raw session output, scores, metrics.json). Running the same command
again resumes: finished repetitions are kept, unfinished ones start over. Stdlib only; a person starts it.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CONFIG = Path(os.environ.get("BENCH_CONFIG") or HERE / "bench.json")
PROMPTS = HERE / "prompts"
TASKS = HERE / "tasks"
PRINT_LOCK = threading.Lock()
LIMIT_RE = re.compile(r"usage limit|rate.?limit|limit reached|out of (extra )?usage|credit balance|quota",
                      re.IGNORECASE)
# no lingering MSBuild nodes or build servers that would lock files of a finished repetition
DOTNET_ENV = {"DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1", "MSBUILDDISABLENODEREUSE": "1",
              "DOTNET_CLI_USE_MSBUILD_SERVER": "0", "UseSharedCompilation": "false"}

try:
    sys.stdout.reconfigure(errors="replace")
except AttributeError:
    pass


class LimitReached(Exception):
    """The plan's usage limit or the API rate limit stopped a session; the run can be resumed later."""


def log(msg: str) -> None:
    with PRINT_LOCK:
        print(f"[bench {dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def load_config() -> dict:
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    cfg["out_dir"] = str(Path(os.path.expandvars(os.path.expanduser(cfg.get("out_dir", "~/sdlc-bench")))))
    return cfg


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def remove_tree(path: Path) -> None:
    """Delete a folder; on Windows .git objects are read-only and build servers may hold files, so clear the flag
    and, when something is still locked, move the folder aside instead."""
    if not path.exists():
        return

    def unlock(func, p, _exc):
        try:
            os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass
    try:
        shutil.rmtree(path, onexc=unlock) if sys.version_info >= (3, 12) else shutil.rmtree(path, onerror=unlock)
    except OSError:
        pass
    if path.exists():
        path.rename(path.with_name(f"{path.name}.stale-{int(time.time())}"))


def tail(text: str, lines: int = 60, limit: int = 6000) -> str:
    out = "\n".join(text.splitlines()[-lines:])
    return out[-limit:]


# ------------------------------------------------------------------ processes

def windows_command(cmd: list[str]) -> list[str] | str:
    """A .cmd/.bat shim runs through cmd.exe, which re-parses arguments: quote each and drop what cmd.exe acts on."""
    if os.name != "nt" or Path(cmd[0]).suffix.lower() not in (".cmd", ".bat"):
        return cmd

    def quote(arg: str) -> str:
        arg = re.sub(r"\s*[\r\n]+\s*", " ", arg).replace('"', "'").replace("%", " percent").replace("!", ".")
        return '"' + re.sub(r"(\\+)$", r"\1\1", arg) + '"'
    return " ".join(quote(a) for a in cmd)


def kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def run_proc(cmd: list[str], cwd: Path, timeout_s: float, stdin: str | None = None,
             env: dict | None = None) -> tuple[int, str, str, bool]:
    """(exit code, stdout, stderr, timed_out); output decoded as UTF-8 with replacement."""
    kwargs: dict = {"cwd": str(cwd), "stdin": subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                    "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "env": env}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(windows_command(cmd), **kwargs)
    try:
        out, err = proc.communicate(stdin.encode("utf-8") if stdin is not None else None, timeout=timeout_s)
        return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), False
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        out, err = proc.communicate()
        return -9, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), True


def load_task(name: str) -> dict:
    """tasks/<name>/: brief.md (given to the agents), hidden/ (acceptance suite and reference), task.json."""
    root = TASKS / name
    if not (root / "task.json").exists():
        known = ", ".join(sorted(p.name for p in TASKS.iterdir() if (p / "task.json").exists()))
        raise SystemExit(f"unknown task '{name}' (known: {known})")
    task = json.loads((root / "task.json").read_text(encoding="utf-8"))
    task.update({"name": name, "dir": root, "brief": root / "brief.md", "hidden": root / "hidden"})
    task.setdefault("app_env", {})
    task.setdefault("limits", {})
    task.setdefault("tasks_min", 3)
    task.setdefault("tasks_max", 8)
    return task


def task_limits(cfg: dict, task: dict) -> dict:
    return {**cfg["limits"], **task.get("limits", {})}


def usable_exe(path: str) -> bool:
    """False for a Windows .exe that is not a real program (a broken npm install of Claude Code leaves a tiny
    placeholder bin/claude.exe, which Windows reports as an "Unsupported 16-Bit Application")."""
    p = Path(path)
    if os.name != "nt":
        return p.is_file()
    if p.suffix.lower() == ".cmd":  # npm shim: check the program it starts
        target = p.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        return usable_exe(str(target)) if target.exists() else p.is_file()
    if p.suffix.lower() != ".exe":
        return p.is_file()
    try:
        with open(p, "rb") as f:
            head = f.read(2)
        return head == b"MZ" and p.stat().st_size > 1_000_000
    except OSError:
        return False


_CLAUDE: list[str] = []


def find_claude(cfg: dict) -> str:
    """BENCH_CLAUDE, else the configured command on PATH, else the native installer's location; the first one that
    is a real program and answers --version."""
    if _CLAUDE:
        return _CLAUDE[0]
    command = cfg["claude"]["command"]
    candidates = [os.environ.get("BENCH_CLAUDE"), command if Path(command).is_absolute() else shutil.which(command),
                  str(Path.home() / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude"))]
    if os.name == "nt":
        candidates += [shutil.which("claude.exe"), shutil.which("claude.cmd")]
    tried = []
    for c in dict.fromkeys(x for x in candidates if x):
        if not usable_exe(c):
            tried.append(f"{c} (not a usable program)")
            continue
        code, _out, _err, _ = run_proc([c, "--version"], Path.home(), 60)
        if code == 0:
            _CLAUDE.append(c)
            return c
        tried.append(f"{c} (--version exit {code})")
    raise SystemExit("no working Claude Code found. Tried:\n  " + "\n  ".join(tried or ["nothing on PATH"])
                     + "\nFix: install Claude Code (irm https://claude.ai/install.ps1 | iex), or set BENCH_CLAUDE / "
                       "claude.command in bench.json to the full path of a working claude.exe.")


def resolve(program: str) -> str:
    found = shutil.which(program)
    if not found:
        raise SystemExit(f"'{program}' was not found on PATH")
    return found


# ------------------------------------------------------------------ claude sessions

def prompt(name: str, **values) -> str:
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def usage_of(result: dict) -> dict:
    """Tokens per model from Claude Code's JSON result (`modelUsage`), falling back to the top-level `usage`."""
    per_model: dict[str, dict] = {}
    for model, u in (result.get("modelUsage") or {}).items():
        per_model[model] = {"input": int(u.get("inputTokens") or 0), "output": int(u.get("outputTokens") or 0),
                            "cache_read": int(u.get("cacheReadInputTokens") or 0),
                            "cache_write": int(u.get("cacheCreationInputTokens") or 0),
                            "cost_cli": float(u.get("costUSD") or 0)}
    if not per_model and result.get("usage"):
        u = result["usage"]
        per_model[result.get("_model", "unknown")] = {
            "input": int(u.get("input_tokens") or 0), "output": int(u.get("output_tokens") or 0),
            "cache_read": int(u.get("cache_read_input_tokens") or 0),
            "cache_write": int(u.get("cache_creation_input_tokens") or 0),
            "cost_cli": float(result.get("total_cost_usd") or 0)}
    return per_model


def price(cfg: dict, model: str, u: dict) -> float:
    p = cfg["prices"].get(model)
    if not p:
        base = re.sub(r"-\d{8}$", "", model)
        p = cfg["prices"].get(base) or next((v for k, v in cfg["prices"].items() if base.startswith(k)), None)
    if not p:
        return float(u.get("cost_cli") or 0)
    return (u["input"] * p["input"] + u["output"] * p["output"] + u["cache_read"] * p["cache_read"]
            + u["cache_write"] * p["cache_write"]) / 1_000_000


def parse_result(stdout: str) -> dict:
    for line in reversed(stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict) and ("result" in data or data.get("type") == "result"):
                return data
    try:
        data = json.loads(stdout)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


class Rep:
    """One repetition of one variant: its folders, session log, and counters."""

    def __init__(self, cfg: dict, task: dict, bench_dir: Path, variant: dict, rep: int, judge: bool):
        self.cfg, self.task, self.variant, self.rep, self.judge = cfg, task, variant, rep, judge
        self.limits = task_limits(cfg, task)
        self.dir = bench_dir / variant["name"] / f"rep-{rep}"
        self.ws = self.dir / "workspace"
        self.sessions_dir = self.dir / "sessions"
        self.score_dir = self.dir / "score"
        self.sessions: list[dict] = []
        self.corrections = {"design_fixes": 0, "build_fix_sessions": 0, "tasks_failed": 0, "tasks": 0,
                            "review": {"blocker": 0, "major": 0, "minor": 0}, "fix_review_sessions": 0,
                            "fix_build_after_review": 0, "rejected_findings": None}
        self.notes: list[str] = []
        self.label = f"{variant['name']}#{rep}"
        self.last_text = ""

    def model(self, role: str) -> str:
        """planner (design), coder (implement, fixes), reviewer (review; defaults to the planner)."""
        key = self.variant.get(role) or (self.variant["planner"] if role == "reviewer" else None)
        return self.cfg["models"][key]

    # ---------- sessions ----------
    def session(self, stage: str, role: str, text: str, limits_key: str, tools: list[str] | None = None,
                cwd: Path | None = None, task: str | None = None) -> dict:
        cfg_c = self.cfg["claude"]
        model = self.model(role) if role in ("planner", "coder", "reviewer") else self.cfg["models"][role]
        lim = self.limits[limits_key]
        exe = find_claude(self.cfg)
        cmd = [exe, "-p", "--output-format", "json", "--model", model, "--max-turns", str(lim["max_turns"]),
               "--permission-mode", cfg_c["permission_mode"], *cfg_c.get("extra_args", [])]
        if cfg_c.get("disallowed_tools"):
            cmd += ["--disallowedTools", *cfg_c["disallowed_tools"]]
        cmd += ["--allowedTools", *(tools or cfg_c["allowed_tools"])]
        n = len(self.sessions) + 1
        stem = f"{n:02d}-{stage}" + (f"-{task}" if task else "")
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        (self.sessions_dir / f"{stem}.prompt.md").write_text(text, encoding="utf-8")
        env = {**os.environ, **DOTNET_ENV, "SDLC_INTENT": "off", "BENCH_STAGE": stage}
        log(f"{self.label}: {stage}{' ' + task if task else ''} on {model}")
        t0 = time.time()
        code, out, err, timed_out = run_proc(cmd, cwd or self.ws, lim["timeout_min"] * 60, stdin=text, env=env)
        (self.sessions_dir / f"{stem}.json").write_text(out, encoding="utf-8")
        if err.strip():
            (self.sessions_dir / f"{stem}.stderr.txt").write_text(err, encoding="utf-8")
        result = parse_result(out)
        result.setdefault("_model", model)
        per_model = usage_of(result)
        text_out = str(result.get("result") or "")
        record = {"n": n, "stage": stage, "task": task, "role": role, "model": model, "exit": code,
                  "timed_out": timed_out, "is_error": bool(result.get("is_error")) or (code != 0 and not result),
                  "subtype": result.get("subtype"), "turns": result.get("num_turns"),
                  "seconds": round(time.time() - t0, 1), "cost_cli": float(result.get("total_cost_usd") or 0),
                  "cost_calc": round(sum(price(self.cfg, m, u) for m, u in per_model.items()), 4),
                  "tokens": per_model, "reply": text_out[:500]}
        self.sessions.append(record)
        self.last_text = text_out
        if (record["is_error"] or code != 0) and LIMIT_RE.search(text_out + "\n" + tail(err, 20)):
            raise LimitReached(f"{self.label} {stage}: {(text_out or tail(err, 3))[:200]}")
        if not result and code != 0:
            self.notes.append(f"{stem}: claude exited {code}: {tail(err, 5)[:300]}")
        return record

    # ---------- dotnet ----------
    def dotnet(self, args: list[str], cwd: Path, timeout_min: float | None = None) -> tuple[int, str]:
        exe = os.environ.get("BENCH_DOTNET") or resolve(self.cfg["dotnet"]["command"])
        env = {**os.environ, **DOTNET_ENV}
        code, out, err, timed_out = run_proc([exe, *args], cwd,
                                             (timeout_min or self.cfg["dotnet"]["timeout_min"]) * 60, env=env)
        text = out + ("\n" + err if err.strip() else "")
        return (124 if timed_out else code), text

    def verify(self) -> tuple[bool, str, str]:
        """Build and test from the workspace root. (ok, failing command, output tail)."""
        code, out = self.dotnet(["build", "-nologo"], self.ws)
        if code != 0:
            return False, "dotnet build", tail(errors_first(out))
        code, out = self.dotnet(["test", "-nologo", "--no-build"], self.ws)
        if code != 0:
            return False, "dotnet test", tail(errors_first(out))
        return True, "", ""

    def build_until_green(self, context: str) -> bool:
        ok, command, output = self.verify()
        attempts = 0
        while not ok and attempts < self.cfg["build_fix_attempts"]:
            attempts += 1
            self.corrections["build_fix_sessions"] += 1
            self.session("fix_build", "coder", prompt("fix-build", context=context, command=command, output=output),
                         "fix_build", task=f"after-{context.split()[0]}")
            ok, command, output = self.verify()
        return ok

    # ---------- workspace ----------
    def prepare(self) -> None:
        remove_tree(self.dir)
        (self.ws / "docs").mkdir(parents=True)
        shutil.copy(self.task["brief"], self.ws / "docs" / "brief.md")
        (self.ws / ".gitignore").write_text("bin/\nobj/\n*.db\n*.db-*\nTestResults/\n.vs/\n*.user\n", encoding="utf-8")
        (self.ws / "CLAUDE.md").write_text(
            "Client brief and contract: docs/brief.md. Code, identifiers, and commit messages in English.\n",
            encoding="utf-8")
        settings = {"permissions": {"allow": self.cfg["claude"]["allowed_tools"],
                                    "deny": ["WebFetch", "WebSearch"]}}
        write_json(self.ws / ".claude" / "settings.json", settings)
        git = ["git", "-c", "user.name=bench", "-c", "user.email=bench@localhost"]
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "brief"]):
            subprocess.run([*git, *args], cwd=self.ws, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "bench-agent"], cwd=self.ws, check=True)
        subprocess.run(["git", "config", "user.email", "agent@localhost"], cwd=self.ws, check=True)

    # ---------- pipeline ----------
    def build(self) -> None:
        if self.variant.get("mode") == "solo":
            self.session("solo", "coder", prompt("solo"), "solo")
            self.build_until_green("the solo build session")
        else:
            tasks = self.design()
            if tasks:
                for path, spec in tasks:
                    self.implement(path, spec)
            else:
                self.notes.append("no valid task plan; the coder built the whole brief in one session")
                self.session("solo", "coder", prompt("solo"), "solo")
                self.build_until_green("the fallback build session")
        self.review_and_fix()

    def design(self) -> list[tuple[Path, dict]]:
        lo, hi = self.task["tasks_min"], self.task["tasks_max"]
        self.session("design", "planner", prompt("design", tasks_min=lo, tasks_max=hi), "design")
        tasks, errors = load_tasks(self.ws, lo, hi)
        if errors:
            self.corrections["design_fixes"] += 1
            self.session("design_fix", "planner",
                         "The task files under tasks/ do not follow the required format:\n- " + "\n- ".join(errors)
                         + "\n\nCorrect them (format in your previous instructions: id, title, goal, change, "
                           f"acceptance are required), keep {lo} to {hi} tasks, then `git add -A` and "
                           "`git commit -m \"design: fix task specs\"`.", "design")
            tasks, errors = load_tasks(self.ws, lo, hi)
        if errors:
            self.notes.append("task plan still invalid: " + "; ".join(errors[:5]))
            return []
        self.corrections["tasks"] = len(tasks)
        return tasks

    def implement(self, path: Path, spec: dict) -> None:
        task_id = str(spec.get("id") or path.stem)
        text = prompt("implement", task_file=f"tasks/{path.name}", task_body=path.read_text(encoding="utf-8").strip(),
                      task_id=task_id, task_title=str(spec.get("title") or "").replace('"', "'"))
        self.session("implement", "coder", text, "implement", task=task_id)
        if not self.build_until_green(f"{task_id} implementation"):
            self.corrections["tasks_failed"] += 1

    def review_and_fix(self) -> None:
        note = " and the design `docs/design.md`" if (self.ws / "docs" / "design.md").exists() else ""
        self.session("review", "reviewer", prompt("review", design_note=note), "review",
                           tools=self.cfg["claude"]["review_tools"])
        findings = extract_json(self.last_text, "findings")
        findings = [f for f in (findings or {}).get("findings", []) if isinstance(f, dict)]
        write_json(self.dir / "review.json", findings)
        for f in findings:
            sev = str(f.get("severity", "")).lower()
            if sev in self.corrections["review"]:
                self.corrections["review"][sev] += 1
        if any(str(f.get("severity", "")).lower() in ("blocker", "major") for f in findings):
            self.corrections["fix_review_sessions"] += 1
            self.session("fix_review", "coder", prompt("fix-review", findings=json.dumps(findings, indent=2)),
                         "fix_review")
            before = self.corrections["build_fix_sessions"]
            self.build_until_green("the review fix session")
            self.corrections["fix_build_after_review"] = self.corrections["build_fix_sessions"] - before

    # ---------- whole repetition ----------
    def run(self) -> dict:
        started = time.time()
        self.prepare()
        metrics = {"task": self.task["name"], "variant": self.variant["name"], "rep": self.rep, "mode": self.variant.get("mode", "pipeline"),
                   "planner": self.model("planner"), "coder": self.model("coder"),
                   "reviewer": self.model("reviewer"), "started": now_iso(),
                   "complete": False}
        write_json(self.dir / "metrics.json", metrics)
        try:
            self.build()
        finally:
            metrics["build_seconds"] = round(time.time() - started)
            metrics["sessions"] = self.sessions
            metrics["corrections"] = self.corrections
            write_json(self.dir / "metrics.json", metrics)
        metrics["quality"] = score(self.cfg, self.task, self.ws, self.score_dir)
        if self.judge and self.cfg.get("judge", {}).get("enabled", True):
            metrics["judge"] = self.run_judge()
        metrics.update({"sessions": self.sessions, "corrections": self.corrections, "notes": self.notes,
                        "totals": totals(self.sessions), "finished": now_iso(),
                        "wall_seconds": round(time.time() - started), "complete": True})
        write_json(self.dir / "metrics.json", metrics)
        return metrics

    def run_judge(self) -> dict:
        target = self.score_dir / "judge"
        remove_tree(target)
        target.mkdir(parents=True)
        for part in ("src", "tests"):
            if (self.ws / part).exists():
                shutil.copytree(self.ws / part, target / part,
                                ignore=shutil.ignore_patterns("bin", "obj", "TestResults", "*.db"))
        shutil.copy(self.task["brief"], target / "brief.md")
        before = len(self.sessions)
        self.session("judge", self.cfg["judge"]["model"], prompt("judge"), "judge", tools=["Read", "Glob", "Grep"],
                     cwd=target)
        rec = self.sessions[before] if len(self.sessions) > before else {}
        data = extract_json(self.last_text if len(self.sessions) > before else "", "scores") or {}
        return {"model": rec.get("model"), "scores": data.get("scores") or {}, "overall": data.get("overall"),
                "strengths": data.get("strengths") or [], "weaknesses": data.get("weaknesses") or [],
                "cost_calc": rec.get("cost_calc"), "cost_cli": rec.get("cost_cli")}


def errors_first(text: str) -> str:
    """Compiler/test errors first, then the rest, so the tail sent to the agent holds the useful lines."""
    lines = text.splitlines()
    errs = [ln for ln in lines if re.search(r"\berror\b|Failed |\[FAIL\]|Assert\.", ln)]
    seen, uniq = set(), []
    for ln in errs:
        key = ln.strip()
        if key not in seen:
            seen.add(key)
            uniq.append(ln)
    return "\n".join(lines[-25:] + (["", "--- errors ---"] + uniq[:60] if uniq else []))


def extract_json(text: str, key: str):
    """The last JSON object in a reply that contains `key` (replies may wrap JSON in prose or code fences)."""
    candidates = []
    for m in re.finditer(r"\{", text):
        depth = 0
        for i in range(m.start(), len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(text[m.start():i + 1])
                    break
    for chunk in reversed(candidates):
        if f'"{key}"' in chunk:
            try:
                data = json.loads(chunk)
            except ValueError:
                continue
            if isinstance(data, dict) and key in data:
                return data
    return None


def load_tasks(ws: Path, lo: int = 3, hi: int = 8) -> tuple[list[tuple[Path, dict]], list[str]]:
    files = sorted((ws / "tasks").glob("*.yaml")) + sorted((ws / "tasks").glob("*.yml"))
    errors: list[str] = []
    if not lo <= len(files) <= hi:
        errors.append(f"expected {lo} to {hi} task files in tasks/, found {len(files)}")
    tasks = []
    for path in files:
        try:
            spec = parse_yaml(path.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{path.name}: not valid YAML ({str(e)[:120]})")
            continue
        if not isinstance(spec, dict):
            errors.append(f"{path.name}: not a YAML mapping")
            continue
        missing = [k for k in ("id", "title", "goal", "change", "acceptance") if not spec.get(k)]
        if missing:
            errors.append(f"{path.name}: missing {', '.join(missing)}")
        tasks.append((path, spec))
    return tasks, errors


def parse_yaml(text: str):
    """The factory's own YAML subset parser (sdlc/tools/yamlish.py) when present, else a key-presence fallback."""
    tools = REPO / "sdlc" / "tools" / "yamlish.py"
    if tools.exists():
        spec = importlib.util.spec_from_file_location("bench_yamlish", tools)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader
        spec.loader.exec_module(module)
        return module.load(text)
    data = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if m:
            data[m.group(1)] = m.group(2).strip() or True
    return data


def totals(sessions: list[dict]) -> dict:
    """Cost and tokens of building the app (judge excluded: it is measurement, not production)."""
    out = {"cost_calc": 0.0, "cost_cli": 0.0, "turns": 0, "sessions": 0, "seconds": 0.0, "by_model": {},
           "by_stage": {}, "judge_cost_calc": 0.0}
    for s in sessions:
        if s["stage"] == "judge":
            out["judge_cost_calc"] += s["cost_calc"]
            continue
        out["cost_calc"] += s["cost_calc"]
        out["cost_cli"] += s["cost_cli"]
        out["turns"] += int(s.get("turns") or 0)
        out["sessions"] += 1
        out["seconds"] += s["seconds"]
        st = out["by_stage"].setdefault(s["stage"], {"cost_calc": 0.0, "sessions": 0})
        st["cost_calc"] += s["cost_calc"]
        st["sessions"] += 1
        for model, u in (s.get("tokens") or {}).items():
            m = out["by_model"].setdefault(model, {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0})
            for k in m:
                m[k] += int(u.get(k) or 0)
    for k in ("cost_calc", "cost_cli", "judge_cost_calc", "seconds"):
        out[k] = round(out[k], 4)
    for st in out["by_stage"].values():
        st["cost_calc"] = round(st["cost_calc"], 4)
    return out


# ------------------------------------------------------------------ scoring (no model calls)

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def load_suite(task: dict):
    spec = importlib.util.spec_from_file_location(f"bench_acceptance_{task['name']}", task["hidden"] / "acceptance.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class App:
    """The built application (or BENCH_APP_CMD in selftests) as a restartable process."""

    def __init__(self, cmd: list[str], db: Path, port: int, startup_s: float, log_path: Path, env: dict | None = None):
        self.cmd, self.db, self.port, self.startup_s, self.log_path = cmd, db, port, startup_s, log_path
        self.extra_env = env or {}
        self.proc: subprocess.Popen | None = None
        self.url = f"http://127.0.0.1:{port}"

    def start(self) -> None:
        env = {**os.environ, "APP_DB_PATH": str(self.db), "ASPNETCORE_URLS": self.url,
               "ASPNETCORE_ENVIRONMENT": "Production", "DOTNET_NOLOGO": "1", **self.extra_env}
        self.log_file = open(self.log_path, "ab")
        kwargs: dict = {"stdout": self.log_file, "stderr": subprocess.STDOUT, "env": env, "cwd": str(self.db.parent)}
        if os.name != "nt":
            kwargs["start_new_session"] = True
        self.proc = subprocess.Popen(self.cmd, **kwargs)
        deadline = time.time() + self.startup_s
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"application exited with code {self.proc.returncode} during start")
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=2) as r:
                    if r.status == 200:
                        return
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        raise RuntimeError(f"no answer from /health within {self.startup_s:.0f} s")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            kill_tree(self.proc)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                pass
        self.proc = None
        if getattr(self, "log_file", None):
            self.log_file.close()
            self.log_file = None

    def restart(self) -> None:
        self.stop()
        time.sleep(1)
        self.start()


def score(cfg: dict, task: dict, ws: Path, out: Path) -> dict:
    remove_tree(out)
    out.mkdir(parents=True)
    q: dict = {"code": code_metrics(ws), "dependencies": dependencies(cfg, ws), "git": git_stats(ws)}
    dotnet = os.environ.get("BENCH_DOTNET") or shutil.which(cfg["dotnet"]["command"]) or "dotnet"
    timeout = cfg["dotnet"]["timeout_min"] * 60
    env = {**os.environ, **DOTNET_ENV}

    def dn(args, cwd, name):
        code, so, se, to = run_proc([dotnet, *args], cwd, timeout, env=env)
        (out / f"{name}.log").write_text(so + "\n" + se, encoding="utf-8")
        return (124 if to else code), so + "\n" + se

    app_dir = out / "app"
    code, text = dn(["build", task["project"], "-c", "Release", "-nologo", "-o", str(app_dir)], ws, "build-release")
    q["build_ok"] = code == 0
    results = out / "testresults"
    code, text = dn(["test", "-nologo", "--logger", "trx", "--results-directory", str(results),
                     "--collect", "XPlat Code Coverage"], ws, "test")
    q["own_tests"] = trx_counts(results)
    q["own_tests"]["exit"] = code
    q["coverage"] = coverage(results)
    analysis = out / "analysis-src"
    shutil.copytree(ws, analysis, ignore=shutil.ignore_patterns(".git", "bin", "obj", "TestResults", "*.db"))
    code, text = dn(["build", "-nologo", "-c", "Release", "-p:AnalysisMode=All", "-p:EnableNETAnalyzers=true",
                     "-p:TreatWarningsAsErrors=false", "-p:WarningsAsErrors=", "-p:RunAnalyzersDuringBuild=true"],
                    analysis, "analysis")
    q["warnings"] = warning_stats(text, q["code"]["loc"])
    remove_tree(analysis)
    q["hidden"] = hidden_tests(cfg, task, out, app_dir, dotnet, q["build_ok"])
    write_json(out / "quality.json", q)
    return q


def hidden_tests(cfg: dict, task: dict, out: Path, app_dir: Path, dotnet: str, build_ok: bool) -> dict:
    override = os.environ.get("BENCH_APP_CMD")
    if not build_ok and not override:
        return {"score": 0.0, "passed": 0, "count": 0, "error": "release build failed", "tests": [],
                "by_category": {}}
    db_dir = out / "db"
    db_dir.mkdir(exist_ok=True)
    port = free_port()
    cmd = override.format(port=port, db=db_dir / "app.db").split("\x1f") if override else \
        [dotnet, str(app_dir / task["dll"]), "--urls", f"http://127.0.0.1:{port}"]
    app = App(cmd, db_dir / "app.db", port, cfg["dotnet"]["startup_timeout_s"], out / "app.log", task["app_env"])
    suite = load_suite(task)
    try:
        app.start()
        result = suite.run_suite(app.url, app.restart)
    except Exception as e:  # noqa: BLE001
        result = {"score": 0.0, "passed": 0, "count": len(suite.TESTS), "error": str(e)[:300], "tests": [],
                  "by_category": {}}
    finally:
        app.stop()
    write_json(out / "hidden.json", result)
    return result


def trx_counts(results: Path) -> dict:
    out = {"total": 0, "passed": 0, "failed": 0}
    for trx in results.rglob("*.trx"):
        try:
            root = ET.parse(trx).getroot()
        except ET.ParseError:
            continue
        for el in root.iter():
            if el.tag.endswith("Counters"):
                for k in out:
                    out[k] += int(el.attrib.get(k, 0) or 0)
    return out


def coverage(results: Path) -> float | None:
    rates = []
    for xml in results.rglob("coverage.cobertura.xml"):
        try:
            rates.append(float(ET.parse(xml).getroot().attrib.get("line-rate", "nan")))
        except (ET.ParseError, ValueError):
            pass
    rates = [r for r in rates if r == r]
    return round(100 * max(rates), 1) if rates else None


WARN_RE = re.compile(r"(?P<file>[^\s(]+\.cs)\((?P<line>\d+),\d+\): warning (?P<code>[A-Z]+\d+)")


# Signal rather than style: compiler warnings, reliability/security/usage rules (CA2xxx, CA3xxx, CA5xxx), and the
# maintainability metrics. AnalysisMode=All also reports hundreds of style rules that say little about quality.
IMPORTANT = {"CA1502", "CA1505", "CA1506", "CA1849", "CA1806", "CA1062"}


def warning_stats(text: str, loc: int) -> dict:
    seen = set()
    by_code: dict[str, int] = {}
    for m in WARN_RE.finditer(text):
        key = (Path(m.group("file")).name, m.group("line"), m.group("code"))
        if key in seen:
            continue
        seen.add(key)
        by_code[m.group("code")] = by_code.get(m.group("code"), 0) + 1
    total = sum(by_code.values())
    important = sum(v for k, v in by_code.items() if k.startswith(("CS", "CA2", "CA3", "CA5")) or k in IMPORTANT)
    return {"total": total, "per_kloc": round(1000 * total / loc, 1) if loc else None,
            "important": important, "important_per_kloc": round(1000 * important / loc, 1) if loc else None,
            "compiler": sum(v for k, v in by_code.items() if k.startswith("CS")),
            "complexity": {k: by_code.get(k, 0) for k in ("CA1502", "CA1505", "CA1506")},
            "top": dict(sorted(by_code.items(), key=lambda kv: -kv[1])[:12])}


METHOD_RE = re.compile(r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|async|override|virtual|"
                       r"sealed|partial|extern|unsafe|new)\s+)+[\w<>\[\],.?() ]+?\s+(\w+)\s*(?:<[^>]*>)?\s*\(.*$")
CTOR_RE = re.compile(r"^\s*(?:public|private|protected|internal)\s+([A-Z]\w*)\s*\([^;]*$")
LAMBDA_RE = re.compile(r"=>\s*\{?\s*$")  # block lambda, e.g. app.MapPost("/x", (...) => {
BRANCH_RE = re.compile(r"\b(if|case|for|foreach|while|catch|when)\b|&&|\|\||\?\?|\?(?![.\[?])")


def cs_files(root: Path) -> list[Path]:
    skip = {"bin", "obj", "Migrations", "TestResults"}
    return [p for p in root.rglob("*.cs") if not skip.intersection(p.relative_to(root).parts)]


def code_metrics(ws: Path) -> dict:
    """Size, method length, approximate cyclomatic complexity, duplication; same rules for every variant."""
    src, tests = cs_files(ws / "src") if (ws / "src").exists() else [], \
        cs_files(ws / "tests") if (ws / "tests").exists() else []
    methods: list[tuple[str, int, int]] = []
    loc = 0
    windows: dict[str, int] = {}
    for path in src:
        lines = strip_comments(path.read_text(encoding="utf-8", errors="replace")).splitlines()
        code = [ln for ln in lines if ln.strip()]
        loc += len(code)
        norm = [re.sub(r"\s+", " ", ln.strip()) for ln in code if ln.strip() not in ("{", "}", "};", "});")]
        for i in range(len(norm) - 5):
            key = "\n".join(norm[i:i + 6])
            if len(key) > 120:
                windows[key] = windows.get(key, 0) + 1
        methods += method_spans(path.name, lines)
    dup_windows = sum(c - 1 for c in windows.values() if c > 1)
    lengths = sorted(m[1] for m in methods)
    cx = sorted(m[2] for m in methods)
    test_loc, test_cases = 0, 0
    for path in tests:
        text = strip_comments(path.read_text(encoding="utf-8", errors="replace"))
        test_loc += sum(1 for ln in text.splitlines() if ln.strip())
        test_cases += len(re.findall(r"\[(Fact|Theory)\b", text)) + len(re.findall(r"\[InlineData\b", text))
    big = sorted((m for m in methods if m[1] > 40 or m[2] > 10), key=lambda m: -m[1])[:10]
    return {"files": len(src), "loc": loc, "methods": len(methods),
            "method_len_max": lengths[-1] if lengths else 0,
            "method_len_p90": lengths[int(0.9 * (len(lengths) - 1))] if lengths else 0,
            "methods_over_40_lines": sum(1 for x in lengths if x > 40),
            "complexity_max": cx[-1] if cx else 0, "complexity_avg": round(statistics.mean(cx), 2) if cx else 0,
            "methods_over_complexity_10": sum(1 for x in cx if x > 10),
            "duplication_pct": round(100 * dup_windows * 6 / loc, 1) if loc else 0.0,
            "test_files": len(tests), "test_loc": test_loc, "test_cases": test_cases,
            "largest_methods": [{"method": m[0], "lines": m[1], "complexity": m[2]} for m in big]}


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"(?m)^\s*//.*$", "", text)


def method_spans(file: str, lines: list[str]) -> list[tuple[str, int, int]]:
    out = []
    i = 0
    while i < len(lines):
        line0 = lines[i]
        m = METHOD_RE.match(line0) or CTOR_RE.match(line0)
        name = m.group(1) if m else None
        if m and line0.rstrip().endswith(";") and "=>" not in line0:
            name = None  # a declaration or a call, not a method body
        if not name and LAMBDA_RE.search(line0) and not re.match(r"^\s*(if|for|foreach|while|switch|catch)\b", line0):
            name = f"lambda@{i + 1}"
        if not name or re.match(r"^\s*(if|for|foreach|while|switch|using|return|new|catch)\b", line0):
            i += 1
            continue
        j, depth, opened, body = i, 0, False, []
        while j < len(lines):
            line = re.sub(r'"(?:\\.|[^"\\])*"', '""', lines[j])
            after = line.split("=>", 1)[1].strip() if "=>" in line else ""
            if "=>" in line and not opened and "{" not in line.split("=>", 1)[0] and after and \
                    not after.startswith("{"):
                k = j
                while k < len(lines) and not lines[k].rstrip().endswith(";"):
                    k += 1
                body = lines[i:k + 1]
                j = k
                break
            depth += line.count("{") - line.count("}")
            opened = opened or "{" in line
            body.append(lines[j])
            if opened and depth <= 0:
                break
            if not opened and line.rstrip().endswith(";"):
                if not any("=>" in b for b in body):
                    body = []  # an abstract or interface member without a body
                break
            j += 1
        if body:
            text = "\n".join(re.sub(r'"(?:\\.|[^"\\])*"', '""', b) for b in body)
            out.append((f"{file}:{name}", len([b for b in body if b.strip()]),
                        1 + len(BRANCH_RE.findall(text))))
        i = max(j, i) + 1
    return out


def dependencies(cfg: dict, ws: Path) -> dict:
    names = set()
    for path in list(ws.rglob("*.csproj")) + list(ws.rglob("Directory.Packages.props")):
        if {"bin", "obj"}.intersection(path.relative_to(ws).parts):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        names.update(re.findall(r'<Package(?:Reference|Version)\s+Include="([^"]+)"', text))
    allowed = tuple(cfg.get("allowed_packages", []))
    return {"packages": sorted(names), "not_allowed": sorted(n for n in names if not n.startswith(allowed))}


def git_stats(ws: Path) -> dict:
    try:
        commits = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=ws, capture_output=True, text=True,
                                 check=True).stdout.strip()
        stat = subprocess.run(["git", "diff", "--shortstat", "HEAD~" + str(max(int(commits) - 1, 0)), "HEAD"],
                              cwd=ws, capture_output=True, text=True).stdout
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ws, capture_output=True, text=True).stdout
    except (subprocess.CalledProcessError, OSError, ValueError):
        return {}
    nums = dict((k, int(v)) for v, k in re.findall(r"(\d+) (insertion|deletion)", stat))
    return {"commits": int(commits), "insertions": nums.get("insertion", 0), "deletions": nums.get("deletion", 0),
            "uncommitted_files": len([ln for ln in dirty.splitlines() if ln.strip()])}


# ------------------------------------------------------------------ commands

def selected_variants(cfg: dict, names: str | None) -> list[dict]:
    variants = cfg["variants"]
    if names:
        wanted = [n.strip() for n in names.split(",") if n.strip()]
        unknown = set(wanted) - {v["name"] for v in variants}
        if unknown:
            raise SystemExit(f"unknown variants: {', '.join(sorted(unknown))}")
        return [v for v in variants if v["name"] in wanted]
    return [v for v in variants if v.get("enabled", True)]


def bench_dir(cfg: dict, name: str | None) -> Path:
    root = Path(cfg["out_dir"])
    if name:
        return root / name
    runs = sorted((p for p in root.glob("*") if (p / "manifest.json").exists()), key=lambda p: p.stat().st_mtime)
    if not runs:
        raise SystemExit(f"no benchmark runs in {root}")
    return runs[-1]


def preflight(cfg: dict) -> dict:
    env: dict = {"claude": None, "dotnet": None, "python": sys.version.split()[0], "factory_commit": None}
    claude = find_claude(cfg)
    dotnet = os.environ.get("BENCH_DOTNET") or shutil.which(cfg["dotnet"]["command"])
    missing = [n for n, p in (("claude", claude), ("dotnet", dotnet), ("git", shutil.which("git"))) if not p]
    if missing:
        raise SystemExit(f"missing on PATH: {', '.join(missing)}")
    for key, exe in (("claude", claude), ("dotnet", dotnet)):
        code, out, err, _ = run_proc([exe, "--version"], REPO, 60)
        env[key] = (out or err).strip().splitlines()[0] if (out or err).strip() else f"exit {code}"
    try:
        env["factory_commit"] = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True,
                                               text=True).stdout.strip()
    except OSError:
        pass
    return env


def cmd_run(a) -> int:
    cfg = load_config()
    if a.reps:
        cfg["reps"] = a.reps
    variants = selected_variants(cfg, a.variants)
    name = a.name or dt.datetime.now().strftime("%Y%m%d-%H%M")
    out = Path(cfg["out_dir"]) / name
    manifest = read_json(out / "manifest.json") or {}
    previous = manifest_task(manifest)
    task_name = a.task or previous or cfg.get("task", "stayengine")
    if previous and previous != task_name:
        raise SystemExit(f"run '{name}' was started with task '{previous}'; use another --name for '{task_name}'")
    task = load_task(task_name)
    env = preflight(cfg)
    manifest.update({"name": name, "task": task_name, "task_title": task.get("title"),
                     "created": manifest.get("created") or now_iso(), "updated": now_iso(),
                     "environment": env, "reps": cfg["reps"], "variants": variants, "models": cfg["models"],
                     "prices": cfg["prices"], "judge": cfg.get("judge"), "brief_sha": sha(task["brief"]),
                     "suite_sha": sha(task["hidden"] / "acceptance.py"),
                     "prompts_sha": {p.stem: sha(p) for p in sorted(PROMPTS.glob("*.md"))}})
    write_json(out / "manifest.json", manifest)
    jobs = [(v, r) for r in range(1, cfg["reps"] + 1) for v in variants]  # interleaved: rep 1 of all variants first
    todo = [(v, r) for v, r in jobs if not (read_json(out / v["name"] / f"rep-{r}" / "metrics.json") or {})
            .get("complete")]
    log(f"benchmark '{name}' in {out}: {len(jobs) - len(todo)} of {len(jobs)} repetitions already finished, "
        f"{len(todo)} to run ({', '.join(v['name'] for v in variants)}; {cfg['reps']} reps; task {task_name})")
    log(f"claude: {env['claude']}; dotnet: {env['dotnet']}")
    stop = threading.Event()
    failures: list[str] = []

    def job(v, r):
        if stop.is_set():
            return
        rep = Rep(cfg, task, out, v, r, judge=not a.no_judge)
        try:
            m = rep.run()
            h = m["quality"]["hidden"]
            log(f"{rep.label}: hidden {h.get('score')}% ({h.get('passed')}/{h.get('count')}), build cost "
                f"${m['totals']['cost_calc']:.2f}, {m['wall_seconds'] // 60} min")
        except LimitReached as e:
            stop.set()
            failures.append(str(e))
            log(f"usage limit: {e}. Stopping; run the same command later to resume.")
        except Exception as e:  # noqa: BLE001 - one broken repetition must not stop the others
            failures.append(f"{rep.label}: {type(e).__name__}: {e}")
            log(f"{rep.label}: failed: {type(e).__name__}: {e}")

    try:
        if a.parallel > 1:
            with concurrent.futures.ThreadPoolExecutor(a.parallel) as pool:
                list(pool.map(lambda vr: job(*vr), todo))
        else:
            for v, r in todo:
                job(v, r)
    except KeyboardInterrupt:
        log("interrupted; finished repetitions are kept, run the same command to resume")
        return 130
    manifest["updated"] = now_iso()
    write_json(out / "manifest.json", manifest)
    log(f"done. Report: python sdlc/bench/bench.py report {name}")
    if failures:
        log("problems:\n  " + "\n  ".join(failures))
    report_paths = write_report(cfg, [out])
    log(f"report: {report_paths[0]}")
    return 1 if failures else 0


def manifest_task(manifest: dict) -> str | None:
    """Task of an existing run; runs made before tasks existed used the DeskBooking brief."""
    if not manifest:
        return None
    return manifest.get("task") or "deskbooking"


def sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def cmd_status(a) -> int:
    cfg = load_config()
    out = bench_dir(cfg, a.name)
    manifest = read_json(out / "manifest.json") or {}
    print(f"{out}")
    for v in manifest.get("variants", []):
        row = []
        for r in range(1, manifest.get("reps", 0) + 1):
            m = read_json(out / v["name"] / f"rep-{r}" / "metrics.json")
            row.append("done" if m and m.get("complete") else ("started" if m else "-"))
        print(f"  {v['name']:<16} {' '.join(f'{x:<8}' for x in row)}")
    return 0


def cmd_rescore(a) -> int:
    cfg = load_config()
    out = bench_dir(cfg, a.name)
    rep_dir = out / a.variant / f"rep-{a.rep}"
    m = read_json(rep_dir / "metrics.json")
    if not m:
        raise SystemExit(f"no metrics in {rep_dir}")
    task = load_task(manifest_task(read_json(out / "manifest.json") or {}) or cfg.get("task", "stayengine"))
    m["quality"] = score(cfg, task, rep_dir / "workspace", rep_dir / "score")
    m["rescored"] = now_iso()
    write_json(rep_dir / "metrics.json", m)
    print(json.dumps({"hidden": m["quality"]["hidden"].get("score"), "build_ok": m["quality"]["build_ok"]}))
    return 0


def cmd_report(a) -> int:
    cfg = load_config()
    dirs = [bench_dir(cfg, n) for n in a.names] if a.names else [bench_dir(cfg, None)]
    paths = write_report(cfg, dirs)
    print((paths[0].read_text(encoding="utf-8")))
    print(f"\nreport: {paths[0]}\n        {paths[1]}")
    return 0


# ------------------------------------------------------------------ report

def mean(values):
    vals = [v for v in values if isinstance(v, (int, float))]
    return statistics.mean(vals) if vals else None


def spread(values):
    vals = [v for v in values if isinstance(v, (int, float))]
    return (min(vals), max(vals)) if vals else (None, None)


def collect(out: Path) -> dict[str, list[dict]]:
    manifest = read_json(out / "manifest.json") or {}
    data: dict[str, list[dict]] = {}
    for v in manifest.get("variants", []):
        for rep_dir in sorted((out / v["name"]).glob("rep-*")):
            m = read_json(rep_dir / "metrics.json")
            if m and m.get("complete"):
                data.setdefault(v["name"], []).append(m)
    return data


def summarize(reps: list[dict]) -> dict:
    def q(path):
        vals = []
        for m in reps:
            cur = m
            for p in path.split("."):
                cur = cur.get(p) if isinstance(cur, dict) else None
            vals.append(cur)
        return vals

    hidden = q("quality.hidden.score")
    cost = q("totals.cost_calc")
    sec = [((m["quality"]["hidden"].get("by_category") or {}).get("security") or {}) for m in reps]
    sec_pct = [100 * s["passed"] / s["total"] if s.get("total") else None for s in sec]
    corrections = [m["corrections"]["build_fix_sessions"] + m["corrections"]["design_fixes"] for m in reps]
    review = [m["corrections"]["review"]["blocker"] + m["corrections"]["review"]["major"] for m in reps]
    tokens_in = [sum(u["input"] + u["cache_read"] + u["cache_write"] for u in m["totals"]["by_model"].values())
                 for m in reps]
    tokens_out = [sum(u["output"] for u in m["totals"]["by_model"].values()) for m in reps]
    judge = [((m.get("judge") or {}).get("overall")) for m in reps]
    s = {"reps": len(reps), "planner": reps[0]["planner"], "coder": reps[0]["coder"],
         "reviewer": reps[0].get("reviewer") or reps[0]["planner"], "mode": reps[0]["mode"],
         "hidden": mean(hidden), "hidden_range": spread(hidden), "security": mean(sec_pct), "cost": mean(cost),
         "cost_range": spread(cost), "cost_cli": mean(q("totals.cost_cli")), "tokens_in": mean(tokens_in),
         "tokens_out": mean(tokens_out), "turns": mean(q("totals.turns")), "minutes": mean(
             [x / 60 for x in q("wall_seconds") if x]), "build_fixes": mean(corrections),
         "tasks_failed": mean(q("corrections.tasks_failed")), "review_blocker_major": mean(review),
         "build_ok": mean([1 if x else 0 for x in q("quality.build_ok")]),
         "own_tests": mean(q("quality.own_tests.total")), "own_tests_failed": mean(q("quality.own_tests.failed")),
         "coverage": mean(q("quality.coverage")), "loc": mean(q("quality.code.loc")),
         "method_len_max": mean(q("quality.code.method_len_max")),
         "methods_over_40": mean(q("quality.code.methods_over_40_lines")),
         "complexity_max": mean(q("quality.code.complexity_max")),
         "duplication": mean(q("quality.code.duplication_pct")), "warnings_kloc": mean(q("quality.warnings.important_per_kloc")),
         "bad_packages": mean([len(x or []) for x in q("quality.dependencies.not_allowed")]),
         "judge": mean(judge), "judge_cost": mean(q("totals.judge_cost_calc"))}
    s["value"] = (s["hidden"] / s["cost"]) if s["hidden"] is not None and s["cost"] else None
    by_stage: dict[str, list[float]] = {}
    for m in reps:
        for stage, v in m["totals"]["by_stage"].items():
            by_stage.setdefault(stage, []).append(v["cost_calc"])
    s["cost_by_stage"] = {k: statistics.mean(v) for k, v in by_stage.items()}
    fails: dict[str, int] = {}
    for m in reps:
        for t in m["quality"]["hidden"].get("tests") or []:
            if not t["passed"]:
                fails[t["id"]] = fails.get(t["id"], 0) + 1
    s["failed_tests"] = fails
    s["judge_scores"] = {k: mean([((m.get("judge") or {}).get("scores") or {}).get(k) for m in reps])
                         for k in ("correctness", "security", "robustness", "simplicity", "readability", "tests")}
    return s


def pareto(summary: dict[str, dict]) -> set[str]:
    pts = {k: (v["hidden"], v["cost"]) for k, v in summary.items() if v["hidden"] is not None and v["cost"]}
    front = set()
    for k, (h, c) in pts.items():
        if not any((h2 >= h and c2 <= c) and (h2 > h or c2 < c) for k2, (h2, c2) in pts.items() if k2 != k):
            front.add(k)
    return front


def fmt(v, digits=1, prefix="", suffix=""):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{prefix}{v:.{digits}f}{suffix}"
    return f"{prefix}{v}{suffix}"


def verdict(summary: dict[str, dict]) -> list[str]:
    ok = {k: v for k, v in summary.items() if v["hidden"] is not None}
    if not ok:
        return ["Brak ukończonych powtórzeń."]
    best_q = max(ok, key=lambda k: ok[k]["hidden"])
    cheapest = min(ok, key=lambda k: ok[k]["cost"] or 1e9)
    best_v = max(ok, key=lambda k: ok[k]["value"] or 0)
    lines = [f"- Najwyższa jakość (ukryte testy): **{best_q}** ({fmt(ok[best_q]['hidden'])}%, "
             f"${fmt(ok[best_q]['cost'], 2)} za aplikację).",
             f"- Najtaniej: **{cheapest}** (${fmt(ok[cheapest]['cost'], 2)}, {fmt(ok[cheapest]['hidden'])}%).",
             f"- Najlepszy stosunek jakości do ceny: **{best_v}** ({fmt(ok[best_v]['value'], 1)} pkt/$)."]
    base = "opus-opus"
    if base in ok:
        o = ok[base]
        lines.append(f"- Względem {base} (Opus w każdej roli):")
        for k in sorted(ok):
            if k == base:
                continue
            f = ok[k]
            dq, dc = f["hidden"] - o["hidden"], (f["cost"] or 0) - (o["cost"] or 0)
            lo_f, hi_f = f["hidden_range"]
            lo_o, hi_o = o["hidden_range"]
            overlap = lo_f is not None and lo_o is not None and not (lo_f > hi_o or lo_o > hi_f)
            pct = f" ({100 * dc / o['cost']:+.0f}%)" if o.get("cost") else ""
            fixes = (f["build_fixes"] or 0) - (o["build_fixes"] or 0)
            lines.append(f"  - **{k}** ({role_label(f)}): jakość {dq:+.1f} pkt, koszt {dc:+.2f} ${pct}, "
                         f"poprawki builda {fixes:+.1f}"
                         + ("; różnica jakości w granicach rozrzutu powtórzeń" if overlap else "") + ".")
    if any(v["reps"] < 3 for v in ok.values()):
        lines.append("- Uwaga: mniej niż 3 powtórzenia w części wariantów; różnice kilku punktów to jeszcze szum.")
    return lines


def role_label(s: dict) -> str:
    return f"plan {short(s['planner'])}, kod {short(s['coder'])}, review {short(s['reviewer'])}"


def write_report(cfg: dict, dirs: list[Path]) -> tuple[Path, Path]:
    runs = [(d.name, {k: summarize(v) for k, v in collect(d).items()}) for d in dirs]
    target = dirs[0] if len(dirs) == 1 else Path(cfg["out_dir"]) / ("compare-" + "-vs-".join(d.name for d in dirs))
    target.mkdir(parents=True, exist_ok=True)
    md = [f"# Benchmark modeli: {', '.join(n for n, _ in runs)}", ""]
    for name, summary in runs:
        front = pareto(summary)
        mf = read_json(Path(cfg["out_dir"]) / name / "manifest.json") or {}
        md += [f"## {name} (zadanie: {mf.get('task_title') or manifest_task(mf) or '?'})", "", *verdict(summary), ""]
        md += ["| Wariant | Plan / kod / review | Powt. | Ukryte testy % | Bezpiecz. % | Koszt $ | Pkt/$ | Tokeny wej. (z cache) / wyj. (tys.) |"
               " Tury | Min | Poprawki builda | Blocker+major z review | Front Pareto |",
               "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for k, s in sorted(summary.items(), key=lambda kv: -(kv[1]["hidden"] or 0)):
            lo, hi = s["hidden_range"]
            md.append(f"| {k} | {short(s['planner'])} / {short(s['coder'])} / {short(s['reviewer'])} | {s['reps']} | {fmt(s['hidden'])} "
                      f"({fmt(lo)}–{fmt(hi)}) | {fmt(s['security'], 0)} | {fmt(s['cost'], 2)} | {fmt(s['value'], 1)} | "
                      f"{fmt((s['tokens_in'] or 0) / 1000, 0)} / {fmt((s['tokens_out'] or 0) / 1000, 0)} | "
                      f"{fmt(s['turns'], 0)} | {fmt(s['minutes'], 0)} | {fmt(s['build_fixes'])} | "
                      f"{fmt(s['review_blocker_major'])} | {'tak' if k in front else ''} |")
        md += ["", "### Jakość kodu (średnie z powtórzeń)", "",
               "| Wariant | LOC | Najdłuższa metoda | Metod > 40 linii | Maks. złożoność | Duplikacja % |"
               " Istotne ostrzeżenia / KLOC | Własne testy (nieudane) | Pokrycie % | Niedozwolone pakiety | Ocena sędziego |",
               "|---|---|---|---|---|---|---|---|---|---|---|"]
        for k, s in sorted(summary.items()):
            md.append(f"| {k} | {fmt(s['loc'], 0)} | {fmt(s['method_len_max'], 0)} | {fmt(s['methods_over_40'])} | "
                      f"{fmt(s['complexity_max'], 0)} | {fmt(s['duplication'])} | {fmt(s['warnings_kloc'])} | "
                      f"{fmt(s['own_tests'], 0)} ({fmt(s['own_tests_failed'], 0)}) | {fmt(s['coverage'])} | "
                      f"{fmt(s['bad_packages'], 0)} | {fmt(s['judge'])} |")
        md += ["", "### Ocena sędziego (ślepa, 1–10)", "",
               "| Wariant | Poprawność | Bezpiecz. | Odporność | Prostota | Czytelność | Testy |",
               "|---|---|---|---|---|---|---|"]
        for k, s in sorted(summary.items()):
            j = s["judge_scores"]
            md.append(f"| {k} | " + " | ".join(fmt(j[x]) for x in ("correctness", "security", "robustness",
                                                                    "simplicity", "readability", "tests")) + " |")
        md += ["", "### Koszt per etap ($, średnio)", ""]
        stages = sorted({st for s in summary.values() for st in s["cost_by_stage"]})
        md += ["| Wariant | " + " | ".join(stages) + " |", "|---|" + "---|" * len(stages)]
        for k, s in sorted(summary.items()):
            md.append(f"| {k} | " + " | ".join(fmt(s["cost_by_stage"].get(st), 2) for st in stages) + " |")
        md += ["", "### Które ukryte testy padały (liczba powtórzeń)", ""]
        tests = sorted({t for s in summary.values() for t in s["failed_tests"]})
        if tests:
            md += ["| Test | " + " | ".join(sorted(summary)) + " |", "|---|" + "---|" * len(summary)]
            for t in tests:
                md.append(f"| {t} | " + " | ".join(str(summary[k]["failed_tests"].get(t, "")) for k in sorted(summary))
                          + " |")
        else:
            md.append("Żaden.")
        judge_cost = sum((s["judge_cost"] or 0) * s["reps"] for s in summary.values())
        build_cost = sum((s["cost"] or 0) * s["reps"] for s in summary.values())
        md += ["", f"Koszt całego przebiegu: budowa ${build_cost:.2f}, sędzia ${judge_cost:.2f} "
                   "(koszt sędziego nie wchodzi do kosztu wariantu).", ""]
    if len(runs) > 1:
        md += ["## Porównanie przebiegów", "", "| Wariant | " + " | ".join(
            f"{n}: testy % / $" for n, _ in runs) + " |", "|---|" + "---|" * len(runs)]
        for k in sorted({k for _, s in runs for k in s}):
            cells = []
            for _, s in runs:
                v = s.get(k)
                cells.append(f"{fmt(v['hidden'])} / {fmt(v['cost'], 2)}" if v else "-")
            md.append(f"| {k} | " + " | ".join(cells) + " |")
    md += ["", "Metodyka: sdlc/bench/README.md. Koszt liczony z tokenów wg cennika w bench.json (kolumna Koszt); "
               "ukryte testy są jedyną miarą „bliskości ideału”, ocena sędziego jest pomocnicza."]
    md_path = target / "report.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    html_path = target / "report.html"
    html_path.write_text(render_html(runs, "\n".join(md)), encoding="utf-8")
    write_json(target / "report.json", {n: s for n, s in runs})
    return md_path, html_path


def short(model: str) -> str:
    return re.sub(r"^claude-", "", model or "")


def render_html(runs: list[tuple[str, dict]], md: str) -> str:
    """Self-contained page: cost vs hidden-test score per repetition, then the markdown tables rendered."""
    colors = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#4b5563"]
    points = []
    for _, summary in runs:
        for k in summary:
            if k not in [p[0] for p in points]:
                points.append((k, colors[len(points) % len(colors)]))
    color = dict(points)
    charts = []
    for name, summary in runs:
        pts = [(k, s["cost"], s["hidden"]) for k, s in summary.items() if s["cost"] is not None and s["hidden"] is not None]
        if not pts:
            continue
        max_c = max(c for _, c, _ in pts) * 1.15 or 1
        w, h, pad = 560, 320, 48
        svg = [f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="koszt vs jakość">',
               f'<line x1="{pad}" y1="{h - pad}" x2="{w - 10}" y2="{h - pad}" stroke="#999"/>',
               f'<line x1="{pad}" y1="10" x2="{pad}" y2="{h - pad}" stroke="#999"/>',
               f'<text x="{w / 2}" y="{h - 10}" text-anchor="middle" font-size="12">koszt aplikacji ($)</text>',
               f'<text x="14" y="{h / 2}" font-size="12" transform="rotate(-90 14 {h / 2})" text-anchor="middle">'
               'ukryte testy (%)</text>']
        for tick in range(0, 101, 20):
            y = h - pad - (h - pad - 10) * tick / 100
            svg.append(f'<text x="{pad - 6}" y="{y + 4}" font-size="10" text-anchor="end">{tick}</text>')
        for i in range(5):
            c = max_c * i / 4
            x = pad + (w - pad - 10) * i / 4
            svg.append(f'<text x="{x}" y="{h - pad + 14}" font-size="10" text-anchor="middle">{c:.2f}</text>')
        for k, c, hq in pts:
            x = pad + (w - pad - 10) * c / max_c
            y = h - pad - (h - pad - 10) * hq / 100
            svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{color[k]}"/>'
                       f'<text x="{x + 10:.1f}" y="{y + 4:.1f}" font-size="12">{html.escape(k)}</text>')
        svg.append("</svg>")
        charts.append(f"<h2>{html.escape(name)}: jakość vs koszt (średnie)</h2>" + "".join(svg))
    body = md_to_html(md)
    return ("<!DOCTYPE html><html lang='pl'><meta charset='utf-8'><title>Benchmark modeli</title><style>"
            "body{font:14px/1.5 system-ui,sans-serif;max-width:1200px;margin:24px auto;padding:0 16px;color:#111}"
            "table{border-collapse:collapse;margin:8px 0 20px;font-size:13px}td,th{border:1px solid #ddd;"
            "padding:4px 8px;text-align:right}td:first-child,th:first-child{text-align:left}th{background:#f4f4f5}"
            "@media(prefers-color-scheme:dark){body{background:#111;color:#eee}th{background:#222}td,th{border-color:#333}}"
            "</style><body>" + "".join(charts) + body + "</body></html>")


def md_to_html(md: str) -> str:
    out, table = [], []

    def inline(s: str) -> str:
        s = html.escape(s)
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)

    def flush():
        if table:
            rows = [r for r in table if not re.match(r"^\|[-|\s]+\|$", r)]
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            out.append("<table><tr>" + "".join(f"<th>{inline(c)}</th>" for c in cells[0]) + "</tr>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in cells[1:])
                       + "</table>")
            table.clear()

    for line in md.splitlines():
        if line.startswith("|"):
            table.append(line)
            continue
        flush()
        if line.startswith("### "):
            out.append(f"<h3>{inline(line[4:])}</h3>")
        elif line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{inline(line[2:])}</h1>")
        elif line.startswith("- "):
            out.append(f"<p>• {inline(line[2:])}</p>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    flush()
    return "\n".join(out)


# ------------------------------------------------------------------ selftest

def cmd_selftest(a) -> int:
    """For each task: the hidden suite must pass on the reference implementation and catch every seeded bug
    (task.json "mutations")."""
    import tempfile
    names = [a.task] if a.task else sorted(p.name for p in TASKS.iterdir() if (p / "task.json").exists())
    ok = True
    for name in names:
        task = load_task(name)
        print(f"== {name}: {task.get('title', '')}")
        suite = load_suite(task)
        ref = (task["hidden"] / "reference_app.py").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            cases = [("reference", ref)] + [(n, ref.replace(old, new)) for n, old, new in task.get("mutations", [])]
            for i, (case, source) in enumerate(cases):
                if case != "reference" and source == ref:
                    print(f"FAIL {case}: mutation did not apply")
                    ok = False
                    continue
                app_py = Path(tmp) / f"app_{i}.py"
                app_py.write_text(source, encoding="utf-8")
                db = Path(tmp) / f"app_{i}.db"
                port = free_port()
                app = App([sys.executable, str(app_py), "--port", str(port), "--db", str(db)], db, port, 20,
                          Path(tmp) / f"app_{i}.log", task["app_env"])
                try:
                    app.start()
                    r = suite.run_suite(app.url, app.restart)
                finally:
                    app.stop()
                failed = [t["id"] for t in r["tests"] if not t["passed"]]
                good = (not failed) if case == "reference" else bool(failed)
                ok &= good
                print(f"{'ok  ' if good else 'FAIL'} {case:<28} score {r['score']:>5}%  "
                      + (f"caught by: {', '.join(failed)}" if case != "reference" else
                         f"{r['passed']}/{r['count']} tests" + (f"; failed: {failed}" if failed else "")))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="build every enabled variant N times, then score and report")
    r.add_argument("--name", help="folder name of this benchmark run (default: date-time); same name resumes")
    r.add_argument("--task", help="task under sdlc/bench/tasks (default: bench.json 'task'; a resumed run keeps its own)")
    r.add_argument("--variants", help="comma-separated variant names (default: enabled ones in bench.json)")
    r.add_argument("--reps", type=int, help="repetitions per variant (default: bench.json)")
    r.add_argument("--parallel", type=int, default=1, help="repetitions at the same time (default 1)")
    r.add_argument("--no-judge", action="store_true", help="skip the blind model judge")
    rp = sub.add_parser("report", help="report of one run, or comparison of several runs")
    rp.add_argument("names", nargs="*")
    st = sub.add_parser("status", help="progress of a run")
    st.add_argument("name", nargs="?")
    rs = sub.add_parser("rescore", help="score a finished repetition again")
    rs.add_argument("name")
    rs.add_argument("variant")
    rs.add_argument("rep", type=int)
    sf = sub.add_parser("selftest", help="check the hidden acceptance suites against the references and seeded bugs")
    sf.add_argument("--task", help="only this task (default: all)")
    a = p.parse_args(argv)
    return {"run": cmd_run, "report": cmd_report, "status": cmd_status, "rescore": cmd_rescore,
            "selftest": cmd_selftest}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
