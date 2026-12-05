"""Runner label of the workflows (sdlc/standards/self-hosted-runner.md, "The variable SDLC_RUNS_ON").

Every Linux job in .github/workflows takes its runner label from the variable SDLC_RUNS_ON, so a project moves all
its CI to a self-hosted runner by setting one variable and without editing a workflow. The factory check runs this
test in every project, so it also reads the workflows the project adds (ci.yml, build-release.yml, ...).
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
RUNS_ON = "runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}"
LINE = re.compile(r"^\s*runs-on:\s*(?P<value>.*?)(?:\s+#.*)?\s*$")


def runs_on_errors(name: str, text: str) -> list[str]:
    """One message per runs-on line that names an ubuntu label in another form than RUNS_ON."""
    errors = []
    for number, line in enumerate(text.splitlines(), 1):
        m = LINE.match(line)
        if m and "ubuntu" in m["value"].lower() and f"runs-on: {m['value']}" != RUNS_ON:
            errors.append(f"{name}:{number}: write `{RUNS_ON}` instead of `{line.strip()}` "
                          "(sdlc/standards/self-hosted-runner.md)")
    return errors


class RunsOnTests(unittest.TestCase):
    def test_rule(self) -> None:
        accepted = ["runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}",
                    "runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}  # one switch for all CI",
                    "runs-on: macos-latest", "runs-on: windows-2025", "runs-on: ${{ matrix.os }}",
                    "runs-on: [self-hosted, linux]", "# runs-on: ubuntu-latest", 'run: echo "runs-on: ubuntu-latest"']
        refused = ["runs-on: ubuntu-latest", "runs-on: ubuntu-24.04  # pinned", "runs-on: [ubuntu-latest]",
                   'runs-on: "ubuntu-latest"', "runs-on: Ubuntu-Latest",
                   "runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-24.04' }}",
                   "runs-on: ${{ matrix.os || 'ubuntu-latest' }}",
                   "runs-on: \"${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}\""]
        for line in accepted:
            self.assertEqual(runs_on_errors("ci.yml", f"jobs:\n  build:\n    {line}\n"), [], line)
        for line in refused:
            errors = runs_on_errors("ci.yml", f"jobs:\n  build:\n    {line}\n")
            self.assertEqual(len(errors), 1, line)
            self.assertTrue(errors[0].startswith(f"ci.yml:3: write `{RUNS_ON}` instead of `{line}`"), errors[0])

    def test_workflows_of_this_repository(self) -> None:
        folder = REPO / ".github" / "workflows"
        files = sorted(p for p in folder.glob("*") if p.suffix in (".yml", ".yaml"))
        errors = []
        for p in files:
            errors += runs_on_errors(f".github/workflows/{p.name}", p.read_text(encoding="utf-8"))
        self.assertEqual(errors, [], "\n" + "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
