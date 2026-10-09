"""Tests for the factory tools. Run: python -m unittest discover -s sdlc/tools/tests -v

Each test copies sdlc/ and .claude/ into a temporary repository, because the tools resolve
the repository root from their own location.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


class ToolTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        shutil.copytree(REPO / "sdlc", self.root / "sdlc", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / ".claude", self.root / ".claude")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_tool(self, tool: str, *args: str, stdin: str | None = None) -> tuple[int, str]:
        p = subprocess.run([sys.executable, str(self.root / "sdlc" / "tools" / tool), *args],
                           cwd=self.root, capture_output=True, text=True, input=stdin, encoding="utf-8")
        return p.returncode, p.stdout + p.stderr

    def write(self, path: str, text: str) -> Path:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target


class StateTests(ToolTestCase):
    def init(self) -> int:
        return self.run_tool("state.py", "init", "--name", "Demo", "--client", "ACME", "--skip-backlog")[0]

    def test_init_allocates_ids_and_validates(self) -> None:
        self.assertEqual(self.init(), 0)
        self.assertFalse((self.root / ".sdlc" / "tasks.md").exists())
        self.assertIn("REQ-001", self.run_tool("state.py", "next-id", "REQ")[1])
        self.assertIn("REQ-002", self.run_tool("state.py", "next-id", "req")[1])
        self.assertIn("ADR-0001", self.run_tool("state.py", "next-id", "ADR")[1])
        self.assertIn("FB-001", self.run_tool("state.py", "next-id", "FB")[1])
        self.assertNotEqual(self.run_tool("state.py", "next-id", "XYZ")[0], 0)
        self.assertEqual(self.run_tool("state.py", "validate")[0], 0)

    def test_gate_blocks_later_phases(self) -> None:
        self.init()
        code, out = self.run_tool("state.py", "set-phase", "implementation")
        self.assertNotEqual(code, 0)
        self.assertIn("G1", out)
        self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
        self.assertEqual(self.run_tool("state.py", "set-phase", "implementation")[0], 0)
        events = self.run_tool("events.py", "tail")[1]
        self.assertIn('"type": "gate.decided"', events)
        self.assertIn('"phase": "implementation"', events)

    def test_init_requires_backlog_cli(self) -> None:
        env = {**os.environ, "PATH": str(self.root)}
        p = subprocess.run([sys.executable, str(self.root / "sdlc" / "tools" / "state.py"), "init",
                            "--name", "Demo", "--client", "ACME"], cwd=self.root, capture_output=True,
                           text=True, env=env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("npm i -g backlog.md", p.stdout + p.stderr)
        self.assertFalse((self.root / ".sdlc" / "state.json").exists())

    def test_checkpoint_lifecycle(self) -> None:
        self.init()
        self.assertEqual(self.run_tool("state.py", "checkpoint", "add", "CP-001", "--covers", "UC-001")[0], 0)
        self.assertNotEqual(self.run_tool("state.py", "checkpoint", "add", "CP-001")[0], 0)
        self.assertIn("CP-001", self.run_tool("state.py", "status")[1])
        self.run_tool("state.py", "checkpoint", "set", "CP-001", "--status", "accepted")
        self.assertIn("awaiting review: none", self.run_tool("state.py", "status")[1])


class TraceCheckTests(ToolTestCase):
    REQ = "# SRS\n\n### REQ-001 — Login\n- Acceptance: login under 2 s\n- Status: draft\n"

    def test_rules_follow_phase(self) -> None:
        self.write("docs/01-requirements/requirements.md", self.REQ)
        self.assertEqual(self.run_tool("trace_check.py", "--phase", "requirements")[0], 0)
        code, out = self.run_tool("trace_check.py", "--phase", "use-cases")
        self.assertEqual(code, 1)
        self.assertIn("REQ-001 is not covered", out)
        self.write("docs/02-use-cases/UC-001-login.md", "# UC-001 — Log in\n\n- Covers: REQ-001\n- Status: draft\n")
        self.assertEqual(self.run_tool("trace_check.py", "--phase", "use-cases", "--write")[0], 0)
        self.assertTrue((self.root / "docs" / "traceability.md").exists())
        self.assertIn("no automated test", self.run_tool("trace_check.py", "--phase", "implementation")[1])
        self.write("tests/login.spec.ts", "describe('UC-001 login', () => {});")
        self.assertEqual(self.run_tool("trace_check.py", "--phase", "implementation")[0], 0)
        self.assertIn("no manual test scenario", self.run_tool("trace_check.py", "--phase", "acceptance")[1])

    def test_missing_acceptance_and_unknown_cover(self) -> None:
        self.write("docs/01-requirements/requirements.md", "### REQ-001 — Login\n- Status: draft\n")
        self.write("docs/02-use-cases/UC-001-login.md", "# UC-001\n- Covers: REQ-001, REQ-099\n")
        out = self.run_tool("trace_check.py", "--phase", "use-cases")[1]
        self.assertIn("REQ-001 has no 'Acceptance:'", out)
        self.assertIn("unknown ID REQ-099", out)

    def test_tasks_and_feedback_cover_known_ids(self) -> None:
        self.write("docs/01-requirements/requirements.md", self.REQ)
        self.write("docs/02-use-cases/UC-001-login.md", "# UC-001\n- Covers: REQ-001\n")
        self.write("backlog/tasks/task-001 - Login.md",
                   "---\nid: TASK-001\ntitle: Login\n---\n\n## Description\n\nCovers: UC-001, UC-009\n")
        self.write("docs/04-ux/feedback/FB-001-button.md", "# FB-001 — Button\n- Covers: UC-001\n- Status: open\n")
        code, out = self.run_tool("trace_check.py", "--phase", "use-cases", "--write")
        self.assertEqual(code, 1)
        self.assertIn("TASK-001 covers unknown ID UC-009", out)
        self.assertNotIn("FB-001", out)
        self.write("backlog/tasks/task-001 - Login.md",
                   "---\nid: TASK-001\ntitle: Login\n---\n\n## Description\n\nCovers: UC-001\n")
        self.assertEqual(self.run_tool("trace_check.py", "--phase", "use-cases", "--write")[0], 0)
        self.assertIn("| REQ-001 | TASK-001 |",
                      (self.root / "docs" / "traceability.md").read_text(encoding="utf-8"))

    def test_context_folder_is_not_scanned_for_tests(self) -> None:
        self.write("docs/01-requirements/requirements.md", self.REQ)
        self.write("docs/02-use-cases/UC-001-login.md", "# UC-001\n- Covers: REQ-001\n")
        self.write("context/reference/tests/example.spec.ts", "describe('UC-001', () => {});")
        self.assertEqual(self.run_tool("trace_check.py", "--phase", "implementation")[0], 1)


class GitLintTests(ToolTestCase):
    def lint_commit(self, message: str) -> int:
        self.write("msg.txt", message + "\n")
        return self.run_tool("git_lint.py", "commit", str(self.root / "msg.txt"))[0]

    def test_commit_messages(self) -> None:
        self.assertEqual(self.lint_commit("feat(auth): add login [UC-001]"), 0)
        self.assertEqual(self.lint_commit("feat(auth): add login\n\nRefs: UC-001"), 0)
        self.assertEqual(self.lint_commit("docs: update readme"), 0)
        self.assertEqual(self.lint_commit("feat(auth): add login"), 1)
        self.assertEqual(self.lint_commit("Added login."), 1)
        self.assertEqual(self.lint_commit("fix: Broken login [BUG-001]"), 1)
        self.assertEqual(self.lint_commit("feat: add login [UC-001]\nno blank line"), 1)

    def test_branch_names(self) -> None:
        for ok in ["feat/UC-001-login", "fix/BUG-002-null-total", "phase/04-architecture",
                   "docs/CR-001-new-field", "docs/FB-003-button-label", "chore/update-deps", "release/v1.0.0",
                   "develop"]:
            self.assertEqual(self.run_tool("git_lint.py", "branch", ok)[0], 0, ok)
        for bad in ["feat/login", "Feature/X", "hotfix/login", "release/1.0"]:
            self.assertEqual(self.run_tool("git_lint.py", "branch", bad)[0], 1, bad)

    def test_pr_title(self) -> None:
        self.assertEqual(self.run_tool("git_lint.py", "title", "feat(cart): add coupon [UC-004]")[0], 0)
        self.assertEqual(self.run_tool("git_lint.py", "title", "Coupons")[0], 1)


class GuardTests(ToolTestCase):
    def guard(self, command: str) -> int:
        return self.run_tool("guard_command.py", stdin=json.dumps({"tool_input": {"command": command}}))[0]

    def test_blocks_one_way_doors(self) -> None:
        for cmd in ["git push origin main", "git push origin HEAD:main", "git push --force origin feat/x",
                    "git push -f", "git push --force-with-lease", "terraform apply", "tofu destroy",
                    "rm -rf /", "rm -rf .git", "npm publish", "gh pr merge 3 --admin",
                    "kubectl delete ns app", "psql -c 'DROP DATABASE app'"]:
            self.assertEqual(self.guard(cmd), 2, cmd)

    def test_allows_normal_work(self) -> None:
        for cmd in ["git push -u origin feat/UC-001-main-menu", "git push origin develop", "terraform plan",
                    "rm -rf ./build", "npm test", "gh pr create --fill", "git commit -m 'docs: x'",
                    "git push --force-with-lease origin feat/UC-001-main-menu"]:
            self.assertEqual(self.guard(cmd), 0, cmd)

    def test_allows_force_with_lease_on_shared_branches(self) -> None:
        for cmd in ["git push --force-with-lease origin main", "git push --force-with-lease origin develop"]:
            self.assertEqual(self.guard(cmd), 2, cmd)

    def test_invalid_payload_is_allowed(self) -> None:
        self.assertEqual(self.run_tool("guard_command.py", stdin="not json")[0], 0)


class SyncAdaptersTests(ToolTestCase):
    def test_generates_and_detects_drift(self) -> None:
        self.assertEqual(self.run_tool("sync_adapters.py", "--check")[0], 1)
        self.assertEqual(self.run_tool("sync_adapters.py")[0], 0)
        self.assertEqual(self.run_tool("sync_adapters.py", "--check")[0], 0)
        droid = (self.root / ".factory" / "droids" / "code-reviewer.md").read_text(encoding="utf-8")
        self.assertIn('"Execute"', droid)
        self.assertNotIn('"Edit"', droid)
        self.assertIn("model: opus", droid)
        copilot_agent = (self.root / ".github" / "agents" / "code-reviewer.agent.md").read_text(encoding="utf-8")
        self.assertIn('"execute"', copilot_agent)
        self.assertIn('"read"', copilot_agent)
        self.assertIn('"search"', copilot_agent)
        self.assertNotIn('"edit"', copilot_agent)
        self.assertNotIn("model:", copilot_agent)
        skill = self.root / ".claude" / "skills" / "sdlc-factory" / "SKILL.md"
        skill.write_text(skill.read_text(encoding="utf-8") + "\nextra\n", encoding="utf-8")
        self.assertEqual(self.run_tool("sync_adapters.py", "--check")[0], 1)

    def test_rejects_bad_frontmatter(self) -> None:
        self.write(".claude/skills/Bad_Name/SKILL.md", "---\nname: other\ndescription: x\n---\nbody\n")
        code, out = self.run_tool("sync_adapters.py")
        self.assertEqual(code, 1)
        self.assertIn("Bad_Name", out)


class PlatformWatchTests(ToolTestCase):
    def test_status_flags_unreviewed_and_touch_records(self) -> None:
        # Reset state: the copied sdlc/platform-watch.json reflects the real repo's history,
        # which drifts over time and must not affect this test.
        (self.root / "sdlc" / "platform-watch.json").unlink(missing_ok=True)
        code, out = self.run_tool("platform_watch.py", "status", "--strict")
        self.assertEqual(code, 1)
        self.assertIn("never checked", out)
        code, _ = self.run_tool("platform_watch.py", "touch", "github-copilot", "--note", "checked custom agents docs")
        self.assertEqual(code, 0)
        code, out = self.run_tool("platform_watch.py", "status")
        self.assertEqual(code, 0)
        self.assertIn("checked custom agents docs", out)
        copilot_line = next(line for line in out.splitlines() if line.startswith("github-copilot"))
        self.assertIn("last checked", copilot_line)
        self.assertNotIn("never checked", copilot_line)

    def test_touch_rejects_unknown_platform(self) -> None:
        code, _ = self.run_tool("platform_watch.py", "touch", "bogus-platform")
        self.assertEqual(code, 2)


class EventsTests(ToolTestCase):
    def test_emit_tail_and_validation(self) -> None:
        code, out = self.run_tool("events.py", "emit", "--type", "task.start", "--role", "developer",
                                  "--task", "TASK-001", "--ids", "UC-001, REQ-002")
        self.assertEqual(code, 0, out)
        event = json.loads(out)
        self.assertEqual(event["ids"], ["UC-001", "REQ-002"])
        self.assertNotEqual(self.run_tool("events.py", "emit", "--type", "bogus")[0], 0)
        files = list((self.root / ".sdlc" / "events").glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0].name, r"^\d{4}-\d{2}\.jsonl$")
        self.assertIn("TASK-001", self.run_tool("events.py", "tail", "--type", "task.start")[1])

    def test_hook_maps_claude_code_payloads_and_never_fails(self) -> None:
        payload = {"hook_event_name": "PreToolUse", "session_id": "abc123", "tool_name": "Task",
                   "tool_input": {"subagent_type": "developer", "description": "UC-001"}}
        self.assertEqual(self.run_tool("events.py", "hook", stdin=json.dumps(payload))[0], 0)
        self.run_tool("events.py", "hook", stdin=json.dumps({"hook_event_name": "SubagentStop", "session_id": "abc123"}))
        self.assertEqual(self.run_tool("events.py", "hook", stdin="not json")[0], 0)
        out = self.run_tool("events.py", "tail")[1]
        self.assertIn('"type": "subagent.start"', out)
        self.assertIn('"role": "developer"', out)
        self.assertIn('"type": "subagent.end"', out)


class BacklogSetupTests(ToolTestCase):
    def test_check_reports_missing_and_accepts_standard(self) -> None:
        code, out = self.run_tool("backlog_setup.py", "check")
        self.assertEqual(code, 1)
        self.assertIn("missing backlog/config.yml", out)
        config = self.run_tool("backlog_setup.py", "config")[1]
        self.assertIn('"In Review"', config)
        self.assertIn("auto_commit: false", config)
        self.write("backlog/config.yml", config)
        self.assertEqual(self.run_tool("backlog_setup.py", "check")[0], 0)
        self.write("backlog/config.yml", config.replace('"phase:ux", ', "").replace("auto_commit: false", "auto_commit: true"))
        out = self.run_tool("backlog_setup.py", "check")[1]
        self.assertIn("labels missing: phase:ux", out)
        self.assertIn("auto_commit must be false", out)


class ContextTests(ToolTestCase):
    def test_scan_ack_change_and_register(self) -> None:
        self.write("context/client/brief.md", "Shop for bikes")
        self.write("context/team/2026-10-01-kickoff.md", "Notes")
        code, out = self.run_tool("context.py", "scan", "--strict")
        self.assertEqual(code, 1)
        self.assertIn("2 new", out)
        self.assertEqual(self.run_tool("context.py", "ack", "context/client/brief.md", "--used-in", "brief.md")[0], 0)
        self.assertIn("1 new", self.run_tool("context.py", "scan")[1])
        self.run_tool("context.py", "ack", "--all", "--used-in", "brief.md")
        self.assertEqual(self.run_tool("context.py", "scan", "--strict")[0], 0)
        self.write("context/client/brief.md", "Shop for bikes and scooters")
        self.assertIn("changed  context/client/brief.md", self.run_tool("context.py", "scan")[1])
        self.assertEqual(self.run_tool("context.py", "register")[0], 0)
        register = (self.root / "docs" / "00-discovery" / "sources.md").read_text(encoding="utf-8")
        self.assertIn("| `context/client/brief.md` | client | pending |", register)
        self.assertIn("`context/team/2026-10-01-kickoff.md` | team |", register)

    def test_export_unsorted_and_removed(self) -> None:
        self.write("context/README.md", "ignored")
        self.write("context/client/.gitkeep", "")
        self.write("context/client/spec.docx", "binary")
        self.write("context/notes.txt", "loose")
        out = self.run_tool("context.py", "scan")[1]
        self.assertIn("export   context/client/spec.docx", out)
        self.assertIn("unsorted context/notes.txt", out)
        self.assertNotIn("README", out)
        self.assertNotIn(".gitkeep", out)
        self.write("context/client/spec.md", "text export")
        self.assertNotIn("export   context/client/spec.docx", self.run_tool("context.py", "scan")[1])
        self.run_tool("context.py", "ack", "--all", "--used-in", "brief.md")
        (self.root / "context" / "notes.txt").unlink()
        self.assertIn("removed  context/notes.txt", self.run_tool("context.py", "scan")[1])
        self.run_tool("context.py", "ack", "--all", "--used-in", "n/a")
        self.assertEqual(self.run_tool("context.py", "scan", "--strict")[0], 0)


if __name__ == "__main__":
    unittest.main()
