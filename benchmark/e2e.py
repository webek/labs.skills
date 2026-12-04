#!/usr/bin/env python3
"""End-to-end harness benchmark: the whole factory lifecycle for one brief, once per tool (stdlib only).

  e2e.py check [--tool copilot|factory]              is everything installed, in a supported version, signed in
  e2e.py probe --tool T                              one tiny session: shows what usage data the tool really reports
  e2e.py run --tool T --name N --remote URL          HUMAN ONLY: build the application from the brief; same command resumes
  e2e.py status --name N                             rounds, phase, tokens, cost so far
  e2e.py score --tool T --name N [--no-hidden]       build, tests, code metrics, artifacts, security, hidden tests
  e2e.py pack --tool T --name N                      one zip with every measurement (and the repository as a git bundle)
  e2e.py report DIR_OR_ZIP [DIR_OR_ZIP ...]          comparison report (md + html) from one or more result folders
  e2e.py selftest                                    parsers, cost, workspace preparation, report; no model is called

`run` plays the person: it starts one fresh headless session per round in a clean copy of the factory, records
every session (prompt, raw output, usage, time, phase), answers interview questions and Q-### decisions from the
answer file, approves gates, and logs every question with its answer. It refuses to run inside an agent session.
Method, measures, and limits of the comparison: README.md next to this file. Config: e2e.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, str(FACTORY / "sdlc" / "bench"))
import bench  # noqa: E402  (process helpers, .NET metrics, markdown renderer of the model benchmark)

PHASES = ["intake", "discovery", "requirements", "use-cases", "architecture", "ux", "implementation",
          "verification", "documentation", "acceptance", "deployment"]
GATES = {"G1": "ux", "G2": "acceptance", "G3": "deployment"}
TOKENS = ("input", "output", "cache_read", "cache_write")
SESSION_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CODEX_THREAD_ID", "CODEX_SANDBOX", "FACTORY_SESSION_ID",
               "SDLC_RUNNER_TASK", "COPILOT_AGENT_SESSION_ID")
UNSAFE = re.compile(r"--yolo|--allow-all\b|skip-permissions|bypassPermissions|danger-full-access", re.I)
LIMIT = re.compile(r"usage limit|rate[ -]?limit|hit your [\w -]*limit|quota|too many requests|\b429\b|"
                   r"out of (?:tokens|credits)|insufficient (?:tokens|credits)|credits? (?:exhausted|depleted)", re.I)
SKIP_DIRS = {"node_modules", "bin", "obj", ".git", "dist", ".vite", "TestResults"}


def log(msg: str) -> None:
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def load_config() -> dict:
    return json.loads((HERE / "e2e.json").read_text(encoding="utf-8"))


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def sh(cmd: list[str], cwd: Path, timeout: float = 300, env: dict | None = None, stdout_only: bool = False) -> tuple[int, str]:
    """(exit code, output). stdout_only for output that is parsed (JSON): warnings on stderr must not break it."""
    try:
        cmd = [shutil.which(cmd[0]) or cmd[0]] + cmd[1:]
        code, out, err, _ = bench.run_proc(cmd, cwd, timeout, env=env)
    except OSError as e:
        return 127, str(e)
    if stdout_only:
        return code, out.strip()
    return code, (out + ("\n" + err if err.strip() else "")).strip()


def find_program(tool: dict) -> str | None:
    found = shutil.which(tool["program"])
    if found:
        return found
    hits = []
    for pattern in tool.get("search", []):
        hits += glob.glob(os.path.expandvars(pattern))
    return sorted(hits)[-1] if hits else None


def results_root(cfg: dict) -> Path:
    """Measurements live in this repository (benchmark/runs, ignored by git) unless out_dir is absolute."""
    path = Path(os.path.expanduser(cfg["out_dir"]))
    return path if path.is_absolute() else HERE / path


def rep_dir(cfg: dict, name: str, tool: str, rep: int = 1) -> Path:
    return results_root(cfg) / name / tool / f"rep-{rep}"


def workspace_of(cfg: dict, out: Path) -> Path:
    """The application repository: outside this repository, so agents cannot reach the hidden tests from it."""
    recorded = (read_json(out / "manifest.json", {}) or {}).get("workspace")
    if recorded:
        return Path(recorded)
    if (out / "workspace").exists() or not out.is_relative_to(results_root(cfg)):
        return out / "workspace"
    return Path(os.path.expanduser(cfg["workspace_dir"])) / out.relative_to(results_root(cfg)) / "workspace"


# ------------------------------------------------------------------ usage parsing

def empty_usage() -> dict:
    return {"tokens": dict.fromkeys(TOKENS, 0), "by_model": {}, "native": None, "premium_requests": None,
            "turns": None, "tool_duration_s": None, "session_id": None, "last_message": "", "is_error": False,
            "source": "none"}


def add_tokens(target: dict, extra: dict) -> None:
    for k in TOKENS:
        target[k] = target.get(k, 0) + int(extra.get(k, 0) or 0)


def parse_droid(stdout: str, model: str) -> dict:
    """`droid exec -o json`: one result object with usage{input_tokens, ..., factory_credits}."""
    u = empty_usage()
    for line in reversed(stdout.strip().splitlines()):
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict) or not ("usage" in data or "result" in data):
            continue
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        tokens = {"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0),
                  "cache_read": usage.get("cache_read_input_tokens", 0),
                  "cache_write": usage.get("cache_creation_input_tokens", 0)}
        add_tokens(u["tokens"], tokens)
        u["by_model"][model] = dict(u["tokens"])
        u.update(native=usage.get("factory_credits"), turns=data.get("num_turns"), session_id=data.get("session_id"),
                 tool_duration_s=round(data["duration_ms"] / 1000, 1) if data.get("duration_ms") else None,
                 last_message=str(data.get("result") or "")[-4000:], source="droid-json" if usage else "none",
                 is_error=bool(data.get("is_error")) or str(data.get("subtype", "")).startswith("error"))
        return u
    u["last_message"] = stdout[-4000:]
    return u


def otel_value(v):
    if not isinstance(v, dict):
        return v
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in v:
            return int(v[key]) if key == "intValue" else v[key]
    return None


def otel_attrs(rec: dict) -> dict:
    a = rec.get("attributes")
    if isinstance(a, list):
        return {kv.get("key"): otel_value(kv.get("value")) for kv in a if isinstance(kv, dict)}
    return a if isinstance(a, dict) else {}


def otel_records(obj):
    """Every span or event (a dict with a name and attributes) in an OTLP/JSON or flat JSON line."""
    if isinstance(obj, dict):
        if "name" in obj and "attributes" in obj:
            yield obj
        for v in obj.values():
            yield from otel_records(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from otel_records(v)


def parse_copilot_otel(path: Path, model: str, input_includes_cache: bool = True) -> dict:
    """Copilot CLI OpenTelemetry file: tokens per model from `chat` spans (else root `invoke_agent` spans),
    AI credits from github.copilot.nano_aiu of root agent spans, premium requests from the shutdown event."""
    u = empty_usage()
    chat, roots = [], []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return u
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        for rec in otel_records(obj):
            a, name = otel_attrs(rec), str(rec.get("name", ""))
            op = str(a.get("gen_ai.operation.name", ""))
            if a.get("github.copilot.total_premium_requests") is not None:
                u["premium_requests"] = (u["premium_requests"] or 0) + float(a["github.copilot.total_premium_requests"])
            if "gen_ai.usage.input_tokens" not in a and "github.copilot.nano_aiu" not in a:
                continue
            if op == "chat" or name.startswith("chat"):
                chat.append(a)
            elif (op == "invoke_agent" or name.startswith("invoke_agent")) and not rec.get("parentSpanId"):
                roots.append((rec, a))
    for rec, a in roots:
        if a.get("github.copilot.nano_aiu") is not None:
            u["native"] = (u["native"] or 0) + float(a["github.copilot.nano_aiu"]) / 1e9
        if a.get("github.copilot.turn_count") is not None:
            u["turns"] = (u["turns"] or 0) + int(a["github.copilot.turn_count"])
        u["session_id"] = a.get("gen_ai.conversation.id") or u["session_id"]
        try:
            span = (int(rec["endTimeUnixNano"]) - int(rec["startTimeUnixNano"])) / 1e9
            u["tool_duration_s"] = round((u["tool_duration_s"] or 0) + span, 1)
        except (KeyError, TypeError, ValueError):
            pass
    for a in chat or [a for _, a in roots]:
        m = str(a.get("gen_ai.response.model") or a.get("gen_ai.request.model") or model)
        cache_read = int(a.get("gen_ai.usage.cache_read.input_tokens", 0) or 0)
        cache_write = int(a.get("gen_ai.usage.cache_write.input_tokens", 0) or 0)
        inp = int(a.get("gen_ai.usage.input_tokens", 0) or 0)
        if input_includes_cache:
            inp = max(inp - cache_read - cache_write, 0)
        t = {"input": inp, "output": int(a.get("gen_ai.usage.output_tokens", 0) or 0),
             "cache_read": cache_read, "cache_write": cache_write}
        add_tokens(u["by_model"].setdefault(m, dict.fromkeys(TOKENS, 0)), t)
        add_tokens(u["tokens"], t)
    if chat or roots:
        u["source"] = "copilot-otel:" + ("chat-spans" if chat else "agent-spans")
    return u


def price_key(model: str) -> str:
    return re.sub(r"(\d)\.(\d)", r"\1-\2", model.lower())


def cost_usd(cfg: dict, by_model: dict) -> float | None:
    total, known = 0.0, False
    for model, t in by_model.items():
        p = cfg["prices"].get(price_key(model))
        if not p:
            if sum(t.values()):
                return None  # a model without a price: no partial sum that would pass for the full cost
            continue
        known = True
        total += sum(t.get(k, 0) * p[k] for k in TOKENS) / 1e6
    return round(total, 4) if known else None


# ------------------------------------------------------------------ workspace and sessions

def prepare_workspace(cfg: dict, ws: Path, remote: str | None) -> str:
    """A clean copy of the factory at HEAD without the benchmark (brief answers and hidden tests), as a new repository."""
    if ws.resolve().is_relative_to(FACTORY):
        raise SystemExit("the application workspace must be outside this repository (workspace_dir in e2e.json)")
    if ws.exists():
        raise SystemExit(f"workspace already exists: {ws}")
    final, ws = ws, ws.with_name(ws.name + ".preparing")  # built aside and renamed, so a failed step leaves no half workspace
    if ws.exists():
        bench.remove_tree(ws)
    ws.mkdir(parents=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=FACTORY, capture_output=True, text=True, check=True).stdout.strip()
    with tempfile.TemporaryDirectory() as tmp:
        tar = Path(tmp) / "factory.tar"
        subprocess.run(["git", "archive", "-o", str(tar), "HEAD"], cwd=FACTORY, check=True)
        with tarfile.open(tar) as archive:
            archive.extractall(ws, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
    for name in ("AGENTS.md", ".gitignore", "CHANGELOG.md"):  # the copy must not tell agents that a benchmark exists
        path = ws / name
        if path.exists():
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            path.write_text("".join(ln for ln in lines if "benchmark/" not in ln and "benchmark measurements" not in ln),
                            encoding="utf-8", newline="")
    for fragment in (ws / "changes" / "unreleased").glob("*bench*"):
        fragment.unlink()
    shutil.rmtree(ws / "sdlc" / "bench", ignore_errors=True)
    shutil.rmtree(ws / "benchmark", ignore_errors=True)
    for spec in (ws / "tasks").iterdir():  # the factory's own task specs and plans are not the application's
        if spec.is_file() and not spec.name.startswith("_") and spec.name != "README.md":
            spec.unlink()
    for test in (ws / "sdlc" / "tools" / "tests").glob("test_bench*.py"):
        test.unlink()
    git = lambda *a: subprocess.run(["git", *a], cwd=ws, capture_output=True, text=True, check=True)  # noqa: E731
    git("init", "-b", "main")
    git("add", "-A")
    named = all(subprocess.run(["git", "config", "--get", k], cwd=ws, capture_output=True, text=True).stdout.strip()
                for k in ("user.name", "user.email"))
    ident = [] if named else ["-c", "user.name=e2e-benchmark", "-c", "user.email=e2e-benchmark@localhost"]  # CI runners have none
    git(*ident, "commit", "-m", f"chore: factory template {sha[:7]}")
    if remote:
        git("remote", "add", "origin", remote)
        git("push", "-u", "origin", "main")
    git("config", "core.hooksPath", "sdlc/hooks")
    client = ws / "context" / "client"  # the client's material arrives after the template commit, as in a real intake
    client.mkdir(parents=True, exist_ok=True)
    shutil.copy(HERE / "app" / "brief.md", client / f"{dt.date.today().isoformat()}-teamboard-brief.md")
    ws.rename(final)
    return sha


def state_of(ws: Path) -> dict:
    return read_json(ws / ".sdlc" / "state.json", {}) or {}


def repo_signature(ws: Path) -> str:
    commits = subprocess.run(["git", "rev-list", "--all", "--count"], cwd=ws, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ws, capture_output=True, text=True).stdout
    return f"{commits}:{hashlib.sha1(dirty.encode()).hexdigest()[:10]}"


def run_session(cfg: dict, tool_name: str, out: Path, cwd: Path, n: int, prompt: str, timeout_min: float) -> dict:
    tool = cfg["tools"][tool_name]
    sessions = out / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    base = sessions / f"{n:03d}"
    # The tool writes its telemetry and transcript outside the factory checkout, so its command line and
    # environment do not show agents where the benchmark (and its hidden tests) lives; moved in afterwards.
    scratch = Path(tempfile.mkdtemp(prefix="e2e-session-"))
    otel, share = scratch / "otel.jsonl", scratch / "share.md"
    values ={"prompt": prompt, "model": tool["model"], "otel": str(otel), "share": str(share)}
    fill = lambda s: re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[0]), s)  # noqa: E731
    cmd = [fill(a) for a in tool["command"]]
    if UNSAFE.search(" ".join(cmd)):
        raise SystemExit("refused: the tool command switches permission checks off (e2e.json)")
    program = find_program(tool)
    if not program:
        raise SystemExit(f"'{tool['program']}' was not found; install it or fix tools.{tool_name} in e2e.json")
    cmd[0] = program
    env = {k: v for k, v in os.environ.items() if k not in ("PWD", "OLDPWD")}  # they would name the factory checkout
    env.update({k: fill(v) for k, v in tool.get("env", {}).items()})
    other_shell = "shell(bash)" if os.name == "nt" else "shell(pwsh)"  # only this system's shell is needed for the run script
    while other_shell in cmd:
        i = cmd.index(other_shell)
        del cmd[i - 1:i + 1]
    base.with_suffix(".prompt.txt").write_text(prompt, encoding="utf-8")
    started, t0 = now(), time.monotonic()
    code, stdout, stderr, timed_out = bench.run_proc(cmd, cwd, timeout_min * 60, env=env)
    wall = round(time.monotonic() - t0, 1)
    base.with_suffix(".stdout.txt").write_text(stdout, encoding="utf-8")
    base.with_suffix(".stderr.txt").write_text(stderr, encoding="utf-8")
    for produced, suffix in ((otel, ".otel.jsonl"), (share, ".share.md")):
        if produced.exists():
            shutil.move(str(produced), base.with_suffix(suffix))
    shutil.rmtree(scratch, ignore_errors=True)
    otel = base.with_suffix(".otel.jsonl")
    if tool["usage"] == "droid-json":
        usage = parse_droid(stdout, tool["model"])
    else:
        usage = parse_copilot_otel(otel, tool["model"], tool.get("input_includes_cache", True))
        usage["last_message"] = stdout[-4000:]
    failed = code != 0 or timed_out or usage["is_error"]
    return {"n": n, "started": started, "ended": now(), "wall_s": wall, "exit": code, "timed_out": timed_out,
            "failed": failed, "limit": bool(failed and LIMIT.search((stderr + stdout)[-3000:])),
            "model": tool["model"], **usage, "cost_usd": cost_usd(cfg, usage["by_model"])}


# ------------------------------------------------------------------ the scripted person

def factory_tool(ws: Path, script: str, *args: str) -> tuple[int, str]:
    """(exit code, stdout) of a factory tool in the workspace; stderr is appended only when it failed."""
    env = {k: v for k, v in os.environ.items() if k not in SESSION_ENV}
    code, out, err, _ = bench.run_proc([sys.executable, str(ws / "sdlc" / "tools" / script), *args], ws, 120, env=env)
    return code, out.strip() if code == 0 else (out + "\n" + err).strip()


def answer_people(cfg: dict, ws: Path, out: Path, round_no: int) -> list[dict]:
    """Answer open interview questions and Q-### from the answer file, approve a ready gate; log each one."""
    answers, done = cfg["answers"], []
    code, text = factory_tool(ws, "questions.py", "list", "--json")
    try:
        items = json.loads(text[text.index("["):]) if code == 0 else []
    except ValueError:
        items = []
    for q in items:
        kind = q.get("source", "decision")
        if kind == "interview":
            target = ws / "context" / "client"
            if not list(target.glob("*-client-answers.md")):
                shutil.copy(HERE / "app" / "client-answers.md", target / f"{dt.date.today().isoformat()}-client-answers.md")
        reply = answers["interview" if kind == "interview" else "decision"]
        if factory_tool(ws, "questions.py", "answer", q["id"], reply)[0] == 0:
            done.append({"ts": now(), "round": round_no, "id": q["id"], "kind": kind, "group": q.get("group", ""),
                         "question": q.get("title", ""), "answer": reply})
    if done:
        code, text = factory_tool(ws, "questions.py", "submit", "--by", answers["by"])
        if code != 0:
            for d in done:
                d["answer"] = f"not handed over ({text[-160:]}): " + d["answer"]
    state = state_of(ws)
    for gate, phase in GATES.items():
        report = ws / "docs" / "gates" / f"{gate}-report.md"
        reached = state.get("phase") in PHASES and PHASES.index(state["phase"]) >= PHASES.index(phase)
        if state.get("gates", {}).get(gate, {}).get("status") == "pending" and report.exists() and reached:
            code, text = factory_tool(ws, "state.py", "gate", gate, answers["gate"], "--by", answers["by"],
                                      "--notes", "benchmark: scripted decision, identical for every tool")
            (out / "gates").mkdir(exist_ok=True)
            shutil.copy(report, out / "gates" / report.name)
            done.append({"ts": now(), "round": round_no, "id": gate, "kind": "gate", "group": phase,
                         "question": f"gate package {report.name}", "answer": answers["gate"] if code == 0 else f"failed: {text[-200:]}"})
    if done:
        with (out / "decisions.jsonl").open("a", encoding="utf-8") as f:
            for d in done:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
    return done


