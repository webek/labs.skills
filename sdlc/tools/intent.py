#!/usr/bin/env python3
"""Intent check of a human prompt: a light model classifies it, rules take over when no model answers (stdlib).

  intent.py classify [--platform claude-code|factory|codex] [--json]   prompt on stdin; prints the context block
  intent.py show                                                       effective configuration

Used by the UserPromptSubmit hook (human_input.py). Configuration: sdlc/intent.json. The model call goes
through the CLI of the platform that runs the hook (its own login; never API keys or other accounts), with
tools off, in a temporary folder so no project hooks run, and SDLC_INTENT_CHILD=1 so a hook in the child
session does nothing. The classifier sees the prompt (cut to PROMPT_LIMIT characters) and a project hint
(phase, G1 status, open Q-### ids) and nothing else from the repository. The trace in
.sdlc/intents/<YYYY-MM>.jsonl keeps the result without the prompt text.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import SDLC_DIR, STATE_ROOT, TREE  # noqa: E402

CONFIG = Path(os.environ.get("SDLC_INTENT_CONFIG") or TREE / "sdlc" / "intent.json")
HARNESSES = TREE / "sdlc" / "harnesses.json"
TRACE_DIR = SDLC_DIR / "intents"
INTENTS = ("decision", "new-requirement", "change-request", "bug-report", "question", "instruction", "feedback",
           "status", "unclear")
SCOPES = ("small", "medium", "large")
DEFAULTS = {"enabled": True, "timeout_seconds": 15, "min_chars": 25, "confidence_threshold": 0.75,
            "harness": "auto", "model": None, "effort": "low", "platforms": ["claude-code", "factory", "codex"],
            "command": None, "skip_patterns": []}
PLATFORM_HARNESS = {"claude-code": "claude", "factory": "factory", "codex": "codex"}
PROMPT_LIMIT = 3000  # keeps the classifier input under ~1.5k tokens together with the instructions
BLOCK_LIMIT = 900
ID_RE = re.compile(r"\b(?:REQ|NFR|UC|ADR|CP|Q|CR|BUG|MTS|TC|TASK|TA|G)-?\d{1,4}\b")
# Session variables of the parent harness: Claude Code refuses to start inside another session, and none of
# them may make the child look like the interactive session.
PARENT_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR",
              "CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "FACTORY_SESSION_ID",
              "FACTORY_PROJECT_DIR", "SDLC_PLATFORM")
SYSTEM = "You are a strict intent classifier. Reply with one JSON object only."
INSTRUCTIONS = """Classify the user's message to an AI software factory agent. Reply with ONE JSON object only (no prose, no code fence):
{"intent":"decision|new-requirement|change-request|bug-report|question|instruction|feedback|status|unclear","summary":"one sentence, in the message's language","confidence":0.0,"ambiguities":["max 4, short"],"questions":[{"q":"clarifying question in the message's language","options":["2-4 short choices"]}],"affects":["IDs like UC-003, REQ-012, Q-004"],"scope":"small|medium|large"}
Meanings: new-requirement = a new capability; change-request = change to agreed scope or behaviour; bug-report = something works wrongly; instruction = a task for the agent; decision = an answer to a question, gate, or checkpoint; status = asks for progress; feedback = opinion on delivered work; unclear = you cannot tell.
Rules: write summary, ambiguities, and questions in the same human language as the Message (Polish message -> Polish, English -> English). Confidence below 0.75 whenever you would have to guess the goal, the target, or the expected result. Questions are what the agent should ask the user to resolve the ambiguities (max 3, multiple choice); none when the message is clear."""

RULES = [  # (intent, confidence, pattern) checked in order; PL + EN keywords
    ("bug-report", 0.6, r"\b(bug|b[łl][aąe]d|nie dzia[łl]a|crash|wywala|zepsu|exception|wyj[aą]tek|error|regres|"
                        r"broken|doesn'?t work|not working|fails?|failing|500)\b"),
    ("change-request", 0.55, r"\b(zmie[ńn]|zmian[aęy]|zamiast|przer[oó]b|change|instead|modify|rename|replace|"
                             r"usu[ńn]|remove|drop)\b"),
    ("new-requirement", 0.55, r"\b(dodaj|nowa? funkcj|nowy|chc[eę],? ?[żz]eby|chcia[łl]bym|potrzebuj|add|new feature|"
                              r"support for|should also|we need|i want|i'd like)\b"),
    ("status", 0.6, r"\b(status|post[eę]p|gdzie jeste[śs]my|co zosta[łl]o|progress|what'?s left|how far)\b"),
    ("feedback", 0.5, r"\b(podoba|[śs]wietn|super|nie podoba|looks good|great|feedback|uwag[ia])\b"),
    ("question", 0.55, r"(\?\s*$|^(what|how|why|when|where|which|can|could|is|are|do|does|czy|jak|dlaczego|co|kiedy|"
                       r"gdzie|kt[oó]r)\b)"),
    ("instruction", 0.45, r"^(run|zr[oó]b|uruchom|napraw|fix|implement|zaimplementuj|write|napisz|create|utw[oó]rz|"
                          r"update|zaktualizuj|check|sprawd[źz]|review|deploy|test|start)\b"),
]
POLISH = re.compile(r"[ąćęłńóśźż]|\b(czy|jak|nie|jest|dodaj|zmie[ńn]|prosz[eę]|chc[eę])\b", re.I)


def load_config() -> dict:
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    cfg = {**DEFAULTS, **{k: v for k, v in data.items() if not k.startswith("$")}}
    if os.environ.get("SDLC_INTENT", "").strip().lower() in ("0", "off", "false", "no"):
        cfg["enabled"] = False
    return cfg


# Harnesses deliver background-task completions and reminders as user turns; they are not human intent.
HARNESS_NOTICE = re.compile(r"^\s*(<system-reminder>|Background task (completed|failed)|<task-notification>)"
                            r"|\btask_id: [0-9a-f-]{8,}", re.I)


def skip_reason(prompt: str, cfg: dict) -> str | None:
    """Why the prompt is not classified, or None. Runner sessions and the classifier's own child never classify."""
    if os.environ.get("SDLC_INTENT_CHILD") or os.environ.get("SDLC_RUNNER_TASK"):
        return "child"
    if not cfg.get("enabled", True):
        return "disabled"
    text = prompt.strip()
    if not text:
        return "empty"
    if text.startswith("/"):
        return "command"
    if HARNESS_NOTICE.search(text):
        return "harness"
    if len(text) < int(cfg.get("min_chars", 25)):
        return "short"
    for pattern in cfg.get("skip_patterns") or []:
        try:
            if re.fullmatch(pattern, text, re.I | re.S):
                return "pattern"
        except re.error:
            continue
    return None


