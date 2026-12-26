#!/usr/bin/env python3
"""Model policy of the factory: tier per role, model per tier and platform (sdlc/models.json, stdlib only).

  models.py show                 role -> tier -> model and effort on each platform
  models.py apply                write model/effort from the policy into .claude/agents/*.md frontmatter
  models.py check                exit 1 when an agent's frontmatter differs from the policy (CI)
  models.py for ROLE [--platform claude|codex] [--tier deep|standard|light] [--live]   one role's model, as JSON
  models.py fallback [status | on [--model M] [--hours H] [--reason R] | off [--model M]]
                                 models marked unavailable (usage limit) and where their roles run instead

Tiers, strongest first: frontier (thinking that shapes later work: architecture, requirements, task specs),
deep (hard judgement: reviews, security, risky changes), standard (implementation from a precise spec), light
(low-risk text work), fast (mechanical lookups). Roles get a default tier. For a single
task that is harder or simpler than usual the orchestrator changes the effort of that delegation first, and its tier
only when the model must change (AGENTS.md, Models). Codex files are generated from the same policy by
sync_adapters.py. The intent check takes its effort from sdlc/intent.json, and `show` prints that one.

Fallback: a tier may name a weaker "fallback" tier (frontier -> deep). While its model is unavailable, its roles
run there: the Claude Code model router hook (model_route.py) rewrites the Agent delegation, and runner.py picks
the fallback model for a spec. Unavailable = marked in .sdlc/usage/model-fallback.json (a usage limit seen by the
router or runner, or `fallback on`), or a status-line rate-limit window at or above the policy's usage_threshold.
The agent files keep the policy models; nothing in the repository changes when a fallback starts or ends.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "sdlc" / "models.json"
AGENTS = ROOT / ".claude" / "agents"
TIERS = ("frontier", "deep", "standard", "light", "fast")  # strongest first
PLATFORMS = ("claude", "codex")
CLAUDE_EFFORTS = {"low", "medium", "high", "xhigh", "max"}
DEFAULT_HOLD_HOURS = 5


def load(path: Path = POLICY) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    errors = validate(data)
    if errors:
        raise ValueError("; ".join(errors))
    return data


def validate(data: dict) -> list[str]:
    errors = []
    tiers = data.get("tiers", {})
    for tier in TIERS:
        if tier not in tiers:
            errors.append(f"tier {tier} missing")
            continue
        for platform in PLATFORMS:
            spec = tiers[tier].get(platform) or {}
            if not spec.get("model"):
                errors.append(f"tier {tier}: no {platform} model")
        effort = (tiers[tier].get("claude") or {}).get("effort", "")
        if effort and effort not in CLAUDE_EFFORTS:
            errors.append(f"tier {tier}: claude effort {effort!r} not one of {sorted(CLAUDE_EFFORTS)}")
    for tier in TIERS:
        target = (tiers.get(tier) or {}).get("fallback")
        if target and (target not in TIERS or TIERS.index(target) <= TIERS.index(tier)):
            errors.append(f"tier {tier}: fallback {target!r} must be a weaker tier")
    for role, tier in data.get("roles", {}).items():
        if tier not in TIERS:
            errors.append(f"role {role}: unknown tier {tier!r}")
    return errors


def tier_of(role: str, data: dict | None = None) -> str:
    data = data or load()
    return data["roles"].get(role, "standard")


def for_role(role: str, platform: str = "claude", tier: str | None = None, data: dict | None = None,
             live: bool = False) -> dict:
    """The policy model of a role; live=True applies the fallback of an unavailable model."""
    data = data or load()
    tier = tier or tier_of(role, data)
    if live:
        return {"role": role, **effective(tier, platform, data)}
    spec = data["tiers"][tier].get(platform) or {}
    return {"role": role, "tier": tier, "platform": platform, "model": spec.get("model", ""),
            "effort": spec.get("effort", "")}


# ---------- fallback when a model is unavailable ----------

def state_dir() -> Path:
    override = os.environ.get("SDLC_MODELS_STATE_DIR")
    if override:
        return Path(override)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from paths import SDLC_DIR  # noqa: E402 - the main checkout, shared by worktrees
    return SDLC_DIR / "usage"


def stamp(epoch: float | None) -> str:
    if not epoch:
        return "further notice"
    return dt.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")


def read_marks(now: float | None = None) -> dict:
    """{model: {"until": epoch or None, "since": iso, "reason": str}} without expired marks."""
    now = now or time.time()
    try:
        marks = json.loads((state_dir() / "model-fallback.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(marks, dict):
        return {}
    return {m: v for m, v in marks.items() if isinstance(v, dict) and (v.get("until") is None or v["until"] > now)}


def write_marks(marks: dict) -> None:
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"model-fallback.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(marks, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, folder / "model-fallback.json")


def mark_unavailable(model: str, until: float | None = None, reason: str = "", data: dict | None = None,
                     now: float | None = None) -> float | None:
    """Record that a model hit its limit; until defaults to now + hold_hours. Returns the until time."""
    now = now or time.time()
    if until is None:
        hours = ((data or load()).get("fallback") or {}).get("hold_hours", DEFAULT_HOLD_HOURS)
        until = now + float(hours) * 3600
    marks = read_marks(now)
    marks[model] = {"until": until, "since": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
                    "reason": reason or "usage limit"}
    write_marks(marks)
    return until


def clear_marks(model: str | None = None) -> list[str]:
    marks = read_marks()
    gone = [m for m in marks if model in (None, m)]
    write_marks({m: v for m, v in marks.items() if m not in gone})
    return gone


def rate_windows() -> dict:
    """Claude rate-limit windows from the status line ({"seven_day": {"used_percentage": 46, ...}})."""
    try:
        live = json.loads((state_dir() / "live.json").read_text(encoding="utf-8"))
        return live.get("rate_limits") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def unavailable(model: str, platform: str, data: dict, now: float | None = None,
                windows: dict | None = None) -> str:
    """Why a model should not be used now ('' when it can be)."""
    mark = read_marks(now).get(model)
    if mark:
        return f"{mark.get('reason') or 'usage limit'} until {stamp(mark.get('until'))}"
    if platform != "claude":
        return ""
    thresholds = (data.get("fallback") or {}).get("usage_threshold") or {}
    windows = rate_windows() if windows is None else windows
    for window, limit in thresholds.items():
        used = (windows.get(window) or {}).get("used_percentage")
        if isinstance(used, (int, float)) and used >= limit:
            return f"{window.replace('_', '-')} usage at {used:.0f}% (threshold {limit}%)"
    return ""


def effective(tier: str, platform: str = "claude", data: dict | None = None, now: float | None = None,
              windows: dict | None = None) -> dict:
    """Model and effort to use now for a tier: follows "fallback" while the tier's model is unavailable."""
    data = data or load()
    wanted, reason, seen = tier, "", set()
    while True:
        spec = data["tiers"][tier].get(platform) or {}
        target = data["tiers"][tier].get("fallback")
        why = unavailable(spec.get("model", ""), platform, data, now, windows) if target else ""
        if not why or tier in seen:
            break
        seen.add(tier)
        reason = reason or f"{spec.get('model')}: {why}"
        tier = target
    return {"tier": tier, "platform": platform, "model": spec.get("model", ""), "effort": spec.get("effort", ""),
            "policy_tier": wanted, "fallback_reason": reason}


