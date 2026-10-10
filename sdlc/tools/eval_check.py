#!/usr/bin/env python3
"""Score a factory evaluation run (sdlc/eval/README.md) - stdlib only.

  eval_check.py <project-dir> [--until ux]

Checks, for every phase up to --until: the project reached it, its documents exist and are not
empty, the trace check of that project passes for the phase, and (ux) the G1 report exists and
every use case with a UI has a prototype screen (`data-uc`). Exit 1 when anything fails.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PHASES = ["intake", "discovery", "requirements", "use-cases", "architecture", "ux"]
DOCS = {
    "discovery": ["docs/00-discovery/brief.md", "docs/00-discovery/interview.md"],
    "requirements": ["docs/01-requirements/requirements.md", "docs/01-requirements/glossary.md",
                     "docs/01-requirements/data-inventory.md"],
    "use-cases": ["docs/02-use-cases/index.md"],
    "architecture": ["docs/03-architecture/arc42.md", "docs/03-architecture/tech-selection.md",
                     "docs/03-architecture/threat-model.md", "docs/03-architecture/cost-estimate.md"],
    "ux": ["docs/04-ux/ux-spec.md", "docs/04-ux/prototype/index.html", "docs/gates/G1-report.md"],
}


def check(project: Path, until: str) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []
    try:
        state = json.loads((project / ".sdlc" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [("project state", False, ".sdlc/state.json missing or unreadable")]
    phase = state.get("phase", "intake")
    target = PHASES.index(until)
    reached = phase not in PHASES or PHASES.index(phase) >= target
    results.append(("phase reached", reached, f"project is in '{phase}', expected at least '{until}'"))
    for name in PHASES[1:target + 1]:
        for doc in DOCS.get(name, []):
            path = project / doc
            ok = path.is_file() and path.stat().st_size > 200
            results.append((f"{name}: {doc}", ok, "missing or nearly empty"))
        p = subprocess.run([sys.executable, str(project / "sdlc" / "tools" / "trace_check.py"), "--phase", name],
                           cwd=project, capture_output=True, text=True, check=False)
        results.append((f"{name}: trace check", p.returncode == 0, p.stdout.strip().splitlines()[-1] if p.stdout else ""))
    if until == "ux":
        ucs = sorted((project / "docs" / "02-use-cases").glob("UC-*.md"))
        screens = set()
        for html in (project / "docs" / "04-ux" / "prototype").rglob("*.html"):
            screens |= set(re.findall(r'data-uc="(UC-\d{3})"', html.read_text(encoding="utf-8", errors="ignore")))
        ui_ucs = [u for u in ucs if not re.search(r"(?im)^#+\s*(API notes|No UI)", u.read_text(encoding="utf-8"))]
        missing = [u.name[:6] for u in ui_ucs if u.name[:6] not in screens]
        results.append(("ux: every UI use case has a screen", not missing, f"no screen for {', '.join(missing)}"))
        gate = state.get("gates", {}).get("G1", {}).get("status")
        results.append(("ux: G1 waiting for a decision", gate == "pending", f"G1 is '{gate}'"))
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", type=Path)
    ap.add_argument("--until", choices=PHASES[1:], default="ux")
    a = ap.parse_args()
    results = check(a.project.resolve(), a.until)
    failed = [r for r in results if not r[1]]
    for name, ok, detail in results:
        print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"  ({detail})"))
    print(f"eval: {len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
