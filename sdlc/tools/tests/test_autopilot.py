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
from collections.abc import Callable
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
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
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
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        autopilot.stop_on_signals()
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        with self.assertRaises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGTERM)
        self.assertNotEqual(signal.getsignal(signal.SIGTERM), signal.SIG_IGN)  # a switch races with a second signal
        signal.raise_signal(signal.SIGTERM)  # the second one does not interrupt the clean-up
        try:
            signal.raise_signal(signal.SIGINT)  # nor does Ctrl+C after it
        except KeyboardInterrupt:  # a failed test, not the end of the whole test run
            self.fail("Ctrl+C after another signal interrupts the clean-up")

    def test_ctrl_c_counts_once_like_the_other_signals(self) -> None:
        installed = {}
        with mock.patch.object(autopilot.signal, "signal", lambda sig, handler: installed.update({sig: handler})), \
                mock.patch.object(autopilot.signal, "getsignal", lambda sig: signal.SIG_DFL):
            autopilot.stop_on_signals()
        others = () if os.name == "nt" else (signal.SIGHUP, signal.SIGTERM)
        self.assertEqual(set(installed), {signal.SIGINT, *others})
        self.assertEqual(len(set(installed.values())), 1)  # one handler, so one flag for all of them
        with self.assertRaises(KeyboardInterrupt):
            installed[signal.SIGINT]()
        try:
            for handler in installed.values():
                handler()  # a later signal of any kind does not interrupt the clean-up
        except KeyboardInterrupt:
            self.fail("a later signal interrupts the clean-up")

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


def check(conclusion: str, started: str = "2026-12-23T16:49:08Z", name: str = "factory") -> dict:
    return {"__typename": "CheckRun", "name": name, "workflowName": "sdlc-checks", "conclusion": conclusion,
            "status": "COMPLETED" if conclusion else "QUEUED", "startedAt": started}


class RoundPromptTests(unittest.TestCase):
    def test_fresh_and_resumed_prompts(self) -> None:
        fresh = autopilot.round_prompt("phase", "/sdlc-factory continue", False)
        self.assertTrue(fresh.startswith("/sdlc-factory continue\n\nContinue the factory: the current phase has no"))
        self.assertTrue(fresh.endswith(autopilot.ONE_ITEM))
        self.assertEqual(autopilot.round_prompt("limit", "/sdlc-factory continue", True), autopilot.RESUME["limit"])

    def test_the_session_knows_that_autopilot_started_it(self) -> None:
        out = autopilot.run_round([sys.executable, "-c", "import os; print(os.environ['SDLC_AUTOPILOT'])"], {}, 60)[0]
        self.assertEqual(out.strip(), "1")
        self.assertIn("SDLC_AUTOPILOT", autopilot.SESSION_ENV)  # and cannot start autopilot itself


def pr(number: int, *checks: dict, conclusion: str = "", decision: str = "", review: str = "SUCCESS",
       mergeable: str = "MERGEABLE") -> dict:
    """One entry of `gh pr list --json`, with the fields that gh prints for a check run and a commit status."""
    status = {"__typename": "StatusContext", "context": "sdlc/review", "startedAt": "2026-12-23T17:05:26Z",
              "state": review}
    return {"number": number, "headRefName": f"feature/TASK-{number}-x", "headRefOid": "a1", "mergeable": mergeable,
            "reviewDecision": decision,
            "statusCheckRollup": [*(checks or [check(conclusion)]), *([status] if review else [])]}


