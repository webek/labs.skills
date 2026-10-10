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
sys.path.insert(0, str(REPO / "sdlc" / "tools"))


class ToolTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        shutil.copytree(REPO / "sdlc", self.root / "sdlc",
                        ignore=shutil.ignore_patterns("__pycache__", "node_modules", ".venv", "dist"))
        shutil.copytree(REPO / ".claude", self.root / ".claude")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_tool(self, tool: str, *args: str, stdin: str | None = None, env: dict | None = None) -> tuple[int, str]:
        p = subprocess.run([sys.executable, str(self.root / "sdlc" / "tools" / tool), *args],
                           cwd=self.root, capture_output=True, text=True, input=stdin, encoding="utf-8",
                           env=env)
        return p.returncode, p.stdout + p.stderr

    def write(self, path: str, text: str) -> Path:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def init(self, collaboration: str = "solo") -> int:
        return self.run_tool("state.py", "init", "--name", "Demo", "--client", "ACME", "--collaboration",
                             collaboration, "--skip-backlog")[0]

    def task(self, number: int, status: str, labels: list[str], covers: str = "") -> None:
        label_lines = "".join(f"  - {label}\n" for label in labels)
        self.write(f"backlog/tasks/task-{number:03d} - Item.md",
                   f"---\nid: TASK-{number:03d}\ntitle: Item\nstatus: {status}\nlabels:\n{label_lines}---\n\n"
                   f"## Description\n\nCovers: {covers}\n")


class StateTests(ToolTestCase):
    def test_init_allocates_ids_and_validates(self) -> None:
        self.assertEqual(self.init(), 0)
        self.assertFalse((self.root / ".sdlc" / "tasks.md").exists())
        self.assertIn("REQ-001", self.run_tool("state.py", "next-id", "REQ")[1])
        self.assertIn("REQ-002", self.run_tool("state.py", "next-id", "req")[1])
        self.assertIn("ADR-0001", self.run_tool("state.py", "next-id", "ADR")[1])
        self.assertIn("FB-001", self.run_tool("state.py", "next-id", "FB")[1])
        self.assertEqual(self.run_tool("state.py", "next-id", "UC", "--count", "3")[1].split(),
                         ["UC-001", "UC-002", "UC-003"])
        self.assertNotEqual(self.run_tool("state.py", "next-id", "XYZ")[0], 0)
        self.assertEqual(self.run_tool("state.py", "validate")[0], 0)
        self.assertFalse((self.root / ".sdlc" / ".state.lock").exists())
        self.assertIn("collaboration: solo", self.run_tool("state.py", "status")[1])

    def test_init_requires_collaboration(self) -> None:
        code, out = self.run_tool("state.py", "init", "--name", "Demo", "--client", "ACME", "--skip-backlog")
        self.assertNotEqual(code, 0)
        self.assertIn("--collaboration", out)

    def test_gate_blocks_later_phases_and_needs_its_phase(self) -> None:
        self.init()
        code, out = self.run_tool("state.py", "set-phase", "implementation")
        self.assertNotEqual(code, 0)
        self.assertIn("G1", out)
        code, out = self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")
        self.assertNotEqual(code, 0)
        self.assertIn("follows 'ux'", out)
        self.assertEqual(self.run_tool("state.py", "gate", "G1", "pending", "--by", "orchestrator")[0], 0)
        self.run_tool("state.py", "set-phase", "ux")
        self.assertEqual(self.run_tool("state.py", "gate", "G1", "approved", "--by", "Jan")[0], 0)
        self.assertEqual(self.run_tool("state.py", "set-phase", "implementation")[0], 0)
        self.assertNotEqual(self.run_tool("state.py", "complete-phase", "deployment")[0], 0)
        events = self.run_tool("events.py", "tail")[1]
        self.assertIn('"type": "gate.decided"', events)
        self.assertIn('"phase": "implementation"', events)

    def test_init_requires_backlog_cli(self) -> None:
        env = {**os.environ, "PATH": str(self.root)}
        code, out = self.run_tool("state.py", "init", "--name", "Demo", "--client", "ACME", "--collaboration", "team",
                                  env=env)
        self.assertNotEqual(code, 0)
        self.assertIn("npm i -g backlog.md", out)
        self.assertFalse((self.root / ".sdlc" / "state.json").exists())

    def test_checkpoint_lifecycle(self) -> None:
        self.init()
        self.assertEqual(self.run_tool("state.py", "checkpoint", "add", "CP-001", "--covers", "UC-001")[0], 0)
        self.assertNotEqual(self.run_tool("state.py", "checkpoint", "add", "CP-001")[0], 0)
        self.assertIn("CP-001", self.run_tool("state.py", "status")[1])
        self.run_tool("state.py", "checkpoint", "set", "CP-001", "--status", "accepted")
        self.assertIn("awaiting review: none", self.run_tool("state.py", "status")[1])

    def test_stale_lock_is_replaced(self) -> None:
        self.init()
        lock = self.write(".sdlc/.state.lock", "1")
        old = lock.stat().st_mtime - 120
        os.utime(lock, (old, old))
        self.assertEqual(self.run_tool("state.py", "next-id", "REQ")[0], 0)


