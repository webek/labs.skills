#!/usr/bin/env python3
"""Claude Code model router: send a delegation to the fallback tier while its model is unavailable (stdlib only).

  model_route.py pre    PreToolUse on Agent/Task: when the role's model is unavailable (sdlc/models.json
                        "fallback", models.py fallback), rewrite tool_input.model to the fallback model's alias
  model_route.py post   PostToolUse / PostToolUseFailure on Agent/Task: a usage-limit error of a model that has a
                        fallback marks it unavailable until its reset (or hold_hours), and tells the orchestrator
                        to delegate the same brief again

Example: Fable 5.2 (frontier) hits its limit while the task-planner runs. The failed delegation is recorded, the
next task-planner delegation runs on Opus 5.5 (deep), and Fable is used again after the reset. The agent files
keep the policy models; only the Agent call changes. Claude Code only: other platforms read their generated
agent files (models.py fallback on + the platform's own model switch). Fails open: any error lets the call
through unchanged.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import models  # noqa: E402
from events import duplicate_hook  # noqa: E402

AGENT_TOOLS = {"Agent", "Task"}
ALIASES = {"fable": "claude-fable", "opus": "claude-opus", "sonnet": "claude-sonnet", "haiku": "claude-haiku"}
# A failed delegation: the generic limit wording. A delegation that "succeeded" carries the limit message as its
# whole answer, so it needs a short text and the specific wording (a planner writing about rate limiting is not one).
LIMIT = re.compile(r"usage limit|rate[ -]?limit|hit your [\w -]*limit|quota|too many requests|\b429\b|"
                   r"out of (?:extra )?usage|limit reached", re.I)
LIMIT_STRICT = re.compile(r"(?:usage|weekly|session|5-hour|five-hour|model) limit|hit your [\w -]*limit|"
                          r"out of (?:extra )?usage|limit reached", re.I)
RESET = re.compile(r"resets?\s+(?:at\s+)?(.{3,40}?)(?:[.)\n]|$)", re.I)


def alias_of(model: str) -> str:
    """Agent tool alias of a model id (claude-opus-5-5 -> opus); the id itself when no alias fits."""
    for alias, prefix in ALIASES.items():
        if model.startswith(prefix):
            return alias
    return model


def model_of_alias(alias: str, data: dict) -> str:
    """Policy model id behind an alias or id given in the Agent call ('' when unknown)."""
    if not alias:
        return ""
    for tier in models.TIERS:
        model = (data["tiers"][tier].get("claude") or {}).get("model", "")
        if alias in (model, alias_of(model)):
            return model
    return alias


def role_of(tool_input: dict) -> str:
    return str(tool_input.get("subagent_type") or "").strip()


def emit(note: str, role: str) -> None:
    try:
        import events
        events.emit_event("model.fallback", role=role or None, platform="claude-code", note=note)
    except Exception:  # noqa: BLE001 - unknown event type or no state: the routing still applies
        pass


def route(payload: dict, data: dict) -> dict | None:
    """The PreToolUse output that switches the delegation's model, or None to let it through unchanged."""
    tool_input = payload.get("tool_input") or {}
    role = role_of(tool_input)
    if payload.get("tool_name") not in AGENT_TOOLS or role not in data["roles"]:
        return None
    tier = data["roles"][role]
    asked = model_of_alias(str(tool_input.get("model") or ""), data)
    if asked:  # the orchestrator chose a model: keep it unless that model is the unavailable one
        tiers = [t for t in models.TIERS if (data["tiers"][t].get("claude") or {}).get("model") == asked]
        if not tiers:
            return None
        tier = tiers[0]
    use = models.effective(tier, "claude", data)
    if not use["fallback_reason"]:
        return None
    reason = f"{use['fallback_reason']}; {role} runs on {use['model']} ({use['tier']} tier) instead"
    emit(reason, role)
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "permissionDecisionReason": "model router: " + reason,
                                   "updatedInput": {**tool_input, "model": alias_of(use["model"])}}}


def response_text(payload: dict) -> tuple[str, bool]:
    """(text, failed) of a finished delegation."""
    if payload.get("error"):
        return str(payload["error"]), True
    resp = payload.get("tool_response")
    if isinstance(resp, dict):
        resp = resp.get("content") or resp.get("result") or resp
    if isinstance(resp, list):
        resp = " ".join(str(c.get("text", "")) if isinstance(c, dict) else str(c) for c in resp)
    return str(resp or ""), False


def reset_time(text: str) -> float | None:
    try:
        import autopilot
        return autopilot.parse_retry(text)
    except Exception:  # noqa: BLE001 - no parsable reset: hold_hours applies
        return None


def observe(payload: dict, data: dict) -> str:
    """After a delegation: mark its model unavailable on a usage-limit error. Returns a note for the agent."""
    tool_input = payload.get("tool_input") or {}
    role = role_of(tool_input)
    if payload.get("tool_name") not in AGENT_TOOLS or role not in data["roles"]:
        return ""
    text, failed = response_text(payload)
    if not (LIMIT.search(text) if failed else len(text) < 600 and LIMIT_STRICT.search(text)):
        return ""
    model = model_of_alias(str(tool_input.get("model") or ""), data) or \
        (data["tiers"][data["roles"][role]].get("claude") or {}).get("model", "")
    tiers = [t for t in models.TIERS if (data["tiers"][t].get("claude") or {}).get("model") == model
             and data["tiers"][t].get("fallback")]
    if not tiers:
        return ""  # no cheaper equivalent configured: the normal usage-limit handling applies
    until = models.mark_unavailable(model, reset_time(text), f"usage limit seen in a {role} delegation", data)
    fallback = data["tiers"][data["tiers"][tiers[0]]["fallback"]]["claude"]["model"]
    note = (f"Model router: {model} hit its usage limit; until {models.stamp(until)} every {tiers[0]} role runs on "
            f"{fallback}. Delegate the same brief to {role} again now; the router switches the model.")
    emit(note, role)
    return note


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    if os.environ.get("SDLC_PLATFORM", "claude-code") not in ("", "claude-code", "claude"):
        return
    try:
        payload = json.load(sys.stdin)
        if isinstance(payload, dict) and duplicate_hook(payload):
            return  # GitHub Copilot CLI runs the .claude hooks too; the router serves Claude Code delegations
        data = models.load()
        if mode == "pre":
            out = route(payload, data)
            if out:
                print(json.dumps(out))
        else:
            note = observe(payload, data)
            if note:
                event = payload.get("hook_event_name") or "PostToolUse"
                print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": note}}))
    except Exception:  # noqa: BLE001 - the router is advisory: never block or break a delegation
        return


if __name__ == "__main__":
    main()