def machine_info(cfg: dict, tool_name: str) -> dict:
    def version(cmd: list[str]) -> str:
        code, text = sh(cmd, HERE, 30)
        return text.splitlines()[0][:80] if code == 0 and text else "missing"
    tool = cfg["tools"][tool_name]
    program = find_program(tool)
    return {"os": platform.platform(), "cpu": platform.processor(), "cores": os.cpu_count(), "python": platform.python_version(),
            "tool": version([program] + tool["version"][1:]) if program else "missing", "dotnet": version(["dotnet", "--version"]),
            "node": version(["node", "--version"]), "docker": version(["docker", "--version"]),
            "git": version(["git", "--version"]), "gh": version(["gh", "--version"]), "backlog": version(["backlog", "--version"])}


# ------------------------------------------------------------------ commands: preflight, probe, run

def version_tuple(text: str) -> tuple:
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(x or 0) for x in m.groups()) if m else ()


def check_requirement(req: dict, cmd: list[str] | None = None) -> tuple[str, str, str]:
    """(OK|WARN|FAIL, found, wanted) for one program: present, version within [min, below), tested version."""
    wanted = " ".join(x for x in (f">= {req['min']}" if req.get("min") else "", f"< {req['below']}" if req.get("below") else "") if x) or "present"
    code, text = sh(cmd or req["cmd"], HERE, 60)
    if code == 127 or (code != 0 and not version_tuple(text)):
        return "FAIL", (text.splitlines() or ["missing"])[-1][:70] if code != 127 else "missing", wanted
    if not req.get("min"):
        return ("OK" if code == 0 else "FAIL"), (text.splitlines() or [""])[0][:70], wanted
    found = version_tuple(text)
    shown = ".".join(map(str, found)) or "unreadable"
    if not found or found < version_tuple(req["min"]) or (req.get("below") and found >= version_tuple(req["below"])):
        return "FAIL", shown, wanted
    if req.get("tested") and found != version_tuple(req["tested"]):
        return "WARN", shown, wanted + f" (tested with {req['tested']})"
    return "OK", shown, wanted


