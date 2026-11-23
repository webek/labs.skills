#!/usr/bin/env python3
"""Model policy of the factory: tier per role, model per tier and platform (sdlc/models.json, stdlib only).

  models.py show                 role -> tier -> model and effort on each platform
  models.py apply                write model/effort from the policy into .claude/agents/*.md frontmatter
  models.py check                exit 1 when an agent's frontmatter differs from the policy (CI)
  models.py for ROLE [--platform claude|codex] [--tier deep|standard|light]   one role's model, as JSON

Tiers, strongest first: frontier (thinking that shapes later work: architecture, requirements, task specs),
deep (hard judgement: reviews, security, risky changes), standard (implementation from a precise spec), light
(low-risk text work), fast (mechanical lookups). Roles get a default tier; the orchestrator moves a single delegation up or down a tier when the task
is harder or simpler than usual (sdlc-factory, section 4). Codex and Factory files are generated from the
same policy by sync_adapters.py.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "sdlc" / "models.json"
AGENTS = ROOT / ".claude" / "agents"
TIERS = ("frontier", "deep", "standard", "light", "fast")  # strongest first
PLATFORMS = ("claude", "codex")
CLAUDE_EFFORTS = {"low", "medium", "high", "xhigh", "max"}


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
    for role, tier in data.get("roles", {}).items():
        if tier not in TIERS:
            errors.append(f"role {role}: unknown tier {tier!r}")
    return errors


def tier_of(role: str, data: dict | None = None) -> str:
    data = data or load()
    return data["roles"].get(role, "standard")


def for_role(role: str, platform: str = "claude", tier: str | None = None, data: dict | None = None) -> dict:
    data = data or load()
    tier = tier or tier_of(role, data)
    spec = data["tiers"][tier].get(platform) or {}
    return {"role": role, "tier": tier, "platform": platform, "model": spec.get("model", ""),
            "effort": spec.get("effort", "")}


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
    data = load()
    print(f"{'role':<20} {'tier':<9} {'claude':<16} {'codex':<22}")
    for role in sorted(set(data["roles"]) | set(agent_names())):
        c, x = for_role(role, "claude", data=data), for_role(role, "codex", data=data)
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
    print(json.dumps(for_role(a.role, a.platform, a.tier)))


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
    sp.set_defaults(fn=cmd_for)
    args = p.parse_args()
    try:
        args.fn(args)
    except ValueError as e:
        sys.exit(f"error: sdlc/models.json: {e}")


if __name__ == "__main__":
    main()