class FlowTests(ToolTestCase):
    def test_default_is_solo_and_team_profile(self) -> None:
        cfg = json.loads(self.run_tool("flow.py", "show")[1])
        self.assertEqual(cfg["collaboration"], "solo")
        self.assertEqual(cfg["approvals"], {"main": 0, "release": 0})
        self.assertIn("sdlc/review", cfg["required_checks"])
        self.assertEqual(self.run_tool("flow.py", "init", "--collaboration", "team")[0], 0)
        self.assertNotEqual(self.run_tool("flow.py", "init", "--collaboration", "solo")[0], 0)
        cfg = json.loads(self.run_tool("flow.py", "show")[1])
        self.assertEqual(cfg["approvals"], {"main": 1, "release": 2})
        self.assertTrue(cfg["prevent_self_review"])
        self.assertNotIn("sdlc/review", cfg["required_checks"])
        cfg = json.loads(self.run_tool("flow.py", "set", "--regulated", "--org", "acme", "--add-check", "build")[1])
        self.assertEqual(cfg["approvals"]["main"], 2)
        self.assertIn("build", cfg["required_checks"])
        self.assertNotEqual(self.run_tool("flow.py", "set", "--ticket-pattern", "ABC-(")[0], 0)

    def test_set_needs_a_chosen_profile_and_init_keeps_it(self) -> None:
        code, out = self.run_tool("flow.py", "set", "--org", "acme")
        self.assertNotEqual(code, 0)
        self.assertIn("chosen first", out)
        self.assertFalse((self.root / ".sdlc" / "flow.json").exists())
        self.run_tool("flow.py", "init", "--collaboration", "solo")
        code, out = self.run_tool("state.py", "init", "--name", "Demo", "--client", "ACME", "--collaboration", "team",
                                  "--skip-backlog")
        self.assertNotEqual(code, 0)
        self.assertIn("already sets collaboration 'solo'", out)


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
        self.assertIn("no automated test", self.run_tool("trace_check.py", "--phase", "implementation", "--final")[1])
        self.assertIn("no automated test", self.run_tool("trace_check.py", "--phase", "verification")[1])
        self.write("tests/login.spec.ts", "describe('UC-001 login', () => {});")
        self.assertEqual(self.run_tool("trace_check.py", "--phase", "implementation", "--final")[0], 0)
        self.assertIn("no manual test scenario", self.run_tool("trace_check.py", "--phase", "acceptance")[1])

    def test_implementation_checks_only_implemented_use_cases(self) -> None:
        self.write("docs/01-requirements/requirements.md", self.REQ)
        self.write("docs/02-use-cases/UC-001-login.md", "# UC-001\n- Covers: REQ-001\n")
        self.write("docs/02-use-cases/UC-002-logout.md", "# UC-002\n- Covers: REQ-001\n")
        self.task(1, "In Progress", ["phase:implementation"], "UC-001")
        self.assertEqual(self.run_tool("trace_check.py", "--phase", "implementation")[0], 0)
        code, out = self.run_tool("trace_check.py", "--phase", "implementation", "--require", "feature/UC-002-logout")
        self.assertEqual(code, 1)
        self.assertIn("UC-002 has no automated test", out)
        self.task(1, "In Review", ["phase:implementation"], "UC-001")
        self.assertIn("UC-001 has no automated test", self.run_tool("trace_check.py", "--phase", "implementation")[1])

    def test_test_reference_conventions(self) -> None:
        from trace_check import UC_IN_TEST
        found = lambda text: {a or b for a, b in UC_IN_TEST.findall(text)}  # noqa: E731
        self.assertEqual(found("public class PasswordReset_UC012Tests"), {"012"})
        self.assertEqual(found("class TestUC012:"), {"012"})
        self.assertEqual(found("def test_uc_012_reset():"), {"012"})
        self.assertEqual(found("x = func_012()"), set())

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
        self.assertEqual(self.run_tool("trace_check.py", "--phase", "implementation", "--final")[0], 1)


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
        for ok in ["feature/UC-001-login", "fix/BUG-002-null-total", "hotfix/BUG-003-invoice",
                   "feature/TASK-005-requirements", "fix/FB-003-button-label", "backport/123-to-release/1.4",
                   "release/1.0", "main", "dependabot/npm_and_yarn/vite-8.4.0"]:
            self.assertEqual(self.run_tool("git_lint.py", "branch", ok)[0], 0, ok)
        for bad in ["feature/login", "Feature/X", "hotfix/login", "release/v1.0.0", "develop",
                    "phase/04-architecture", "feat/UC-001-login", "chore/update-deps", "feature/ABC-12-export"]:
            self.assertEqual(self.run_tool("git_lint.py", "branch", bad)[0], 1, bad)

    def test_company_ticket_pattern(self) -> None:
        self.run_tool("flow.py", "init", "--collaboration", "team", "--ticket-pattern", r"ABC-\d+")
        self.assertEqual(self.run_tool("git_lint.py", "branch", "feature/ABC-12-export-pdf")[0], 0)
        self.assertEqual(self.run_tool("git_lint.py", "title", "feat(export): add pdf export [ABC-12]")[0], 0)

    def test_pr_title_depends_on_profile(self) -> None:
        self.assertEqual(self.run_tool("git_lint.py", "title", "feat(cart): add coupon [UC-004]")[0], 0)
        self.assertEqual(self.run_tool("git_lint.py", "title", "Coupons")[0], 1)
        self.assertEqual(self.run_tool("git_lint.py", "title", "docs(readme): explain setup")[0], 0)
        self.run_tool("flow.py", "init", "--collaboration", "team")
        self.assertEqual(self.run_tool("git_lint.py", "title", "docs(readme): explain setup")[0], 1)
        self.assertEqual(self.run_tool("git_lint.py", "title", "docs(readme): explain setup [TASK-002]")[0], 0)
        self.assertEqual(self.lint_commit("docs: wip"), 0)

    def test_release_pr_body(self) -> None:
        for body, code in [("## Release PR\nOn main: #123\n", 0), ("On main: n/a: code removed on main\n", 0),
                           ("On main: <!-- #123 or n/a -->\n", 1), ("nothing\n", 1)]:
            self.write("body.md", body)
            self.assertEqual(self.run_tool("git_lint.py", "release-body", str(self.root / "body.md"))[0], code, body)