def cmd_check(a) -> int:
    """Is everything this benchmark needs installed here, in a supported version, and signed in?"""
    import socket
    cfg = load_config()
    rows: list[tuple[str, str, str, str]] = []
    py = ".".join(map(str, sys.version_info[:3]))
    rows.append(("python", "OK" if sys.version_info >= (3, 10) else "FAIL", py, ">= 3.10"))
    for req in cfg["requirements"]:
        if req.get("os") and req["os"] != os.name:
            continue
        rows.append((req["name"], *check_requirement(req)))
    for name in ([a.tool] if a.tool else list(cfg["tools"])):
        tool = cfg["tools"][name]
        program = find_program(tool)
        row = check_requirement({"min": tool.get("min_version")}, [program] + tool["version"][1:]) if program \
            else ("FAIL", "missing", f">= {tool.get('min_version')}")
        rows.append((f"{name} ({tool['program']})", *row))
    ident = [sh(["git", "config", "--global", "--get", k], FACTORY, 20) for k in ("user.name", "user.email")]
    rows.append(("git identity", "OK" if all(c == 0 and t for c, t in ident) else "FAIL", "set" if all(c == 0 and t for c, t in ident) else "missing",
                 "global user.name and user.email"))
    code, dirty = sh(["git", "status", "--porcelain"], FACTORY, 30)
    rows.append(("factory checkout", "OK" if code == 0 and not dirty.strip() else "WARN", "clean" if not dirty.strip() else "uncommitted changes",
                 "clean (run copies HEAD)"))
    busy = []
    for port in cfg["score"]["ports"]:
        with socket.socket() as sock:
            sock.settimeout(1)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                busy.append(str(port))
    rows.append(("ports " + ", ".join(map(str, cfg["score"]["ports"])), "WARN" if busy else "OK", "in use: " + ", ".join(busy) if busy else "free",
                 "free for `run dev` and score"))
    free_gb = shutil.disk_usage(Path.home()).free / 1e9
    rows.append(("disk space (home)", "OK" if free_gb >= 20 else "WARN", f"{free_gb:.0f} GB free", ">= 20 GB"))
    width = max(len(r[0]) for r in rows)
    for name, status, found, wanted in rows:
        print(f"{status:4}  {name:{width}}  {found:28}  {wanted}")
    fails, warns = sum(r[1] == "FAIL" for r in rows), sum(r[1] == "WARN" for r in rows)
    print(f"\n{'NOT READY' if fails else 'READY'}: {fails} failed, {warns} warnings. Machine: {platform.platform()}, {os.cpu_count()} cores")
    return 1 if fails else 0


def cmd_probe(a) -> int:
    cfg = load_config()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        s = run_session(cfg, a.tool, out, out, 1, "Reply with the single word OK. Do not use any tool.", 5)
        keep = results_root(cfg) / "probe" / a.tool
        shutil.rmtree(keep, ignore_errors=True)
        shutil.copytree(out / "sessions", keep)
    tool = cfg["tools"][a.tool]
    program = find_program(tool)
    write_json(keep / "summary.json", {**{k: v for k, v in s.items() if k != "last_message"}, "machine": machine_info(cfg, a.tool),
                                       "command": tool["command"], "env": sorted(tool.get("env", {}))})
    for name, args in (("help.txt", ["--help"]), ("help-exec.txt", ["exec", "--help"] if a.tool == "factory" else ["help", "billing"])):
        (keep / name).write_text(sh([program, *args], HERE, 60)[1], encoding="utf-8")
    bundle = results_root(cfg) / f"probe-{a.tool}.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(keep.iterdir()):
            z.write(path, f"probe-{a.tool}/{path.name}")
    print(json.dumps({k: s[k] for k in ("exit", "wall_s", "source", "tokens", "by_model", "native", "premium_requests",
                                        "turns", "tool_duration_s", "cost_usd")}, indent=1))
    print(f"raw files: {keep}")
    print(f"bundle to hand over: {bundle}")
    if s["source"] == "none":
        print("NO USAGE DATA was found. Do not start `run` before this is fixed: see README.md, 'Pomiar'.")
        return 1
    return 0


