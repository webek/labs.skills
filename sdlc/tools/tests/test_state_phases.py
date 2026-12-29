"""state.py: open tasks and specs keep a phase open, a finished phase enters the next one, no phase is skipped."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tools import ToolTestCase  # noqa: E402
from state import GATES, PHASES  # noqa: E402


class CompletePhaseTests(ToolTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_tool("state.py", "init", "--name", "Demo", "--client", "ACME", "--collaboration", "solo",
                      "--skip-backlog")  # not self.init(): there every phase counts as done

    def reach(self, phase: str) -> None:
        """Go there as a project does: complete every phase before it, and a person approves the gates."""
        for number, before in enumerate(PHASES[:PHASES.index(phase)], 1):
            self.complete(before)
            for gate in (g for g, after in GATES.items() if after == before):
                self.run_tool("state.py", "gate", gate, "approved", "--by", "Jan")
                self.run_tool("state.py", "set-phase", PHASES[number])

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
        self.reach("requirements")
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
        other = self.write("backlog/tasks/task-002 - Other.md", "---\nid: TASK-002\ntitle: Phase 07 checks\n"
                           "status: To Do\nlabels:\n  - phase:intake\n---\n")
        self.assertIn("1 task(s) are not finished: TASK-002 (To Do).", self.complete("intake")[1])
        other.unlink()
        self.assertEqual(self.complete("intake")[0], 0)

    def test_a_long_list_is_cut_after_ten_tasks(self) -> None:
        for number in range(1, 13):
            self.task(number, "To Do", ["phase:intake"])
        out = self.complete("intake")[1]
        self.assertIn("12 task(s) are not finished: TASK-001 (To Do), ", out)
        self.assertIn("TASK-010 (To Do) and 2 more. Finish them", out)
        self.assertNotIn("TASK-011", out)

    def test_the_board_of_the_main_checkout_counts(self) -> None:
        shutil.copytree(self.root / "sdlc" / "tools", self.root / "wt" / "sdlc" / "tools")
        self.write("wt/.git", f"gitdir: {self.root.as_posix()}/.git/worktrees/wt\n")  # linked worktree, no board
        self.task(1, "To Do", ["phase:intake"])
        self.write("tasks/TASK-001.yaml", "id: TASK-001\n")
        code, out = self.run_tool("../../wt/sdlc/tools/state.py", "complete-phase", "intake")
        self.assertEqual((code, self.state()["phase"]), (1, "intake"), out)
        self.assertIn("TASK-001 (To Do, spec)", out)

    def test_set_phase_passes_only_completed_phases(self) -> None:
        code, out = self.run_tool("state.py", "set-phase", "requirements")
        self.assertEqual((code, self.state()["phase"]), (1, "intake"))
        self.assertIn("cannot enter 'requirements': not complete: intake, discovery. Run state.py complete-phase intake",
                      out)
        self.assertIn("gate G1 (after 'ux') is pending", self.run_tool("state.py", "set-phase", "implementation")[1])
        self.reach("ux")
        self.assertEqual(self.run_tool("state.py", "set-phase", "discovery")[0], 0)  # going back is free
        self.assertEqual(self.state()["phases"]["discovery"]["status"], "in-progress")  # and opens the phase again
        self.assertEqual(self.state()["phases"]["requirements"]["status"], "done")
        self.assertIn("not complete: discovery.", self.run_tool("state.py", "set-phase", "ux")[1])
        self.assertIn("phase -> requirements", self.complete("discovery")[1])
        self.run_tool("state.py", "set-phase", "requirements")  # already current and done: nothing changes
        self.assertEqual(self.state()["phases"]["requirements"]["status"], "done")
        self.assertIn("phase -> ux", self.run_tool("state.py", "set-phase", "ux")[1])  # the rest is still done

    def test_an_open_phase_before_the_current_one_does_not_stop_set_phase(self) -> None:
        self.reach("ux")
        self.complete("ux")
        state = self.state()
        state["phases"]["discovery"]["status"] = "in-progress"  # skipped under the old rule
        self.write(".sdlc/state.json", json.dumps(state))
        self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
        code, out = self.run_tool("state.py", "set-phase", "implementation")
        self.assertEqual((code, self.state()["phase"]), (0, "implementation"), out)

    def test_the_rework_after_a_rejected_gate_is_not_skipped(self) -> None:
        self.reach("ux")
        before, log = self.state(), self.run_tool("events.py", "tail")[1]
        self.assertEqual(self.run_tool("state.py", "set-phase", "ux")[0], 0)  # already current and open: nothing changes
        self.assertEqual({**self.state(), "updated": before["updated"]}, before)
        self.assertEqual(self.run_tool("events.py", "tail")[1], log)
        self.complete("ux")
        self.run_tool("state.py", "set-phase", "ux")
        self.assertEqual(self.state()["phases"]["ux"]["status"], "done")  # it waits for its gate
        self.run_tool("state.py", "gate", "G1", "rejected", "--by", "Jan")
        self.run_tool("state.py", "set-phase", "ux")  # sdlc-gate-review: the person named the phase of the gate
        self.assertEqual(self.state()["phases"]["ux"]["status"], "in-progress")
        self.task(1, "To Do", ["phase:ux"])
        self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
        code, out = self.run_tool("state.py", "set-phase", "implementation")
        self.assertEqual((code, self.state()["phase"]), (1, "ux"))
        self.assertIn("not complete: ux. Run state.py complete-phase ux;", out)
        self.assertIn("TASK-001 (To Do)", self.complete("ux")[1])
        self.task(1, "Done", ["phase:ux"])
        self.assertIn("phase -> implementation", self.complete("ux")[1])
        self.run_tool("state.py", "gate", "G1", "rejected", "--by", "Jan")
        self.run_tool("state.py", "set-phase", "use-cases")  # the person named an earlier phase
        self.complete("use-cases")
        self.assertEqual(self.state()["phases"]["architecture"]["status"], "done")  # only passed on the way
        self.assertIn("phase -> ux", self.complete("architecture")[1])
        self.assertEqual(self.state()["phases"]["ux"]["status"], "in-progress")  # its gate is still rejected

    def test_the_last_phase_is_done_only_after_its_gate(self) -> None:
        self.reach("deployment")
        code, out = self.complete("deployment")
        self.assertEqual((code, self.state()["phases"]["deployment"]["status"]), (1, "in-progress"))
        self.assertIn("cannot complete 'deployment': gate G3 is pending", out)
        self.run_tool("state.py", "gate", "G3", "approved", "--by", "Jan")
        self.run_tool("state.py", "gate", "G2", "rejected", "--by", "Jan")  # every gate counts, not only G3
        self.assertIn("cannot complete 'deployment': gate G2 is rejected", self.complete("deployment")[1])
        self.run_tool("state.py", "gate", "G2", "approved", "--by", "Jan")
        code, out = self.complete("deployment")
        self.assertEqual((code, self.state()["phases"]["deployment"]["status"]), (0, "done"), out)
        self.assertIn("next: the project is released", out)
        self.run_tool("state.py", "set-phase", "deployment")
        self.assertEqual(self.state()["phases"]["deployment"]["status"], "done")  # it stays released

    def test_a_missing_entry_keeps_the_gate_closed(self) -> None:
        self.reach("ux")
        state = self.state()
        del state["gates"], state["phases"]["verification"]
        self.write(".sdlc/state.json", json.dumps(state))
        code, out = self.complete("ux")
        self.assertEqual(code, 0, out)
        self.assertIn("next: gate G1 is pending", out)
        self.assertIn("gate G1 (after 'ux') is pending", self.run_tool("state.py", "set-phase", "implementation")[1])
        self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
        self.assertIn("not complete: implementation. Run state.py complete-phase ux;",
                      self.run_tool("state.py", "set-phase", "verification")[1])
        self.assertIn("phase -> implementation", self.complete("ux")[1])
        self.assertIn("phase -> verification", self.complete("implementation")[1])
        self.assertEqual(self.state()["phases"]["verification"]["status"], "in-progress")  # it was not done

    def test_an_empty_entry_counts_as_missing(self) -> None:
        self.reach("ux")
        self.complete("ux")
        for gates in (None, {}, {"G1": None}, {"G1": {}}):
            state = self.state()
            state["gates"], state["phases"]["implementation"] = gates, None
            self.write(".sdlc/state.json", json.dumps(state))
            self.assertEqual(self.run_tool("state.py", "validate"), (0, "state ok\n"), gates)
            code, out = self.run_tool("state.py", "set-phase", "implementation")
            self.assertEqual((code, self.state()["phase"]), (1, "ux"), out)
            self.assertIn("gate G1 (after 'ux') is pending", out)
        self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
        self.assertEqual(self.run_tool("state.py", "set-phase", "implementation")[0], 0)
        self.assertEqual(self.state()["phases"]["implementation"]["status"], "in-progress")

    def test_an_invalid_state_is_named_and_stays_as_it_is(self) -> None:
        self.reach("ux")
        state = self.state()
        for change, error in (({"phase": "design"},
                               "unknown phase: design; a person sets `phase` in .sdlc/state.json to one of: "
                               + ", ".join(PHASES)),
                              ({"gates": {"G1": {"by": "Jan"}}}, "invalid gate entry: G1"),
                              ({"gates": {"G1": "approved"}}, "invalid gate entry: G1"),
                              ({"phases": {"ux": "done"}}, "invalid phase entry: ux"),
                              ({"gates": {"G4": None}}, "invalid gate entry: G4")):
            path = self.write(".sdlc/state.json", json.dumps({**state, **change}))
            for command, phase in (("set-phase", "implementation"), ("complete-phase", "ux")):
                self.assertEqual(self.run_tool("state.py", command, phase), (1, f"state invalid:\n  {error}\n"))
            self.assertEqual(path.read_text(encoding="utf-8"), json.dumps({**state, **change}))
        without = {key: value for key, value in state.items() if key != "phase"}
        for broken, phase in (({**state, "phase": "design"}, "design"), (without, None)):
            self.write(".sdlc/state.json", json.dumps(broken))
            self.assertIn(f"Phase:   {phase}\n", self.run_tool("state.py", "status")[1])
            code, out = self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
            self.assertEqual((code, self.state()["gates"]["G1"]["status"]), (1, "pending"))
            self.assertIn(f"cannot decide G1: it follows 'ux' and the project is in '{phase}'; `state.py", out)

    def test_implementation_needs_the_merge(self) -> None:
        self.reach("implementation")
        self.task(1, "In Review", ["phase:implementation"])
        self.assertIn("TASK-001 (In Review)", self.complete("implementation")[1])
        self.task(1, "Done", ["phase:implementation"])
        self.assertIn("phase -> verification", self.complete("implementation")[1])

    def test_a_gate_stops_the_move(self) -> None:
        self.reach("ux")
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
