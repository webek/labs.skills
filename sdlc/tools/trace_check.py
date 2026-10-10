#!/usr/bin/env python3
"""Verify traceability between requirements, use cases, tests, and manual scenarios.

Rules depend on the phase (from .sdlc/state.json or --phase); see sdlc/standards/traceability.md.
--write regenerates docs/traceability.md. Exit code 1 when a rule fails.

During `implementation` a UC must have an automated test once it is implemented: a Backlog task
covering it is In Review or Done, or the UC is named with --require (CI passes the PR branch and
title). --final applies the rule to every live UC; it runs at the phase exit and in later phases.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backlog_setup import read_tasks  # noqa: E402
from paths import SDLC_DIR, TREE as ROOT  # noqa: E402

DOCS = ROOT / "docs"
PHASES = ["intake", "discovery", "requirements", "use-cases", "architecture", "ux",
          "implementation", "verification", "documentation", "acceptance", "deployment"]
HEADING = re.compile(r"^#{2,4}\s+(?P<id>(?:REQ|NFR|RISK)-\d{3})\b\s*[—:-]*\s*(?P<title>.*)$")
ATTR = re.compile(r"^\s*(?:[-*]\s+)?\**(?P<k>Covers|Status|Acceptance|Mitigation)\**\s*:\s*\**\s*(?P<v>.*)$")
ID_REF = re.compile(r"\b(?:REQ|NFR|UC|ADR|RISK|MTS|CR|FB)-\d{3,4}\b")
# UC-012, UC_012, UC012 anywhere in an identifier (TestUC012, PasswordReset_UC012Tests);
# lowercase uc_012 / uc012 when not preceded by a letter (test_uc_012_reset, but not func_012).
UC_IN_TEST = re.compile(r"UC[-_]?(\d{3})(?!\d)|(?<![A-Za-z])uc[-_]?(\d{3})(?!\d)")
IMPLEMENTED = {"In Review", "Done"}
SKIP_DIRS = {".git", "node_modules", "bin", "obj", "dist", "build", ".venv", "venv", "__pycache__",
             "docs", "sdlc", ".claude", ".factory", ".sdlc", ".github", "coverage", ".next", "target",
             "context", "backlog"}
TEST_DIR_NAMES = {"test", "tests", "__tests__", "e2e", "spec", "specs", "acceptance", "integration"}
TEST_FILE = re.compile(r"(\.test\.|\.spec\.|Tests?\.cs$|^test_.*\.py$|_test\.py$|_test\.go$|\.feature$|Test\.java$|Test\.kt$)")
TEXT_EXT = {".cs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".py", ".go", ".java", ".kt", ".feature",
            ".rb", ".php", ".swift", ".dart", ".rs"}


@dataclass
class Item:
    id: str
    title: str = ""
    source: str = ""
    attrs: dict = field(default_factory=dict)

    @property
    def covers(self) -> set[str]:
        return set(ID_REF.findall(self.attrs.get("Covers", "")))

    @property
    def withdrawn(self) -> bool:
        return self.attrs.get("Status", "").strip().lower().startswith("withdrawn")


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def parse_attrs(lines: list[str]) -> dict:
    attrs: dict = {}
    for line in lines:
        m = ATTR.match(line)
        if m and m["k"] not in attrs:
            attrs[m["k"]] = m["v"].strip()
    return attrs


def parse_headed(path: Path) -> list[Item]:
    if not path.exists():
        return []
    items: list[Item] = []
    current: Item | None = None
    block: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines() + ["## END"]:
        m = HEADING.match(line)
        if m or line.startswith("## "):
            if current is not None:
                current.attrs = parse_attrs(block)
            block = []
            current = Item(m["id"], m["title"].strip(), rel(path)) if m else None
            if current is not None:
                items.append(current)
            continue
        block.append(line)
    return items


def parse_files(folder: Path, prefix: str) -> list[Item]:
    if not folder.exists():
        return []
    items = []
    for path in sorted(folder.glob(f"{prefix}-*.md")):
        m = re.match(rf"({prefix}-\d{{3,4}})", path.name)
        if not m:
            continue
        text = path.read_text(encoding="utf-8").splitlines()
        title = next((t.lstrip("# ").strip() for t in text if t.startswith("# ")), path.stem)
        items.append(Item(m[1], title, rel(path), parse_attrs(text)))
    return items


def parse_tasks() -> list[Item]:
    return [Item(t["id"], t["title"], rel(t["file"]), {"Covers": t["covers"], "Status": t["status"]})
            for t in read_tasks(ROOT)]


def find_test_refs() -> dict[str, set[str]]:
    refs: dict[str, set[str]] = {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        parts = set(Path(dirpath).relative_to(ROOT).parts)
        for name in filenames:
            path = Path(dirpath) / name
            if path.suffix not in TEXT_EXT:
                continue
            if not (parts & TEST_DIR_NAMES or TEST_FILE.search(name)):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for upper, lower in set(UC_IN_TEST.findall(text)):
                refs.setdefault(f"UC-{upper or lower}", set()).add(rel(path))
    return refs


def current_phase(arg: str | None) -> str:
    if arg:
        return arg
    state = SDLC_DIR / "state.json"
    if state.exists():
        return json.loads(state.read_text(encoding="utf-8")).get("phase", "intake")
    return "intake"


def check(phase: str, final: bool = False, require: set[str] | None = None) -> tuple[list[str], dict]:
    at = PHASES.index(phase)
    reached = lambda p: at >= PHASES.index(p)  # noqa: E731
    req_file = DOCS / "01-requirements" / "requirements.md"
    reqs = parse_headed(req_file)
    ucs = parse_files(DOCS / "02-use-cases", "UC")
    adrs = parse_files(DOCS / "03-architecture" / "adr", "ADR")
    risks = parse_headed(DOCS / "03-architecture" / "threat-model.md")
    mts = parse_files(DOCS / "07-manual-testing", "MTS")
    crs = parse_files(DOCS / "changes", "CR")
    fbs = parse_files(DOCS / "04-ux" / "feedback", "FB")
    tasks = parse_tasks()
    tests = find_test_refs() if reached("implementation") else {}
    errors: list[str] = []

    all_items = reqs + ucs + adrs + risks + mts + crs + fbs
    seen: dict[str, str] = {}
    for it in all_items:
        if it.id in seen:
            errors.append(f"duplicate ID {it.id} in {it.source} and {seen[it.id]}")
        seen[it.id] = it.source
    known = set(seen)

    if reached("requirements"):
        if not req_file.exists():
            errors.append(f"missing {rel(req_file)}")
        for r in reqs:
            if not r.withdrawn and not r.attrs.get("Acceptance"):
                errors.append(f"{r.id} has no 'Acceptance:' criterion ({r.source})")
    live_ucs = [u for u in ucs if not u.withdrawn]
    if reached("use-cases"):
        covered = set().union(*(u.covers for u in live_ucs)) if live_ucs else set()
        for r in reqs:
            if r.id.startswith("REQ") and not r.withdrawn and r.id not in covered:
                errors.append(f"{r.id} is not covered by any use case")
        for u in live_ucs:
            if not {c for c in u.covers if c.startswith("REQ")}:
                errors.append(f"{u.id} does not cover any REQ ({u.source})")
            for c in u.covers - known:
                errors.append(f"{u.id} covers unknown ID {c}")
    if reached("architecture"):
        for a in adrs:
            if not a.attrs.get("Status"):
                errors.append(f"{a.id} has no 'Status:' ({a.source})")
        for k in risks:
            if not k.attrs.get("Mitigation"):
                errors.append(f"{k.id} has no 'Mitigation:' ({k.source})")
    if reached("implementation"):
        everything = final or at > PHASES.index("implementation")
        implemented = set(require or ()) | {c for t in tasks if t.attrs.get("Status") in IMPLEMENTED
                                            for c in t.covers}
        for u in live_ucs:
            if (everything or u.id in implemented) and u.id not in tests:
                errors.append(f"{u.id} has no automated test referencing it")
    for it in tasks + fbs:
        for c in it.covers - known:
            errors.append(f"{it.id} covers unknown ID {c} ({it.source})")
    tasks_by_id: dict[str, list[str]] = {}
    for t in tasks:
        for c in t.covers:
            tasks_by_id.setdefault(c, []).append(t.id)
    mts_cover: dict[str, list[str]] = {}
    for m in mts:
        for c in m.covers:
            mts_cover.setdefault(c, []).append(m.id)
    if reached("acceptance"):
        for u in live_ucs:
            if u.id not in mts_cover:
                errors.append(f"{u.id} has no manual test scenario (MTS)")
    model = {"reqs": reqs, "ucs": ucs, "tests": tests, "mts_cover": mts_cover, "tasks_by_id": tasks_by_id,
             "adrs": adrs, "risks": risks, "mts": mts, "crs": crs, "fbs": fbs, "tasks": tasks}
    return errors, model


def write_matrix(phase: str, errors: list[str], model: dict) -> Path:
    ucs_by_req: dict[str, list[str]] = {}
    for u in model["ucs"]:
        for c in u.covers:
            ucs_by_req.setdefault(c, []).append(u.id)
    out = ["# Traceability matrix", "",
           f"Generated by `sdlc/tools/trace_check.py` (phase: `{phase}`). Do not edit by hand.", "",
           "## Requirements → use cases", "", "| Requirement | Title | Use cases | Status |", "|---|---|---|---|"]
    for r in model["reqs"]:
        out.append(f"| {r.id} | {r.title} | {', '.join(sorted(ucs_by_req.get(r.id, []))) or '—'} | {r.attrs.get('Status', '')} |")
    out += ["", "## Use cases → tests and manual scenarios", "",
            "| Use case | Title | Covers | Tasks | Automated tests | Manual scenarios |", "|---|---|---|---|---|---|"]
    for u in model["ucs"]:
        tasks = ", ".join(sorted(model["tasks_by_id"].get(u.id, []))) or "—"
        tests = "<br>".join(sorted(model["tests"].get(u.id, []))) or "—"
        manual = ", ".join(sorted(model["mts_cover"].get(u.id, []))) or "—"
        out.append(f"| {u.id} | {u.title} | {', '.join(sorted(u.covers))} | {tasks} | {tests} | {manual} |")
    out += ["", "## Open issues", ""] + ([f"- {e}" for e in errors] or ["None."]) + [""]
    target = DOCS / "traceability.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out), encoding="utf-8")
    return target


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phase", choices=PHASES, help="override phase from .sdlc/state.json")
    ap.add_argument("--write", action="store_true", help="regenerate docs/traceability.md")
    ap.add_argument("--final", action="store_true", help="every live UC needs a test (phase exit, gates)")
    ap.add_argument("--require", default="", help="text with UC IDs that must have tests (PR branch and title)")
    args = ap.parse_args()
    phase = current_phase(args.phase)
    require = {f"UC-{m[0] or m[1]}" for m in UC_IN_TEST.findall(args.require)}
    errors, model = check(phase, args.final, require)
    if args.write and PHASES.index(phase) >= PHASES.index("requirements"):
        print(f"wrote {rel(write_matrix(phase, errors, model))}")
    if errors:
        print(f"traceability: {len(errors)} problem(s) for phase '{phase}':")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)
    print(f"traceability ok for phase '{phase}' "
          f"({len(model['reqs'])} requirements, {len(model['ucs'])} use cases)")


if __name__ == "__main__":
    main()
