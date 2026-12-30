"""state.py: open tasks and specs keep a phase open, a finished phase enters the next one, no phase is skipped."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import shutil
import sys
import unittest
from collections import deque
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tools import ToolTestCase  # noqa: E402
import state as state_tool  # noqa: E402
from state import APPROVED, GATES, PHASES  # noqa: E402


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

    def test_a_new_release_needs_both_decisions_again(self) -> None:
        self.assertEqual(self.run_tool("state.py", "gate", "G2", "approved", "--by", "Jan"),  # never reopened: no hint
                         (1, "cannot decide G2: it follows 'acceptance' and the project is in 'intake'\n"))
        self.reach("deployment")
        self.write("docs/gates/G2-report.md", "# G2 of the first release")
        self.run_tool("state.py", "gate", "G3", "approved", "--by", "Jan", "--notes", "1.0")
        self.run_tool("state.py", "set-phase", "implementation")  # not released yet: rework keeps G2
        self.assertEqual(self.state()["gates"]["G2"]["status"], "approved")
        self.complete("implementation")
        self.run_tool("state.py", "set-phase", "deployment")
        self.complete("deployment")
        first = self.state()["gates"]
        self.run_tool("state.py", "gate", "G3", "pending", "--by", "orchestrator")  # offered again
        self.assertIn("gates G2 and G3 are open again", self.run_tool("state.py", "set-phase", "implementation")[1])
        gates = self.state()["gates"]
        self.assertEqual(gates["G1"], first["G1"])
        for gate in ("G2", "G3"):
            self.assertEqual((gates[gate]["status"], gates[gate]["earlier"]), ("reopened", [first[gate]]))
        self.assertEqual(self.run_tool("state.py", "validate"), (0, "state ok\n"))
        self.assertIn("invalid choice: 'reopened'",
                      self.run_tool("state.py", "gate", "G1", "reopened", "--by", "orchestrator")[1])
        for status in ("approved", "pending"):  # only the phase of the gate makes its new report
            self.assertEqual(self.run_tool("state.py", "gate", "G2", status, "--by", "Jan"),
                             (1, "cannot decide G2: it follows 'acceptance' and the project is in 'implementation'; "
                                 "it is open again: write its new report in that phase, then set it to pending\n"))
        self.assertEqual(self.complete("implementation"),  # opened once, not at every phase
                         (0, "phase implementation done\nphase -> verification\n"))
        self.assertIn("gate G2 (after 'acceptance') is reopened",
                      self.run_tool("state.py", "set-phase", "deployment")[1])
        self.assertIn("phase -> acceptance", self.run_tool("state.py", "set-phase", "acceptance")[1])
        self.assertEqual(self.state()["phases"]["acceptance"]["status"], "in-progress")
        self.task(1, "To Do", ["phase:acceptance"])
        self.assertIn("TASK-001", self.run_tool("stop_check.py", stdin="{}")[1])  # the old report ends no session
        self.run_tool("state.py", "gate", "G2", "pending", "--by", "orchestrator")
        self.assertEqual(self.run_tool("stop_check.py", stdin="{}")[1], "")  # the new package is ready
        self.task(1, "Done", ["phase:acceptance"])
        self.run_tool("state.py", "gate", "G2", "rejected", "--by", "Ewa")
        self.run_tool("state.py", "gate", "G2", "approved", "--by", "Ewa")
        self.assertEqual([old["status"] for old in self.state()["gates"]["G2"]["earlier"]], ["approved", "rejected"])
        self.assertIn("phase -> deployment", self.complete("acceptance")[1])
        self.assertEqual(self.state()["phases"]["deployment"]["status"], "in-progress")
        self.assertIn("gate G3 is reopened", self.complete("deployment")[1])
        self.run_tool("state.py", "gate", "G3", "approved-with-changes", "--by", "Ewa")
        self.assertIn("next: the project is released", self.complete("deployment")[1])
        self.run_tool("state.py", "set-phase", "acceptance")  # the third release
        state = self.state()
        self.assertEqual([old["by"] for old in state["gates"]["G3"]["earlier"]], ["Jan", "Ewa"])
        state["gates"]["G3"] = {"status": "approved-with-changes"}  # it went back before this rule existed
        self.write(".sdlc/state.json", json.dumps(state))
        self.run_tool("state.py", "set-phase", "implementation")
        self.assertEqual(self.state()["gates"]["G3"]["status"], "reopened")

    def test_a_project_that_went_back_before_the_rule_needs_both_decisions(self) -> None:
        self.reach("deployment")
        self.run_tool("state.py", "gate", "G3", "approved", "--by", "Jan")
        self.complete("deployment")
        released = self.state()
        enter, g2, g3 = ("set-phase", "deployment"), ("gate", "G2", "approved"), ("gate", "G3", "pending")
        for phase, status, commands in (("verification", "done", [enter]), ("documentation", "done", [enter]),
                                        ("acceptance", "done", [enter]), ("acceptance", "in-progress", [g2]),
                                        ("acceptance", "in-progress", [g3])):
            with self.subTest(phase=phase, commands=commands):  # the old set-phase left both gates approved
                phases = {**released["phases"], phase: {"status": status}}
                self.write(".sdlc/state.json", json.dumps({**released, "phase": phase, "phases": phases}))
                for command in commands:
                    self.run_tool("state.py", *command, *(("--by", "Ewa") if command[0] == "gate" else ()))
                if self.state()["phase"] != "deployment":
                    self.assertIn("gates G2 and G3 are open again", self.complete("acceptance")[1])
                state = self.state()
                self.assertEqual((state["phase"], state["phases"]["deployment"]["status"]),
                                 ("deployment", "in-progress"))
                self.assertEqual([state["gates"][g]["status"] for g in GATES], ["approved", "reopened", "reopened"])
                self.run_tool("state.py", "gate", "G3", "approved", "--by", "Ewa")
                self.assertIn("gate G2 is reopened", self.complete("deployment")[1])
        self.write(".sdlc/state.json", json.dumps({**released, "phase": "acceptance"}))
        self.assertIn("open again", self.run_tool("state.py", "set-phase", "acceptance")[1])  # before a new G2 is made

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
        self.write(".sdlc/state.json", json.dumps({**self.state(), "gates": {"G1": "approved"}}))
        self.assertEqual(self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")[0], 0)  # repairs it

    def test_init_never_replaces_a_state_with_decisions(self) -> None:
        self.reach("implementation")
        before = self.state()
        self.assertEqual(before["gates"]["G1"]["status"], "approved")
        for option, error in (((), "state already exists"), (("--force",), "unrecognized arguments: --force")):
            code, out = self.run_tool("state.py", "init", "--name", "Other", "--client", "ACME", "--collaboration",
                                      "solo", "--skip-backlog", *option)
            self.assertNotEqual(code, 0, option)
            self.assertIn(error, out)
            self.assertEqual(self.state(), before, option)

    def test_an_invalid_state_is_named_and_stays_as_it_is(self) -> None:
        self.reach("ux")
        state, person = self.state(), "; a person repairs it in .sdlc/state.json"
        for change, error in (({"phase": "design"},
                               "unknown phase: design; a person sets `phase` in .sdlc/state.json to one of: "
                               + ", ".join(PHASES)),
                              ({"gates": {"G1": {"by": "Jan"}}}, f"invalid gate entry: G1{person}"),
                              ({"gates": {"G1": "approved"}}, f"invalid gate entry: G1{person}"),
                              ({"phases": {"ux": "done"}}, f"invalid phase entry: ux{person}"),
                              ({"phases": {"ux": {"started": "x"}}}, f"invalid phase entry: ux{person}"),
                              ({"phases": ["ux"]}, f"`phases` is no object{person}"),
                              ({"gates": "G1"}, f"`gates` is no object{person}"),
                              ({"gates": {"G4": None}}, f"invalid gate entry: G4{person}")):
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

    def test_status_shows_invalid_entries(self) -> None:
        state = self.state()
        state["phases"].update(ux="done", discovery={"started": "x"})
        state["gates"].update(G1="approved", G2={"by": "Jan"})
        self.write(".sdlc/state.json", json.dumps(state))
        code, out = self.run_tool("state.py", "status")
        self.assertEqual(code, 0, out)
        self.assertIn("Phases:  intake=in-progress, discovery=invalid, ", out)
        self.assertIn(", ux=invalid, ", out)
        self.assertIn("Gates:   G1=invalid, G2=invalid, G3=pending\n", out)

    def test_a_gate_that_is_not_reached_needs_no_repair(self) -> None:
        self.assertEqual(self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan"),
                         (1, "cannot decide G1: it follows 'ux' and the project is in 'intake'\n"))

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


class ReleaseGateWalkTests(unittest.TestCase):
    """Runs every command from every state that a released project can reach, in memory."""
    LATE = PHASES[PHASES.index("implementation"):]
    AGENT = [("set-phase", p) for p in LATE] + [("complete-phase", p) for p in LATE] + [
        ("gate", g, "pending") for g in GATES]
    PERSON = [("gate", g, status) for g in GATES for status in ("approved", "rejected")]
    WALK: list[tuple[dict, tuple, dict]] = []  # both tests read the same walk

    def setUp(self) -> None:
        self.now: dict = {}
        for name, fake in (("load", lambda: json.loads(json.dumps(self.now))), ("save", self.save),
                           ("unfinished", lambda _: []), ("emit_event", mock.Mock()),
                           ("locked", contextlib.nullcontext)):
            patcher = mock.patch.object(state_tool, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def save(self, state: dict) -> None:
        state_tool.validate(state)
        self.now = state

    def run_command(self, state: dict, command: tuple) -> dict:
        """The state after the command; the same state when the tool refuses it."""
        self.now = state
        run = {"set-phase": state_tool.cmd_set_phase, "complete-phase": state_tool.cmd_complete_phase,
               "gate": state_tool.cmd_gate}[command[0]]
        args = argparse.Namespace(phase=command[1], gate=command[1], status=command[-1], by="Jan", notes="")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(SystemExit):
            run(args)
        return self.now

    def releases(self) -> Iterator[dict]:
        """A release, and every state that the old tool left when a release went back; `old` decided its gates."""
        for phase in self.LATE:
            for status in ("done",) if phase == "deployment" else ("done", "in-progress"):
                yield {"phase": phase, "phases": {p: {"status": status if p == phase else "done"} for p in PHASES},
                       "gates": {g: {"status": "approved", "by": "old"} for g in GATES}}

    def reachable(self) -> list[tuple[dict, tuple, dict]]:
        if not self.WALK:
            self.WALK.extend(self.explore())
        return self.WALK

    def explore(self) -> Iterator[tuple[dict, tuple, dict]]:
        """Every (state, command, next state) from there; an old approval makes a state of its own."""
        queue, seen = deque(self.releases()), set()
        while queue:
            before = queue.popleft()
            key = (before["phase"], *(e["status"] for e in before["phases"].values()),
                   *((e["status"], e["status"] in APPROVED and e["by"] == "old") for e in before["gates"].values()))
            if key not in seen:
                seen.add(key)
                for command in self.AGENT + self.PERSON:
                    after = self.run_command(before, command)
                    yield before, command, after
                    queue.append(after)

    def test_only_a_person_approves_and_no_decision_is_lost(self) -> None:
        def decisions(entry: dict) -> list[dict]:
            own = {key: value for key, value in entry.items() if key != "earlier"}
            return entry.get("earlier", []) + ([own] if own["status"] in (*APPROVED, "rejected") else [])

        for before, command, after in self.reachable():
            for gate, entry in after["gates"].items():
                old = before["gates"][gate]
                self.assertEqual(decisions(entry)[:len(decisions(old))], decisions(old), command)
                if command in self.AGENT and entry["status"] in APPROVED:
                    self.assertEqual(entry, old, command)
            if after["phase"] != before["phase"]:  # so deployment is never entered on a decision about the old release
                # not done: a person rejected G3 after the release, so the same release goes on, and its G2 counts
                finished = before["phases"]["deployment"]["status"] == "done"
                late = [after["gates"][g] for g in (("G2", "G3") if finished else ("G3",))]
                self.assertFalse([e for e in late if e["status"] in APPROVED and e["by"] == "old"], (before, command))

    def test_no_state_is_a_dead_end(self) -> None:
        for state in {id(before): before for before, _, _ in self.reachable()}.values():
            now = state
            for _ in range(2 * len(self.LATE)):
                for gate in (g for g in GATES if now["gates"][g]["status"] not in APPROVED):
                    for status in ("pending", "approved"):  # refused until the project is in the phase of the gate
                        now = self.run_command(now, ("gate", gate, status))
                now = self.run_command(now, ("complete-phase", now["phase"]))
            self.assertEqual((now["phase"], now["phases"]["deployment"]["status"]), ("deployment", "done"), state)
            self.assertTrue(all(entry["status"] in APPROVED for entry in now["gates"].values()), state)


if __name__ == "__main__":
    unittest.main()
