#!/usr/bin/env python3
"""Run task specs, each in a fresh headless agent session (stdlib only).

  runner.py run [--parallel 2] [--harness claude,codex] [--tasks TA-1,TA-2] [--once] [--dry-run]
                [--worktrees | --no-worktrees] [--retry --tasks TA-1 [--notes-file findings.md]]
  runner.py status [--json]                running runs and the last 10 with tokens and cost
  runner.py logs <run_id|task> [--follow] [--lines 200]
  runner.py clean                          remove clean worktrees of finished runs (prints what it removed)

`run` takes the specs `spec.py ready` lists (Backlog To Do, dependencies Done, valid, not running, no finished
run) and starts
one session per task with the brief of `spec.py brief`: harness = --harness, else the preferred harness of
the presence registry, else the first available one in sdlc/harnesses.json (limited ones are skipped). The
model is the spec's tier on that harness (sdlc/models.json). Each harness's `task_command` is used (fallback:
`command`); placeholders {prompt}, {model}, {effort}, {max_turns}. When the program is a .cmd/.bat shim and the
harness sets "stdin_prompt", the prompt goes through stdin, because cmd.exe would mangle a multi-line argument.

The queue lasts the whole invocation: the overview is read again when a run ends and every REFRESH_SECONDS,
so tasks that become ready are picked up; --once runs only what is ready at the start (all of it, slot by slot).
--retry runs the --tasks again although they have a finished run or another Backlog status (rework after a
review); --notes-file appends the review findings to the brief.

The agent does the git work (branch, commits, PR) and never touches the Backlog. The runner does the board
bookkeeping in the main checkout (In Progress before a session, To Do again after a usage limit); the
orchestrator moves tasks to In Review/Done after reading the run records or PRs. The runner starts sessions,
records them, and enforces the timeout. With --worktrees (default when --parallel > 1) every task runs in a
detached worktree at origin/<base> under ../.sdlc-wt/<repo>/<ID> (kept for a retry; `clean` removes only
clean, finished ones). Records: .sdlc/runs/<run_id>.json, raw output: .sdlc/runs/<run_id>.log.

Human-only like autopilot: `run` (except --dry-run) refuses inside an agent session. Commands that switch
permission checks off are refused.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot  # noqa: E402
import backlog_setup  # noqa: E402
import models  # noqa: E402
import spec as specs  # noqa: E402
from paths import STATE_ROOT  # noqa: E402

RUNS = specs.RUNS
WORKTREES = Path(os.environ.get("SDLC_WORKTREES") or STATE_ROOT.parent / ".sdlc-wt" / STATE_ROOT.name)
UPDATE_SECONDS = 10
REFRESH_SECONDS = 30
MAX_LIMIT_RETRIES = 3
TOKENS = ("input", "output", "cache_read", "cache_write")
STATUSES = ("running", "ok", "error", "limit", "timeout", "killed")
RESULT_LINE = re.compile(r"^\s*(\{.*\"task\".*\"status\".*\})\s*$")


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t: dt.datetime) -> str:
    return t.isoformat()


# ---------- optional modules of other tools ----------

def emit(event_type: str, **fields) -> None:
    """Activity log entry; an event type the log does not know yet becomes a note."""
    try:
        import events  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return
    try:
        events.emit_event(event_type, **fields)
    except ValueError:
        try:
            events.emit_event("note", **{**fields, "note": f"{event_type}: {fields.get('note', '')}"[:300]})
        except Exception:  # noqa: BLE001 - the activity log must never stop a run
            pass
    except Exception:  # noqa: BLE001
        pass


def presence_call(name: str, **fields) -> object:
    try:
        import presence  # type: ignore[import-not-found]  # noqa: PLC0415
        fn = getattr(presence, name, None)
        return fn(**fields) if callable(fn) else None
    except Exception:  # noqa: BLE001 - presence is optional
        return None


def preferred_harness(config: dict) -> str | None:
    pref = presence_call("preferred")
    if isinstance(pref, dict):
        pref = pref.get("harness") or pref.get("platform") or pref.get("name")
    if not pref:
        return None
    try:
        import events  # noqa: PLC0415
        norm = events.normalize_platform
    except Exception:  # noqa: BLE001
        norm = lambda x: str(x).lower()  # noqa: E731
    for name in config["harnesses"]:
        if name == pref or norm(name) == norm(pref):
            return name
    return None


# ---------- configuration ----------

def load_config() -> dict:
    config = autopilot.load_config()
    for name, cfg in config.get("harnesses", {}).items():
        command = " ".join(str(p) for p in cfg.get("task_command") or [])
        if autopilot.BYPASS.search(command):
            raise ValueError(f"harness {name!r} task_command turns permission checks off "
                             f"({autopilot.BYPASS.search(command)[0]!r}); that is not allowed")
    return config


def template(cfg: dict) -> list[str]:
    return list(cfg.get("task_command") or cfg["command"])


def model_for(cfg: dict, tier: str) -> tuple[str, str]:
    """(model, effort) of a tier on the harness's model family; empty when the family is unknown."""
    family = cfg.get("task_models") or cfg.get("models")
    if family not in models.PLATFORMS:
        return "", ""
    data = models.load()
    entry = models.effective(tier or "standard", family, data)  # the fallback tier while the model is limited
    return entry.get("model", ""), entry.get("effort", "")