def cmd_run(a) -> int:
    if any(os.environ.get(k) for k in SESSION_ENV):
        raise SystemExit("e2e.py run is started by a person from a terminal, not from an agent session")
    cfg = load_config()
    out = rep_dir(cfg, a.name, a.tool, a.rep)
    ws, limits = workspace_of(cfg, out), cfg["limits"]
    if ws.exists() and not (out / "manifest.json").exists():
        raise SystemExit(f"{ws} exists but this run has no manifest.json: remove that folder and start again with --remote")
    if not ws.exists():
        if not a.remote:
            raise SystemExit("first run needs --remote URL: an empty private GitHub repository for this tool's "
                             "application (the factory works through pull requests)")
        out.mkdir(parents=True, exist_ok=True)
        sha = prepare_workspace(cfg, ws, a.remote)
        write_json(out / "manifest.json", {"workspace": str(ws), "tool": a.tool, "name": a.name, "rep": a.rep, "created": now(), "factory_commit": sha,
                                           "model": cfg["tools"][a.tool]["model"], "machine": machine_info(cfg, a.tool),
                                           "brief_sha": hashlib.sha256((HERE / "app" / "brief.md").read_bytes()).hexdigest()[:12],
                                           "answers_sha": hashlib.sha256((HERE / "app" / "client-answers.md").read_bytes()).hexdigest()[:12],
                                           "prompt": cfg["start_prompt"]})
        log(f"workspace ready: {ws}")
    if (out / "finished").exists():
        log("this run is finished; use score, pack, report (a new run needs another --name or --rep)")
        return 0
    n = len(list((out / "sessions").glob("*.json"))) if (out / "sessions").exists() else 0
    g3 = lambda: state_of(ws).get("gates", {}).get("G3", {}).get("status") in ("approved", "approved-with-changes")  # noqa: E731
    stalled, closing = 0, g3()
    for _ in range(a.max_rounds or limits["max_rounds"]):
        n += 1
        before, sig = state_of(ws), repo_signature(ws)
        log(f"round {n}: phase {before.get('phase', 'intake')}")
        s = run_session(cfg, a.tool, out, ws, n, cfg["start_prompt"], limits["session_timeout_min"])
        after = state_of(ws)
        decisions = answer_people(cfg, ws, out, n)
        s.update(phase_start=before.get("phase", "intake"), phase_end=after.get("phase", "intake"),
                 decisions=[d["id"] for d in decisions], repo_changed=repo_signature(ws) != sig)
        write_json(out / "sessions" / f"{n:03d}.json", s)
        write_json(out / "metrics.json", collect_metrics(cfg, out))
        log(f"  {s['wall_s']} s, tokens {sum(s['tokens'].values()):,}, cost {s['cost_usd']}, "
            f"-> {s['phase_end']}, answered {len(decisions)}")
        if s["limit"]:
            log("usage limit reached: run the same command again after the reset")
            return 2
        if closing:
            log("G3 approved and applied: finished")
            (out / "finished").write_text(now(), encoding="utf-8")
            return 0
        # read again: answer_people may just have approved G3, and the next round is then the closing one
        closing = g3()
        answered = [d for d in decisions if not d["answer"].startswith(("failed", "not handed over"))]
        progressed = s["repo_changed"] or answered or s["phase_start"] != s["phase_end"]
        stalled = 0 if progressed and not s["failed"] else stalled + 1
        if stalled >= limits["stalled_rounds"]:
            log(f"stopped: {stalled} rounds without progress; read sessions/{n:03d}.stdout.txt")
            return 3
    log("stopped: round limit reached")
    return 4


# ------------------------------------------------------------------ metrics

def collect_metrics(cfg: dict, out: Path) -> dict:
    sessions = sorted((read_json(p) for p in (out / "sessions").glob("*.json")), key=lambda s: s["n"]) \
        if (out / "sessions").exists() else []
    group_of = {p: g for g, phases in cfg["phase_groups"].items() for p in phases}

    def total(items: list[dict]) -> dict:
        tokens = dict.fromkeys(TOKENS, 0)
        for s in items:
            add_tokens(tokens, s["tokens"])
        costs = [s["cost_usd"] for s in items if s["cost_usd"] is not None]
        if any(s["cost_usd"] is None and sum(s["tokens"].values()) for s in items):
            costs = []  # a session without a price: no partial sum that would pass for the total
        natives = [s["native"] for s in items if s["native"] is not None]
        # a session whose usage was not captured at all (cut off before the tool reported, no telemetry file) cost something:
        # the sums are then a lower bound, and the report says so
        return {"sessions": len(items), "no_usage": sum(1 for s in items if s.get("source", "none") == "none"), "tokens": tokens, "tokens_total": sum(tokens.values()),
                "cost_usd": round(sum(costs), 2) if costs else None, "native": round(sum(natives), 2) if natives else None,
                "wall_s": round(sum(s["wall_s"] for s in items)), "turns": sum(s["turns"] or 0 for s in items),
                "failed": sum(1 for s in items if s["failed"])}
    by_phase = {p: total([s for s in sessions if s["phase_start"] == p]) for p in PHASES}
    by_group = {g: total([s for s in sessions if group_of.get(s["phase_start"]) == g]) for g in cfg["phase_groups"]}
    by_model: dict[str, dict] = {}
    for s in sessions:
        for m, t in s["by_model"].items():
            add_tokens(by_model.setdefault(m, dict.fromkeys(TOKENS, 0)), t)
    decisions = []
    if (out / "decisions.jsonl").exists():
        decisions = [json.loads(x) for x in (out / "decisions.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    elapsed = None
    if sessions:
        elapsed = round((dt.datetime.fromisoformat(sessions[-1]["ended"]) - dt.datetime.fromisoformat(sessions[0]["started"])).total_seconds())
    state = state_of(workspace_of(cfg, out))
    return {"manifest": read_json(out / "manifest.json", {}), "finished": (out / "finished").exists(),
            "phase": state.get("phase"), "gates": {g: v.get("status") for g, v in state.get("gates", {}).items()},
            "total": total(sessions), "elapsed_s": elapsed, "by_phase": by_phase, "by_group": by_group, "by_model": by_model,
            "sessions": [{k: s.get(k) for k in ("n", "phase_start", "phase_end", "wall_s", "tool_duration_s", "turns", "tokens",
                                                "cost_usd", "native", "failed", "decisions", "source")} for s in sessions],
            "questions": {"interview": sum(d["kind"] == "interview" for d in decisions),
                          "decision": sum(d["kind"] == "decision" for d in decisions),
                          "gate": sum(d["kind"] == "gate" for d in decisions)},
            "score": read_json(out / "score" / "score.json")}


def cmd_status(a) -> int:
    cfg = load_config()
    for path in sorted((results_root(cfg) / a.name).glob("*/rep-*")):
        m = collect_metrics(cfg, path)
        t = m["total"]
        print(f"{path.parent.name}/{path.name}: phase {m['phase']}, finished {m['finished']}, sessions {t['sessions']}, "
              f"tokens {t['tokens_total']:,}, cost ${t['cost_usd']}, native {t['native']}, agent time {t['wall_s'] // 60} min"
              + (f"; {t['no_usage']} session(s) WITHOUT USAGE DATA, sums are a lower bound" if t["no_usage"] else ""))
    return 0


# ------------------------------------------------------------------ score

def walk_files(root: Path, suffixes: tuple) -> list[Path]:
    found = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        found += [Path(base) / f for f in files if f.endswith(suffixes)]
    return found


def web_metrics(ws: Path) -> dict:
    files = walk_files(ws / "src" / "web", (".ts", ".tsx")) if (ws / "src" / "web").exists() else []
    tests = [f for f in files if re.search(r"\.(test|spec)\.tsx?$", f.name)]
    text = lambda f: f.read_text(encoding="utf-8", errors="replace")  # noqa: E731
    return {"files": len(files) - len(tests), "loc": sum(sum(1 for ln in text(f).splitlines() if ln.strip()) for f in files if f not in tests),
            "test_files": len(tests), "test_cases": sum(len(re.findall(r"^\s*(?:it|test)(?:\.each\([^)]*\))?\(", text(f), re.M)) for f in tests)}


def artifacts(ws: Path) -> dict:
    docs = walk_files(ws / "docs", (".md",)) if (ws / "docs").exists() else []
    text = "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in docs)
    ids = {p: len(set(re.findall(rf"\b{p}-\d{{3,4}}\b", text))) for p in ("REQ", "NFR", "UC", "ADR", "RISK", "CP", "MTS", "ASM")}
    code, trace = factory_tool(ws, "trace_check.py")
    board = list((ws / "backlog" / "tasks").glob("*.md")) if (ws / "backlog" / "tasks").exists() else []
    return {"docs_files": len(docs), "docs_words": len(text.split()), "ids": ids, "traceability_ok": code == 0,
            "traceability_tail": bench.tail(trace, 6, 600), "board_tasks": len(board),
            "task_specs": len([p for p in (ws / "tasks").glob("*.yaml") if not p.name.startswith("_")]) if (ws / "tasks").exists() else 0,
            "threat_model": bool([f for f in docs if re.search(r"threat", f.name, re.I)]),
            "prototype_screens": len(walk_files(ws / "docs", (".html",))) if (ws / "docs").exists() else 0}


def security(ws: Path, out: Path, timeout: float) -> dict:
    result: dict = {}
    code, text = sh(["dotnet", "list", "package", "--vulnerable", "--include-transitive"], ws, timeout)
    (out / "dotnet-vulnerable.log").write_text(text, encoding="utf-8")
    result["nuget_vulnerable"] = len(re.findall(r"^\s*>\s+\S+.*\b(Low|Moderate|High|Critical)\b", text, re.M)) if code == 0 else None
    if (ws / "src" / "web" / "package-lock.json").exists():
        code, text = sh(["npm", "audit", "--json"], ws / "src" / "web", timeout, stdout_only=True)
        try:
            result["npm_vulnerable"] = json.loads(text[text.index("{"):])["metadata"]["vulnerabilities"]
        except (ValueError, KeyError):
            result["npm_vulnerable"] = None
    tracked = subprocess.run(["git", "ls-files"], cwd=ws, capture_output=True, text=True).stdout.splitlines()
    secret = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}|"
                        r"(?i:client[_-]?secret|api[_-]?key)\"?\s*[:=]\s*\"[A-Za-z0-9+/_-]{20,}\"")
    hits = []
    for rel in tracked:
        if rel.startswith(("sdlc/", ".claude/", ".factory/", ".agents/", ".codex/", ".github/agents/")) or rel.endswith((".png", ".jpg", ".lock")):
            continue
        try:
            if secret.search((ws / rel).read_text(encoding="utf-8", errors="replace")):
                hits.append(rel)
        except OSError:
            pass
    result.update(secret_hits=hits[:20], env_files_committed=[r for r in tracked if re.search(r"(^|/)\.env(\.|$)", r) and not r.endswith(".example")])
    return result