class GuardTests(ToolTestCase):
    def guard(self, command: str, tool: str = "Bash") -> int:
        payload = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(self.root)}
        return self.run_tool("guard_command.py", stdin=json.dumps(payload))[0]

    def guard_file(self, path: str, *only_write: str) -> int:
        payload = {"tool_name": "Edit", "tool_input": {"file_path": str(self.root / path)}, "cwd": str(self.root)}
        args = ["--only-write", *only_write] if only_write else []
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)}
        return self.run_tool("guard_command.py", *args, stdin=json.dumps(payload), env=env)[0]

    def test_blocks_never_list_and_human_actions(self) -> None:
        for cmd in ["git push origin main", "git push origin HEAD:main", "git push origin HEAD:refs/heads/main",
                    "git -C . push origin main", "bash -c 'git push origin main'", "echo $(git push origin main)",
                    "git push origin release/1.4", "git push --force origin feature/x", "git push -f",
                    "git push --force-with-lease", "git push --force-with-lease origin feature/UC-001-a:main",
                    "git push --no-verify origin feature/UC-001-a", "git push origin v1.0.0", "git push --tags",
                    "git push origin --delete feature/UC-001-a", "git tag -a v1.0.0 -m release",
                    "git -c core.hooksPath=/dev/null commit -m x", "SDLC_ALLOW_MAIN_PUSH=1 git push",
                    "terraform apply", "tofu destroy", "rm -rf /", "rm -rf .", "rm -r -f /", "rm -rf .git",
                    "npm publish", "gh pr merge 3 --admin", "gh pr merge 3 --merge", "gh pr review 3 --approve",
                    "gh release create v1.0.0", "gh api repos/o/r/rulesets -f name=x", "gh repo delete o/r",
                    "kubectl delete ns app", "psql -c 'DROP DATABASE app'",
                    "python sdlc/tools/state.py gate G1 approved --by Jan",
                    "python sdlc/tools/flow.py set --collaboration solo", "python sdlc/tools/github_setup.py apply",
                    "python -m http.server 8000 --bind 0.0.0.0 --directory docs/04-ux/prototype"]:
            self.assertEqual(self.guard(cmd), 2, cmd)
        self.assertEqual(self.guard("Remove-Item -Recurse -Force C:\\", tool="PowerShell"), 2)

    def test_allows_normal_work(self) -> None:
        for cmd in ["git push -u origin feature/UC-001-main-menu", "terraform plan", "rm -rf ./build", "npm test",
                    "gh pr create --fill", "git commit -m 'docs: x; y && z'", "gh pr merge 3 --squash --auto",
                    "git push --force-with-lease origin feature/UC-001-main-menu", "git tag cp/CP-001 origin/main",
                    "git push origin cp/CP-001", "python sdlc/tools/state.py gate G1 pending --by orchestrator",
                    "gh api repos/o/r/statuses/abc -f state=success -f context=sdlc/review",
                    "git config core.hooksPath sdlc/hooks", "python sdlc/tools/github_setup.py plan"]:
            self.assertEqual(self.guard(cmd), 0, cmd)

    def test_tool_owned_files_and_scoped_writers(self) -> None:
        (self.root / ".git").mkdir()
        for path in [".sdlc/state.json", ".sdlc/flow.json", "docs/traceability.md", ".github/agents/x.agent.md",
                     "backlog/tasks/task-001 - X.md", ".env"]:
            self.assertEqual(self.guard_file(path), 2, path)
        for path in ["docs/01-requirements/requirements.md", ".env.example", "src/app.py"]:
            self.assertEqual(self.guard_file(path), 0, path)
        self.assertEqual(self.guard_file("src/app.py", "docs/06-quality/"), 2)
        self.assertEqual(self.guard_file("docs/06-quality/security-report.md", "docs/06-quality/"), 0)

    def test_factory_and_copilot_payloads(self) -> None:
        (self.root / ".git").mkdir()
        env = {**os.environ, "FACTORY_PROJECT_DIR": str(self.root)}
        env.pop("CLAUDE_PROJECT_DIR", None)
        cases = [
            ({"tool_name": "Execute", "tool_input": {"command": "git push origin main"}}, 2),
            ({"tool_name": "Execute", "tool_input": {"command": "npm test"}}, 0),
            ({"tool_name": "Create", "tool_input": {"file_path": str(self.root / ".sdlc" / "state.json")}}, 2),
            ({"tool_name": "ApplyPatch", "tool_input": {"input": "*** Begin Patch\n*** Update File: docs/traceability.md\n"}}, 2),
            ({"tool_name": "ApplyPatch", "tool_input": {"input": "*** Begin Patch\n*** Add File: src/app.py\n"}}, 0),
            ({"tool_name": "Write", "tool_input": {"path": ".sdlc/flow.json"}, "cwd": str(self.root)}, 2),
            ({"toolName": "bash", "toolArgs": json.dumps({"command": "gh pr review 3 --approve"})}, 2),
        ]
        for payload, code in cases:
            self.assertEqual(self.run_tool("guard_command.py", stdin=json.dumps(payload), env=env)[0], code, payload)

    def test_unreadable_payload_is_blocked(self) -> None:
        self.assertEqual(self.run_tool("guard_command.py", stdin="not json")[0], 2)

    def test_hook_wrapper_fails_closed_without_python(self) -> None:
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("sh not available")
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})
        p = subprocess.run([sh, str(self.root / "sdlc" / "tools" / "hook.sh"), "guard"], input=payload,
                           capture_output=True, text=True, env={**os.environ, "PATH": str(self.root / "empty")})
        self.assertEqual(p.returncode, 2, p.stderr)
        p = subprocess.run([sh, str(self.root / "sdlc" / "tools" / "hook.sh"), "events"], input="{}",
                           capture_output=True, text=True, env={**os.environ, "PATH": str(self.root / "empty")})
        self.assertEqual(p.returncode, 0)