def agent_names() -> list[str]:
    return sorted(p.stem for p in AGENTS.glob("*.md"))


def frontmatter_lines(text: str) -> tuple[list[str], int]:
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[0] != "---":
        raise ValueError("missing frontmatter")
    return lines, lines.index("---", 1)


def apply_to(text: str, model: str, effort: str) -> str:
    lines, end = frontmatter_lines(text)
    head = lines[1:end]
    set_keys = {"model": model, "effort": effort}
    for key, value in set_keys.items():
        idx = next((i for i, line in enumerate(head) if re.match(rf"^{key}:", line)), None)
        if not value:
            if idx is not None:
                head.pop(idx)
            continue
        if idx is not None:
            head[idx] = f"{key}: {value}"
        else:
            after = next((i for i, line in enumerate(head) if line.startswith("model:")), len(head) - 1)
            head.insert(after + 1, f"{key}: {value}")
    return "\n".join(["---", *head, *lines[end:]])


def current(text: str) -> dict:
    lines, end = frontmatter_lines(text)
    meta = dict(re.match(r"^(\w+):\s*(.*)$", line).groups() for line in lines[1:end] if re.match(r"^\w+:", line))
    return {"model": meta.get("model", ""), "effort": meta.get("effort", "")}


def drift(data: dict | None = None) -> list[str]:
    data = data or load()
    out = []
    for name in agent_names():
        want = for_role(name, "claude", data=data)
        have = current((AGENTS / f"{name}.md").read_text(encoding="utf-8"))
        if (have["model"], have["effort"]) != (want["model"], want["effort"]):
            out.append(f"{name}: frontmatter model={have['model'] or '-'} effort={have['effort'] or '-'}, "
                       f"policy {want['tier']} -> model={want['model']} effort={want['effort'] or '-'}")
    for name in agent_names():
        if name not in data["roles"]:
            out.append(f"{name}: no tier in sdlc/models.json (uses standard)")
    return out