# ---------- project hint ----------

def project_hint() -> str:
    phase, g1 = "none", "pending"
    try:
        state = json.loads((SDLC_DIR / "state.json").read_text(encoding="utf-8"))
        phase = state.get("phase") or "none"
        g1 = ((state.get("gates") or {}).get("G1") or {}).get("status") or "pending"
    except (OSError, ValueError, AttributeError):
        pass
    try:
        import questions
        open_q = [q["id"] for q in questions.decision_questions(STATE_ROOT) if q.get("status") == "open"]
    except Exception:  # noqa: BLE001 - the hint is optional
        open_q = []
    return f"phase={phase}; G1={g1}; open questions: {', '.join(open_q[:15]) or 'none'}"


def classifier_input(prompt: str) -> str:
    text = prompt.strip()
    if len(text) > PROMPT_LIMIT:
        text = text[:PROMPT_LIMIT] + " [...]"
    return f"{INSTRUCTIONS}\nProject: {project_hint()}\nMessage:\n<<<\n{text}\n>>>\n"


# ---------- model call ----------

def model_family(harness: str) -> str:
    """Model family of the harness in sdlc/models.json: task_models, else models of harnesses.json (as the
    runner uses them), else codex for Codex and claude for the others."""
    hcfg = harness_config(harness)
    family = hcfg.get("task_models") or hcfg.get("models")
    if family in ("claude", "codex"):
        return family
    return "codex" if harness == "codex" else "claude"


def light_model(harness: str, cfg: dict) -> tuple[str, str]:
    """(model, effort) for the harness: intent.json first, else the fast tier of sdlc/models.json."""
    model, effort = cfg.get("model") or "", cfg.get("effort") or ""
    if not model or not effort:
        try:
            import models
            spec = models.for_role("intent", model_family(harness), tier="fast")
        except Exception:  # noqa: BLE001
            spec = {"model": "", "effort": ""}
        model, effort = model or spec["model"], effort or spec["effort"]
    return model, effort