class NextStepTests(unittest.TestCase):
    held_specs = staticmethod(autopilot.held_specs)  # the real one; setUp replaces it
    project_state = staticmethod(autopilot.project_state)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tasks: list[dict] = []
        self.waiting: list[dict] = []
        self.answers: list[dict] = []
        self.state = {"mode": "auto", "phase": "implementation", "phases": {}, "gates": {
            "G1": {"status": "approved"}, "G2": {"status": "pending"}, "G3": {"status": "pending"}}}
        for target, name, value in (
                (autopilot.stop_check, "read_tasks", lambda root: self.tasks),
                (autopilot.stop_check, "TREE", self.root), (autopilot, "SDLC_DIR", self.root),
                (autopilot, "project_state", lambda: self.state),
                (autopilot.questions, "pending", lambda root: self.answers),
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

    def test_the_phase_boundary(self) -> None:
        self.assertEqual(autopilot.next_step(), "phase")
        self.tasks = [{**self.task("TASK-8", "To Do", "blocked"), "labels": ["phase:discovery", "blocked"]}]
        self.assertEqual(autopilot.next_step(), "phase")  # a task of another phase holds nothing up
        self.tasks += [self.task("TASK-1", "To Do", "blocked"), self.task("TASK-2", "Done")]
        self.assertEqual(autopilot.next_step(), "blocked")
        self.assertEqual(autopilot.held_tasks(self.state), ["TASK-1"])
        self.tasks.append(self.task("TASK-9", "To Do"))  # depends on the blocked one
        self.assertEqual(autopilot.next_step(), "blocked")
        self.tasks.append(self.task("TASK-3", "To Do"))
        self.assertEqual(autopilot.next_step(), "tasks")
        self.tasks = [self.task("TASK-1", "In Review", "needs-decision")]  # and no open question to wait for
        self.assertEqual(autopilot.next_step(), "blocked")
        self.tasks = []
        self.state.update(phase="deployment", phases={"deployment": {"status": "done"}})
        self.assertEqual(autopilot.next_step(), "phase")  # G3 is not approved
        self.state["gates"]["G3"]["status"] = "approved-with-changes"
        self.assertEqual(autopilot.next_step(), "done")
        self.state["phases"]["deployment"]["status"] = "in-progress"
        self.assertEqual(autopilot.next_step(), "phase")  # approved, but not released yet
        self.state = {}
        self.assertEqual(autopilot.next_step(), "done")  # no project yet: intake needs a person

    def test_a_state_that_is_damaged_or_went_back_is_not_done(self) -> None:
        path = self.root / "state.json"
        released = {"phase": "deployment", "phases": {"deployment": {"status": "done"}},
                    "gates": {"G3": {"status": "approved"}}}
        with mock.patch.object(autopilot, "project_state", self.project_state), \
                mock.patch.object(autopilot.time, "sleep") as sleep:
            self.assertEqual(autopilot.next_step(), "done")  # no file: no project yet
            sleep.assert_not_called()  # and no second read
            for text in ('{"phase": "depl', "[]", "{}", '{"phase": "ux", "gates": ["G1"]}', '{"phase": "design"}',
                         '{"phase": ["ux"]}', '{"phase": 5}'):
                path.write_text(text, encoding="utf-8")
                self.assertEqual(autopilot.next_step(), "blocked", text)
            self.assertEqual(sleep.call_args_list, [mock.call(2)] * 3)  # 3 texts cannot be read: one reader each
            path.write_text('{"phase": "depl', encoding="utf-8")  # a tool is replacing the file
            sleep.side_effect = lambda seconds: path.write_text(json.dumps(released), encoding="utf-8")
            self.assertEqual(autopilot.next_step(), "done")  # the second read is good
            sleep.side_effect = None
            for change, step in (({}, "done"), ({"phase": "implementation"}, "phase"), ({"phases": None}, "blocked"),
                                 ({"phases": {"deployment": None}}, "blocked"), ({"gates": None}, "blocked"),
                                 ({"gates": {"G3": None}}, "blocked"), ({"gates": {"G3": "approved"}}, "blocked"),
                                 ({"phases": {"deployment": {}}}, "phase"), ({"gates": {"G3": {}}}, "phase")):
                path.write_text(json.dumps({**released, **change}), encoding="utf-8")
                self.assertEqual(autopilot.next_step(), step, change)
            self.assertEqual(self.project_state()["gates"], {"G3": {"status": "pending"}})  # an empty entry

    def test_one_read_of_the_state_decides(self) -> None:
        (self.root / "state.json").write_text("{}", encoding="utf-8")  # the file is there; the reads are these fakes
        self.tasks = [self.task("TASK-1", "To Do")]
        with mock.patch.object(autopilot, "project_state", side_effect=[{}, self.state, self.state]) as read:
            self.assertEqual(autopilot.next_step(), "blocked")  # a read that failed, good ones after it: not done
            self.assertEqual(read.call_count, 1)
        self.assertEqual(autopilot.next_step(), "tasks")
        self.state.update(mode="supervised", phase="acceptance")  # its gate package waits for a person
        (self.root / "docs" / "gates").mkdir(parents=True)
        (self.root / "docs" / "gates" / "G2-report.md").write_text("# G2", encoding="utf-8")
        with mock.patch.object(autopilot, "project_state", side_effect=[self.state, {}, {}]) as read:
            self.assertEqual(autopilot.next_step(), "people")  # a good read, failed ones after it: not done either
            self.assertEqual(read.call_count, 1)
        self.assertEqual((autopilot.broken_state(), autopilot.waiting_for_people()), (False, ["G2"]))  # they read

    def test_decisions_of_a_state_edited_by_hand(self) -> None:
        path = self.root / "state.json"
        cases = (({"checkpoints": None}, set()),
                 ({"gates": {"G1": {}, "G2": {"status": "approved", "date": "d"}}, "checkpoints": 5},
                  {("G2", "approved", "d")}),
                 ({"gates": {"G1": {"status": ["approved"]}}}, {("G1", "['approved']", "None")}),
                 ({"checkpoints": [None, "CP-1", ["x"], {"id": "CP-2", "status": "accepted", "reviewed": {"at": 1}}]},
                  {("CP-2", "accepted", "{'at': 1}")}))
        with mock.patch.object(autopilot, "project_state", self.project_state):
            for change, found in cases:
                path.write_text(json.dumps({"phase": "ux", **change}), encoding="utf-8")
                self.assertEqual(autopilot.decisions(), found, change)

    def test_people_before_the_end(self) -> None:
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

    def wait(self, *answers: list[dict] | None, seconds: float = 600,
             meanwhile: Callable[[], object] = lambda: None) -> tuple[str, int]:
        """(result, number of polls that found nothing); `meanwhile` runs in each pause, and the clock is a fake."""
        queue, pauses, decided = list(answers), [], autopilot.decisions()

        def sleep(s: float) -> None:
            pauses.append(s)
            meanwhile()
        with mock.patch.object(autopilot, "my_pull_requests", lambda: queue.pop(0) if len(queue) > 1 else queue[0]), \
                mock.patch.object(autopilot, "now", lambda: sum(pauses)), \
                mock.patch.object(autopilot.time, "sleep", sleep):
            return autopilot.wait_for_review(["TASK-1", "TASK-2"], seconds, decided), len(pauses)

    def test_wait_ends_when_a_pull_request_changes(self) -> None:
        self.assertEqual(self.wait([pr(1)], [pr(1)], []), ("review", 2))  # merged or closed: not open any more
        self.assertEqual(self.wait([pr(1), pr(2)], [pr(2)]), ("review", 1))
        self.assertEqual(self.wait([pr(1), pr(2)], [pr(1), pr(2, conclusion="FAILURE")]), ("review", 1))
        self.assertEqual(self.wait([pr(1)], [pr(1, decision="CHANGES_REQUESTED")]), ("review", 1))
        self.assertEqual(self.wait([pr(1, mergeable="UNKNOWN")], [pr(1, mergeable="CONFLICTING")]), ("review", 1))
        self.assertEqual(self.wait([pr(2, conclusion="FAILURE")]), ("review", 0))  # nothing to wait for
        self.assertEqual(self.wait([pr(1, conclusion="SUCCESS")]), ("", 11))  # the time is over
        self.assertEqual(self.wait([pr(1), pr(12, conclusion="FAILURE")]), ("", 11))  # TASK-12: not ours

    def test_only_the_newest_run_of_a_check_counts(self) -> None:
        # times and order of runs on one head commit, from the pull requests 15, 24, and 102 of this repository
        failed, passed = check("FAILURE", "2026-10-31T21:33:40Z"), check("SUCCESS", "2026-11-07T21:32:19Z")
        cancelled = check("CANCELLED", "2026-12-22T20:15:35Z")
        for runs, waits in (((failed, passed), True), ((passed, failed), True),  # gh does not promise an order
                            ((passed, check("FAILURE", "2026-12-22T20:15:44Z")), False),
                            ((failed, cancelled), False), ((passed, cancelled), True), ((cancelled,), True),
                            ((failed, check("", "0001-01-01T00:00:00Z")), True),  # the new run has not started
                            ((failed, {**check(""), "startedAt": None}), True),
                            ((failed, {k: v for k, v in check("").items() if k != "startedAt"}), True),
                            ((failed, {**passed, "name": "dashboard"}), False),  # another check
                            ((failed, {**passed, "workflowName": "other"}), False)):
            with self.subTest(runs=runs):
                self.assertEqual(self.wait([pr(1, *runs)]), ("", 11) if waits else ("review", 0))

    def test_an_answer_or_a_decision_ends_the_wait(self) -> None:
        gate, checkpoint = self.state["gates"]["G2"], {"id": "CP-001"}
        self.state["checkpoints"] = [checkpoint]
        for entry, ready, field in ((gate, "pending", "date"), (checkpoint, "ready-for-review", "reviewed")):
            entry.update({"status": "rejected", field: "10:00"})
            steps = iter(({"status": ready, field: "10:05"}, {"status": "rejected", field: "10:10"}))
            again = self.wait([pr(1)], meanwhile=lambda e=entry, s=steps: e.update(next(s)))
            self.assertEqual(again, ("answers", 2), field)  # offered again: no decision; rejected again: a new one
        self.assertEqual(self.wait([pr(1)], meanwhile=lambda: self.answers.append({"id": "Q-001"})), ("answers", 1))
        self.assertEqual(self.wait([pr(1, conclusion="FAILURE")]), ("answers", 0))  # still there: before gh is asked

    def test_a_failed_gh_is_not_an_empty_list(self) -> None:
        self.assertEqual(self.wait(None, [pr(1)], None, [pr(1)], []), ("review", 4))
        self.assertEqual(self.wait(None), ("gh", 11))  # it never answered
        self.assertEqual(self.wait(None, [pr(1)], None), ("", 11))
        for code, expected in ((0, []), (4, None)):  # 4: gh is not signed in
            out = autopilot.output_of(sys.executable, "-c", f"print('[]'); raise SystemExit({code})")
            with mock.patch.object(autopilot, "output_of", lambda *cmd, out=out: out):
                self.assertEqual(autopilot.my_pull_requests(), expected)

    def test_no_task_in_review_ends_the_wait(self) -> None:
        with mock.patch.object(autopilot, "my_pull_requests", lambda: [pr(1)]):
            self.assertEqual(autopilot.wait_for_review([], -1, set()), "review")

    def test_a_pull_request_without_a_review_needs_a_round(self) -> None:
        for review in ("", "PENDING", "FAILURE"):  # solo: a required check; team: the subagent reviews first as well
            for decision in ("", "REVIEW_REQUIRED"):
                self.assertEqual(self.wait([pr(1), pr(2, decision=decision, review=review)]), ("review", 0), review)
        self.assertEqual(self.wait([pr(1, decision="REVIEW_REQUIRED")], seconds=-1), ("", 0))  # a person's turn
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
            for value in ("UNKNOWN", "CONFLICTING", "MERGEABLE"):
                prs[0].update(mergeable=value)
                self.assertEqual(autopilot.progress_mark(), marks[0], value)  # GitHub computed it, not the round
            for change in (lambda: prs.append(pr(2)), lambda: prs[1].update(statusCheckRollup=[]),
                           lambda: prs.__setitem__(1, pr(2, review="FAILURE")),  # reviewed, without a commit
                           lambda: prs.pop(0),  # merged
                           lambda: self.tasks.append(self.task("TASK-1", "To Do")),
                           lambda: self.tasks[0].update(status="In Review"), lambda: self.spec("TASK-2"),
                           lambda: self.state.update(phase="verification"),
                           lambda: events_.append({"type": "task.done"})):
                change()
                marks.append(autopilot.progress_mark())
            with mock.patch.object(autopilot, "my_pull_requests", lambda: None):
                self.assertEqual(autopilot.progress_mark(), marks[-1])  # gh failed: no progress
        self.assertEqual(len(set(marks)), 10)


if __name__ == "__main__":
    unittest.main()
