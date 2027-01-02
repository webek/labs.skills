#!/usr/bin/env python3
"""Run the factory unattended across agent harnesses: switch on usage limits, come back when they reset (stdlib).

  autopilot.py run [--harness claude,codex] [--prompt TEXT] [--resume SESSION_ID] [--from-harness NAME]
                   [--max-runs 500] [--dry-run] [--skip-ci-check]
  autopilot.py harnesses                      which harnesses are installed, limited, or ready
  autopilot.py status                         what autopilot is doing now

Harnesses and their order: sdlc/harnesses.json (Claude Code, Codex, Copilot; edit the commands
for your setup). Models: sdlc/models.json, tier of the orchestrator. Each round runs one harness headless in
this repository, then:
  - usage limit (5-hour, weekly, quota, credits)  -> mark that harness limited until its reset, write
    .sdlc/handoff.md, and continue at once with the next available harness;
  - waiting for people (open questions, a gate package ready) -> wait for answers or a decision
    (questions.py wait), then continue;
  - open unblocked tasks in the phase, also specs nobody has implemented -> continue;
  - only pull requests are left -> a round when one needs a review or a repair, else wait until one changes or a
    person answers;
  - no open task in the phase -> a round completes the phase and enters the next one;
  - only tasks that wait for a person are left, or the last phase is done and G3 approved -> stop.
Before every round the first available harness in the order is chosen (the one `presence.py use <harness>`
prefers comes first), so work returns to the preferred one as soon as its limit resets. Every round is a fresh
session that reads .sdlc/handoff.md and takes one work item (SDLC_AUTOPILOT=1 tells it so); only a session that a
usage limit interrupted is resumed, by the same harness. When every harness is limited, autopilot sleeps until the
earliest reset, and stops when that is more than 8 days away. A limit without a reset time is tried again after 30
minutes (cooldown_minutes), then after twice as long each time, at most a day; Claude not before 5 hours after its
hook recorded a limit without a reset time. A known reset is waited for, from the second limit in a row for at
least 30 minutes, then twice as long each time, at most a day. A harness that meets 13 limits without a productive
round in between stops the run. A wait whose length autopilot chose itself (no reset time, or longer than the
harness said) ends when a person starts autopilot again; a wait until the date of the harness itself stays.
Interactive Claude Code sessions wait for a 5-hour reset by themselves; autopilot is for
unattended runs, weekly limits, and switching between subscriptions.

Human-only: a person starts autopilot from a terminal. It refuses to run inside an agent session
(CLAUDECODE, CODEX_*, COPILOT_CLI, AI_AGENT, ...: SESSION_ENV), and the factory guard blocks `autopilot.py run` for
agents.
Harness commands that turn permission checks off (--dangerously-skip-permissions, bypassPermissions, --yolo,
danger-full-access, ...) are refused, so the factory guard and the permission rules stay in force. Autopilot
stops after max_failed_rounds failed or stalled rounds in a row, ends a round that runs longer than
round_timeout_minutes, and waits wait_people_hours for people (sdlc/harnesses.json, "autopilot"). A round that ends
at its own turn or budget limit (--max-turns, --max-budget-usd in the command) is not a failure.
A billing error takes that harness out until autopilot is
started again and work continues with another harness; with none left, autopilot stops. A person may widen
the permissions of a harness in sdlc/harnesses.json (for example Copilot --allow-all-tools) on their own
responsibility. A program missing from PATH is also looked up through the harness's "search" globs (highest
app version). Programs are never taken from the current folder or the repository: autopilot sets
NoDefaultCurrentDirectoryInExePath for itself and the harnesses (and their hooks), so a planted python.cmd or
codex.cmd cannot run instead of the real program.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import IO

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff  # noqa: E402
from backlog_setup import PHASES  # noqa: E402
import models  # noqa: E402
import questions  # noqa: E402
import stop_check  # noqa: E402
import usage  # noqa: E402
from paths import SDLC_DIR, STATE_ROOT, TREE  # noqa: E402

CONFIG = Path(os.environ.get("SDLC_HARNESSES") or TREE / "sdlc" / "harnesses.json")
STATE = SDLC_DIR / "usage" / "harnesses.json"
STATUS = SDLC_DIR / "usage" / "autopilot.json"
# Windows (cmd.exe, shutil.which, CreateProcess) otherwise searches the current folder before PATH.
os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
CMD_LIMIT = 8191  # longest command line cmd.exe accepts
DEFAULT_COOLDOWN = 30 * 60
ERROR_COOLDOWN = 15 * 60
MAX_ERRORS = 2  # per harness: rounds that fail (not a limit) before it is put on a cooldown
MAX_LIMIT_ROUNDS = 13  # per harness, without a productive round in between; unknown resets then took a week
MAX_SLEEP = 8 * 86400  # the longest usage window is a week: a later reset is a wrong date, or a person has to know
BROKEN_STATE = ".sdlc/state.json is damaged or has no known phase"
# Defaults of the "autopilot" object in sdlc/harnesses.json.
LIMITS = {"max_failed_rounds": 3,  # in a row, over all harnesses: failed or stalled rounds before autopilot stops
          "round_timeout_minutes": 180,  # a round that runs longer is killed and counts as failed
          "wait_people_hours": 6}  # questions.py wait --timeout; no answer by then: stop instead of waiting forever
MAX_LIMIT = 10_000  # upper bound of each value
PR_FAILED = {"FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"}
PROGRESS_EVENTS = {"task.done", "checkpoint.ready", "gate.ready", "decision.requested", "phase.change"}
last_prs: list = []  # the pull requests in the last progress mark; they stay when gh fails
CI_RETRY_SECONDS = 300  # after a CI check without an answer; each one counts as a failed round, but uses no round up
CAPPED = ("error_max_turns", "error_max_budget_usd")  # Claude Code result subtypes: the round used its own limit up
# Harness sessions, and the sessions the runner and the intent classifier start (their children must never
# start autopilot or the runner again). AI_AGENT: any value, some harnesses put their name and version into it.
SESSION_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CODEX_THREAD_ID", "CODEX_SANDBOX",
               "CODEX_SANDBOX_NETWORK_DISABLED", "COPILOT_CLI", "COPILOT_AGENT_SESSION_ID", "AI_AGENT",
               "SDLC_RUNNER_TASK", "SDLC_RUN_ID",
               "SDLC_INTENT_CHILD", "SDLC_AUTOPILOT")
# Flags and values that switch a harness's permission checks off. The factory guard (hooks) and the permission
# rules must stay in force, so autopilot refuses to run a command that contains one.
BYPASS = re.compile(r"dangerously|bypass[-_ ]?(?:permissions|approvals)|skip[-_]permissions|\byolo\b"
                    r"|danger-full-access|permission-mode[= ]*bypass", re.I)
# The last one is what Codex says for an account without quota or credits (insufficient_quota): no date ends that.
# It is the whole sentence: the text of the API itself ("You exceeded your current quota, please check your plan
# and billing details") can stand in the output of a project's own test, and must not turn a harness off.
BILLING = re.compile(r"billing[_ ]error|payment required|\b402\b|quota exceeded\. check your plan and billing details",
                     re.I)
LIMIT = re.compile(r"usage limit|rate[ -]?limit|hit your [\w -]*limit|quota|too many requests|\b429\b|"
                   r"credits? (?:exhausted|exceeded|depleted)|out of credits|insufficient (?:credits|balance)|"
                   r"premium requests?|out of tokens|insufficient tokens|tokens? (?:exhausted|depleted)", re.I)
RETRY_AT = re.compile(r"(?:try again|available again|retry|resets?|reset)\s+(?:at|after|on)\s+", re.I)
RETRY_IN = re.compile(r"\bin\s+(?:(?P<d>\d+)\s*d(?:ays?)?)?\s*(?:(?P<h>\d+)\s*h(?:ours?|rs?)?)?\s*"
                      r"(?:(?P<m>\d+)\s*m(?:in(?:ute)?s?)?)?", re.I)
ISO_TIME = re.compile(r"\b(20\d\d-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?)")
RESUME = {
    "takeover": "You are taking over the software factory from {prev} ({reason}). Read .sdlc/handoff.md first, "
                "run `python sdlc/tools/handoff.py resume --by {name}`, then continue from Orient.",
    "limit": "Your usage limit has reset. Continue the interrupted work item.",
    "error": "The previous round ended with an error; .sdlc/handoff.md has its last message. Check how far its work "
             "item got, then continue it.",
    "answers": "People answered in the dashboard or the chat. Run `python sdlc/tools/questions.py pending` and "
               "`python sdlc/tools/state.py status`, apply what arrived, then continue the factory.",
    "tasks": "Continue the factory: the current phase still has open, unblocked tasks.",
    "phase": "Continue the factory: the current phase has no open task. Check its Definition of Done in "
             "sdlc/process.md. When something is missing, plan it as tasks. Otherwise run `python sdlc/tools/state.py "
             "complete-phase <phase>`: it enters the next phase, whose tasks you plan, or names the gate whose package "
             "you prepare.",
    "review": "Continue the factory: only pull requests are left, and one was merged or closed or needs work. Check "
              "them once (sdlc-factory, Orient): move merged tasks to Done, have every pull request without a "
              "successful sdlc/review status reviewed by the reviewer subagent, and fix failed checks, "
              "merge conflicts, and requested changes.",
}


ONE_ITEM = ("Take one work item. When it is finished, save the next step with `python sdlc/tools/handoff.py next "
            "\"<step>\"` and end the turn: autopilot starts the next item in a fresh session.")


def require_ci(n: int, name: str) -> tuple[str, str]:
    """What the check of the CI runner (ci_preflight.py) means for this round, as (repair, unanswered). Both are empty
    when CI can run. `repair` is a text for the prompt when a session has to repair it first. `unanswered` says why
    nothing is known, for example in a network failure: ask again later. Stops autopilot when a person has to act,
    because the pull requests of a round could not merge."""
    import ci_preflight  # noqa: PLC0415
    print("[autopilot] checking the CI runner", flush=True)
    found = ci_preflight.ensure()
    ci_preflight.show(found)
    if found["status"] == "ready":
        return "", ""
    if found["status"] == "unknown":
        return "", f"the CI check got no answer: {found['reason']}"
    if found["owner"] == "agent":
        return (f"Repair CI before any other work: {found['reason']}. What to do: {'; '.join(found['fix'])}. When a "
                "pull request for this is open already, check it instead of opening a second one."), ""
    write_status(state="stopped", round=n, harness=name, reason=f"CI cannot run: {found['reason']}"[:300])
    print(f"[autopilot] stopped before round {n}: CI cannot run, so no pull request could merge. Do what the lines "
          "above say, then start autopilot again (--skip-ci-check: for a project without GitHub Actions)", flush=True)
    sys.exit(1)


def inside_agent_session() -> bool:
    return any(os.environ.get(name) for name in SESSION_ENV)


def now() -> float:
    return time.time()


def stamp(epoch: float | None) -> str:
    return dt.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M") if epoch else "?"


# ---------- configuration and state ----------

def load_config() -> dict:
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    for name in data.get("order", []):
        if name not in data.get("harnesses", {}):
            raise ValueError(f"{CONFIG.name}: order names unknown harness {name!r}")
    for name, cfg in data.get("harnesses", {}).items():
        for key in ("command", "resume"):
            command = " ".join(str(part) for part in cfg.get(key) or [])
            if BYPASS.search(command):
                raise ValueError(f"{CONFIG.name}: harness {name!r} {key} turns permission checks off "
                                 f"({BYPASS.search(command)[0]!r}); that is not allowed")
    return data


def round_limits(config: dict) -> dict:
    """LIMITS with the values of the "autopilot" object; ValueError for an unknown key or a wrong value."""
    own = config.get("autopilot", {})
    if not isinstance(own, dict):
        raise ValueError(f"{CONFIG.name}: autopilot must be an object")
    for key, value in own.items():
        if key not in LIMITS:
            raise ValueError(f"{CONFIG.name}: autopilot.{key} is unknown; use {', '.join(LIMITS)}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= MAX_LIMIT:
            raise ValueError(f"{CONFIG.name}: autopilot.{key} must be a number above 0, at most {MAX_LIMIT}")
    return {**LIMITS, **own}


def load_state() -> dict:
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def write_status(**fields: object) -> None:
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps({"ts": usage.iso(usage.utcnow()), **fields}, ensure_ascii=False, indent=1),
                      encoding="utf-8")


def trusted(path: str) -> bool:
    """False for a program directly in the current folder (where Windows looks first) or anywhere in the repository,
    where an agent could have planted it."""
    p = Path(path).resolve()
    if p.parent == Path.cwd().resolve():
        return False
    for root in {Path(STATE_ROOT).resolve(), Path(TREE).resolve()}:
        if p == root or root in p.parents:
            return False
    return True


def version_key(path: str) -> tuple:
    """Sort key of a search match: the X.Y.Z of an app-X.Y.Z folder, then the modification time."""
    m = re.search(r"app-(\d+(?:\.\d+)*)", path.replace("\\", "/"))
    return (tuple(int(x) for x in m[1].split(".")) if m else (), os.path.getmtime(path))


def executable(cfg: dict) -> str | None:
    """Full path of the harness program: an absolute path as given, on PATH (with PATHEXT, so npm .cmd shims
    count), or the highest-version match of the harness's "search" globs (for example a CLI bundled with
    a desktop app). Matches inside the current folder or the repository are ignored."""
    exe = (cfg.get("command") or [""])[0]
    if not exe:
        return None
    if Path(exe).is_absolute():
        return exe if Path(exe).is_file() and trusted(exe) else None
    found = shutil.which(exe)
    if found and trusted(found):
        return found
    matches = [p for pattern in cfg.get("search") or []
               for p in glob.glob(os.path.expandvars(os.path.expanduser(pattern))) if Path(p).is_file() and trusted(p)]
    return max(matches, key=version_key) if matches else None


def installed(cfg: dict) -> bool:
    return executable(cfg) is not None


def availability(name: str, cfg: dict, state: dict, at: float | None = None) -> tuple[str, float | None]:
    """('ready'|'limited'|'error'|'billing'|'missing'|'disabled', until)."""
    at = at or now()
    if not cfg.get("enabled", True):
        return "disabled", None
    if not installed(cfg):
        return "missing", None
    s = state.get(name, {})
    if s.get("status") == "billing":  # does not reset with time; a person restarting autopilot clears it
        return "billing", None
    until = s.get("until")
    if name == "claude":  # the Claude Code StopFailure hook records interactive limits too
        paused = usage.limits()["paused"]
        if paused:
            until = max(until or 0, paused.get("resets_at") or at + DEFAULT_COOLDOWN)
            s = {**s, "status": "limited"}
    if until and until > at:
        return ("error" if s.get("status") == "error" else "limited"), until
    return "ready", None


def overview(config: dict, state: dict) -> list[dict]:
    out = []
    for name in config["order"]:
        cfg = config["harnesses"][name]
        status, until = availability(name, cfg, state)
        s = state.get(name, {})
        out.append({"name": name, "status": status, "until": until, "session": s.get("session"),
                    "rounds": s.get("rounds", 0), "last_run": s.get("last_run"), "reason": s.get("reason", ""),
                    "command": executable(cfg) or (cfg.get("command") or [""])[0]})
    return out


def preferred_order(config: dict) -> list[str]:
    """The harness order with the preferred harness (`presence.py use <harness>`) first."""
    order = list(config["order"])
    try:
        import events  # noqa: PLC0415
        import presence  # noqa: PLC0415
        want = presence.preferred()
    except Exception:  # noqa: BLE001 - no presence file: the configured order
        return order
    if not want:
        return order
    first = [n for n in order if events.normalize_platform(n) == want]
    return first + [n for n in order if n not in first]


def pick(config: dict, state: dict, allowed: list[str] | None) -> tuple[str | None, float | None]:
    """First ready harness, the preferred one before the order; otherwise (None, earliest reset of a limited one)."""
    earliest = None
    for name in preferred_order(config):
        if allowed and name not in allowed:
            continue
        status, until = availability(name, config["harnesses"][name], state)
        if status == "ready":
            return name, None
        if until and status in ("limited", "error"):
            earliest = min(earliest or until, until)
    return None, earliest


# ---------- one round ----------

def build_command(cfg: dict, prompt: str, session: str | None) -> list[str]:
    template = cfg.get("resume") if session and cfg.get("resume") else cfg["command"]
    platform = cfg.get("models")
    model = models.for_role("orchestrator", platform)["model"] if platform in models.PLATFORMS else ""
    values = {"prompt": prompt, "session": session or "", "model": model}
    out: list[str] = []
    for part in template:
        if part == "{model}" and not model:
            if out and out[-1].startswith("-"):
                out.pop()  # drop the flag of an empty placeholder
            continue
        out.append(part.format(**values))
    if out:
        out[0] = executable(cfg) or out[0]
    return out


def windows_command(cmd: list[str]) -> list[str] | str:
    """On Windows a .cmd/.bat program runs through cmd.exe, which re-parses the arguments: quote every one and
    drop the characters cmd.exe would act on even inside quotes (line breaks, %, !, ")."""
    if os.name != "nt" or Path(cmd[0]).suffix.lower() not in (".cmd", ".bat"):
        return cmd
    def quote(arg: str) -> str:
        arg = re.sub(r"\s*[\r\n]+\s*", " ", arg).replace('"', "'").replace("%", " percent").replace("!", ".")
        return '"' + re.sub(r"(\\+)$", r"\1\1", arg) + '"'  # backslashes before the closing quote stay literal
    line = " ".join(quote(arg) for arg in cmd)
    if len(line) > CMD_LIMIT:
        raise ValueError(f"command line is {len(line)} characters; cmd.exe accepts at most {CMD_LIMIT}")
    return line


def parse_output(kind: str, stdout: str, stderr: str, code: int) -> dict:
    result = {"text": "", "session": None, "is_error": code != 0}
    if kind == "json-result":  # Claude Code -p --output-format json
        for line in reversed(stdout.strip().splitlines()):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict) and ("result" in data or "session_id" in data):
                subtype = str(data.get("subtype", ""))
                result.update(text=str(data.get("result") or ""), session=data.get("session_id"),
                              is_error=bool(data.get("is_error")) or code != 0 or subtype.startswith("error"))
                if subtype in CAPPED:  # the next round continues from the handoff; no progress still counts as a stall
                    result.update(text=result["text"] or f"round ended at its own limit ({subtype})", is_error=False)
                break
        else:
            result["text"] = stdout[-4000:]
    elif kind == "codex-jsonl":  # codex exec --json: thread.started, item.completed, turn.failed, error
        messages: list[str] = []
        own: list[str] = []  # the errors of Codex; with stderr, all that limit_of() and billing_error() read
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):  # a line that is JSON, but no event
                continue
            kind_ = event.get("type", "")
            if kind_ == "thread.started":
                result["session"] = event.get("thread_id") or result["session"]
            elif kind_ == "item.completed" and isinstance(event.get("item"), dict):  # else it is no item of Codex
                if event["item"].get("type") == "agent_message":
                    messages.append(str(event["item"].get("text", "")))
            elif kind_ == "turn.completed":  # Codex went on after the errors before it: it had tried again
                result["is_error"], own = code != 0, []
            elif kind_ in ("turn.failed", "error"):
                result["is_error"] = True
                err = event.get("error") or event.get("message", "")  # `error` has its text at the top level
                said = str((err.get("message") if isinstance(err, dict) else err) or "")
                # turn.failed has the error that ended the turn; the ones before it are of tries Codex made again
                own = [said] if kind_ == "turn.failed" and said else [*own, said]
                messages.append(said)
        result["text"] = "\n".join(m for m in messages if m)[-6000:]
        # stderr last: a reset time of an event wins over a time in stderr, which may be that of a log line
        result["own"] = "\n".join(m for m in [*own, stderr.strip()[-2000:]] if m)
    else:
        result["text"] = stdout[-6000:]
    if result["is_error"] and stderr.strip():
        result["text"] = (result["text"] + "\n" + stderr.strip()[-2000:]).strip()
    return result


