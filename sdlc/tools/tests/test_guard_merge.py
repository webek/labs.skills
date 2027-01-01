"""Acceptance of the guard merge (TASK-412..417, TASK-486): every decision the project's guard tests asserted is in
the case files, each with the template's answer, and the rules of the merge stay inside the guard's time budget."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tools import ToolTestCase  # noqa: E402  (test_tools puts REPO/sdlc/tools first on sys.path)

CASES = Path(__file__).resolve().parent / "guard_cases"
# The ledger of the project's guard tests: these files and no others, each with the number of commands in its
# groups with "from" (the project's test). A case file that is not named here is not read by this test, whatever
# keys its groups have. Name a file here only when it records rows of the project's tests; a new one is called
# <task>-project-guard.json, and the test fails for a file of that ending that is not named here. The sum of the
# numbers is the count of decisions that sdlc/GUARD-HANDOVER.md names.
PROJECT_ROWS = {"TASK-412.json": 77, "TASK-413.json": 74, "TASK-414.json": 43, "TASK-415.json": 19,
                "TASK-416.json": 19, "TASK-417-project-guard.json": 997, "TASK-486-project-guard.json": 24}
KEPT = {"allow": 65, "refuse": 11}  # the project expected this answer, the template keeps the other one


class GuardMergeTests(ToolTestCase):
    def test_every_project_row_is_in_a_case_file(self) -> None:
        rows, kept = {}, {"allow": 0, "refuse": 0}
        for path in CASES.glob("*-project-guard.json"):
            self.assertIn(path.name, PROJECT_ROWS, "a file of the project's tests that PROJECT_ROWS does not name")
        for name in PROJECT_ROWS:
            for group in json.loads((CASES / name).read_text(encoding="utf-8"))["groups"]:
                if "from" in group:
                    rows[name] = rows.get(name, 0) + len(group["commands"])
                if "project" in group:
                    self.assertNotEqual(group["project"], group["want"], group["from"])
                    self.assertTrue(group.get("why"), group["from"])
                    kept[group["project"]] += len(group["commands"])
        self.assertEqual(rows, PROJECT_ROWS)
        self.assertEqual(kept, KEPT)

    def test_the_rules_of_the_merge_stay_in_time(self) -> None:
        """CPU time of one check, caches cleared, the least of three tries. 250 write targets stay far below
        BUDGET_SECONDS, the time after which the watchdog refuses, and 2000 cost less than 24 times as much: linear
        is 8 times, quadratic 64. Under full load a check took up to four times as long and the ratio was 5 to 12."""
        import guard_command
        (self.root / ".git").mkdir()
        (self.root / "docs").mkdir()

        def cpu(cmd: str) -> float:
            best = 99.0
            for _ in range(3):
                for name in ("check_raw", "shell_line", "path_forms", "missing_folder", "tool_only",
                             "holding_checkout"):
                    getattr(guard_command, name).cache_clear()
                start = time.thread_time()
                self.assertIsNone(guard_command.check_command(cmd, str(self.root)), cmd[:30])
                best = min(best, time.thread_time() - start)
            return best

        def words(prefix: str, count: int) -> str:
            return " ".join(f"docs/{prefix}{i}.txt" for i in range(count))

        families = {"redirects": lambda n: "; ".join(f"echo x > docs/r{i}.txt" for i in range(n)),
                    "tee": lambda n: "tee " + words("t", n),
                    "sed": lambda n: "sed -i s/a/b/ " + words("s", n)}
        for name, make in families.items():
            small, large = cpu(make(250)), cpu(make(2000))
            self.assertLess(small, guard_command.BUDGET_SECONDS, name)
            self.assertLess(large, 24 * max(small, 0.05), name)
        for cmd in ["gh api repos/o/r/issues " + " ".join(f"-f k{i}=v" for i in range(5000)),
                    "gh " + "-x y " * 5000 + "pr view", "npm " + "-x " * 5000 + "zzz",
                    "yarn " + "--x npm " * 5000 + "zzz", " ".join(f"A{i}=1" for i in range(5000)) + " ls",
                    "curl " + "-sS " * 5000 + "https://api.github.com/zen", "git " + "-c a.b=c " * 2000 + "status",
                    "python -c \"" + "x = open(a) ; " * 5000 + "\""]:
            self.assertLess(cpu(cmd), guard_command.BUDGET_SECONDS / 2, cmd[:30])
