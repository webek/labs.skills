#!/usr/bin/env python3
"""Track the context inbox (context/): client materials, team notes, external references.

  context.py scan [--strict]                     new, changed, removed, and unreadable files
  context.py ack <path>... --used-in "<docs>"    mark files as processed into the docs
  context.py ack --all --used-in "<docs>"        mark everything currently pending
  context.py register                            write docs/00-discovery/sources.md

The index lives in .sdlc/context-index.json. --strict exits 1 when anything is pending.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import SDLC_DIR, STATE_ROOT as ROOT  # noqa: E402  (one inbox: the main checkout)

CONTEXT = ROOT / "context"
INDEX = SDLC_DIR / "context-index.json"
STATE = SDLC_DIR / "state.json"
REGISTER = ROOT / "docs" / "00-discovery" / "sources.md"
CATEGORIES = ("client", "team", "reference")
NEEDS_EXPORT = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".rtf",
                ".msg", ".pages", ".numbers", ".key", ".vsd", ".vsdx", ".fig", ".sketch", ".xd",
                ".zip", ".7z", ".rar", ".tar", ".gz", ".mp3", ".mp4", ".m4a", ".wav", ".mov"}
READABLE = {".md", ".txt", ".pdf", ".csv", ".json", ".yaml", ".yml", ".xml", ".html", ".htm",
            ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".feature", ".sql", ".mmd", ".puml",
            ".eml", ".log", ".ini", ".toml"}


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_index() -> dict:
    if INDEX.exists():
        return json.loads(INDEX.read_text(encoding="utf-8"))
    return {"files": {}}


def save_index(index: dict) -> None:
    INDEX.parent.mkdir(exist_ok=True)
    INDEX.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def current_files() -> dict[str, Path]:
    if not CONTEXT.exists():
        return {}
    files = {}
    for p in sorted(CONTEXT.rglob("*")):
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(CONTEXT).parts) \
                and p != CONTEXT / "README.md":
            files[rel(p)] = p
    return files


def has_export(p: Path) -> bool:
    return any(s.suffix.lower() in READABLE for s in p.parent.glob(p.stem + ".*") if s != p)


def scan() -> dict[str, list[str]]:
    index = load_index()["files"]
    files = current_files()
    out: dict[str, list[str]] = {"new": [], "changed": [], "removed": [], "export": [], "unsorted": []}
    for key, p in files.items():
        parts = p.relative_to(CONTEXT).parts
        if len(parts) < 2 or parts[0] not in CATEGORIES:
            out["unsorted"].append(key)
        if p.suffix.lower() in NEEDS_EXPORT and not has_export(p):
            out["export"].append(key)
        if key not in index:
            out["new"].append(key)
        elif index[key]["sha256"] != sha256(p):
            out["changed"].append(key)
    out["removed"] = sorted(set(index) - set(files))
    return out


def phase() -> str:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8")).get("phase", "intake")
    return "intake"


def cmd_scan(a: argparse.Namespace) -> None:
    r = scan()
    processed = len(load_index()["files"]) - len(r["changed"]) - len(r["removed"])
    print(f"context: {len(r['new'])} new, {len(r['changed'])} changed, {len(r['removed'])} removed, "
          f"{max(processed, 0)} processed")
    hints = {"export": "agents cannot read this format; add a text export next to it (same name, .md/.pdf/.csv)",
             "unsorted": "move into context/client/, context/team/ or context/reference/"}
    for kind in ("new", "changed", "removed", "export", "unsorted"):
        for key in r[kind]:
            print(f"  {kind:<8} {key}" + (f"  -> {hints[kind]}" if kind in hints else ""))
    if a.strict and (r["new"] or r["changed"] or r["removed"]):
        sys.exit(1)


def cmd_ack(a: argparse.Namespace) -> None:
    index = load_index()
    files = current_files()
    if a.all:
        r = scan()
        targets = r["new"] + r["changed"] + r["removed"]
    else:
        targets = [Path(t).as_posix().removeprefix("./") for t in a.paths]
    if not targets:
        sys.exit("nothing to acknowledge (give paths or --all)")
    for key in targets:
        if key in files:
            index["files"][key] = {"sha256": sha256(files[key]), "size": files[key].stat().st_size,
                                   "processed": now(), "phase": phase(), "used_in": a.used_in,
                                   "note": a.note or ""}
        elif key in index["files"]:
            del index["files"][key]
        else:
            sys.exit(f"not found in context/: {key}")
    save_index(index)
    print(f"acknowledged {len(targets)} file(s)")


def cmd_register(_: argparse.Namespace) -> None:
    index = load_index()["files"]
    pending = scan()
    rows = ["# Sources", "",
            "Generated by `sdlc/tools/context.py register` from `context/`. Do not edit by hand.", "",
            "| File | Category | Processed | Phase | Used in | Note |", "|---|---|---|---|---|---|"]
    for key in current_files():
        cat = Path(key).parts[1] if len(Path(key).parts) > 2 else "unsorted"
        info = index.get(key) if key not in pending["changed"] else None
        if info:
            rows.append(f"| `{key}` | {cat} | {info['processed'][:10]} | {info['phase']} | "
                        f"{info['used_in']} | {info.get('note', '')} |")
        else:
            rows.append(f"| `{key}` | {cat} | pending | | | |")
    REGISTER.parent.mkdir(parents=True, exist_ok=True)
    REGISTER.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"wrote {rel(REGISTER)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("scan")
    sp.add_argument("--strict", action="store_true")
    sp.set_defaults(fn=cmd_scan)
    sp = sub.add_parser("ack")
    sp.add_argument("paths", nargs="*")
    sp.add_argument("--all", action="store_true")
    sp.add_argument("--used-in", required=True, help="documents or IDs the content went into")
    sp.add_argument("--note")
    sp.set_defaults(fn=cmd_ack)
    sub.add_parser("register").set_defaults(fn=cmd_register)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