def parse_retry(text: str, at: float | None = None) -> float | None:
    """Reset time from a limit message: 'resets 2:50am', 'try again at 3:45 PM', 'in 2 hours 5 minutes', ISO."""
    at = at or now()
    base = dt.datetime.fromtimestamp(at, dt.timezone.utc)
    m = ISO_TIME.search(text)
    if m:
        value = usage.parse_iso(m[1])
        if value and value.timestamp() > at:
            return value.timestamp()
    resets = usage.parse_reset(RETRY_AT.sub("resets ", text), base)
    if resets:
        return resets
    for m in RETRY_IN.finditer(text):
        d, h, mi = (int(m[k] or 0) for k in ("d", "h", "m"))
        if d or h or mi:
            return at + d * 86400 + h * 3600 + mi * 60
    return None


def limit_of(name: str, result: dict, at: float | None = None) -> tuple[bool, float | None]:
    at = at or now()
    if name == "claude" and usage.limits()["paused"]:
        return True, usage.limits()["paused"].get("resets_at")
    text = result.get("own", result["text"])  # Codex: its own errors, not what the agent wrote before them
    if not result["is_error"] or not LIMIT.search(text):
        return False, None
    return True, parse_retry(text, at)


def billing_error(name: str, result: dict) -> bool:
    """A billing problem (plan, credits, spend limit) does not reset with time: a person resolves it."""
    if name == "claude" and usage.limits().get("billing"):
        return True
    return bool(result["is_error"] and BILLING.search(result.get("own", result["text"])))