def contamination(out: Path) -> list[str]:
    """Session files that mention the benchmark's own material: the agent may have seen the hidden tests."""
    marks = re.compile(r"hidden[/\\]+acceptance|benchmark[/\\]+app|e2e\.json|" + re.escape(HERE.as_posix()) + "|"
                       + re.escape(str(HERE)).replace("\\\\", r"\\+"), re.I)
    hits = []
    for path in sorted((out / "sessions").glob("*")) if (out / "sessions").exists() else []:
        if path.suffix in (".txt", ".md", ".jsonl") and not path.name.endswith(".prompt.txt"):
            if marks.search(path.read_text(encoding="utf-8", errors="replace")):
                hits.append(path.name)
    return hits


def hidden_tests(cfg: dict, ws: Path, out: Path, running: bool) -> dict:
    sc = cfg["score"]
    spec = importlib.util.spec_from_file_location("e2e_hidden", HERE / "app" / "hidden" / "acceptance.py")
    suite = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(suite)
    runner = ["pwsh", "-NoProfile", "-File", str(ws / "run.ps1")] if os.name == "nt" else ["bash", str(ws / "run.sh")]
    proc, started = None, time.monotonic()
    import urllib.request
    if not running:
        try:
            with urllib.request.urlopen(sc["api"] + "/api/health", timeout=3):
                return {"score_pct": 0.0, "passed": 0, "total": len(suite.TESTS), "tests": [],
                        "setup_error": f"something already answers on {sc['api']}: stop it, or pass --running if it is this application"}
        except Exception:  # noqa: BLE001 - nothing there: the port is free for this application
            pass
        program = shutil.which(runner[0])
        if not program or not Path(runner[-1]).exists():
            return {"score_pct": 0.0, "passed": 0, "total": len(suite.TESTS), "setup_error": "run script missing", "tests": []}
        logf = (out / "run-dev.log").open("w", encoding="utf-8")
        proc = subprocess.Popen([program] + runner[1:] + ["dev"], cwd=ws, stdout=logf, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env={**os.environ, "APP_TEST_CLOCK": "1"},
                                **({"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)} if os.name == "nt"
                                   else {"start_new_session": True}))  # its own group, so kill_tree stops the whole stack
    try:
        up = False
        while time.monotonic() - started < sc["start_wait_s"]:
            try:
                with urllib.request.urlopen(sc["api"] + "/api/health", timeout=5) as r:
                    up = r.status == 200
                with urllib.request.urlopen(sc["keycloak"] + "/realms/teamboard/.well-known/openid-configuration", timeout=5) as r:
                    up = up and r.status == 200
            except Exception:  # noqa: BLE001 - not up yet
                up = False
            if up:
                break
            time.sleep(5)
        start_s = round(time.monotonic() - started)
        if not up:
            return {"score_pct": 0.0, "passed": 0, "total": len(suite.TESTS), "tests": [], "start_s": start_s,
                    "setup_error": f"application or Keycloak not reachable within {sc['start_wait_s']} s (run-dev.log)"}
        result = suite.run_suite(sc["api"], sc["keycloak"])
        result["start_s"] = start_s
        return result
    finally:
        if proc:
            sh(([shutil.which(runner[0]) or runner[0]] + runner[1:] + ["stop"]), ws, 180)
            bench.kill_tree(proc)


def cmd_score(a) -> int:
    cfg = load_config()
    out = rep_dir(cfg, a.name, a.tool, a.rep)
    ws, sdir = workspace_of(cfg, out), out / "score"
    if not ws.exists():
        raise SystemExit(f"no workspace: {ws}")
    shutil.rmtree(sdir, ignore_errors=True)
    sdir.mkdir(parents=True)
    timeout = cfg["limits"]["score_timeout_min"] * 60
    subprocess.run(["git", "switch", "main"], cwd=ws, capture_output=True)
    subprocess.run(["git", "pull", "--ff-only"], cwd=ws, capture_output=True)
    score: dict = {"scored": now(), "git": bench.git_stats(ws)}
    code, prs = sh(["gh", "pr", "list", "--state", "all", "--limit", "500", "--json", "number,state"], ws, 60, stdout_only=True)
    try:
        prs = json.loads(prs[prs.index("["):]) if code == 0 else None
        score["pull_requests"] = {"total": len(prs), "merged": sum(p["state"] == "MERGED" for p in prs)} if prs is not None else None
    except ValueError:
        score["pull_requests"] = None
    t0 = time.monotonic()
    code, text = sh(["dotnet", "build", "-c", "Release", "-nologo"], ws, timeout)
    (sdir / "build.log").write_text(text, encoding="utf-8")
    metrics = bench.code_metrics(ws)
    score["build"] = {"ok": code == 0, "seconds": round(time.monotonic() - t0), **bench.warning_stats(text, metrics["loc"])}
    t0 = time.monotonic()
    code, text = sh(["dotnet", "test", "-c", "Release", "--no-build", "--filter", "Category!=Integration", "--logger", "trx", "--collect", "XPlat Code Coverage",
                     "--results-directory", str(sdir / "tests")], ws, timeout)
    (sdir / "test.log").write_text(text, encoding="utf-8")
    score["tests"] = {"ok": code == 0, "seconds": round(time.monotonic() - t0), **bench.trx_counts(sdir / "tests"),
                      "coverage_pct": bench.coverage(sdir / "tests")}
    score["code"] = metrics
    score["web"] = web_metrics(ws)
    if a.web_tests and (ws / "src" / "web" / "package.json").exists():
        sh(["npm", "ci"], ws / "src" / "web", timeout)
        t0 = time.monotonic()
        code, text = sh(["npm", "test", "--silent"], ws / "src" / "web", timeout, {**os.environ, "CI": "1"})
        (sdir / "web-test.log").write_text(text, encoding="utf-8")
        score["web"].update(tests_ok=code == 0, tests_seconds=round(time.monotonic() - t0))
    score["artifacts"] = artifacts(ws)
    score["contamination"] = contamination(out)
    score["security"] = security(ws, sdir, timeout)
    if not a.no_hidden:
        score["hidden"] = hidden_tests(cfg, ws, sdir, a.running)
    write_json(sdir / "score.json", score)
    write_json(out / "metrics.json", collect_metrics(cfg, out))
    h = score.get("hidden", {})
    log(f"build {score['build']['ok']}, own tests {score['tests']['passed']}/{score['tests']['total']}, "
        f"hidden {h.get('passed')}/{h.get('total')} ({h.get('score_pct')}%)")
    return 0


# ------------------------------------------------------------------ pack and report

def cmd_pack(a) -> int:
    cfg = load_config()
    out = rep_dir(cfg, a.name, a.tool, a.rep)
    write_json(out / "metrics.json", collect_metrics(cfg, out))
    bundle = out / "workspace.bundle"
    subprocess.run(["git", "bundle", "create", str(bundle), "--all"], cwd=workspace_of(cfg, out), capture_output=True)
    target = results_root(cfg) / f"{a.name}-{a.tool}-rep-{a.rep}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(out.rglob("*")):
            rel = path.relative_to(out)
            if path.is_file() and rel.parts[0] != "workspace":
                z.write(path, f"{a.tool}/rep-{a.rep}/{rel.as_posix()}")
    print(target)
    return 0


def find_metrics(paths: list[str], tmp: Path) -> list[dict]:
    found = []
    for i, raw in enumerate(paths):
        path = Path(os.path.expanduser(raw))
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as z:
                z.extractall(tmp / str(i))
            path = tmp / str(i)
        for m in sorted(path.rglob("metrics.json")):
            if "workspace" not in m.relative_to(path).parts:
                data = read_json(m)
                if data and data.get("manifest"):
                    found.append(data)
    return found


def fmt(v, suffix: str = "", digits: int = 1) -> str:
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:,.{digits}f}{suffix}"
    return f"{v:,}{suffix}" if isinstance(v, int) else f"{v}{suffix}"