def harness_config(name: str) -> dict:
    try:
        return (json.loads(HARNESSES.read_text(encoding="utf-8")).get("harnesses") or {}).get(name) or {}
    except (OSError, ValueError):
        return {}


def find_executable(name: str) -> str | None:
    cfg = harness_config(name)
    if cfg and not cfg.get("enabled", True):
        return None
    cfg = {**cfg, "command": cfg.get("command") or [{"claude": "claude", "factory": "droid", "codex": "codex"}
                                                     .get(name, name)]}
    try:
        import autopilot  # same lookup as autopilot: PATH with PATHEXT, search globs, never the repository
        return autopilot.executable(cfg)
    except Exception:  # noqa: BLE001
        return shutil.which(cfg["command"][0])


def build_command(harness: str, cfg: dict, workdir: str) -> tuple[list[str], str] | None:
    """(argv, output kind) of the classifier call; the classifier input goes to stdin."""
    model, effort = light_model(harness, cfg)
    if cfg.get("command"):
        argv = [str(p).format(model=model, effort=effort) for p in cfg["command"]]
        return argv, "auto"
    exe = find_executable(harness)
    if not exe:
        return None
    if harness == "claude":
        argv = [exe, "-p", "--output-format", "json", "--tools", "", "--safe-mode", "--no-session-persistence",
                "--system-prompt", SYSTEM]
        argv += ["--model", model] if model else []
        argv += ["--effort", effort] if effort else []
        return argv, "json-result"
    if harness == "factory":
        argv = [exe, "exec", "-o", "json", "--cwd", workdir, "--only-tools", "Read"]
        argv += ["-m", model] if model else []
        argv += ["-r", effort] if effort else []
        return argv, "json-result"
    if harness == "codex":
        argv = [exe, "exec", "--json", "--sandbox", "read-only", "--skip-git-repo-check", "-C", workdir]
        argv += ["-m", model] if model else []
        argv += ["-c", f"model_reasoning_effort={effort}"] if effort else []
        return argv + ["-"], "codex-jsonl"
    return None


def windows_argv(argv: list[str]) -> list[str] | str:
    try:
        import autopilot
    except Exception:  # noqa: BLE001
        return argv
    return autopilot.windows_command(argv)


def run_cli(argv: list[str], stdin: str, timeout: float, workdir: str) -> tuple[int | None, str]:
    """(exit code or None on timeout, stdout). Output goes to a file, not a pipe: an npm .cmd shim leaves node
    holding the pipe after the shim is killed, and reading a pipe would then outlast the timeout."""
    env = {k: v for k, v in os.environ.items() if k not in PARENT_ENV}
    env.update(SDLC_INTENT_CHILD="1", NoDefaultCurrentDirectoryInExePath="1", PYTHONUTF8="1")
    with tempfile.TemporaryFile() as out:
        kwargs: dict = {"cwd": workdir, "env": env, "stdin": subprocess.PIPE, "stdout": out,
                        "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(windows_argv(argv), **kwargs)
        try:
            try:
                proc.stdin.write(stdin.encode("utf-8"))
                proc.stdin.close()
            except OSError:
                pass
            code: int | None = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            code = None
        out.seek(0)
        return code, out.read().decode("utf-8", "replace")


def kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=5,
                           check=False)
        else:
            os.killpg(proc.pid, 9)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        proc.kill()
        proc.wait(timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        pass


def model_text(kind: str, stdout: str) -> str | None:
    """The model's answer from the CLI output, or None when the CLI reported an error."""
    if kind in ("json-result", "auto"):
        for line in reversed(stdout.strip().splitlines()):
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict) and "result" in data and "intent" not in data:
                if data.get("is_error") or str(data.get("subtype", "")).startswith("error"):
                    return None
                return str(data.get("result") or "")
        if kind == "json-result":
            return stdout
    if kind in ("codex-jsonl", "auto"):
        messages = []
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") in ("turn.failed", "error"):
                return None
            item = event.get("item") or {}
            if event.get("type") == "item.completed" and item.get("type") in ("agent_message", "assistant_message"):
                messages.append(str(item.get("text") or ""))
        if messages:
            return messages[-1]
    return stdout


