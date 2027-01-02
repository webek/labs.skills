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
CACHES = ("check_raw", "shell_line", "path_forms", "missing_folder", "tool_only", "holding_checkout")
LINEAR = 3  # growth() below this is linear time: it is about 1 for linear time and 8 for quadratic time


def cpu(check, cmd: str, times: int = 1) -> float:
    """CPU seconds of this thread for `times` calls of check(cmd) in a row, the guard's caches cleared before each."""
    import guard_command
    start = time.thread_time()
    for _ in range(times):
        for name in CACHES:
            getattr(guard_command, name).cache_clear()
        check(cmd)
    return time.thread_time() - start


def growth(check, make, count: int = 2000) -> float:
    """The time of one check of make(count) over the time of eight checks of make(count // 8), which are as much
    text: about 1 when the time grows with the length, 8 when it grows with its square. The eight and the one are
    timed one behind the other, so load on the machine slows both alike. Two such pairs are timed, and a third one
    when only one of them is below LINEAR; the middle value counts (of two, the larger). Eight checks count as
    0.05 s at least: the clock of Windows has steps of 0.016 s."""
    small, large = make(count // 8), make(count)

    def pair() -> float:
        eight = max(cpu(check, small, 8), 0.05)
        return cpu(check, large) / eight
    ratios = [pair(), pair()]
    if min(ratios) < LINEAR <= max(ratios):
        ratios.append(pair())
    return sorted(ratios)[1]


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
        """CPU time, caches cleared. A check of 250 write targets stays far below BUDGET_SECONDS, the time after
        which the watchdog refuses. One check of 2000 costs less than LINEAR times eight checks of 250 (growth():
        about 1 for linear time, 8 for quadratic time). Before TASK-490 the two sizes were timed apart, so load that
        came between them failed the test."""
        import guard_command
        (self.root / ".git").mkdir()
        (self.root / "docs").mkdir()

        def check(cmd: str) -> None:
            self.assertIsNone(guard_command.check_command(cmd, str(self.root)), cmd[:30])

        def words(prefix: str, count: int) -> str:
            return " ".join(f"docs/{prefix}{i}.txt" for i in range(count))

        families = {"redirects": lambda n: "; ".join(f"echo x > docs/r{i}.txt" for i in range(n)),
                    "tee": lambda n: "tee " + words("t", n),
                    "sed": lambda n: "sed -i s/a/b/ " + words("s", n)}
        for name, make in families.items():
            self.assertLess(cpu(check, make(250)), guard_command.BUDGET_SECONDS, name)
            self.assertLess(growth(check, make), LINEAR, name)
        for cmd in ["gh api repos/o/r/issues " + " ".join(f"-f k{i}=v" for i in range(5000)),
                    "gh " + "-x y " * 5000 + "pr view", "npm " + "-x " * 5000 + "zzz",
                    "yarn " + "--x npm " * 5000 + "zzz", " ".join(f"A{i}=1" for i in range(5000)) + " ls",
                    "curl " + "-sS " * 5000 + "https://api.github.com/zen", "git " + "-c a.b=c " * 2000 + "status",
                    "python -c \"" + "x = open(a) ; " * 5000 + "\""]:
            self.assertLess(min(cpu(check, cmd) for _ in range(3)), guard_command.BUDGET_SECONDS / 2, cmd[:30])