class StopHookTests(ToolTestCase):
    def stop(self, **payload: object) -> str:
        return self.run_tool("stop_check.py", stdin=json.dumps(payload))[1].strip()

    def test_blocks_while_phase_has_open_tasks(self) -> None:
        self.assertEqual(self.stop(), "")
        self.init()
        self.run_tool("state.py", "set-phase", "requirements")
        self.task(1, "To Do", ["phase:requirements"])
        self.task(2, "In Progress", ["phase:requirements", "blocked"])
        self.task(3, "To Do", ["phase:discovery"])
        result = json.loads(self.stop())
        self.assertEqual(result["decision"], "block")
        self.assertIn("TASK-001", result["reason"])
        self.assertNotIn("TASK-002", result["reason"])
        self.assertEqual(self.stop(stop_hook_active=True), "")
        self.task(1, "In Review", ["phase:requirements"])
        self.assertEqual(self.stop(), "")

    def test_gate_and_supervised_mode_allow_stop(self) -> None:
        self.init()
        self.run_tool("state.py", "set-phase", "ux")
        self.task(1, "To Do", ["phase:ux"])
        self.assertIn("block", self.stop())
        self.write("docs/gates/G1-report.md", "# G1")
        self.assertEqual(self.stop(), "")
        (self.root / "docs" / "gates" / "G1-report.md").unlink()
        self.run_tool("state.py", "project", "--mode", "supervised")
        self.assertEqual(self.stop(), "")