def first_json(text: str) -> dict | None:
    decoder = json.JSONDecoder()
    for m in re.finditer(r"\{", text or ""):
        try:
            data, _ = decoder.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(data, dict) and "intent" in data:
            return data
    return None


def clip(value: object, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def validate(data: dict, prompt: str) -> dict:
    intent = str(data.get("intent", "")).strip().lower()
    try:
        confidence = min(1.0, max(0.0, float(data.get("confidence", 0.5))))
    except (TypeError, ValueError):
        confidence = 0.5
    ambiguities = [clip(a, 140) for a in data.get("ambiguities") or [] if isinstance(a, (str, int, float)) and str(a).strip()]
    questions = []
    for q in data.get("questions") or []:
        if isinstance(q, str):
            q = {"q": q, "options": []}
        if not isinstance(q, dict) or not str(q.get("q", "")).strip():
            continue
        options = [clip(o, 60) for o in q.get("options") or [] if str(o).strip()][:4]
        questions.append({"q": clip(q["q"], 180), "options": options})
    affects = []
    mentioned = {m.upper() for m in ID_RE.findall(prompt)}
    for value in [*(data.get("affects") or []), *ID_RE.findall(prompt)]:
        value = str(value).strip().upper()
        # The hint lists open Q-IDs; models echo them as "affected" when the message never named them.
        if value.startswith("Q-") and value not in mentioned:
            continue
        if ID_RE.fullmatch(value) and value not in affects:
            affects.append(value)
    scope = str(data.get("scope", "")).strip().lower()
    return {"intent": intent if intent in INTENTS else "unclear", "summary": clip(data.get("summary"), 200),
            "confidence": round(confidence if intent in INTENTS else min(confidence, 0.3), 2),
            "ambiguities": ambiguities[:4], "questions": questions[:3], "affects": affects[:8],
            "scope": scope if scope in SCOPES else "medium"}


def rules(prompt: str) -> dict:
    text = prompt.strip()
    lowered = text.lower()
    polish = bool(POLISH.search(text))
    intent, confidence = "unclear", 0.3
    for name, conf, pattern in RULES:
        if re.search(pattern, lowered, re.I | re.M):
            intent, confidence = name, conf
            break
    words = len(re.findall(r"\w+", text))
    if words < 5 and intent not in ("status", "question"):
        intent, confidence = "unclear", 0.3
    ambiguities = []
    questions: list[dict] = []
    if intent == "unclear":
        ambiguities = ["Brak jasnego celu wiadomości." if polish else "The goal of the message is not clear."]
        questions = [{"q": "Czego oczekujesz?" if polish else "What do you expect me to do?",
                      "options": (["Nowa funkcja", "Zmiana istniejącej", "Naprawa błędu", "Odpowiedź na pytanie"]
                                  if polish else ["New feature", "Change existing behaviour", "Fix a bug",
                                                  "Answer a question"])}]
    first = text.splitlines()[0] if text else ""
    result = validate({"intent": intent, "summary": first, "confidence": confidence, "ambiguities": ambiguities,
                       "questions": questions, "scope": "small" if words < 30 else "medium"}, text)
    result["summary"] = clip(first, 120)
    return result


def classify(prompt: str, platform: str, cfg: dict | None = None) -> dict:
    """Intent of the prompt from the light model of the platform's CLI; rules when the CLI is missing, fails,
    times out, or answers with something that is not the expected JSON."""
    cfg = cfg or load_config()
    started = time.monotonic()
    harness = cfg.get("harness") or "auto"
    harness = PLATFORM_HARNESS.get(platform, "") if harness == "auto" else harness
    reason = "no harness for platform"
    if harness or cfg.get("command"):
        workdir = tempfile.mkdtemp(prefix="sdlc-intent-")
        try:
            built = build_command(harness, cfg, workdir)
            if built is None:
                reason = f"{harness} CLI not found"
            else:
                argv, kind = built
                code, stdout = run_cli(argv, classifier_input(prompt), float(cfg.get("timeout_seconds", 15)), workdir)
                if code is None:
                    reason = "timeout"
                else:
                    answer = model_text(kind, stdout)
                    data = first_json(answer) if answer is not None else None
                    if code == 0 and data:
                        result = validate(data, prompt)
                        result.update(source="model", harness=harness or "command",
                                      seconds=round(time.monotonic() - started, 1))
                        return result
                    reason = f"exit {code}" if code else "unparsable output"
        except Exception as e:  # noqa: BLE001 - any failure falls back to rules
            reason = f"error: {type(e).__name__}"
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    result = rules(prompt)
    result.update(source="rules", harness=harness or "", reason=reason, seconds=round(time.monotonic() - started, 1))
    return result


# ---------- output and trace ----------

def needs_questions(result: dict, cfg: dict | None = None) -> bool:
    threshold = float((cfg or {}).get("confidence_threshold", 0.75))
    return result["intent"] == "unclear" or result["confidence"] < threshold or bool(result["ambiguities"])


def format_block(result: dict, cfg: dict | None = None, limit: int = BLOCK_LIMIT) -> str:
    """Context block for the agent, at most `limit` characters."""
    def build(summary: int, items: int, text_len: int) -> str:
        label = "light model" if result.get("source") == "model" else "rules, no model answer"
        head = (f"Intent check ({label}): {result['intent']} (confidence {result['confidence']:.2f}, "
                f"scope {result['scope']})")
        if result.get("summary") and summary:
            head += f" — {clip(result['summary'], summary).rstrip('.')}"
        parts = [head + "."]
        if result.get("affects"):
            parts.append("Affects: " + ", ".join(result["affects"][:6]) + ".")
        if result.get("ambiguities") and items:
            parts.append("Ambiguities: " + "; ".join(clip(a, text_len) for a in result["ambiguities"][:items]) + ".")
        parts.append("Before acting: restate the intent in one sentence.")
        if needs_questions(result, cfg):
            qs = [f"{i}) {clip(q['q'], text_len)}" + (f" [{' / '.join(clip(o, 40) for o in q['options'])}]"
                                                      if q.get("options") else "")
                  for i, q in enumerate(result.get("questions", [])[:items], 1)]
            if qs:
                parts.append("Confidence is low or the request is ambiguous: ask the user these clarifying questions "
                             "(multiple choice; AskUser tool where available) and wait for the answers: " + " ".join(qs))
            else:
                parts.append("Confidence is low or the request is ambiguous: ask the user what they mean "
                             "(2-4 concrete options; AskUser tool where available) and wait for the answer.")
        else:
            parts.append("Then proceed.")
        if result["intent"] in ("new-requirement", "change-request"):
            parts.append("After G1, new-requirement/change-request goes through sdlc-change-request.")
        if result["intent"] == "bug-report":
            parts.append("Bug reports go through sdlc-bugfix: locate, reproduce, root cause, and a validated task spec "
                         "before any code; never fix it in this session.")
        return " ".join(parts)
    for summary, items, text_len in ((200, 4, 140), (120, 3, 100), (80, 2, 70), (60, 1, 60), (0, 0, 40)):
        block = build(summary, items, text_len)
        if len(block) <= limit:
            return block
    return block[:limit - 1] + "…"


def record_trace(result: dict, platform: str, chars: int) -> None:
    """Append the classification without the prompt text, and emit intent.classified."""
    ts = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    entry = {"ts": ts, "platform": platform, "intent": result["intent"], "confidence": result["confidence"],
             "source": result.get("source", ""), "ambiguities": len(result.get("ambiguities", [])),
             "questions": len(result.get("questions", [])), "chars": chars, "seconds": result.get("seconds")}
    try:
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        with (TRACE_DIR / f"{ts[:7]}.jsonl").open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass
    try:
        import events
        events.emit_event("intent.classified", platform=platform or None,
                          note=f"{result['intent']} {result['confidence']:.2f} ({result.get('source', '')})")
    except Exception:  # noqa: BLE001 - ValueError while the event type is unknown; the trace above stays
        pass


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify")
    c.add_argument("--platform", default="")
    c.add_argument("--json", action="store_true")
    sub.add_parser("show")
    args = ap.parse_args()
    cfg = load_config()
    if args.cmd == "show":
        print(json.dumps(cfg, indent=2, ensure_ascii=False))
        return
    if not args.platform:
        try:
            import events
            args.platform = events.detect_platform()
        except Exception:  # noqa: BLE001
            args.platform = "unknown"
    result = classify(sys.stdin.read(), args.platform, cfg)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else format_block(result, cfg))


if __name__ == "__main__":
    main()
