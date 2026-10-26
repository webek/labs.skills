#!/usr/bin/env python3
"""Track when each platform integration was last checked against current docs and models.

  platform_watch.py status [--max-age-days 90] [--strict]   print age per platform
  platform_watch.py touch <platform> [--note "..."]         record today as last-checked

platform: claude-code | openai-codex | github-copilot | factory-droid

State lives in sdlc/platform-watch.json (tracked in git). This is factory-template metadata,
not per-project runtime state, so it does not live under .sdlc/. The sdlc-platform-update
skill reads `status` before auditing a platform and runs `touch` after reviewing it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "sdlc" / "platform-watch.json"
PLATFORMS = ("claude-code", "openai-codex", "github-copilot", "factory-droid")
DEFAULT_MAX_AGE_DAYS = 90


def today() -> str:
    return dt.date.today().isoformat()


def load() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {p: {"last_checked": None, "note": ""} for p in PLATFORMS}


def save(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8",
                     newline="\n")


def age_days(last_checked: str | None) -> int | None:
    if not last_checked:
        return None
    return (dt.date.today() - dt.date.fromisoformat(last_checked)).days


def cmd_status(args: argparse.Namespace) -> None:
    data = load()
    due = False
    for platform in PLATFORMS:
        entry = data.get(platform) or {"last_checked": None, "note": ""}
        age = age_days(entry.get("last_checked"))
        if age is None:
            print(f"{platform:16s} never checked - run the sdlc-platform-update skill")
            due = True
        elif age > args.max_age_days:
            print(f"{platform:16s} last checked {entry['last_checked']} ({age} days ago) - due for review")
            due = True
        else:
            note = f" - {entry['note']}" if entry.get("note") else ""
            print(f"{platform:16s} last checked {entry['last_checked']} ({age} days ago){note}")
    if args.strict and due:
        sys.exit(1)


def cmd_touch(args: argparse.Namespace) -> None:
    data = load()
    data[args.platform] = {"last_checked": today(), "note": args.note or ""}
    save(data)
    print(f"{args.platform}: recorded as checked on {today()}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("status")
    sp.add_argument("--max-age-days", type=int, default=DEFAULT_MAX_AGE_DAYS)
    sp.add_argument("--strict", action="store_true", help="exit 1 if anything is due for review")
    sp.set_defaults(fn=cmd_status)
    sp = sub.add_parser("touch")
    sp.add_argument("platform", choices=PLATFORMS)
    sp.add_argument("--note")
    sp.set_defaults(fn=cmd_touch)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