def output_of(*cmd: str) -> str | None:
    """What the command printed; None when it failed or ran longer than a minute."""
    try:
        p = subprocess.run(cmd, cwd=STATE_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None if p.returncode else p.stdout.strip()


def my_pull_requests() -> list[dict] | None:
    """The open pull requests of the signed-in account; None when gh cannot tell (offline, not signed in)."""
    text = output_of("gh", "pr", "list", "--author", "@me", "--state", "open", "--limit", "100", "--json",
                     "number,headRefName,headRefOid,mergeable,reviewDecision,statusCheckRollup")
    try:
        return json.loads(text or "null")
    except ValueError:
        return None


def newest_checks(pr: dict) -> list[dict]:
    """The newest run of each check: GitHub lists every run on the head commit, also those that a later run replaced.
    A cancelled run says nothing. gh prints the year 0001 as the start of a run that has not started; no start at all
    means the same."""
    runs = [{**c, "startedAt": c.get("startedAt") or "0001"} for c in pr.get("statusCheckRollup") or []
            if c.get("conclusion") != "CANCELLED"]
    runs.sort(key=lambda c: (c["startedAt"].startswith("0001"), c["startedAt"]))
    return list({(c.get("workflowName"), c.get("name") or c.get("context")): c for c in runs}.values())


def review_state(pr: dict) -> str:
    """State of the commit status sdlc/review, which the reviewer subagent sets; "" without a review."""
    return next((c["state"] for c in pr.get("statusCheckRollup") or [] if c.get("context") == "sdlc/review"), "")


def waits_for_github(pr: dict) -> bool:
    """An open pull request that only needs time: the reviewer subagent approved it, no check failed, it has no merge
    conflict, and nobody requested changes. Without a review it needs a round, because only a session can review."""
    failed = any((c.get("conclusion") or c.get("state")) in PR_FAILED for c in newest_checks(pr))
    return (review_state(pr) == "SUCCESS" and not failed and pr.get("mergeable") != "CONFLICTING"
            and pr.get("reviewDecision") != "CHANGES_REQUESTED")


def in_review(state: dict) -> list[str]:
    """Tasks of the phase whose pull request is open; one that needs a decision waits for a person instead."""
    phase = f"phase:{state.get('phase')}"
    return [t["id"] for t in stop_check.read_tasks(stop_check.TREE)
            if phase in t["labels"] and t["status"] == "In Review" and "needs-decision" not in t["labels"]]


def decisions() -> set[tuple]:
    """Decisions on gates and checkpoints, each with its time: the same one made again is new. People make them, and a
    session records checkpoint feedback itself (state.py checkpoint set), so run_rounds() spares one round for a
    decision, not two in a row. A status that only says something is ready is none. Only a file edited by hand has
    checkpoints that are no list of objects, or a value that is no text: such an entry is skipped, and such a value
    counts as its text."""
    state = project_state()
    entries = [(name, gate.get("status"), gate.get("date")) for name, gate in state.get("gates", {}).items()]
    checkpoints = state.get("checkpoints")
    entries += [(cp.get("id"), cp.get("status"), cp.get("reviewed"))
                for cp in (checkpoints if isinstance(checkpoints, list) else []) if isinstance(cp, dict)]
    return {tuple(map(str, entry)) for entry in entries if entry[1] not in ("pending", "ready-for-review", "reopened")}


def wait_for_review(tasks: list[str], seconds: float, decided: set, poll: float = 60) -> str:
    """Block while the pull requests of `tasks` (their ID is in the branch name) only need time. Returns the next
    prompt: answers when a person answered or made a decision that is not in `decided` (decisions()); review when a
    pull request was merged or closed or needs a round, also when none is open. Without one after `seconds`: "" when
    nothing changed, "gh" when gh never answered."""
    if not tasks:  # the task left In Review in the meantime
        return "review"
    branch = re.compile("|".join(rf"{re.escape(t)}(?!\d)" for t in tasks), re.I)
    deadline, watched = now() + seconds, None
    while True:
        if questions.pending(STATE_ROOT) or decisions() - decided:
            return "answers"
        prs = my_pull_requests()
        if prs is not None:
            open_prs = [pr for pr in prs if branch.search(pr["headRefName"])]
            waiting = {pr["number"] for pr in open_prs if waits_for_github(pr)}
            if not waiting or len(waiting) < len(open_prs) or not (watched or waiting) <= waiting:
                return "review"
            watched = waiting
        if now() > deadline:
            return "gh" if watched is None else ""
        time.sleep(poll)


def progress_mark() -> str:
    """What a productive round changes: commits on any local branch, pull requests and their reviews, task states,
    specs, the phase, and events of finished work. Session starts and notes are no progress, so a
    round that only talks leaves the mark as it was."""
    import events  # noqa: PLC0415
    state, prs = project_state(), my_pull_requests()
    if prs is not None:  # without mergeable: GitHub computes it again when main moves, whatever the round did
        last_prs[:] = [[pr["number"], pr["headRefOid"], review_state(pr), waits_for_github({**pr, "mergeable": ""})]
                       for pr in prs]
    done = sum(1 for e in events.read_events() if e.get("type") in PROGRESS_EVENTS)
    return json.dumps([
        output_of("git", "for-each-ref", "--format=%(objectname)", "refs/heads", "refs/remotes/origin/main"),
        last_prs, sorted([t["id"], t["status"], sorted(t["labels"])] for t in stop_check.read_tasks(stop_check.TREE)),
        sorted(p.name for p in (stop_check.TREE / "tasks").glob("*.yaml")), state.get("phase"), done])


def stop_on_signals() -> None:
    """Ctrl+C, a closed terminal (SIGHUP), and SIGTERM end autopilot once, so run_round() ends the harness: in its own
    session it gets none of them (on Windows it shares the console and gets Ctrl+C itself). A later signal of any of
    these, also a second Ctrl+C, does not interrupt the clean-up or the final status. A signal that is ignored stays
    ignored (nohup)."""
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        if not stopping:  # a second signal must not interrupt the clean-up
            stopping = True
            raise KeyboardInterrupt
    signals = (signal.SIGINT,) if os.name == "nt" else (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)
    for sig in signals:
        if signal.getsignal(sig) != signal.SIG_IGN:
            signal.signal(sig, stop)


def file_text(f: IO[bytes]) -> str:
    f.seek(0)
    return f.read().decode("utf-8", errors="replace").replace("\r\n", "\n")


def run_round(cmd: list[str], env: dict, timeout: float) -> tuple[str, str, int]:
    """(stdout, stderr, exit code) of one headless session; 127 when it cannot start, 124 when it ran too long.
    The output goes to files: a background child of the harness can hold a pipe open long after the harness ended."""
    from runner import kill_tree  # noqa: PLC0415 - runner imports autopilot
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            p = subprocess.Popen(windows_command(cmd), cwd=STATE_ROOT, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                 env={**os.environ, **env, "SDLC_INTENT": "off", "SDLC_AUTOPILOT": "1"},
                                 start_new_session=os.name != "nt")
        except (OSError, ValueError) as e:
            return "", str(e), 127
        try:
            code = p.wait(timeout=timeout)
        except BaseException as e:  # the time limit, Ctrl+C, a closed terminal
            kill_tree(p)
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(timeout=10)  # really gone before the next round starts
            if isinstance(e, subprocess.TimeoutExpired):
                return "", "autopilot ended the round: it ran longer than round_timeout_minutes", 124
            raise
        return file_text(out), file_text(err), code


def project_state(again: bool = True) -> dict:
    """The state; {} without a readable one. A read that fails is tried once more after two seconds, because a tool
    may be replacing the file. An empty entry of a gate or phase counts as pending. `gates`, `phases`, or an entry
    of them that is no object is a failed read: handoff.write() after a round cannot read such a file either."""
    try:
        state = json.loads((SDLC_DIR / "state.json").read_text(encoding="utf-8"))
        for key in ("gates", "phases"):
            entries = state.get(key, {})
            if not all(isinstance(entry, dict) for entry in entries.values()):
                raise ValueError(key)
            state[key] = {name: entry or {"status": "pending"} for name, entry in entries.items()}
    except FileNotFoundError:  # no project yet
        return {}
    except (OSError, ValueError, AttributeError):  # AttributeError: the file, `gates`, or `phases` is no object
        if not again:
            return {}
        time.sleep(2)
        return project_state(again=False)
    return state


def broken_state(state: dict | None = None) -> bool:
    """True when no round can use state.json and only a person may repair it. No file: no project yet. A caller that
    has read the state passes it: a second read can be good after one that failed, and would hide the failure."""
    state = project_state() if state is None else state
    return (SDLC_DIR / "state.json").exists() and state.get("phase") not in PHASES


def waiting_for_people(state: dict | None = None) -> list[str]:
    reasons = [q["id"] for q in questions.collect(STATE_ROOT)]
    state = project_state() if state is None else state
    gate = stop_check.GATE_AFTER.get(state.get("phase", ""))
    if gate and state.get("gates", {}).get(gate, {}).get("status") == "pending" \
            and (stop_check.TREE / "docs" / "gates" / f"{gate}-report.md").exists():
        reasons.append(gate)
    return reasons


def held_specs() -> set[str]:
    """Specs that no round can start: a task they depend on is not Done, or runner.py is running them."""
    import spec  # noqa: PLC0415
    return {row["id"] for row in spec.overview() if row["running"] or not row["deps_done"]}


def held_tasks(state: dict) -> list[str]:
    """Tasks of the phase that wait for a person: label needs-decision, or an open task with the label blocked."""
    return [t["id"] for t in stop_check.read_tasks(stop_check.TREE) if f"phase:{state.get('phase')}" in t["labels"]
            and (t["status"] in stop_check.OPEN and stop_check.WAITING_LABELS & set(t["labels"])
                 or t["status"] == "In Review" and "needs-decision" in t["labels"])]


def round_prompt(kind: str, start: str, resumed: bool) -> str:
    """The skill call of the harness, the reason of this round, and the one-item rule; a resumed session has them."""
    return RESUME[kind] if resumed else "\n\n".join(part for part in (start, RESUME[kind], ONE_ITEM) if part)


def next_step() -> str:
    """What the next round is for: answers | tasks | review | people | blocked | broken | phase | done. blocked: the
    tasks that are left wait for a person. broken: the state that was read here cannot be used; the step says so
    itself, because a caller that reads the state again for the cause may get a good one."""
    if questions.pending(STATE_ROOT):
        return "answers"
    state = project_state()
    if broken_state(state):  # the one read above decides: a later read may differ
        return "broken"
    waiting = waiting_for_people(state)
    if not state or state.get("mode") == "supervised" or any(w in state.get("gates", {}) for w in waiting):
        return "people" if waiting else "done"
    tasks = stop_check.open_tasks(state.get("phase", ""), unattended=True)
    if tasks and {t["id"] for t in tasks} - held_specs():
        return "tasks"
    if in_review(state):
        return "review"
    if waiting:
        return "people"
    if held_tasks(state):
        return "blocked"  # the specs that are left depend on them or run elsewhere
    if tasks:
        return "tasks"
    released = (state.get("phase") == "deployment"  # a released project can go back to an earlier phase
                and state.get("phases", {}).get("deployment", {}).get("status") == "done"
                and str(state.get("gates", {}).get("G3", {}).get("status", "")).startswith("approved"))
    return "done" if released else "phase"


# ---------- commands ----------

def stop_after_failures(failures: int, allowed: int, n: int, name: str, s: dict, cause: str = "") -> None:
    """Ends the run at `allowed` failed or stalled rounds in a row. `cause` is "<what>: <detail>" of the last one, when
    the caller knows it; the ones before may have failed for another reason. The detail is text of GitHub or of a
    CLI: it goes to the status and the terminal, not to the shared event log."""
    if failures < allowed:
        return
    last = "the last one: " if cause else ""
    cause = cause or "errors, limits, permission denials, or no new commit, pull request, or task state"
    write_status(state="error", round=n, harness=name, session=s.get("session"), errors=failures,
                 reason=(last + cause)[:300])
    usage.emit("note", role="orchestrator", platform=name,
               note=f"autopilot stopped: {failures} failed or stalled rounds in a row ({last}{cause.split(': ')[0]})")
    print(f"[autopilot] stopped: {failures} failed or stalled rounds in a row ({last}{cause}); see `autopilot.py "
          "harnesses` and .sdlc/handoff.md", flush=True)
    sys.exit(1)


def mark_stopped(reason: str) -> None:
    """The final status of a run that ends between two steps; the last status names its round and harness."""
    try:
        last = json.loads(STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    write_status(state="stopped", **{k: last[k] for k in ("round", "harness", "session") if k in last}, reason=reason)


def cmd_run(a: argparse.Namespace) -> None:
    try:
        run_rounds(a)
    except KeyboardInterrupt:  # Ctrl+C or stop_on_signals(); run_round() has ended the harness
        if not a.dry_run:
            mark_stopped("interrupted")
        with contextlib.suppress(OSError):  # the terminal may be closed
            print("[autopilot] stopped: interrupted (Ctrl+C, SIGTERM, or a closed terminal)", flush=True)
        sys.exit(130)
    except Exception as e:  # a defect, a wrong configuration, a file no tool wrote: the status must not stay running
        if not a.dry_run:
            mark_stopped(f"autopilot failed: {type(e).__name__}: {e}"[:300])
        raise


def run_rounds(a: argparse.Namespace) -> None:
    if inside_agent_session() and not a.dry_run:
        sys.exit("error: autopilot is started by a person from a terminal, not from an agent session "
                 f"({', '.join(n for n in SESSION_ENV if os.environ.get(n))} is set). "
                 "Ask a human to run: python sdlc/tools/autopilot.py run")
    if a.prompt and a.prompt.lstrip().startswith("-"):
        sys.exit("error: --prompt must not start with '-' (the harness would read it as an option)")
    if not a.dry_run:
        stop_on_signals()
        write_status(state="running", round=0)  # until the first round starts; an earlier run is over
    config = load_config()  # after the first status: a wrong configuration ends this run, not the one before
    limits = round_limits(config)
    if not a.dry_run:
        cleared = usage.clear_stale_pauses()  # a person (re)starting autopilot is the signal they were handled
        if cleared:
            print(f"[autopilot] cleared earlier state: {', '.join(cleared)}", flush=True)
    allowed = [h.strip() for h in a.harness.split(",")] if a.harness else None
    state = load_state()
    if not a.dry_run:
        billed = [name for name, s in state.items() if isinstance(s, dict) and s.get("status") == "billing"]
        for name in billed:
            state[name].update(status="ready", reason="")
        if billed:
            save_state(state)
            print(f"[autopilot] cleared billing errors: {', '.join(billed)}", flush=True)
        guessed = [name for name, s in state.items()
                   if isinstance(s, dict) and s.get("until") and s.get("guess") == s["until"]]
        for name in guessed:  # a wait autopilot chose itself, up to a day: a person who starts it says "try now"
            state[name].update(status="ready", until=None, guess=None, reason="")
        if guessed:
            save_state(state)
            print(f"[autopilot] cleared waits without a known reset: {', '.join(guessed)}", flush=True)
    previous = a.from_harness  # harness that worked last (for the takeover prompt)
    interrupted = a.resume  # the session the person names, or the one a usage limit stopped; all others start fresh
    prompt_kind, reason, note_reason = ("first", "", "")  # note_reason: no CLI text, safe for the shared event log
    failures, last_mark, told = 0, None, False  # failed or stalled rounds in a row; told: a decision the round before
    limit_rounds: list = []  # the harness of each round that ended at a limit since the last productive round
    for n in range(1, a.max_runs + 1):
        name, earliest = pick(config, state, allowed)
        while not name:  # sleeping until a reset is no round
            if not earliest:
                if not a.dry_run:  # a dry run writes no status
                    write_status(state="stopped", round=n, reason="no harness installed or enabled")
                sys.exit("error: no harness available; check sdlc/harnesses.json and `autopilot.py harnesses`")
            if earliest > now() + MAX_SLEEP:
                reason = f"every harness is limited, the first one until {stamp(earliest)}"
                if not a.dry_run:
                    write_status(state="stopped", round=n, reason=reason)
                sys.exit(f"error: {reason}. If the date is wrong, a person removes it from harnesses.json (Claude: "
                         "also from live.json) in .sdlc/usage/; then start autopilot again")
            print(f"[autopilot] every harness is limited; sleeping until {stamp(earliest)}", flush=True)
            if a.dry_run:
                return
            write_status(state="paused-limit", round=n, until=earliest, harnesses=overview(config, state))
            time.sleep(max(60, min(earliest + 60 - now(), 3600)))
            state = load_state()
            name, earliest = pick(config, state, allowed)
        if broken_state():
            if not a.dry_run:
                write_status(state="stopped", round=n, reason=BROKEN_STATE)
            sys.exit(f"error: {BROKEN_STATE}; `state.py validate` says what a person has to repair")
        cfg = config["harnesses"][name]
        s = state.setdefault(name, {})
        repair, unanswered = ("", "") if a.dry_run or a.skip_ci_check else require_ci(n, name)
        while unanswered:  # asking again is no round
            failures += 1
            stop_after_failures(failures, limits["max_failed_rounds"], n, name, s, unanswered)
            time.sleep(CI_RETRY_SECONDS)
            repair, unanswered = require_ci(n, name)
        takeover = previous is not None and previous != name
        session, interrupted = None if takeover else interrupted, None
        if prompt_kind == "first" and not takeover:
            prompt = a.prompt or cfg.get("start_prompt", "/sdlc-factory continue") + "\n\n" + ONE_ITEM
        elif takeover:
            prompt = (cfg.get("start_prompt", "") + "\n\n" + RESUME["takeover"].format(
                prev=previous, reason=note_reason or "round finished", name=name) + "\n\n" + ONE_ITEM).strip()
        else:
            prompt = round_prompt(prompt_kind, cfg.get("start_prompt", ""), bool(session))
        prompt += "\n\n" + repair if repair else ""
        cmd = build_command(cfg, prompt, session)
        flags = " ".join(part for part in cmd[1:] if part != prompt)
        if BYPASS.search(flags):
            reason = f"the {name} command turns permission checks off ({BYPASS.search(flags)[0]!r})"
            if not a.dry_run:
                write_status(state="stopped", round=n, harness=name, reason=reason)
            sys.exit(f"error: {reason}")
        print(f"[autopilot] round {n}: {name} ({cmd[0]})" + (f" (resume {session})" if session else "")
              + (f", taking over from {previous}" if takeover else ""), flush=True)
        if a.dry_run:
            print("[autopilot] dry run: " + " ".join(cmd))
            return
        write_status(state="running", round=n, harness=name, session=session)
        if takeover:
            usage.emit("harness.switch", role="orchestrator", platform=name,
                       note=f"{previous} -> {name}: {note_reason or 'preferred harness available'}"[:200])
        if not session or n == 1:  # a session resumed after a limit knows the state of its start, and no later one
            decided = decisions()  # what this session finds when it reads the state
        stdout, stderr, code = run_round(cmd, cfg.get("env") or {}, limits["round_timeout_minutes"] * 60)
        result = parse_output(cfg.get("output", "text"), stdout, stderr, code)
        s.update(session=result["session"] or session, last_run=usage.iso(usage.utcnow()),
                 rounds=s.get("rounds", 0) + 1)
        if billing_error(name, result):  # does not reset with time: a person checks, then starts autopilot again
            reason = note_reason = f"{name} billing error"
            s.update(status="billing", until=None, reason=reason)
            save_state(state)
            handoff.write(name, reason, result["text"], s.get("session") or "")
            previous = name
            if any(pick(config, state, allowed)):  # another harness is ready, or limited until a known reset
                usage.emit("note", role="orchestrator", platform=name, note=f"autopilot: {reason}, switching harness")
                print(f"[autopilot] billing error in {name}: it stays off until autopilot is started again (a person "
                      "checks the plan, credits, or spend limit); continuing with another harness", flush=True)
                prompt_kind = "limit"
                continue
            write_status(state="billing", round=n, harness=name, session=s.get("session"))
            usage.emit("note", role="orchestrator", platform=name, note=f"autopilot stopped: {name} billing error")
            print(f"[autopilot] stopped: billing error in {name} and no other harness; a person checks the plan, "
                  "credits, or spend limit (python sdlc/tools/usage.py limits)", flush=True)
            sys.exit(1)
        limited, until = limit_of(name, result)
        if limited:
            limit_rounds.append(name)
            # Without a reset time: the cooldown, then twice as long each time, at most a day. A known reset stays, but
            # from the second limit in a row the wait is at least the one before: "retry in 1 minute" ends no run.
            doubled = limit_rounds.count(name) - (2 if until else 1)
            cooldown = cfg.get("cooldown_minutes", DEFAULT_COOLDOWN // 60) * 60
            known = until  # the date of the harness; a later one is a guess, which the next start of autopilot ends
            until = max(until or 0, now() + (min(cooldown * 2 ** doubled, 86400) if doubled >= 0 else 0))
            reason = note_reason = f"{name} usage limit until {stamp(until)}"
            s.update(status="limited", until=until, guess=None if until == known else until, reason=reason, errors=0)
            usage.emit("usage.limit", role="orchestrator", platform=name, note=reason[:200])
        elif result["is_error"]:
            s["errors"] = s.get("errors", 0) + 1
            note_reason = f"{name} failed (exit {code})"
            reason = f"{note_reason}: {result['text'][-160:]}"  # CLI text stays in the local handoff and state
            if s["errors"] >= MAX_ERRORS:
                s.update(status="error", until=now() + ERROR_COOLDOWN, reason=reason)
        else:
            s.update(status="ready", until=None, reason="", errors=0)
        save_state(state)
        print(f"[autopilot] round {n} ended: {'limit' if limited else 'error' if result['is_error'] else 'ok'}"
              f" ({name}, session {s.get('session')})", flush=True)
        # Always leave a handoff: the next round may run on another harness.
        handoff.write(name, reason or f"{name} finished round {n}", result["text"], s.get("session") or "")
        previous = name
        if limited:
            failures = 0
            if limit_rounds.count(name) >= MAX_LIMIT_ROUNDS:  # perhaps an error that only looks like a limit
                stop_after_failures(len(limit_rounds), 0, n, name, s)
        elif result["is_error"]:
            failures += 1
        stop_after_failures(failures, limits["max_failed_rounds"], n, name, s)
        if limited or result["is_error"]:
            prompt_kind = "limit" if limited else "error"
            interrupted = s.get("session") if limited else None
            continue
        reason = note_reason = ""
        step = next_step()
        news = bool(decisions() - decided)  # a decision since the session read the state; no round has applied it
        if news:  # whatever the step: questions.py wait only sees what comes later, done and blocked end the run
            step = "answers"
        usage.emit("note", role="orchestrator", platform=name, note=f"autopilot round {n} ({name}): {step}")
        mark = None if step in ("people", "blocked", "broken", "done") else progress_mark()
        same = mark is not None and mark == last_mark
        stalled = same and (told or not news)  # a decision spares one round, not two in a row: a session records
        told, last_mark = news, mark  # checkpoint feedback itself, and that looks like the decision of a person
        if stalled:
            failures += 1
        elif not same:  # a spared round leaves both counts as they are; only a mark that moved starts them again
            failures = 0
            limit_rounds.clear()
        stop_after_failures(failures, limits["max_failed_rounds"], n, name, s)
        if step == "done":
            write_status(state="done", round=n, harness=name, session=s.get("session"))
            print("[autopilot] nothing left to do")
            return
        if step in ("blocked", "broken"):  # broken: a read now may be good, and would name a task as the cause
            held = BROKEN_STATE if step == "broken" else ", ".join(held_tasks(project_state())) or BROKEN_STATE
            write_status(state="stopped", round=n, harness=name, reason=f"a person has to act: {held}")
            print(f"[autopilot] stopped: what is left waits for a person: {held}; resolve them, remove the "
                  "label blocked or needs-decision, and start autopilot again", flush=True)
            sys.exit(1)
        if step == "people":
            write_status(state="waiting-people", round=n, harness=name, waiting=waiting_for_people())
            print(f"[autopilot] waiting for people: {', '.join(waiting_for_people())}", flush=True)
            waited = subprocess.run([sys.executable, str(Path(__file__).with_name("questions.py")), "wait",
                                     "--timeout", str(limits["wait_people_hours"] * 3600)], check=False)
            # Timed out: do not wait forever; a person starts autopilot again. The wait reports what changes after
            # its own first read, so a decision made just before that is seen here at the latest: it gets its round.
            if waited.returncode == 3 and not decisions() - decided:
                write_status(state="stopped", round=n, harness=name, reason="no answers before the wait timeout")
                print(f"[autopilot] stopped: no answers within {limits['wait_people_hours']:g} h", flush=True)
                sys.exit(1)
            if waited.returncode not in (0, 3):  # questions.py failed, for example on a state.json it cannot read
                reason = f"questions.py wait ended with exit code {waited.returncode}"
                write_status(state="stopped", round=n, harness=name, reason=reason)
                print(f"[autopilot] stopped: {reason}; what it printed is above", flush=True)
                sys.exit(1)
            prompt_kind = "answers"
        elif step == "review":
            write_status(state="waiting-people", round=n, harness=name,
                         waiting=[*waiting_for_people(), "pull requests"])
            print("[autopilot] checking the open pull requests; waiting while they only need time", flush=True)
            prompt_kind = wait_for_review(in_review(project_state()), limits["wait_people_hours"] * 3600, decided)
            if prompt_kind not in RESUME:
                why = ("GitHub did not answer; check `gh auth status` and the network" if prompt_kind == "gh" else
                       "no pull request was merged or needed a repair (a comment alone starts no round)")
                write_status(state="stopped", round=n, harness=name, reason=why)
                print(f"[autopilot] stopped: no answer came within {limits['wait_people_hours']:g} h, and {why}",
                      flush=True)
                sys.exit(1)
        else:
            prompt_kind = step
        time.sleep(2)
    if not a.dry_run:  # --dry-run --max-runs 0
        mark_stopped(f"--max-runs {a.max_runs} reached")
    print(f"[autopilot] stopped after --max-runs {a.max_runs}")


def cmd_harnesses(a: argparse.Namespace) -> None:
    rows = overview(load_config(), load_state())
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    for r in rows:
        extra = f" until {stamp(r['until'])}" if r["until"] else ""
        print(f"{r['name']:<9} {r['status']:<9}{extra:<24} rounds {r['rounds']:<4} {r['reason'][:80]}")
        if r["status"] != "missing":
            print(f"{'':<9} {r['command']}")


def cmd_status(_: argparse.Namespace) -> None:
    try:
        print(STATUS.read_text(encoding="utf-8"))
    except OSError:
        print("autopilot has not run in this project")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("run")
    sp.add_argument("--harness", help="comma-separated subset of sdlc/harnesses.json, in its order")
    sp.add_argument("--prompt", help="first prompt (default: the harness's start_prompt)")
    sp.add_argument("--resume", help="session ID of the first harness to continue")
    sp.add_argument("--from-harness", help="harness that worked last; the first round then takes over from it")
    sp.add_argument("--max-runs", type=int, default=500, help="rounds; sleeping until a reset is none (default 500)")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--skip-ci-check", action="store_true",
                    help="start without the check of the CI runner (a project without GitHub Actions)")
    sp.set_defaults(fn=cmd_run)
    sp = sub.add_parser("harnesses")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_harnesses)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    args = p.parse_args()
    try:
        args.fn(args)
    except ValueError as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