def model_fallback(cfg: dict, model: str) -> bool:
    """True when the run's model has a fallback tier on this harness, so a limit of that model alone is
    recorded for the model (the next run takes the fallback) instead of stopping the whole harness."""
    family = cfg.get("task_models") or cfg.get("models")
    if not model or family not in models.PLATFORMS:
        return False
    data = models.load()
    return any((data["tiers"][t].get(family) or {}).get("model") == model and data["tiers"][t].get("fallback")
               for t in models.TIERS)


def build_command(cfg: dict, prompt: str, model: str, effort: str, max_turns: int) -> tuple[list[str], str | None]:
    """(argv, stdin text or None). Empty {model}/{effort}/{max_turns} drop their flag."""
    parts = template(cfg)
    exe = autopilot.executable({**cfg, "command": parts})
    shim = bool(exe) and Path(exe).suffix.lower() in (".cmd", ".bat")
    use_stdin = shim and bool(cfg.get("stdin_prompt")) and "{prompt}" in parts
    values = {"{model}": model, "{effort}": effort, "{max_turns}": str(max_turns or "")}
    out: list[str] = []
    for part in parts:
        if part in values and not values[part]:
            if out and out[-1].startswith("-"):
                out.pop()
            continue
        if part == "{prompt}":
            if not use_stdin:
                out.append(prompt)
            continue
        for key, value in values.items():
            part = part.replace(key, value)
        out.append(part.replace("{session}", ""))
    if out:
        out[0] = exe or out[0]
    flags = " ".join(p for p in out[1:] if p != prompt)
    if autopilot.BYPASS.search(flags):
        raise ValueError(f"command turns permission checks off ({autopilot.BYPASS.search(flags)[0]!r})")
    return out, (prompt if use_stdin else None)


def uses_max_turns(cfg: dict) -> bool:
    return any("{max_turns}" in p for p in template(cfg))


# ---------- output parsing ----------

