"""autopilot.py: the limits of a round and what the next round is for."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autopilot  # noqa: E402


def stand_in(beat: Path) -> str:
    """Code of a harness whose child writes to the file ten times a second for 30 s."""
    child = f"import time\nfor i in range(300):\n open({str(beat)!r}, 'w').write(str(i)); time.sleep(0.1)"
    return f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"


class RoundLimitTests(unittest.TestCase):
    def assert_stopped(self, beat: Path) -> None:
        time.sleep(1)
        last = beat.read_text()
        time.sleep(1)
        self.assertEqual(beat.read_text(), last)  # the child does not run on

    def test_a_hung_round_is_killed_with_its_children(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            beat = Path(tmp) / "beat"
            started = time.monotonic()
            out, err, code = autopilot.run_round([sys.executable, "-c", stand_in(beat)], {}, 8)
            self.assertLess(time.monotonic() - started, 40)
            self.assertEqual((out, code), ("", 124))
            self.assertIn("round_timeout_minutes", err)
            self.assertNotRegex(err, r"\d")  # 402 would read as a billing error, 429 as a usage limit
            self.assert_stopped(beat)

    @unittest.skipIf(os.name == "nt", "Windows ends all programs of a closed console")
    def test_a_closed_terminal_ends_the_harness_too(self) -> None:
        for sig in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(sig=sig), tempfile.TemporaryDirectory() as tmp:
                beat = Path(tmp) / "beat"
                code = (f"import signal, sys; sys.path.insert(0, {str(Path(autopilot.__file__).parent)!r}); "
                        "import autopilot; signal.signal(signal.SIGHUP, signal.SIG_DFL); autopilot.stop_on_signals(); "
                        f"autopilot.run_round([sys.executable, '-c', {stand_in(beat)!r}], {{}}, 60)")
                p = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.DEVNULL)
                for _ in range(200):
                    if beat.exists():
                        break
                    time.sleep(0.1)
                p.send_signal(sig)
                p.send_signal(signal.SIGTERM)  # a second signal does not interrupt the clean-up
                p.wait(timeout=20)
                self.assert_stopped(beat)

    @unittest.skipIf(os.name == "nt", "no SIGHUP on Windows")
    def test_only_the_first_signal_counts_and_nohup_stays_in_force(self) -> None:
        for sig in (signal.SIGHUP, signal.SIGTERM):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        autopilot.stop_on_signals()
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        with self.assertRaises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGTERM)
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_IGN)  # the clean-up is not interrupted

    def test_a_child_that_holds_the_output_open_does_not_hold_the_round(self) -> None:
        parent = ("import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)']); "
                  "print('result')")
        started = time.monotonic()
        out, _, code = autopilot.run_round([sys.executable, "-c", parent], {}, 60)
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual((out.strip(), code), ("result", 0))

    def test_a_normal_round_returns_its_output(self) -> None:
        code = "import os, sys; print(os.environ['X'], os.environ['SDLC_INTENT']); sys.exit(3)"
        out, _, exit_code = autopilot.run_round([sys.executable, "-c", code], {"X": "1"}, 60)
        self.assertEqual((out.strip(), exit_code), ("1 off", 3))

    def test_limits_come_from_the_configuration(self) -> None:
        self.assertEqual(autopilot.round_limits({}), autopilot.LIMITS)
        self.assertEqual(autopilot.round_limits({"autopilot": {"wait_people_hours": 0.5}})["wait_people_hours"], 0.5)
        for own, message in (({"rounds": 1}, "autopilot.rounds is unknown"),
                             ({"wait_people_hours": 0}, "wait_people_hours must be a number above 0"),
                             ({"round_timeout_minutes": float("nan")}, "minutes must be a number above 0"),
                             ({"round_timeout_minutes": float("inf")}, "at most 10000"),
                             ([], "autopilot must be an object"), (None, "autopilot must be an object"),
                             ({"max_failed_rounds": True}, "max_failed_rounds must be a number above 0"),
                             ({"max_failed_rounds": "3"}, "max_failed_rounds must be a number above 0")):
            with self.assertRaisesRegex(ValueError, message):
                autopilot.round_limits({"autopilot": own})
        self.assertEqual(autopilot.round_limits(autopilot.load_config()), autopilot.LIMITS)  # the shipped file

    def test_a_round_at_its_own_limit_is_not_an_error(self) -> None:
        def parse(subtype: str) -> dict:
            line = json.dumps({"type": "result", "subtype": subtype, "is_error": True, "session_id": "s1"})
            return autopilot.parse_output("json-result", line, "", 1)
        for subtype in ("error_max_turns", "error_max_budget_usd"):
            result = parse(subtype)
            self.assertEqual((result["is_error"], result["session"]), (False, "s1"))
            self.assertIn(subtype, result["text"])
        self.assertTrue(parse("error_during_execution")["is_error"])


def pr(number: int, state: str = "OPEN", conclusion: str = "", decision: str = "", review: str = "SUCCESS") -> dict:
    checks = [{"name": "factory", "conclusion": conclusion, "status": "COMPLETED" if conclusion else "IN_PROGRESS"}]
    return {"number": number, "state": state, "headRefName": f"feature/TASK-{number}-x", "headRefOid": "a1",
            "reviewDecision": decision,
            "statusCheckRollup": checks + ([{"context": "sdlc/review", "state": review}] if review else [])}


class NextStepTests(unittest.TestCase):
    held_specs = staticmethod(autopilot.held_specs)  # the real one; setUp replaces it

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tasks: list[dict] = []
        self.waiting: list[dict] = []
        self.state = {"mode": "auto", "phase": "implementation", "phases": {}, "gates": {
            "G1": {"status": "approved"}, "G2": {"status": "pending"}, "G3": {"status": "pending"}}}
        for target, name, value in (
                (autopilot.stop_check, "read_tasks", lambda root: self.tasks),
                (autopilot.stop_check, "TREE", self.root),
                (autopilot, "project_state", lambda: self.state),
                (autopilot.questions, "pending", lambda root: []),
                (autopilot.questions, "collect", lambda root: self.waiting),
                (autopilot, "held_specs", lambda: {"TASK-9"})):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def task(self, task_id: str, status: str, *labels: str) -> dict:
        return {"id": task_id, "status": status, "labels": ["phase:implementation", *labels]}

    def spec(self, task_id: str) -> None:
        (self.root / "tasks").mkdir(exist_ok=True)
        (self.root / "tasks" / f"{task_id}.yaml").write_text("id: x\n", encoding="utf-8")

    def test_specs_nobody_implemented_are_work(self) -> None:
        self.spec("TASK-1")
        for status in ("To Do", "In Progress"):
            self.tasks = [self.task("TASK-1", status)]
            self.assertEqual(autopilot.next_step(), "tasks", status)

    def test_only_pull_requests_left(self) -> None:
        self.tasks = [self.task("TASK-1", "In Review", "blocked"), self.task("TASK-9", "To Do")]
        self.assertEqual(autopilot.next_step(), "review")  # TASK-9 depends on TASK-1
        self.tasks = [self.task("TASK-9", "To Do")]
        self.assertEqual(autopilot.next_step(), "tasks")  # nothing in review: a session has to sort it out
        self.waiting = [{"id": "Q-001"}]
        self.assertEqual(autopilot.next_step(), "people")  # the answer comes first

    def test_a_pull_request_that_needs_a_decision_waits_for_people(self) -> None:
        self.tasks = [self.task("TASK-1", "In Review", "needs-decision")]
        self.waiting = [{"id": "Q-001"}]
        self.assertEqual(autopilot.next_step(), "people")
        self.tasks.append(self.task("TASK-2", "In Review"))
        self.assertEqual(autopilot.next_step(), "review")
        self.assertEqual(autopilot.in_review(self.state), ["TASK-2"])

    def test_people_and_the_end(self) -> None:
        self.assertEqual(autopilot.next_step(), "done")
        self.waiting = [{"id": "Q-001"}]
        self.assertEqual(autopilot.next_step(), "people")
        self.tasks = [self.task("TASK-1", "To Do")]
        self.assertEqual(autopilot.next_step(), "tasks")  # work that does not depend on the question goes on
        self.state["mode"] = "supervised"
        self.assertEqual(autopilot.next_step(), "people")

    def test_a_ready_gate_waits_for_people_before_open_tasks(self) -> None:
        self.state["phase"] = "acceptance"
        self.tasks = [{**self.task("TASK-1", "To Do"), "labels": ["phase:acceptance"]}]
        self.assertEqual(autopilot.next_step(), "tasks")
        (self.root / "docs" / "gates").mkdir(parents=True)
        (self.root / "docs" / "gates" / "G2-report.md").write_text("# G2", encoding="utf-8")
        self.assertEqual(autopilot.next_step(), "people")

    def wait(self, *answers: list[dict], seconds: float = 3600) -> tuple[bool, int]:
        queue, sleeps = list(answers), []
        with mock.patch.object(autopilot, "my_pull_requests", lambda: queue.pop(0) if len(queue) > 1 else queue[0]), \
                mock.patch.object(autopilot.time, "sleep", sleeps.append):
            return autopilot.wait_for_review(["TASK-1", "TASK-2"], seconds), len(sleeps)

    def test_wait_ends_when_a_pull_request_changes(self) -> None:
        self.assertEqual(self.wait([pr(1)], [pr(1)], [], [pr(1, "MERGED")]), (True, 3))  # []: gh failed once
        self.assertEqual(self.wait([pr(1), pr(2)], [pr(1), pr(2, conclusion="FAILURE")]), (True, 1))
        self.assertEqual(self.wait([pr(1)], [pr(1, decision="CHANGES_REQUESTED")]), (True, 1))
        self.assertEqual(self.wait([pr(1, "MERGED"), pr(2, conclusion="FAILURE")]), (True, 0))  # nothing to wait for
        self.assertEqual(self.wait([pr(1, conclusion="SUCCESS")], seconds=-1), (False, 0))
        self.assertEqual(self.wait([pr(1), pr(12, conclusion="FAILURE")], seconds=-1), (False, 0))  # TASK-12: not ours

    def test_no_task_in_review_ends_the_wait(self) -> None:
        with mock.patch.object(autopilot, "my_pull_requests", lambda: [pr(1)]):
            self.assertTrue(autopilot.wait_for_review([], -1))

    def test_a_pull_request_without_a_review_needs_a_round(self) -> None:
        for review in ("", "PENDING", "FAILURE"):  # solo: a required check; team: the subagent reviews first as well
            for decision in ("", "REVIEW_REQUIRED"):
                self.assertEqual(self.wait([pr(1), pr(2, decision=decision, review=review)]), (True, 0), review)
        self.assertEqual(self.wait([pr(1, decision="REVIEW_REQUIRED")], seconds=-1), (False, 0))  # a person's turn
        self.assertIn("sdlc/review", autopilot.RESUME["review"])

    def test_held_specs(self) -> None:
        import spec
        rows = [{"id": f"TASK-{n}", "running": n == 1, "deps_done": n != 2} for n in (1, 2, 3)]
        with mock.patch.object(spec, "overview", lambda: rows):
            self.assertEqual(self.held_specs(), {"TASK-1", "TASK-2"})

    def test_progress_is_more_than_a_commit(self) -> None:
        prs, events_ = [pr(1)], [{"type": "note"}]
        import events
        with mock.patch.object(autopilot, "my_pull_requests", lambda: prs), \
                mock.patch.object(autopilot, "output_of", lambda *cmd: "c1"), \
                mock.patch.object(events, "read_events", lambda: events_):
            marks = [autopilot.progress_mark()]
            events_.append({"type": "session.start"})
            self.assertEqual(autopilot.progress_mark(), marks[0])  # a round that only talks is no progress
            for change in (lambda: prs.append(pr(2)), lambda: prs[1].update(statusCheckRollup=[]),
                           lambda: prs[0].update(state="MERGED"),
                           lambda: self.tasks.append(self.task("TASK-1", "To Do")),
                           lambda: self.tasks[0].update(status="In Review"), lambda: self.spec("TASK-2"),
                           lambda: self.state.update(phase="verification"),
                           lambda: events_.append({"type": "task.done"})):
                change()
                marks.append(autopilot.progress_mark())
        self.assertEqual(len(set(marks)), 9)


if __name__ == "__main__":
    unittest.main()