class HumanInputTests(ToolTestCase):
    def prompt(self, text: str) -> str:
        return self.run_tool("human_input.py", stdin=json.dumps({"prompt": text}))[1]

    def test_records_gate_checkpoint_and_answer(self) -> None:
        self.assertEqual(self.prompt("G1 approved").strip(), "")
        self.init()
        self.assertIn("could not record G1", self.prompt("G1 approved"))
        self.run_tool("state.py", "set-phase", "ux")
        out = self.prompt("Thanks!\nG1 approved-with-changes: 1) CSV export\n2) Google login")
        self.assertIn("recorded G1 approved-with-changes", out)
        state = json.loads((self.root / ".sdlc" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["gates"]["G1"]["status"], "approved-with-changes")
        self.assertIn("Google login", state["gates"]["G1"]["notes"])
        decision = next((self.root / "context" / "team").glob("*-decision-G1.md")).read_text(encoding="utf-8")
        self.assertIn("approved-with-changes", decision)
        self.run_tool("state.py", "checkpoint", "add", "CP-001")
        self.assertIn("recorded CP-001 rejected", self.prompt("CP-001 rejected: login fails"))
        self.assertIn("recorded answer to Q-003", self.prompt("Q-003: B, limit 50"))
        self.assertEqual(self.prompt("please continue").strip(), "")


class PathsTests(ToolTestCase):
    def test_linked_worktree_points_to_main_checkout(self) -> None:
        from paths import main_worktree
        main = self.root / "main"
        (main / ".git" / "worktrees" / "dev1").mkdir(parents=True)
        (main / ".git" / "worktrees" / "dev1" / "commondir").write_text("../..\n", encoding="utf-8")
        tree = self.root / "wt"
        tree.mkdir()
        (tree / ".git").write_text(f"gitdir: {(main / '.git' / 'worktrees' / 'dev1').as_posix()}\n", encoding="utf-8")
        self.assertEqual(main_worktree(tree).resolve(), main.resolve())
        self.assertEqual(main_worktree(main), main)


class SyncAdaptersTests(ToolTestCase):
    def test_generates_and_detects_drift(self) -> None:
        self.assertEqual(self.run_tool("sync_adapters.py", "--check")[0], 1)
        self.assertEqual(self.run_tool("sync_adapters.py")[0], 0)
        self.assertEqual(self.run_tool("sync_adapters.py", "--check")[0], 0)
        droid = (self.root / ".factory" / "droids" / "code-reviewer.md").read_text(encoding="utf-8")
        self.assertIn('"Execute"', droid)
        self.assertNotIn('"Edit"', droid)
        self.assertIn("model: inherit", droid)
        self.assertNotIn("hooks:", droid)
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

    def test_hooks_for_factory_and_copilot(self) -> None:
        self.assertEqual(self.run_tool("sync_adapters.py")[0], 0)
        factory = json.loads((self.root / ".factory" / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(factory["PreToolUse"][0]["matcher"], "Execute|Edit|ApplyPatch|Create")
        self.assertIn("$FACTORY_PROJECT_DIR/sdlc/tools/hook.sh\" guard", factory["PreToolUse"][0]["hooks"][0]["command"])
        self.assertNotIn("SubagentStart", factory)
        copilot = json.loads((self.root / ".github" / "hooks" / "sdlc.json").read_text(encoding="utf-8"))
        self.assertEqual(copilot["version"], 1)
        guard = copilot["hooks"]["PreToolUse"][0]
        self.assertIn("hook.ps1') guard", guard["powershell"])
        self.assertEqual(guard["env"], {"SDLC_PLATFORM": "copilot"})
        self.assertIn("Stop", copilot["hooks"])

    def test_agents_cannot_spawn_agents(self) -> None:
        for agent in (self.root / ".claude" / "agents").glob("*.md"):
            tools = next(line for line in agent.read_text(encoding="utf-8").splitlines() if line.startswith("tools:"))
            self.assertNotIn("Agent", tools, agent.name)
            self.assertNotIn("Task", tools, agent.name)


class GithubSetupTests(ToolTestCase):
    def test_plan_follows_profile(self) -> None:
        out = self.run_tool("github_setup.py", "plan")[1]
        self.assertIn('"required_approving_review_count": 0', out)
        self.assertIn('"context": "sdlc/review"', out)
        self.assertIn('"actor_type": "RepositoryRole"', out)
        self.assertIn('"allowed_merge_methods": [\n          "squash"', out)
        self.run_tool("flow.py", "init", "--collaboration", "team")
        code, out = self.run_tool("github_setup.py", "plan")
        self.assertNotEqual(code, 0)
        self.assertIn("--org", out)
        self.run_tool("flow.py", "set", "--org", "acme", "--regulated")
        out = self.run_tool("github_setup.py", "plan")[1]
        self.assertIn('"required_approving_review_count": 2', out)
        self.assertIn("<team:release-managers>", out)
        self.assertIn("<team:prod-approvers>", out)
        self.assertIn('"prevent_self_review": true', out)
        self.assertNotIn("sdlc/review", out)
        self.assertEqual(self.run_tool("github_setup.py", "codeowners")[0], 0)
        self.assertIn("@acme/release-managers", (self.root / ".github" / "CODEOWNERS").read_text(encoding="utf-8"))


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

    def test_hook_pairs_subagent_start_and_end(self) -> None:
        start = {"hook_event_name": "SubagentStart", "session_id": "abc123", "agent_id": "a1", "agent_type": "developer"}
        self.assertEqual(self.run_tool("events.py", "hook", stdin=json.dumps(start))[0], 0)
        self.run_tool("events.py", "hook", stdin=json.dumps({**start, "hook_event_name": "SubagentStop"}))
        self.run_tool("events.py", "hook", stdin=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Agent"}))
        self.assertEqual(self.run_tool("events.py", "hook", stdin="not json")[0], 0)
        events = [json.loads(line) for line in self.run_tool("events.py", "tail")[1].splitlines()]
        self.assertEqual([e["type"] for e in events], ["subagent.start", "subagent.end"])
        self.assertTrue(all(e["agent"] == "a1" and e["role"] == "developer" for e in events))

    def test_hook_records_platform_once(self) -> None:
        env = {**os.environ, "SDLC_PLATFORM": "copilot"}
        payload = json.dumps({"hook_event_name": "SessionStart", "session_id": "s-1", "source": "startup"})
        for _ in range(2):  # Copilot CLI runs .github/hooks and .claude/settings.json hooks
            self.run_tool("events.py", "hook", stdin=payload, env=env)
        events = [json.loads(line) for line in self.run_tool("events.py", "tail")[1].splitlines()]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["platform"], "copilot")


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

    def test_read_tasks_parses_labels_and_covers(self) -> None:
        from backlog_setup import read_tasks
        self.task(1, "In Progress", ["phase:ux", "blocked"], "UC-001, REQ-002")
        self.write("backlog/completed/task-002 - Done.md", "---\nid: task-2\ntitle: Done\nlabels: [a, b]\n---\n")
        tasks = {t["id"]: t for t in read_tasks(self.root)}
        self.assertEqual(tasks["TASK-001"]["labels"], ["phase:ux", "blocked"])
        self.assertEqual(tasks["TASK-001"]["covers"], "UC-001, REQ-002")
        self.assertEqual(tasks["TASK-2"]["status"], "Done")
        self.assertEqual(tasks["TASK-2"]["labels"], ["a", "b"])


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


class EvalCheckTests(ToolTestCase):
    def test_reports_missing_project_state(self) -> None:
        code, out = self.run_tool("eval_check.py", str(self.root), "--until", "requirements")
        self.assertEqual(code, 1)
        self.assertIn("project state", out)


if __name__ == "__main__":
    unittest.main()