class StreamParser:
    """Tokens, cost, calls, and the last message from Claude stream-json/json, Codex --json."""

    def __init__(self) -> None:
        self.tokens = dict.fromkeys(TOKENS, 0)
        self.final_tokens: dict | None = None
        self.per_message: dict[str, dict] = {}
        self.turn_tokens = dict.fromkeys(TOKENS, 0)
        self.cost: float | None = None
        self.calls = 0
        self.final_calls: int | None = None
        self.call_ids: set[str] = set()
        self.last_message = ""
        self.is_error = False
        self.session = None
        # Non-JSON output and harness error events only; agent messages stay out, so an agent that writes
        # about a "usage limit" is not mistaken for one. The texts of Codex's error events are kept apart (own):
        # turn.completed and turn.failed say which of them still count, and lines of a log must not push them out.
        self.raw_tail: collections.deque[str] = collections.deque(maxlen=40)
        self.own: collections.deque[str] = collections.deque(maxlen=40)

    @staticmethod
    def usage(u: dict) -> dict:
        def num(*keys: str) -> int:
            for k in keys:
                v = u.get(k)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    return int(v)
            return 0
        return {"input": num("input_tokens", "input"), "output": num("output_tokens", "output"),
                "cache_read": num("cache_read_input_tokens", "cached_input_tokens", "cache_read"),
                "cache_write": num("cache_creation_input_tokens", "cache_write")}

    def call(self, key: object) -> None:
        if key is None:
            self.calls += 1
        elif key not in self.call_ids:
            self.call_ids.add(str(key))
            self.calls += 1

    def feed(self, line: str) -> None:
        text = line.strip()
        if not text:
            return
        try:
            event = json.loads(text)
        except ValueError:
            self.raw_tail.append(text[:500])
            return
        if not isinstance(event, dict):
            return
        self.session = event.get("session_id") or event.get("thread_id") or self.session
        kind = str(event.get("type", ""))
        msg = event.get("msg") if isinstance(event.get("msg"), dict) else None
        if msg and msg.get("type") == "token_count":  # older codex exec --json
            info = msg.get("info") or {}
            total = info.get("total_token_usage") if isinstance(info, dict) else None
            if isinstance(total, dict):
                self.final_tokens = self.usage(total)
            return
        if kind == "token_count":
            total = (event.get("info") or {}).get("total_token_usage") if isinstance(event.get("info"), dict) else None
            if isinstance(total, dict):
                self.final_tokens = self.usage(total)
            return
        if kind == "assistant" and isinstance(event.get("message"), dict):  # claude stream-json
            message = event["message"]
            mid = message.get("id")
            self.call(mid)
            if isinstance(message.get("usage"), dict) and mid:
                self.per_message[str(mid)] = self.usage(message["usage"])
            texts = [c.get("text", "") for c in message.get("content") or [] if isinstance(c, dict)
                     and c.get("type") == "text"]
            if any(texts):
                self.last_message = "\n".join(t for t in texts if t)
            return
        if kind == "result" or ("result" in event and ("usage" in event or "session_id" in event)):
            # claude json/stream-json result
            if isinstance(event.get("usage"), dict):
                self.final_tokens = self.usage(event["usage"])
            if isinstance(event.get("total_cost_usd"), (int, float)):
                self.cost = float(event["total_cost_usd"])
            if isinstance(event.get("num_turns"), int):
                self.final_calls = event["num_turns"]
            if event.get("result") is not None:
                self.last_message = str(event.get("result") or self.last_message)
            if event.get("is_error") or str(event.get("subtype", "")).startswith("error"):
                self.is_error = True
                detail = event.get("result") or event.get("error") or event.get("subtype")
                if detail:
                    self.raw_tail.append(str(detail)[:500])
            return
        if kind == "item.completed" and isinstance(event.get("item"), dict):  # codex
            item = event["item"]
            if item.get("type") != "reasoning":
                self.call(item.get("id"))
            if item.get("type") == "agent_message" and item.get("text"):
                self.last_message = str(item["text"])
            return
        if kind == "turn.completed":  # codex: it went on after the errors before it, so it had tried again
            self.is_error = False
            self.own.clear()
            if isinstance(event.get("usage"), dict):
                u = self.usage(event["usage"])
                self.turn_tokens = {k: self.turn_tokens[k] + u[k] for k in TOKENS}
            return
        if kind in ("turn.failed", "error"):  # codex: the rule of autopilot.parse_output() for codex-jsonl
            self.is_error = True
            err = event.get("error") or event.get("message", "")  # `error` has its text at the top level
            said = str((err.get("message") if isinstance(err, dict) else err) or "")[:500]
            if kind == "turn.failed" and said:  # the error that ended the turn: the ones before it were tries
                self.own.clear()
            if said:
                self.own.append(said)

    def totals(self) -> dict:
        if self.final_tokens is not None:
            return dict(self.final_tokens)
        if any(self.turn_tokens.values()):
            return dict(self.turn_tokens)
        summed = dict.fromkeys(TOKENS, 0)
        for u in self.per_message.values():
            for k in TOKENS:
                summed[k] += u[k]
        return summed

    def call_count(self) -> int:
        return self.final_calls if self.final_calls is not None else self.calls

    def result_line(self) -> dict | None:
        for line in reversed(self.last_message.strip().splitlines()):
            m = RESULT_LINE.match(line.strip().strip("`"))
            if m:
                try:
                    data = json.loads(m[1])
                except ValueError:
                    return None
                return data if isinstance(data, dict) else None
        return None

    def error_text(self) -> str:
        """Text for limit and billing detection: harness errors and non-JSON output, not the agent's messages. The
        error events of Codex come first: their reset time wins over a time in a line of stderr or of a log."""
        return "\n".join([*self.own, *self.raw_tail]).strip()


# ---------- processes and worktrees ----------

def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False,
                           timeout=30)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def git(*args: str, cwd: Path = STATE_ROOT, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=False)


def has_origin() -> bool:
    return git("remote", "get-url", "origin").returncode == 0


