"""state.py complete-phase: open tasks and specs keep a phase open; a finished phase enters the next one."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tools import ToolTestCase  # noqa: E402


class CompletePhaseTests(ToolTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.init()

    def complete(self, phase: str) -> tuple[int, str]:
        return self.run_tool("state.py", "complete-phase", phase)

    def state(self) -> dict:
        return json.loads((self.root / ".sdlc" / "state.json").read_text(encoding="utf-8"))

    def test_a_finished_phase_enters_the_next_one(self) -> None:
        code, out = self.complete("intake")
        self.assertEqual((code, self.state()["phase"]), (0, "discovery"), out)
        self.assertEqual(self.state()["phases"]["intake"]["status"], "done")
        self.assertEqual(self.state()["phases"]["discovery"]["status"], "in-progress")
        self.assertIn("phase -> discovery", out)
        self.assertEqual(self.run_tool("state.py", "set-phase", "discovery")[0], 0)  # the old second command still works
        changes = [line for line in self.run_tool("events.py", "tail")[1].splitlines() if "phase.change" in line]
        self.assertEqual(len(changes), 1)
        self.assertEqual(self.complete("intake")[0], 0)  # an earlier phase again: no move
        self.assertEqual(self.state()["phase"], "discovery")

    def test_open_tasks_and_specs_keep_the_phase_open(self) -> None:
        self.run_tool("state.py", "set-phase", "requirements")
        self.task(1, "To Do", ["phase:requirements"])
        self.task(2, "In Progress", ["phase:requirements", "blocked"])
        self.task(3, "In Review", ["phase:requirements"])
        self.task(4, "To Do", ["phase:architecture"])
        self.write("tasks/TASK-001.yaml", "id: TASK-001\n")
        code, out = self.complete("requirements")
        self.assertEqual(code, 1)
        self.assertIn("2 task(s) are not finished: TASK-001 (To Do, spec), TASK-002 (In Progress).", out)
        self.assertEqual(self.state()["phases"]["requirements"]["status"], "in-progress")
        self.task(1, "Done", ["phase:requirements"])
        self.task(2, "Done", ["phase:requirements"])
        self.assertEqual(self.complete("requirements")[0], 0)
        self.assertEqual(self.state()["phase"], "use-cases")

    def test_the_phase_task_does_not_keep_the_phase_open(self) -> None:
        self.write("backlog/tasks/task-001 - Phase.md", "---\nid: TASK-001\ntitle: Phase 00 intake\n"
                   "status: In Progress\nlabels:\n  - phase:intake\n---\n")
        self.assertEqual(self.complete("intake")[0], 0)

    def test_implementation_needs_the_merge(self) -> None:
        self.run_tool("state.py", "set-phase", "ux")
        self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
        self.run_tool("state.py", "set-phase", "implementation")
        self.task(1, "In Review", ["phase:implementation"])
        self.assertIn("TASK-001 (In Review)", self.complete("implementation")[1])
        self.task(1, "Done", ["phase:implementation"])
        self.assertIn("phase -> verification", self.complete("implementation")[1])

    def test_a_gate_stops_the_move(self) -> None:
        self.run_tool("state.py", "set-phase", "ux")
        self.assertIn("next: gate G1 is pending", self.complete("ux")[1])
        self.assertEqual((self.state()["phase"], self.state()["phases"]["ux"]["status"]), ("ux", "done"))
        self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
        self.assertIn("phase -> implementation", self.complete("ux")[1])
        self.run_tool("state.py", "gate", "G1", "rejected", "--by", "Jan")  # an earlier gate counts as well
        self.assertIn("next: gate G1 is rejected", self.complete("implementation")[1])
        self.assertEqual(self.state()["phase"], "implementation")
        self.assertIn("gate G1 (after 'ux') is rejected", self.run_tool("state.py", "set-phase", "verification")[1])

    def test_supervised_mode_enters_the_next_phase_too(self) -> None:
        self.run_tool("state.py", "project", "--mode", "supervised")  # it only turns the Stop hook off
        self.assertIn("phase -> discovery", self.complete("intake")[1])


if __name__ == "__main__":
    import unittest
    unittest.main()