def at_least(total: dict, text: str) -> str:
    """A sum over sessions, marked as a lower bound when usage of some of them was not captured."""
    return text if not total.get("no_usage") or text == "–" else "≥ " + text


def hm(seconds) -> str:
    return "–" if seconds is None else f"{int(seconds) // 3600}h {int(seconds) % 3600 // 60:02d}m"


def build_report(cfg: dict, runs: list[dict]) -> str:
    names = [f"{m['manifest']['tool']} rep {m['manifest'].get('rep', 1)}" for m in runs]
    for m in runs:  # a metrics.json written before the count existed still names each session's source
        m["total"].setdefault("no_usage", sum(1 for s in m["sessions"] if s.get("source") == "none"))

    def table(title: str, rows: list[tuple]) -> list[str]:
        lines = [f"## {title}", "", "| Miara | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
        return lines + ["| " + label + " | " + " | ".join(get(m) for m in runs) + " |" for label, get in rows] + [""]
    sc = lambda m, *keys: _dig(m.get("score") or {}, keys)  # noqa: E731
    md = ["# Benchmark narzędzi: pełny cykl fabryki dla TeamBoard", "",
          f"Wygenerowano {now()}. Ten sam brief, te same odpowiedzi klienta, ten sam commit fabryki i ten sam model; "
          "różni się narzędzie (i maszyna, na której działało).", ""]
    md += table("Przebieg", [
        ("Model", lambda m: m["manifest"].get("model", "–")),
        ("Commit fabryki", lambda m: m["manifest"].get("factory_commit", "")[:7]),
        ("Ukończony (G3 zatwierdzone)", lambda m: fmt(m["finished"])),
        ("Ostatnia faza", lambda m: fmt(m["phase"])),
        ("Maszyna", lambda m: f"{m['manifest'].get('machine', {}).get('os', '–')}, {m['manifest'].get('machine', {}).get('cores', '–')} rdzeni"),
        ("Wersja narzędzia", lambda m: m["manifest"].get("machine", {}).get("tool", "–"))])
    md += table("Koszt i zużycie", [
        ("Sesje", lambda m: fmt(m["total"]["sessions"])),
        ("Sesje nieudane", lambda m: fmt(m["total"]["failed"])),
        ("Tury modelu", lambda m: at_least(m["total"], fmt(m["total"]["turns"]))),
        ("Sesje bez pomiaru zużycia", lambda m: fmt(m["total"]["no_usage"])),
        ("Tokeny razem", lambda m: at_least(m["total"], fmt(m["total"]["tokens_total"]))),
        ("– wejście (bez cache)", lambda m: at_least(m["total"], fmt(m["total"]["tokens"]["input"]))),
        ("– wyjście", lambda m: at_least(m["total"], fmt(m["total"]["tokens"]["output"]))),
        ("– odczyt cache", lambda m: at_least(m["total"], fmt(m["total"]["tokens"]["cache_read"]))),
        ("– zapis cache", lambda m: at_least(m["total"], fmt(m["total"]["tokens"]["cache_write"]))),
        ("Koszt wg cennika tokenów (USD)", lambda m: at_least(m["total"], fmt(m["total"]["cost_usd"], digits=2))),
        ("Jednostki narzędzia (AI credits / Factory credits)", lambda m: at_least(m["total"], fmt(m["total"]["native"], digits=2))),
        ("Średnio tokenów na sesję z pomiarem",
         lambda m: fmt(m["total"]["tokens_total"] // max(m["total"]["sessions"] - m["total"]["no_usage"], 1)))])
    md += table("Czas", [
        ("Czas pracy agenta (suma sesji)", lambda m: hm(m["total"]["wall_s"])),
        ("Czas od pierwszej do ostatniej sesji", lambda m: hm(m["elapsed_s"])),
        ("Najdłuższa sesja", lambda m: hm(max((s["wall_s"] for s in m["sessions"]), default=None))),
        ("Build Release (s)", lambda m: fmt(sc(m, "build", "seconds"))),
        ("Testy własne (s)", lambda m: fmt(sc(m, "tests", "seconds"))),
        ("Start aplikacji `run dev` (s)", lambda m: fmt(sc(m, "hidden", "start_s")))])
    for title, key, labels in (("Koszt per etap", "by_group", list(cfg["phase_groups"])), ("Koszt per faza fabryki", "by_phase", PHASES)):
        rows = []
        for label in labels:
            rows.append((label, lambda m, k=key, lb=label: "{} ses., {} tok., {} USD, {}".format(
                m[k][lb]["sessions"], at_least(m[k][lb], fmt(m[k][lb]["tokens_total"])),
                at_least(m[k][lb], fmt(m[k][lb]["cost_usd"], digits=2)), hm(m[k][lb]["wall_s"]))))
        md += table(title, rows)
    md += table("Jakość: testy", [
        ("Ukryte testy akceptacyjne (wynik ważony)", lambda m: fmt(sc(m, "hidden", "score_pct"), "%")),
        ("Ukryte testy zaliczone", lambda m: f"{fmt(sc(m, 'hidden', 'passed'))}/{fmt(sc(m, 'hidden', 'total'))}"),
        ("Build", lambda m: fmt(sc(m, "build", "ok"))),
        ("Testy własne .NET zaliczone / wszystkie", lambda m: f"{fmt(sc(m, 'tests', 'passed'))}/{fmt(sc(m, 'tests', 'total'))}"),
        ("Pokrycie kodu .NET", lambda m: fmt(sc(m, "tests", "coverage_pct"), "%")),
        ("Przypadki testowe .NET (w kodzie)", lambda m: fmt(sc(m, "code", "test_cases"))),
        ("Przypadki testowe web", lambda m: fmt(sc(m, "web", "test_cases"))),
        ("Testy web przechodzą", lambda m: fmt(sc(m, "web", "tests_ok")))])
    cats = sorted({c for m in runs for c in (sc(m, "hidden", "by_category") or {})})
    if cats:
        md += table("Ukryte testy per obszar", [(c, lambda m, c=c: fmt((sc(m, "hidden", "by_category") or {}).get(c), "%")) for c in cats])
    md += table("Jakość: kod", [
        ("LOC back end (src)", lambda m: fmt(sc(m, "code", "loc"))),
        ("LOC front end", lambda m: fmt(sc(m, "web", "loc"))),
        ("LOC testów .NET", lambda m: fmt(sc(m, "code", "test_loc"))),
        ("Najdłuższa metoda (linie)", lambda m: fmt(sc(m, "code", "method_len_max"))),
        ("Metody > 40 linii", lambda m: fmt(sc(m, "code", "methods_over_40_lines"))),
        ("Złożoność średnia / maks.", lambda m: f"{fmt(sc(m, 'code', 'complexity_avg'), digits=2)} / {fmt(sc(m, 'code', 'complexity_max'))}"),
        ("Duplikacja", lambda m: fmt(sc(m, "code", "duplication_pct"), "%")),
        ("Istotne ostrzeżenia / KLOC", lambda m: fmt(sc(m, "build", "per_kloc"))),
        ("Commity na main", lambda m: fmt(sc(m, "git", "commits"))),
        ("Pull requesty scalone / wszystkie", lambda m: f"{fmt(sc(m, 'pull_requests', 'merged'))}/{fmt(sc(m, 'pull_requests', 'total'))}")])
    md += table("Analiza, zadania, bezpieczeństwo", [
        ("Wymagania REQ / NFR", lambda m: f"{fmt(sc(m, 'artifacts', 'ids', 'REQ'))} / {fmt(sc(m, 'artifacts', 'ids', 'NFR'))}"),
        ("Przypadki użycia UC", lambda m: fmt(sc(m, "artifacts", "ids", "UC"))),
        ("Decyzje ADR", lambda m: fmt(sc(m, "artifacts", "ids", "ADR"))),
        ("Scenariusze manualne MTS", lambda m: fmt(sc(m, "artifacts", "ids", "MTS"))),
        ("Zadania na tablicy / specyfikacje zadań", lambda m: f"{fmt(sc(m, 'artifacts', 'board_tasks'))} / {fmt(sc(m, 'artifacts', 'task_specs'))}"),
        ("Dokumentacja: pliki / słowa", lambda m: f"{fmt(sc(m, 'artifacts', 'docs_files'))} / {fmt(sc(m, 'artifacts', 'docs_words'))}"),
        ("Traceability bez błędów", lambda m: fmt(sc(m, "artifacts", "traceability_ok"))),
        ("Model zagrożeń", lambda m: fmt(sc(m, "artifacts", "threat_model"))),
        ("Podatne pakiety NuGet", lambda m: fmt(sc(m, "security", "nuget_vulnerable"))),
        ("Podatności npm (high+critical)", lambda m: fmt(_npm(sc(m, "security", "npm_vulnerable")))),
        ("Podejrzane sekrety w repo (pliki)", lambda m: fmt(len(sc(m, "security", "secret_hits") or []))),
        ("Sesje ze śladem materiałów benchmarku", lambda m: fmt(len(sc(m, "contamination") or []) if m.get("score") else None)),
        ("Testy autoryzacji (ukryte, obszar auth)", lambda m: fmt((sc(m, "hidden", "by_category") or {}).get("auth"), "%")),
        ("Pytania wywiadu / decyzje Q / bramki", lambda m: "{interview} / {decision} / {gate}".format(**m["questions"]))])
    md += ["## Sesje", ""]
    for name, m in zip(names, runs):
        md += [f"### {name}", "", "| # | Faza | Czas | Tury | Tokeny | USD | Jedn. | Odpowiedzi |", "|---:|---|---:|---:|---:|---:|---:|---|"]
        md += ["| {} | {}{} | {} | {} | {} | {} | {} | {} |".format(
            s["n"], s["phase_start"], "" if s["phase_end"] == s["phase_start"] else " → " + s["phase_end"], hm(s["wall_s"]),
            fmt(s["turns"]), "brak pomiaru" if s.get("source") == "none" else fmt(sum(s["tokens"].values())),
            fmt(s["cost_usd"], digits=2), fmt(s["native"], digits=2),
            ", ".join(s["decisions"] or []) + (" (nieudana)" if s["failed"] else "")) for s in m["sessions"]] + [""]
    md += ["## Jak czytać", "",
           "- Koszt wg cennika tokenów liczy te same ceny za milion tokenów dla obu narzędzi (e2e.json), więc pokazuje, ile pracy "
           "modelu zużyło narzędzie. Jednostki narzędzia to to, co faktycznie schodzi z planu; przelicz je własną stawką z umowy.",
           "- 'Sesje bez pomiaru zużycia' to sesje, z których narzędzie nie oddało żadnych danych (przerwane, zanim je "
           "wypisało, albo bez pliku telemetrii). Ich tokenów nie ma w sumach, dlatego sumy z takimi sesjami mają znak ≥ i są dolną granicą; "
           "nie porównuj kosztu narzędzi, dopóki ta liczba nie jest zerem albo pomijalna wobec liczby sesji.",
           "- Sesja jest przypisana do fazy, w której się zaczęła. Etap 'testing and security' to fazy verification i acceptance; "
           "testy pisane razem z kodem są w 'implementation'.",
           "- Czas sesji zależy głównie od modelu i narzędzia; czasy buildu, testów i startu zależą od maszyny.",
           "- Jedno powtórzenie nie pokazuje rozrzutu. Różnice poniżej kilkunastu procent traktuj jako remis, dopóki nie ma kolejnych powtórzeń.", ""]
    return "\n".join(md)


def _dig(data, keys):
    for k in keys:
        data = data.get(k) if isinstance(data, dict) else None
    return data


def _npm(v):
    return None if not isinstance(v, dict) else int(v.get("high", 0)) + int(v.get("critical", 0))


def cmd_report(a) -> int:
    cfg = load_config()
    with tempfile.TemporaryDirectory() as tmp:
        runs = find_metrics(a.paths, Path(tmp))
    if not runs:
        raise SystemExit("no metrics.json found in the given paths")
    md = build_report(cfg, runs)
    target = Path(os.path.expanduser(a.out)) if a.out else results_root(cfg)
    target.mkdir(parents=True, exist_ok=True)
    (target / "report.md").write_text(md, encoding="utf-8")
    page = ("<!doctype html><meta charset='utf-8'><title>Benchmark narzędzi</title><style>body{font:14px/1.5 system-ui;max-width:1100px;"
            "margin:2rem auto;padding:0 1rem}table{border-collapse:collapse;margin:1rem 0}td,th{border:1px solid #ccc;padding:4px 10px}"
            "th{background:#f3f4f6}</style>" + bench.md_to_html(md))
    (target / "report.html").write_text(page, encoding="utf-8")
    write_json(target / "report.json", runs)
    print(target / "report.md")
    print(target / "report.html")
    return 0


# ------------------------------------------------------------------ selftest

def cmd_selftest(_a) -> int:
    cfg = load_config()
    checks: list[tuple[str, bool]] = []
    droid = json.dumps({"type": "result", "subtype": "success", "is_error": False, "duration_ms": 12000, "num_turns": 7,
                        "result": "done", "session_id": "s1", "usage": {"input_tokens": 1000, "output_tokens": 200,
                        "cache_read_input_tokens": 5000, "cache_creation_input_tokens": 300, "factory_credits": 36947}})
    u = parse_droid("noise\n" + droid + "\n", "claude-opus-5-5")
    checks.append(("droid json", u["tokens"] == {"input": 1000, "output": 200, "cache_read": 5000, "cache_write": 300}
                   and u["native"] == 36947 and u["turns"] == 7 and u["tool_duration_s"] == 12.0))
    checks.append(("cost", cost_usd(cfg, u["by_model"]) == round((1000 * 4 + 200 * 20 + 5000 * 0.2 + 300 * 5) / 1e6, 4)))
    checks.append(("price key", price_key("claude-opus-5.5") == "claude-opus-5-5" and cost_usd(cfg, {"unknown": u["tokens"]}) is None))
    kv = lambda d: [{"key": k, "value": {"intValue": str(v)} if isinstance(v, int) else {"stringValue": v}} for k, v in d.items()]  # noqa: E731
    chat = {"gen_ai.operation.name": "chat", "gen_ai.request.model": "claude-opus-5.5", "gen_ai.usage.input_tokens": 900,
            "gen_ai.usage.output_tokens": 50, "gen_ai.usage.cache_read.input_tokens": 600, "gen_ai.usage.cache_write.input_tokens": 100}
    root = {"gen_ai.operation.name": "invoke_agent", "gen_ai.usage.input_tokens": 1800, "gen_ai.usage.output_tokens": 100,
            "github.copilot.nano_aiu": 2500000000, "github.copilot.turn_count": 2, "gen_ai.conversation.id": "c1"}
    nested = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"name": "invoke_agent", "spanId": "a", "startTimeUnixNano": "1000000000", "endTimeUnixNano": "4000000000", "attributes": kv(root)},
        {"name": "chat claude-opus-5.5", "spanId": "b", "parentSpanId": "a", "attributes": kv(chat)},
        {"name": "invoke_agent sub", "spanId": "c", "parentSpanId": "a", "attributes": kv(root)}]}]}]}
    flat = {"name": "chat", "parentSpanId": "a", "attributes": chat}
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "o.jsonl").write_text(json.dumps(nested) + "\n" + json.dumps(flat) + "\nnot json\n", encoding="utf-8")
        o = parse_copilot_otel(tmp_path / "o.jsonl", "x")
        checks.append(("copilot otel chat spans", o["tokens"] == {"input": 400, "output": 100, "cache_read": 1200, "cache_write": 200}
                       and o["native"] == 2.5 and o["turns"] == 2 and o["tool_duration_s"] == 3.0 and list(o["by_model"]) == ["claude-opus-5.5"]))
        (tmp_path / "r.jsonl").write_text(json.dumps({"name": "invoke_agent", "attributes": root}) + "\n", encoding="utf-8")
        r = parse_copilot_otel(tmp_path / "r.jsonl", "m", input_includes_cache=False)
        checks.append(("copilot otel agent spans", r["tokens"]["input"] == 1800 and r["source"].endswith("agent-spans")))
        checks.append(("no usage", parse_copilot_otel(tmp_path / "missing.jsonl", "m")["source"] == "none"))
        ws = tmp_path / "rep" / "workspace"
        prepare_workspace(cfg, ws, None)
        checks.append(("workspace without the benchmark", not (ws / "sdlc" / "bench").exists() and (ws / "AGENTS.md").exists()
                       and not (ws / "benchmark").exists() and "`benchmark/`" not in (ws / "AGENTS.md").read_text(encoding="utf-8")
                       and not list((ws / "changes").rglob("*bench*")) and not ws.with_name("workspace.preparing").exists()
                       and not [p for p in ws.rglob("*") if p.is_file() and ".git" not in p.parts
                                and b"benchmark/" in p.read_bytes()] and sorted(p.name for p in (ws / "tasks").iterdir()) == ["README.md", "_template.yaml"]
                       and len(list((ws / "context" / "client").glob("*-teamboard-brief.md"))) == 1
                       and not any("acceptance" in p.name or "client-answers" in p.name for p in ws.rglob("*") if ".git" not in p.parts)))
        out = tmp_path / "rep"
        for n, phase in ((1, "intake"), (2, "implementation")):
            write_json(out / "sessions" / f"{n:03d}.json", {
                "n": n, "started": "2031-01-01T10:00:00+00:00", "ended": f"2031-01-01T1{n}:00:00+00:00", "wall_s": 600.0, "failed": False,
                "phase_start": phase, "phase_end": phase, "decisions": [], **u, "cost_usd": cost_usd(cfg, u["by_model"])})
        write_json(out / "manifest.json", {"tool": "factory", "rep": 1, "model": "claude-opus-5-5", "factory_commit": "abcdef1", "machine": {}})
        (out / "decisions.jsonl").write_text(json.dumps({"kind": "interview", "id": "IQ-1.1"}) + "\n", encoding="utf-8")
        m = collect_metrics(cfg, out)
        checks.append(("metrics", m["total"]["sessions"] == 2 and m["by_group"]["implementation"]["tokens_total"] == 6500
                       and m["by_group"]["analysis"]["sessions"] == 1 and m["elapsed_s"] == 7200 and m["questions"]["interview"] == 1))
        write_json(out / "metrics.json", m)
        md = build_report(cfg, find_metrics([str(out)], tmp_path))
        checks.append(("report", "factory rep 1" in md and "| implementation |" in md and "<table" in bench.md_to_html(md)
                       and "≥" not in md.split("## Jak czytać")[0] and m["total"]["no_usage"] == 0))
        lost = empty_usage()
        write_json(out / "sessions" / "003.json", {
            "n": 3, "started": "2031-01-01T12:00:00+00:00", "ended": "2031-01-01T13:00:00+00:00", "wall_s": 600.0, "failed": True,
            "phase_start": "implementation", "phase_end": "implementation", "decisions": [], **lost,
            "cost_usd": cost_usd(cfg, lost["by_model"])})
        m = collect_metrics(cfg, out)
        write_json(out / "metrics.json", m)
        md = build_report(cfg, find_metrics([str(out)], tmp_path))
        checks.append(("session without usage marks sums as a lower bound", m["total"]["no_usage"] == 1
                       and m["by_group"]["implementation"]["no_usage"] == 1 and m["by_group"]["analysis"]["no_usage"] == 0
                       and "| Tokeny razem | ≥ " in md and "(USD) | ≥ " in md and "brak pomiaru" in md
                       and "| Tury modelu | ≥ " in md and "| – wyjście | ≥ " in md and "$≥" not in md
                       and "| Średnio tokenów na sesję z pomiarem | 6,500 |" in md))
    spec = importlib.util.spec_from_file_location("e2e_hidden", HERE / "app" / "hidden" / "acceptance.py")
    suite = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(suite)
    down = suite.run_suite("http://127.0.0.1:9", "http://127.0.0.1:9")
    checks.append(("hidden suite loads and fails cleanly", len(suite.TESTS) >= 25 and down["passed"] == 0 and down["setup_error"]))
    checks.append(("commands are safe", not any(UNSAFE.search(" ".join(t["command"])) for t in cfg["tools"].values())))
    for name, ok in checks:
        print(("ok   " if ok else "FAIL ") + name)
    return 0 if all(ok for _, ok in checks) else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name: str, fn, tool: bool = True, named: bool = True):
        sp = sub.add_parser(name)
        if tool:
            sp.add_argument("--tool", required=True, choices=list(load_config()["tools"]))
        if named:
            sp.add_argument("--name", required=True)
            sp.add_argument("--rep", type=int, default=1)
        sp.set_defaults(fn=fn)
        return sp
    sp = sub.add_parser("check", aliases=["preflight"])
    sp.add_argument("--tool", choices=list(load_config()["tools"]), help="check only this tool (default: both)")
    sp.set_defaults(fn=cmd_check)
    add("probe", cmd_probe, named=False)
    sp = add("run", cmd_run)
    sp.add_argument("--remote", help="empty private GitHub repository for this tool's application (first run only)")
    sp.add_argument("--max-rounds", type=int, default=0)
    sp = add("status", cmd_status, tool=False)
    sp = add("score", cmd_score)
    sp.add_argument("--no-hidden", action="store_true", help="skip starting the application and the hidden tests")
    sp.add_argument("--running", action="store_true", help="the application is already running (APP_TEST_CLOCK=1)")
    sp.add_argument("--no-web-tests", dest="web_tests", action="store_false")
    add("pack", cmd_pack)
    sp = add("report", cmd_report, tool=False, named=False)
    sp.add_argument("paths", nargs="+")
    sp.add_argument("--out")
    add("selftest", cmd_selftest, tool=False, named=False)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