def worktree_for(task: str, base: str) -> Path:
    """Detached worktree at origin/<base> (local <base> without a remote); an existing one is reused."""
    target = WORKTREES / task
    if (target / ".git").exists():
        return target
    if target.exists() and any(target.iterdir()):
        raise ValueError(f"{target} exists but is not a git worktree; move it away")
    ref = base
    if has_origin():
        fetched = git("fetch", "origin", base)
        if fetched.returncode == 0:
            ref = f"origin/{base}"
        else:
            print(f"[runner] git fetch origin {base} failed; using local {base}", flush=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    made = git("worktree", "add", "--detach", str(target), ref)
    if made.returncode != 0:
        raise ValueError(f"git worktree add failed: {(made.stderr or made.stdout).strip()[-300:]}")
    return target


# ---------- records ----------

def new_run_id(task: str) -> str:
    stamp = utcnow().strftime("%Y%m%dT%H%M%S")
    run_id, n = f"{task}-{stamp}", 1
    while (RUNS / f"{run_id}.json").exists():
        n += 1
        run_id = f"{task}-{stamp}-{n}"
    return run_id


def save_record(record: dict) -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    path = RUNS / f"{record['id']}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_record(run_id: str) -> dict | None:
    try:
        return json.loads((RUNS / f"{run_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- one run ----------

class Run(threading.Thread):
    def __init__(self, spec: dict, harness: str, cfg: dict, cwd: Path, notes: str = "") -> None:
        super().__init__(daemon=True, name=f"run-{spec['id']}")
        self.spec, self.harness, self.cfg, self.cwd = spec, harness, cfg, cwd
        self.model, self.effort = model_for(cfg, spec["tier"])
        self.run_id = new_run_id(spec["id"])
        self.prompt = specs.brief(spec, runner=True, notes=notes)
        self.cmd, self.stdin = build_command(cfg, self.prompt, self.model, self.effort, spec["limits"]["max_turns"])
        self.parser = StreamParser()
        self.lock = threading.Lock()
        self.limit_until: float | None = None
        self.abort_reason = ""
        self.record: dict = {}

    def timeout_seconds(self) -> float:
        override = os.environ.get("SDLC_RUNNER_TIMEOUT_SECONDS")
        if override:
            return float(override)
        return float(self.spec["limits"]["timeout_minutes"]) * 60

    def env(self) -> dict:
        env = {**os.environ, **{k: str(v) for k, v in (self.cfg.get("env") or {}).items()}}
        env.setdefault("SDLC_PLATFORM", self.harness)
        env["SDLC_RUNNER_TASK"] = self.spec["id"]
        env["SDLC_RUN_ID"] = self.run_id
        env["SDLC_INTENT"] = "off"  # no human types into a runner session; the intent check would only cost
        return env

    def snapshot(self, **fields) -> None:
        with self.lock:
            self.record.update(tokens=self.parser.totals(), cost_usd=self.parser.cost,
                               calls=self.parser.call_count(), last_message=self.parser.last_message[-2000:],
                               **fields)
            save_record(self.record)

    def check_in(self) -> None:
        """Show this session as working; claim it when no earlier claim was saved."""
        if not presence_call("heartbeat", session=self.run_id, task=self.spec["id"]):
            presence_call("claim", harness=self.harness, session=self.run_id, role=self.spec["role"],
                          task=self.spec["id"], source="runner", pid=self.record["pid"])

    def read(self, proc: subprocess.Popen, log) -> None:
        assert proc.stdout is not None
        with proc.stdout:  # closed by its reader: run() would wait here for a child process that still holds the pipe
            for line in proc.stdout:
                log.write(line)
                log.flush()
                with self.lock:
                    self.parser.feed(line)

    def run(self) -> None:  # noqa: C901 - one linear lifecycle
        spec = self.spec
        RUNS.mkdir(parents=True, exist_ok=True)
        log_path = RUNS / f"{self.run_id}.log"
        self.record = {"id": self.run_id, "task": spec["id"], "title": spec["title"], "role": spec["role"],
                       "harness": self.harness, "model": self.model, "tier": spec["tier"], "status": "running",
                       "start": iso(utcnow()), "end": None, "pid": None, "cwd": str(self.cwd), "exit": None,
                       "tokens": dict.fromkeys(TOKENS, 0), "cost_usd": None, "calls": 0, "last_message": "",
                       "log": str(log_path)}
        reason = ""
        with log_path.open("w", encoding="utf-8", newline="\n") as log:
            try:
                proc = subprocess.Popen(autopilot.windows_command(self.cmd), cwd=self.cwd, env=self.env(),
                                        stdin=subprocess.PIPE if self.stdin is not None else subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace", bufsize=1,
                                        start_new_session=os.name != "nt")
            except (OSError, ValueError) as e:
                log.write(f"[runner] could not start: {e}\n")
                self.parser.raw_tail.append(str(e))
                self.finish(None, "error", f"could not start: {e}")
                return
            self.record["pid"] = proc.pid
            self.snapshot()
            emit("run.start", role=spec["role"], task=spec["id"], ids=spec["covers"], platform=self.harness,
                 note=f"run {self.run_id}: {self.harness} {self.model or '-'} ({spec['tier']})")
            self.check_in()
            if self.stdin is not None:
                try:
                    assert proc.stdin is not None
                    proc.stdin.write(self.stdin)
                    proc.stdin.close()
                except OSError:
                    pass
            reader = threading.Thread(target=self.read, args=(proc, log), daemon=True)
            reader.start()
            started = time.monotonic()
            last_update = started
            limit_turns = spec["limits"]["max_turns"] if not uses_max_turns(self.cfg) else None
            while True:
                try:
                    code = proc.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    pass
                elapsed = time.monotonic() - started
                if elapsed > self.timeout_seconds():
                    reason = "timeout"
                    kill_tree(proc)
                elif limit_turns and self.parser.call_count() > limit_turns:
                    reason = f"more than {limit_turns} model calls (limits.max_turns)"
                    kill_tree(proc)
                elif self.abort_reason:
                    reason = self.abort_reason
                    kill_tree(proc)
                if time.monotonic() - last_update >= UPDATE_SECONDS:
                    last_update = time.monotonic()
                    self.snapshot()
                    self.check_in()
            reader.join(timeout=30)
        if reason == "timeout":
            self.finish(code, "timeout", f"timeout after {self.timeout_seconds() / 60:g} min")
        elif reason:
            self.finish(code, "killed", reason)
        else:
            self.finish(code, self.classify(code))

    def classify(self, code: int) -> str:
        result = {"text": self.parser.error_text(), "is_error": code != 0 or self.parser.is_error, "session": None}
        if not result["is_error"]:
            return "ok"
        state = autopilot.load_state()
        s = state.setdefault(self.harness, {})
        if autopilot.billing_error(self.harness, result):
            s.update(status="billing", until=None, reason=f"{self.harness} billing error (runner)")
            autopilot.save_state(state)
            return "error"
        limited, until = autopilot.limit_of(self.harness, result)
        if limited and model_fallback(self.cfg, getattr(self, "model", "")):
            until = models.mark_unavailable(self.model, until, f"usage limit in run {self.run_id}")
            note = f"{self.model} usage limit until {autopilot.stamp(until)}; its tier falls back"
            emit("model.fallback", role=self.spec["role"], task=self.spec["id"], platform=self.harness, note=note)
            return "limit"
        if limited:
            until = until or time.time() + self.cfg.get("cooldown_minutes", autopilot.DEFAULT_COOLDOWN // 60) * 60
            self.limit_until = until
            note = f"{self.harness} usage limit until {autopilot.stamp(until)}"
            s.update(status="limited", until=until, reason=note + " (runner)")
            autopilot.save_state(state)
            emit("usage.limit", role=self.spec["role"], task=self.spec["id"], platform=self.harness, note=note)
            return "limit"
        return "error"

    def finish(self, code: int | None, status: str, note: str = "") -> None:
        fields = {"status": status, "end": iso(utcnow()), "exit": code}
        result = self.parser.result_line()
        if result is not None:
            fields["result"] = {k: result.get(k) for k in ("status", "pr", "branch", "notes") if k in result}
        if note and not self.parser.last_message:
            self.parser.last_message = note
        elif note:
            self.parser.last_message = f"{self.parser.last_message}\n[runner] {note}"
        self.snapshot(**fields)
        t = self.record["tokens"]
        emit("run.end", role=self.spec["role"], task=self.spec["id"], ids=self.spec["covers"], platform=self.harness,
             note=(f"run {self.run_id}: {status}" + (f" ({result.get('status')})" if result else "")
                   + f"; tokens in {t['input']} out {t['output']} cache {t['cache_read']}/{t['cache_write']}"
                   + (f"; ${self.record['cost_usd']:.2f}" if self.record.get("cost_usd") else ""))[:300])
        presence_call("release", session=self.run_id)


# ---------- run loop ----------

def choose_harness(config: dict, allowed: list[str] | None) -> tuple[str | None, float | None]:
    state = autopilot.load_state()
    pref = preferred_harness(config)
    if pref and (not allowed or pref in allowed):
        status, _ = autopilot.availability(pref, config["harnesses"][pref], state)
        if status == "ready":
            return pref, None
    return autopilot.pick(config, state, allowed)


def describe(spec: dict, harness: str, cfg: dict, cwd: Path, notes: str = "") -> str:
    model, effort = model_for(cfg, spec["tier"])
    prompt = specs.brief(spec, runner=True, notes=notes)
    cmd, stdin = build_command(cfg, prompt, model, effort, spec["limits"]["max_turns"])
    shown = " ".join(f"<prompt: {len(prompt)} chars>" if part == prompt else
                     (f'"{part}"' if " " in part else part) for part in cmd)
    lines = [f"{spec['id']}: harness {harness}, model {model or '(harness default)'}"
             + (f"/{effort}" if effort else "") + f" (tier {spec['tier']}), timeout {spec['limits']['timeout_minutes']} min",
             f"  cwd: {cwd}", f"  command: {shown}"]
    if stdin is not None:
        lines.append(f"  prompt via stdin ({len(prompt)} chars)")
    return "\n".join(lines)


def cmd_run(a: argparse.Namespace) -> None:  # noqa: C901 - the scheduling loop
    if autopilot.inside_agent_session() and not a.dry_run:
        sys.exit("error: runner.py run is started by a person from a terminal, not from an agent session "
                 f"({', '.join(n for n in autopilot.SESSION_ENV if os.environ.get(n))} is set). "
                 "Ask a human to run: python sdlc/tools/runner.py run")
    if a.retry and not a.tasks:
        sys.exit("error: --retry needs --tasks with the IDs to run again")
    if a.notes_file and not a.retry:
        sys.exit("error: --notes-file goes with --retry --tasks <ID>")
    a.notes = specs.read_notes(a.notes_file)
    config = load_config()
    allowed = [h.strip() for h in a.harness.split(",") if h.strip()] if a.harness else None
    for name in allowed or []:
        if name not in config["harnesses"]:
            sys.exit(f"error: unknown harness {name!r} (sdlc/harnesses.json: {', '.join(config['harnesses'])})")
    only = [t.strip().upper() for t in a.tasks.split(",") if t.strip()] if a.tasks else None
    parallel = max(1, a.parallel)
    use_worktrees = a.worktrees if a.worktrees is not None else parallel > 1
    active: dict[str, Run] = {}
    finished: list[dict] = []
    try:
        schedule(a, config, allowed, only, parallel, use_worktrees, active, finished)
    except KeyboardInterrupt:
        for run in active.values():
            run.abort_reason = "runner interrupted"
        for run in active.values():
            run.join(timeout=60)
        print("[runner] interrupted; running sessions were stopped (status killed)", flush=True)
        sys.exit(130)
    if a.dry_run:
        return
    counts = collections.Counter(r["status"] for r in finished)
    print("[runner] done: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nothing ran"), flush=True)
    if any(r["status"] in ("error", "timeout", "killed") for r in finished):
        sys.exit(1)


def schedule(a: argparse.Namespace, config: dict, allowed: list[str] | None, only: list[str] | None,  # noqa: C901
             parallel: int, use_worktrees: bool, active: dict, finished: list[dict]) -> None:
    """Start ready specs while slots are free. The queue persists over the whole invocation; the spec overview
    (Backlog, run records) is read again only when a run ends or a slot frees, and every REFRESH_SECONDS."""
    retry = frozenset(only or []) if a.retry else frozenset()
    attempted: set[str] = set()
    retries: collections.Counter[str] = collections.Counter()
    queue: list[str] = []
    first = True
    refresh = True
    last_refresh = 0.0

    def refill() -> int:
        """Append newly ready specs to the queue; the number appended."""
        nonlocal first, last_refresh
        rows = {r["id"]: r for r in specs.overview(retry)}
        if first and only:
            for sid in only:
                row = rows.get(sid)
                if row is None:
                    print(f"[runner] skip {sid}: no spec tasks/{sid}.yaml", flush=True)
                elif not row["ready"]:
                    print(f"[runner] skip {sid}: {row['why']}", flush=True)
        first = False
        last_refresh = time.monotonic()
        added = 0
        for sid, r in rows.items():
            if r["ready"] and sid not in attempted and sid not in active and sid not in queue \
                    and (not only or sid in only):
                queue.append(sid)
                added += 1
        return added

    while True:
        if first or (not a.once and (refresh or time.monotonic() - last_refresh >= REFRESH_SECONDS)):
            refill()
            refresh = False
        if a.dry_run:
            if not queue:
                print("[runner] dry run: no ready task")
            for sid in queue:
                spec = specs.normalized(specs.load(sid))
                name, earliest = choose_harness(config, allowed)
                if not name:
                    print(f"{sid}: no harness available" + (f" before {autopilot.stamp(earliest)}" if earliest else ""))
                    continue
                cwd = (WORKTREES / sid) if use_worktrees else STATE_ROOT
                print(describe(spec, name, config["harnesses"][name], cwd, notes=a.notes if sid in retry else ""))
            return
        while queue and len(active) < parallel:
            name, _ = choose_harness(config, allowed)
            if not name:
                break
            sid = queue.pop(0)
            attempted.add(sid)
            spec = specs.normalized(specs.load(sid))
            try:
                cwd = worktree_for(sid, spec["base"]) if use_worktrees else STATE_ROOT
                run = Run(spec, name, config["harnesses"][name], cwd, notes=a.notes if sid in retry else "")
            except ValueError as e:
                print(f"[runner] {sid}: {e}", flush=True)
                continue
            set_board_status(sid, "In Progress")
            print(f"[runner] start {sid} ({run.run_id}): {name} {run.model or '-'} in {cwd}", flush=True)
            run.start()
            active[sid] = run
        for sid, run in list(active.items()):
            if run.is_alive():
                continue
            del active[sid]
            refresh = True
            rec = run.record
            finished.append(rec)
            res = rec.get("result") or {}
            print(f"[runner] end {sid} ({run.run_id}): {rec['status']}" + (f", agent: {res.get('status')}" if res else "")
                  + f", tokens {rec['tokens']}" + (f", ${rec['cost_usd']:.2f}" if rec.get("cost_usd") else ""), flush=True)
            if rec["status"] == "limit":
                set_board_status(sid, "To Do")  # not started for real; ready again for a later invocation
                retries[sid] += 1
                if retries[sid] <= MAX_LIMIT_RETRIES and sid not in queue:
                    queue.append(sid)
                    print(f"[runner] {sid} re-queued after the usage limit of {run.harness}", flush=True)
        if not active and not queue:
            if a.once or not refill():
                break
            continue
        if not active and queue:
            name, earliest = choose_harness(config, allowed)
            if name:
                continue
            if earliest is None:
                print("[runner] no harness installed or enabled; check sdlc/harnesses.json", flush=True)
                break
            if a.once:
                print(f"[runner] every harness is limited until {autopilot.stamp(earliest)}; stopping (--once)",
                      flush=True)
                break
            print(f"[runner] every harness is limited; sleeping until {autopilot.stamp(earliest)}", flush=True)
            time.sleep(max(30, min(earliest + 30 - time.time(), 3600)))
            continue
        time.sleep(1)


def set_board_status(task: str, status: str) -> bool:
    """Bookkeeping in the main checkout's Backlog (a worktree has its own copy of backlog/): In Progress before
    a session starts, so the task is not picked again; To Do after a usage limit. Without the CLI or a
    board, the run records alone keep finished tasks from starting again (spec.finished_runs)."""
    exe = backlog_setup.backlog_cmd()
    if not exe or not (STATE_ROOT / "backlog" / "config.yml").exists():
        return False
    try:
        p = subprocess.run(autopilot.windows_command([exe, "task", "edit", task, "-s", status]), cwd=STATE_ROOT,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        print(f"[runner] could not set {task} to {status}: {e}", flush=True)
        return False
    if p.returncode != 0:
        print(f"[runner] could not set {task} to {status}: {(p.stderr or p.stdout).strip()[-200:]}", flush=True)
    return p.returncode == 0


# ---------- status, logs, clean ----------

def cmd_status(a: argparse.Namespace) -> None:
    records = specs.run_records()
    running = [r for r in records if specs.is_running(r)]
    for r in records:
        if r.get("status") == "running" and r not in running:
            r["status"] = "running (stale: process gone)"
    recent = [r for r in records if r not in running][-10:]
    if a.json:
        print(json.dumps({"running": running, "recent": recent}, ensure_ascii=False, indent=1))
        return

    def row(r: dict) -> str:
        t = r.get("tokens") or {}
        cost = f"${r['cost_usd']:.2f}" if isinstance(r.get("cost_usd"), (int, float)) else "-"
        agent = (r.get("result") or {}).get("status") or ""
        return (f"{r.get('id', ''):<30} {r.get('status', ''):<10} {agent:<8} {r.get('harness', ''):<8} "
                f"{r.get('model') or '-':<18} calls {r.get('calls', 0):<4} in {t.get('input', 0)} out {t.get('output', 0)} "
                f"cache {t.get('cache_read', 0)}/{t.get('cache_write', 0)} {cost}")
    print(f"running: {len(running)}")
    for r in running:
        print("  " + row(r))
    print(f"recent: {len(recent)}")
    for r in recent:
        print("  " + row(r))


def resolve_run(key: str) -> dict | None:
    record = read_record(key)
    if record:
        return record
    matches = [r for r in specs.run_records() if str(r.get("task", "")).upper() == key.upper()]
    return matches[-1] if matches else None


def cmd_logs(a: argparse.Namespace) -> None:
    record = resolve_run(a.run)
    if not record:
        sys.exit(f"error: no run {a.run!r} in .sdlc/runs/")
    path = Path(record.get("log") or RUNS / f"{record['id']}.log")
    if not path.exists():
        sys.exit(f"error: no log {path}")
    with path.open(encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
        sys.stdout.write("".join(lines[-a.lines:]) if a.lines else "".join(lines))
        if not a.follow:
            return
        while True:
            chunk = f.readline()
            if chunk:
                sys.stdout.write(chunk)
                sys.stdout.flush()
                continue
            current = read_record(record["id"]) or {}
            if not specs.is_running(current):
                break
            time.sleep(1)


def cmd_clean(_: argparse.Namespace) -> None:
    listed = git("worktree", "list", "--porcelain")
    if listed.returncode != 0:
        sys.exit(f"error: git worktree list failed: {listed.stderr.strip()}")
    root = WORKTREES.resolve()
    dirs = [Path(line[9:].strip()) for line in listed.stdout.splitlines() if line.startswith("worktree ")]
    ours = [d for d in dirs if d.resolve().parent == root]
    running = specs.running_tasks()
    removed, kept = [], []
    for d in ours:
        task = d.name.upper()
        if task in running:
            kept.append(f"{d}: run in progress")
            continue
        status = git("status", "--porcelain", cwd=d)
        if status.returncode != 0 or status.stdout.strip():
            kept.append(f"{d}: uncommitted changes")
            continue
        on_branch = git("symbolic-ref", "-q", "HEAD", cwd=d).returncode == 0
        if not on_branch and not git("branch", "-a", "--contains", "HEAD", cwd=d).stdout.strip():
            kept.append(f"{d}: detached commits that no branch contains")
            continue
        done = git("worktree", "remove", str(d))
        if done.returncode == 0:
            removed.append(str(d))
        else:
            kept.append(f"{d}: {(done.stderr or done.stdout).strip()[-200:]}")
    git("worktree", "prune")
    print("removed: " + (", ".join(removed) if removed else "nothing"))
    for k in kept:
        print(f"kept {k}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("run")
    sp.add_argument("--parallel", type=int, default=2)
    sp.add_argument("--harness", help="comma-separated harnesses of sdlc/harnesses.json")
    sp.add_argument("--tasks", help="comma-separated task IDs (default: every ready spec)")
    sp.add_argument("--once", action="store_true", help="one pass over the tasks ready now")
    sp.add_argument("--retry", action="store_true",
                    help="run --tasks again although a run finished or the Backlog status is not To Do (rework)")
    sp.add_argument("--notes-file", help="with --retry: review findings appended to the brief")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--worktrees", dest="worktrees", action="store_true", default=None)
    sp.add_argument("--no-worktrees", dest="worktrees", action="store_false")
    sp.set_defaults(fn=cmd_run)
    sp = sub.add_parser("status")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_status)
    sp = sub.add_parser("logs")
    sp.add_argument("run", help="run ID or task ID (latest run of the task)")
    sp.add_argument("--follow", action="store_true")
    sp.add_argument("--lines", type=int, default=200, help="last N lines (0: all)")
    sp.set_defaults(fn=cmd_logs)
    sub.add_parser("clean").set_defaults(fn=cmd_clean)
    args = p.parse_args()
    try:
        args.fn(args)
    except ValueError as e:
        sys.exit(f"error: {e}")
    except KeyboardInterrupt:
        sys.exit("[runner] interrupted; running harness sessions keep their records (runner.py status)")


if __name__ == "__main__":
    main()
