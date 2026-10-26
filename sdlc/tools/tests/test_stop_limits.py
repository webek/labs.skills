"""Stop hook limits: runner-owned specs, continuation cap, runner sessions."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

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

    def test_tasks_with_a_spec_are_left_to_the_runner(self) -> None:
        self.assertIn("block", self.stop(session_id="s1"))
        self.write("tasks/TASK-001.yaml", "id: TASK-001\n")
        self.assertEqual(self.stop(session_id="s1"), "")

    def test_continuations_are_capped_per_session(self) -> None:
        results = [self.stop(session_id="long") for _ in range(5)]
        self.assertTrue(all("block" in r for r in results[:3]), results)
        self.assertEqual(results[3:], ["", ""])
        self.assertIn("block", self.stop(session_id="fresh"))

    def test_runner_sessions_are_never_sent_back(self) -> None:
        self.assertEqual(self.stop(env={"SDLC_RUNNER_TASK": "TASK-001"}, session_id="r"), "")