def cmd_show(_: argparse.Namespace) -> None:
    import intent  # noqa: PLC0415 - intent.py imports this module
    data = load()
    print(f"{'role':<20} {'tier':<9} {'claude':<16} {'codex':<22}")
    for role in sorted(set(data["roles"]) | set(agent_names())):
        c, x = for_role(role, "claude", data=data), for_role(role, "codex", data=data)
        if role == "intent":  # sdlc/intent.json goes before the tier
            for spec in (c, x):
                spec["model"], spec["effort"] = intent.light_model(spec["platform"], intent.load_config())
        print(f"{role:<20} {c['tier']:<9} {c['model'] + '/' + (c['effort'] or '-'):<16} "
              f"{x['model'] + '/' + (x['effort'] or '-'):<22}")
    print()
    for tier in TIERS:
        print(f"{tier}: {data['tiers'][tier].get('use', '')}")


def cmd_apply(_: argparse.Namespace) -> None:
    data = load()
    changed = []
    for name in agent_names():
        path = AGENTS / f"{name}.md"
        want = for_role(name, "claude", data=data)
        text = path.read_text(encoding="utf-8")
        new = apply_to(text, want["model"], want["effort"])
        if new != text.replace("\r\n", "\n"):
            path.write_bytes(new.encode("utf-8"))
            changed.append(f"{name} -> {want['model']}/{want['effort'] or '-'}")
    print("updated: " + (", ".join(changed) if changed else "nothing, agents match the policy"))
    if changed:
        print("next: python sdlc/tools/sync_adapters.py")


def cmd_check(_: argparse.Namespace) -> None:
    problems = drift()
    if problems:
        print("model policy drift:\n  " + "\n  ".join(problems) + "\nrun: python sdlc/tools/models.py apply")
        sys.exit(1)
    print("agents follow sdlc/models.json")


def cmd_for(a: argparse.Namespace) -> None:
    print(json.dumps(for_role(a.role, a.platform, a.tier, live=a.live)))


def cmd_fallback(a: argparse.Namespace) -> None:
    data = load()
    with_fallback = [t for t in TIERS if data["tiers"][t].get("fallback")]
    if a.action == "on":
        model = a.model or data["tiers"][with_fallback[0]]["claude"]["model"]
        until = mark_unavailable(model, time.time() + a.hours * 3600 if a.hours else None,
                                 a.reason or "switched by hand", data)
        print(f"{model} marked unavailable until {stamp(until)}")
    elif a.action == "off":
        gone = clear_marks(a.model)
        print("cleared: " + (", ".join(gone) if gone else "nothing was marked"))
    for tier in with_fallback:
        for platform in PLATFORMS:
            e = effective(tier, platform, data)
            if e["fallback_reason"]:
                print(f"{tier} ({platform}): {e['fallback_reason']} -> {e['tier']} {e['model']}/{e['effort'] or '-'}")
            else:
                spec = data["tiers"][tier][platform]
                print(f"{tier} ({platform}): {spec['model']} available (fallback {data['tiers'][tier]['fallback']})")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show").set_defaults(fn=cmd_show)
    sub.add_parser("apply").set_defaults(fn=cmd_apply)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    sp = sub.add_parser("for")
    sp.add_argument("role")
    sp.add_argument("--platform", choices=PLATFORMS, default="claude")
    sp.add_argument("--tier", choices=TIERS)
    sp.add_argument("--live", action="store_true", help="apply the fallback of an unavailable model")
    sp.set_defaults(fn=cmd_for)
    sp = sub.add_parser("fallback")
    sp.add_argument("action", nargs="?", choices=("status", "on", "off"), default="status")
    sp.add_argument("--model")
    sp.add_argument("--hours", type=float)
    sp.add_argument("--reason")
    sp.set_defaults(fn=cmd_fallback)
    args = p.parse_args()
    try:
        args.fn(args)
    except ValueError as e:
        sys.exit(f"error: sdlc/models.json: {e}")


if __name__ == "__main__":
    main()
