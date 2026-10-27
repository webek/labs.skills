"""Tests for sdlc/tools/run_capture.py (captured runs, TASK-299)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "sdlc" / "tools"))

import run_capture  # noqa: E402

TOOLS = ("run_capture.py", "paths.py")


class ParseTests(unittest.TestCase):
    def test_no_counters_without_a_known_summary(self) -> None:
        for text in ("", "hello ok\n2 errors avoided\n", "Test Suites: 1 passed, 1 total"):
            with self.subTest(text.strip() or "<empty>"):
                self.assertIsNone(run_capture.parse_counters(text))

    def test_counters_for_known_frameworks(self) -> None:
        cases = {
            "=== 2 failed, 10 passed, 1 skipped in 1.2s ===":
                {"parser": "pytest", "passed": 10, "failed": 2, "errors": 0, "skipped": 1, "total": 13},
            "=== 1 error, 12 passed, 3 warnings in 2.00s ===":
                {"parser": "pytest", "passed": 12, "failed": 0, "errors": 1, "skipped": 0, "total": 13},
            "Tests: 2 failed, 10 passed, 12 total":
                {"parser": "jest", "passed": 10, "failed": 2, "errors": 0, "skipped": 0, "total": 12},
            "Tests  2 failed | 10 passed (12)":
                {"parser": "vitest", "passed": 10, "failed": 2, "errors": 0, "skipped": 0, "total": 12},
            "12 passed, 1 skipped in 3.40s":  # pytest -q prints the summary without the banner
                {"parser": "pytest", "passed": 12, "failed": 0, "errors": 0, "skipped": 1, "total": 13},
            "Tests:       12 passed, 12 total":  # all green: no "failed" in the line
                {"parser": "jest", "passed": 12, "failed": 0, "errors": 0, "skipped": 0, "total": 12},
            " Tests  10 passed (10)":
                {"parser": "vitest", "passed": 10, "failed": 0, "errors": 0, "skipped": 0, "total": 10},
            "\x1b[1mTests:\x1b[22m 1 failed, 1 skipped, 2 passed, 4 total":
                {"parser": "jest", "passed": 2, "failed": 1, "errors": 0, "skipped": 1, "total": 4},
            "Test summary: total: 5, failed: 1, succeeded: 4, skipped: 0, duration: 1.2s":
                {"parser": "dotnet", "passed": 4, "failed": 1, "errors": 0, "skipped": 0, "total": 5},
            "Tests run: 12, Failures: 1, Errors: 2, Skipped: 3":
                {"parser": "maven", "passed": 6, "failed": 1, "errors": 2, "skipped": 3, "total": 12},
            "Failed! - Failed: 1, Passed: 10, Skipped: 2, Total: 13":
                {"parser": "dotnet", "passed": 10, "failed": 1, "errors": 0, "skipped": 2, "total": 13},
            "Ran 12 tests in 1.234s\n\nFAILED (failures=1, errors=2, skipped=3)":
                {"parser": "unittest", "passed": 6, "failed": 1, "errors": 2, "skipped": 3, "total": 12},
            "Ran 4 tests in 0.010s\n\nOK (skipped=1)":
                {"parser": "unittest", "passed": 3, "failed": 0, "errors": 0, "skipped": 1, "total": 4},
            "--- FAIL: TestA\n--- PASS: TestB\n--- PASS: TestC\n--- SKIP: TestD\nok  pkg\n":
                {"parser": "go", "passed": 2, "failed": 1, "errors": 0, "skipped": 1, "total": 4},
        }
        for text, expected in cases.items():
            with self.subTest(text.splitlines()[0]):
                self.assertEqual(run_capture.parse_counters(text), expected)

    def test_counters_sum_every_suite(self) -> None:
        text = ("Passed!  - Failed:     0, Passed:    10, Skipped:     0, Total:    10, Duration: 1 s - A.dll\n"
                "Failed!  - Failed:     2, Passed:     3, Skipped:     1, Total:     6, Duration: 1 s - B.dll\n"
                "[INFO] Tests run: 4, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.1 s - in a.T\n"
                "[INFO] Tests run: 4, Failures: 0, Errors: 0, Skipped: 0\n"
                "Tests:       1 failed, 7 passed, 8 total\n")
        self.assertEqual(run_capture.parse_counters(text),
                         {"parser": "dotnet+maven+jest", "passed": 24, "failed": 3, "errors": 0,
                          "skipped": 1, "total": 28})

    def test_excerpt_is_capped_clipped_and_numbered(self) -> None:
        lines = [f"error: boom {i} {'x' * 300}" for i in range(30)]
        excerpt = run_capture.excerpt_errors(lines)
        self.assertEqual(len(excerpt), run_capture.MAX_EXCERPT_LINES)
        self.assertEqual(excerpt[0], "L1: " + f"error: boom 0 {'x' * 300}"[:run_capture.MAX_LINE_CHARS])
        self.assertTrue(all(e.startswith("L") for e in excerpt))

    def test_failure_headers_win_over_generic_error_lines(self) -> None:
        lines = [f"[tool] step {i} ended: error (retry)" for i in range(40)]
        lines += ["ERROR: test_x (pkg.T.test_x)", "  ● Suite › renders", "  Failed Api.T.Get [12 ms]",
                  "a.cs(3,1): error CS1002: ; expected"]
        excerpt = run_capture.excerpt_errors(lines)
        self.assertEqual(len(excerpt), run_capture.MAX_EXCERPT_LINES)
        self.assertEqual(excerpt[-4:], ["L41: ERROR: test_x (pkg.T.test_x)", "L42: ● Suite › renders",
                                        "L43: Failed Api.T.Get [12 ms]", "L44: a.cs(3,1): error CS1002: ; expected"])
        self.assertEqual(excerpt[0], "L1: [tool] step 0 ended: error (retry)")  # leftover slots, in log order

    def test_tail_takes_the_last_lines(self) -> None:
        lines = [f"line {i}" for i in range(30)]
        tail = run_capture.summary_tail(lines)
        self.assertEqual(tail, [f"line {i}" for i in range(18, 30)])


class CaptureRepo(unittest.TestCase):
    """The tool resolves the main checkout from its own place, so each test works in a temporary tree."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="run_capture_"))
        (self.root / "sdlc" / "tools").mkdir(parents=True)
        for name in TOOLS:
            shutil.copyfile(REPO / "sdlc" / "tools" / name, self.root / "sdlc" / "tools" / name)
        self.runs = self.root / ".sdlc" / "runs"
        self.latest = self.runs / "latest"

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def capture(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.root / "sdlc" / "tools" / "run_capture.py"), *args],
                              capture_output=True, text=True, encoding="utf-8", cwd=self.root, timeout=120)

    def record(self, label: str) -> dict:
        return json.loads((self.latest / f"{label}.json").read_text(encoding="utf-8"))

    def n_records(self, label: str) -> int:
        own = re.compile(rf"^{label}-\d{{8}}T\d{{6}}(?:-\d+)?\.json$")
        return len([p for p in self.runs.glob("*.json") if own.match(p.name)])

    def test_success_writes_status_and_log(self) -> None:
        p = self.capture("--id", "test", "--", sys.executable, "-c", "print('hello ok')")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(len(p.stdout.strip().splitlines()), 2)
        rec = self.record("test")
        self.assertEqual((rec["status"], rec["success"], rec["exit"]), ("ok", True, 0))
        self.assertIsNone(rec["tests"])
        self.assertEqual((rec["kind"], rec["label"]), ("capture", "test"))
        self.assertIn("hello ok", (self.latest / "test.log").read_text(encoding="utf-8"))
        # the record and the printed line point at this run's own files, which a parallel run cannot replace
        own = self.runs / f"{rec['id']}.json"
        self.assertEqual(rec["result_file"], str(own))
        self.assertEqual(rec["log"], str(own.with_suffix(".log")))
        self.assertIn(str(own), p.stdout)
        self.assertEqual(json.loads(own.read_text(encoding="utf-8")), rec)

    def test_success_has_no_excerpt_and_failure_numbers_log_lines(self) -> None:
        code = "print('ERROR logged by a passing test')"
        self.capture("--id", "test", "--", sys.executable, "-c", code)
        self.assertEqual(self.record("test")["error_excerpt"], [])
        code = ("import sys; sys.stdout.write('a\\rb\\rc\\n' * 3 + 'error: boom\\n'); sys.exit(1)")
        self.capture("--id", "test", "--", sys.executable, "-c", code)
        self.assertEqual(self.record("test")["error_excerpt"], ["L4: error: boom"])

    def test_failure_reports_excerpt_without_console_flood(self) -> None:
        code = "import sys; print('before'); print('error: boom'); print('after'); sys.exit(3)"
        p = self.capture("--id", "test", "--", sys.executable, "-c", code)
        self.assertEqual(p.returncode, 3)
        self.assertLess(len(p.stdout) + len(p.stderr), 500)
        rec = self.record("test")
        self.assertEqual((rec["status"], rec["success"], rec["exit"]), ("error", False, 3))
        self.assertTrue(any("error: boom" in line for line in rec["error_excerpt"]))
        self.assertIn("after", rec["summary_tail"])

    def test_pytest_counters(self) -> None:
        code = "print('=== 2 failed, 10 passed, 1 skipped, 3 warnings in 1.2s ===')"
        p = self.capture("--id", "test", "--", sys.executable, "-c", code)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.record("test")["tests"],
                         {"parser": "pytest", "passed": 10, "failed": 2, "errors": 0,
                          "skipped": 1, "total": 13})

    def test_timeout_kills_and_reports(self) -> None:
        p = self.capture("--id", "test", "--timeout", "1", "--", sys.executable, "-c",
                         "import time; time.sleep(60)")
        self.assertEqual(p.returncode, 124)
        rec = self.record("test")
        self.assertEqual((rec["status"], rec["timeout"]), ("timeout", True))
        self.assertLess(rec["duration_ms"], 30000)

    def test_start_failure(self) -> None:
        p = self.capture("--id", "test", "--", "definitely-not-a-command-xyz", "--version")
        self.assertEqual(p.returncode, 127)
        rec = self.record("test")
        self.assertEqual((rec["status"], rec["success"]), ("error", False))
        self.assertIn("program not found", rec["reason"])

    def test_latest_is_replaced_and_history_kept(self) -> None:
        self.capture("--id", "test", "--", sys.executable, "-c", "print('first')")
        self.capture("--id", "test", "--", sys.executable, "-c", "print('second')")
        rec = self.record("test")
        self.assertEqual((rec["status"], rec["success"]), ("ok", True))
        self.assertIn("second", (self.latest / "test.log").read_text(encoding="utf-8"))
        self.assertEqual(self.n_records("test"), 2)

    def test_keep_trims_only_this_labels_history(self) -> None:
        for _ in range(3):
            self.capture("--id", "test", "--keep", "2", "--", sys.executable, "-c", "print('x')")
        self.capture("--id", "test-2", "--", sys.executable, "-c", "print('other label')")
        self.assertEqual(self.n_records("test"), 2)  # 'test-2' is a different label
        self.assertEqual(self.n_records("test-2"), 1)
        # a runner record whose task id happens to match a label is never touched
        foreign = self.runs / "TASK-2-20260101T000000.json"
        foreign.write_text(json.dumps({"id": "TASK-2-20260101T000000", "task": "TASK-2",
                                        "status": "ok"}), encoding="utf-8")
        for _ in range(2):
            self.capture("--id", "TASK-2", "--keep", "1", "--", sys.executable, "-c", "print('x')")
        self.assertTrue(foreign.exists())
        self.assertEqual(self.n_records("TASK-2"), 2)  # the foreign one + our 1

    def test_bad_id_and_missing_command_are_rejected(self) -> None:
        p = self.capture("--id", "../evil", "--", sys.executable, "-c", "print('x')")
        self.assertEqual(p.returncode, 2)
        p = self.capture("--id", "test", "--")
        self.assertEqual(p.returncode, 2)
        self.assertFalse((self.latest / "test.json").exists())


if __name__ == "__main__":
    unittest.main()
