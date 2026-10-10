#!/usr/bin/env python3
"""Collaboration profile of the project: who reviews, approves, and releases (stdlib only).

  flow.py show                                   effective profile as JSON
  flow.py init --collaboration team|solo [--org <github-org>] [--ticket-pattern <regex>] [--regulated]
  flow.py set  [--collaboration team|solo] [--org ...] [--ticket-pattern ...] [--regulated|--not-regulated]
               [--add-check <CI job>] [--remove-check <CI job>]     required checks beyond the factory's
               [--team release_managers=<slug>] [--release-app-id <id>]

Profiles (sdlc/standards/git.md):
  team  the company flow: a different person approves every PR (1 on main, 2 on release/*,
        2 on main when regulated), code owners review, last push approved by someone else,
        release-managers create release branches and tags, prod-approvers approve production
        and cannot approve their own change.
  solo  one person owns the repository: same branches, PRs, squash, checks, and release path,
        but no second human approval; the reviewer subagent's `sdlc/review` status is a
        required check instead, and you approve production deployments yourself.

Stored in .sdlc/flow.json (only the chosen values; the rest comes from the profile).
Without the file (e.g. the factory template repository itself) the solo profile applies.
`init` refuses to overwrite; `set` changes an existing profile and is for humans only (the factory
guard hook blocks it for agents on every platform).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import SDLC_DIR  # noqa: E402

FLOW = SDLC_DIR / "flow.json"
COLLABORATIONS = ("team", "solo")
FACTORY_ID = r"(?:REQ|NFR|UC|ADR|RISK|CP|MTS|CR|BUG|ASM|Q|FB|TASK)-\d{3,4}"
TEAMS = {"developers": "developers", "release_managers": "release-managers", "prod_approvers": "prod-approvers"}
BASE_CHECKS = ["factory", "secrets"]
PROFILES: dict[str, dict] = {
    "team": {
        "approvals": {"main": 1, "release": 2},
        "require_code_owner_review": True,
        "require_last_push_approval": True,
        "prevent_self_review": True,
        "review_check_required": False,
        "ticket_in_every_title": True,
    },
    "solo": {
        "approvals": {"main": 0, "release": 0},
        "require_code_owner_review": False,
        "require_last_push_approval": False,
        "prevent_self_review": False,
        "review_check_required": True,
        "ticket_in_every_title": False,
    },
}


def stored() -> dict:
    try:
        data = json.loads(FLOW.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load() -> dict:
    """Effective profile: profile defaults, then the stored choices."""
    chosen = stored()
    collaboration = chosen.get("collaboration", "solo")
    if collaboration not in COLLABORATIONS:
        collaboration = "solo"
    cfg = {"collaboration": collaboration, "configured": FLOW.exists(), "main_branch": "main",
           "regulated": bool(chosen.get("regulated", False)), "ticket_pattern": chosen.get("ticket_pattern") or "",
           "org": chosen.get("org") or "", "teams": {**TEAMS, **(chosen.get("teams") or {})},
           "release_app_id": chosen.get("release_app_id") or "", "supported_releases": 2,
           **json.loads(json.dumps(PROFILES[collaboration]))}
    if cfg["regulated"] and collaboration == "team":
        cfg["approvals"]["main"] = 2
    checks = list(BASE_CHECKS) + (["sdlc/review"] if cfg["review_check_required"] else [])
    cfg["required_checks"] = checks + [c for c in chosen.get("extra_checks", []) if c not in checks]
    return cfg


def ticket_regex(cfg: dict | None = None) -> str:
    """Ticket IDs accepted in branch names and titles: factory IDs plus the company tracker pattern."""
    cfg = cfg or load()
    custom = cfg.get("ticket_pattern")
    return f"(?:{FACTORY_ID}|{custom})" if custom else FACTORY_ID


def save(data: dict) -> None:
    FLOW.parent.mkdir(parents=True, exist_ok=True)
    FLOW.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def apply_options(data: dict, a: argparse.Namespace) -> dict:
    if a.collaboration:
        data["collaboration"] = a.collaboration
    if a.org is not None:
        data["org"] = a.org
    if a.ticket_pattern is not None:
        try:
            re.compile(a.ticket_pattern)
        except re.error as e:
            sys.exit(f"invalid --ticket-pattern: {e}")
        data["ticket_pattern"] = a.ticket_pattern
    if getattr(a, "regulated", None) is not None:
        data["regulated"] = a.regulated
    for pair in getattr(a, "team", None) or []:
        key, _, slug = pair.partition("=")
        if key not in TEAMS or not slug:
            sys.exit(f"--team expects KEY=slug with KEY in {', '.join(TEAMS)}")
        data.setdefault("teams", {})[key] = slug
    if getattr(a, "release_app_id", None) is not None:
        data["release_app_id"] = a.release_app_id
    checks = list(data.get("extra_checks", []))
    for name in getattr(a, "add_check", None) or []:
        if name not in checks:
            checks.append(name)
    for name in getattr(a, "remove_check", None) or []:
        if name in checks:
            checks.remove(name)
    if checks or "extra_checks" in data:
        data["extra_checks"] = checks
    return data


def cmd_show(_: argparse.Namespace) -> None:
    print(json.dumps(load(), indent=2, ensure_ascii=False))


def cmd_init(a: argparse.Namespace) -> None:
    if FLOW.exists():
        sys.exit(f"{FLOW.name} already exists; a human changes it with: python sdlc/tools/flow.py set ...")
    save(apply_options({}, a))
    print(f"collaboration profile: {load()['collaboration']}")


def cmd_set(a: argparse.Namespace) -> None:
    if not FLOW.exists():
        sys.exit("no .sdlc/flow.json yet: the profile is chosen first (state.py init --collaboration team|solo "
                 "or flow.py init --collaboration team|solo)")
    save(apply_options(stored(), a))
    print(json.dumps(load(), indent=2, ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show").set_defaults(fn=cmd_show)
    for name, fn in (("init", cmd_init), ("set", cmd_set)):
        sp = sub.add_parser(name)
        sp.add_argument("--collaboration", choices=COLLABORATIONS, required=name == "init")
        sp.add_argument("--org", help="GitHub organization that owns the teams (team profile)")
        sp.add_argument("--ticket-pattern", help=r"company ticket IDs, e.g. 'ABC-\d+' or '[A-Z][A-Z0-9]+-\d+'")
        sp.add_argument("--regulated", dest="regulated", action="store_true", default=None,
                        help="regulated market: 2 approvals on main (team profile)")
        sp.add_argument("--not-regulated", dest="regulated", action="store_false")
        if name == "set":
            sp.add_argument("--add-check", action="append", help="CI job name that must pass (e.g. build)")
            sp.add_argument("--remove-check", action="append")
            sp.add_argument("--team", action="append", metavar="KEY=SLUG",
                            help="GitHub team slugs: developers=, release_managers=, prod_approvers=")
            sp.add_argument("--release-app-id", help="ID of the GitHub App that tags releases (protect-tags bypass)")
        sp.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
