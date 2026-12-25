"""Stop hook limits: specs, finished work items, continuation cap, runner sessions."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tools import ToolTestCase  # noqa: E402


class StopLimitTests(ToolTestCase):
    def stop(self, env: dict | None = None, **payload: object) -> str:
        old = {k: os.environ.get(k) for k in (env or {})}
        os.environ.update(env or {})
        try:
            return self.run_tool("stop_check.py", stdin=json.dumps(payload))[1].strip()
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def next_step(self, text: str = "dispatch TASK-002", env: dict | None = None) -> tuple[int, str]:
        return self.run_tool("handoff.py", "next", text, env={**os.environ, **(env or {})})

    def setUp(self) -> None:
        super().setUp()
        self.init()
        self.run_tool("state.py", "set-phase", "requirements")
        self.task(1, "To Do", ["phase:requirements"])

    def test_only_a_running_spec_is_left_to_the_runner(self) -> None:
        self.write("tasks/TASK-001.yaml", "id: TASK-001\n")
        self.assertIn("TASK-001 (To Do)", self.stop(session_id="s1"))  # not implemented and nobody runs it
        self.task(1, "In Progress", ["phase:requirements"])
        self.assertEqual(self.stop(session_id="s1"), "")
        (self.root / "tasks" / "TASK-001.yaml").unlink()
        self.assertIn("TASK-001 (In Progress)", self.stop(session_id="s1"))

    def test_unattended_counts_running_specs(self) -> None:
        import stop_check
        self.write("tasks/TASK-001.yaml", "id: TASK-001\n")
        self.task(1, "In Progress", ["phase:requirements"])
        with mock.patch.object(stop_check, "TREE", self.root):
            self.assertEqual(stop_check.open_tasks("requirements"), [])
            self.assertEqual([t["id"] for t in stop_check.open_tasks("requirements", unattended=True)], ["TASK-001"])

    def test_a_finished_work_item_ends_the_session(self) -> None:
        self.run_tool("handoff.py", "note", "UC-007 half done")
        self.assertIn('handoff.py next', self.stop(session_id="s1"))  # a note alone does not end the session
        self.assertIn("this session may end", self.run_tool("handoff.py", "next", "dispatch TASK-002")[1])
        self.assertEqual(self.stop(session_id="s1"), "")
        self.assertIn("block", self.stop(session_id="other"))  # it lets one session end, not every one
        out = self.run_tool("handoff.py", "resume")[1]  # the next session reads the step and owes work again
        self.assertIn("next step: dispatch TASK-002", out)
        self.assertIn("UC-007 half done", out)
        self.assertIn("block", self.stop(session_id="s2"))
        self.assertIn("dispatch TASK-002", self.run_tool("handoff.py", "resume")[1])  # delivered twice
        self.assertNotIn("dispatch TASK-002", self.run_tool("handoff.py", "resume")[1])

    def test_a_session_that_was_sent_back_spends_its_next_step(self) -> None:
        self.assertIn("block", self.stop(session_id="s1"))
        self.next_step()
        self.assertEqual(self.stop(session_id="s1", stop_hook_active=True), "")
        self.assertIn("block", self.stop(session_id="other"))

    def test_a_runner_stop_does_not_spend_the_next_step(self) -> None:
        self.next_step()
        runner = {"SDLC_RUNNER_TASK": "TASK-001"}
        self.assertEqual(self.stop(env=runner, session_id="r", stop_hook_active=True), "")
        self.assertEqual(self.stop(env=runner, session_id="r"), "")
        self.assertEqual(self.stop(session_id="s1"), "")  # the note is still there for the orchestrator
        self.assertIn("block", self.stop(session_id="other"))

    def test_a_stop_without_open_tasks_or_at_a_gate_spends_the_next_step(self) -> None:
        self.task(1, "In Review", ["phase:requirements"])
        self.next_step()
        self.assertEqual(self.stop(session_id="s1"), "")
        self.task(1, "To Do", ["phase:requirements"])
        self.assertIn("block", self.stop(session_id="s1"))
        self.run_tool("state.py", "set-phase", "ux")
        self.task(1, "To Do", ["phase:ux"])
        report = self.write("docs/gates/G1-report.md", "# G1")
        self.next_step("wait for G1")
        self.assertEqual(self.stop(session_id="s2"), "")
        report.unlink()
        self.assertIn("block", self.stop(session_id="s2"))

    def test_which_other_stops_keep_the_next_step(self) -> None:
        state, away = self.root / ".sdlc" / "state.json", self.root / ".sdlc" / "state.away"

        def mode(name: str) -> None:
            self.run_tool("state.py", "project", "--mode", name)
        copilot = {"timestamp": "2026-12-24T10:00:00.000Z"}  # no transcript_path: .github/hooks runs the hook as well
        for name, before, after, env, payload in (
                ("supervised", lambda: mode("supervised"), lambda: mode("auto"), {}, {}),
                ("no state", lambda: state.rename(away), lambda: away.rename(state), {}, {}),
                ("duplicate", lambda: None, lambda: None, {"SDLC_HOOK_SOURCE": "claude"}, copilot)):
            for active in (False, True):
                with self.subTest(stop=name, stop_hook_active=active):
                    self.next_step()
                    before()
                    self.assertEqual(self.stop(env, session_id="s1", stop_hook_active=active, **payload), "")
                    after()
                    kept = self.stop(session_id=f"{name} {active}") == ""  # a normal stop: the step ends it, once
                    self.assertEqual(kept, name == "duplicate" or not active)
        self.assertIn("block", self.stop(session_id="last"))

    def test_a_step_that_was_read_does_not_end_the_reader(self) -> None:
        self.next_step()
        self.assertNotIn("an earlier session", self.run_tool("handoff.py", "resume")[1])
        self.assertIn("block", self.stop(session_id="s2"))
        self.assertIn("dispatch TASK-002 (an earlier session has read this)",
                      self.run_tool("handoff.py", "resume")[1])

    def test_answers_come_before_a_finished_work_item(self) -> None:
        self.write(".sdlc/answers.json", json.dumps({"submitted": {"Q-001": {"answer": "A", "applied": None}}}))
        self.next_step()
        self.assertIn("answers to Q-001", self.stop(session_id="s1"))
        self.run_tool("questions.py", "applied", "Q-001")
        self.assertEqual(self.stop(session_id="s1"), "")  # the step was not spent on the way

    def test_next_needs_a_text_and_keeps_it_on_one_line(self) -> None:
        for text in ("", " \n\t "):
            code, out = self.next_step(text)
            self.assertEqual(code, 2, out)
            self.assertIn("the text is empty", out)
        self.assertIn("block", self.stop(session_id="s1"))  # nothing was saved
        self.assertEqual(self.next_step("merge 124\n\n  then   TASK-436 " + "x" * 600)[0], 0)
        line = next(x for x in self.run_tool("handoff.py", "resume")[1].splitlines() if "next step: " in x)
        text = line.split("next step: ")[1]
        self.assertTrue(text.startswith("merge 124 then TASK-436 xxx"), text)
        self.assertEqual(len(text), 500)

    def test_a_runner_session_cannot_save_a_next_step(self) -> None:
        code, out = self.next_step(env={"SDLC_RUNNER_TASK": "TASK-001"})
        self.assertEqual(code, 1, out)
        self.assertIn("a runner session ends by itself", out)
        self.assertIn("block", self.stop(session_id="s1"))

    def test_continuations_are_capped_per_session(self) -> None:
        results = [self.stop(session_id="long") for _ in range(5)]
        self.assertTrue(all("block" in r for r in results[:3]), results)
        self.assertEqual(results[3:], ["", ""])
        self.assertIn("block", self.stop(session_id="fresh"))

    def test_a_count_that_cannot_be_saved_ends_the_session(self) -> None:
        (self.root / ".sdlc" / "usage" / "stop-continuations.json").mkdir(parents=True)  # no file can be written there
        self.assertEqual(self.stop(session_id="s1"), "")
        self.assertIn("block", self.stop())  # without a session ID nothing is counted

    def test_runner_sessions_are_never_sent_back(self) -> None:
        self.assertEqual(self.stop(env={"SDLC_RUNNER_TASK": "TASK-001"}, session_id="r"), "")
