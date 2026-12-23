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

    def test_continuations_are_capped_per_session(self) -> None:
        results = [self.stop(session_id="long") for _ in range(5)]
        self.assertTrue(all("block" in r for r in results[:3]), results)
        self.assertEqual(results[3:], ["", ""])
        self.assertIn("block", self.stop(session_id="fresh"))

    def test_runner_sessions_are_never_sent_back(self) -> None:
        self.assertEqual(self.stop(env={"SDLC_RUNNER_TASK": "TASK-001"}, session_id="r"), "")
