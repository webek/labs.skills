"""Tests for yamlish.py and spec.py (task specs). Run: python -m pytest sdlc/tools/tests/test_spec.py -q

Each test builds a temporary repository with sdlc/tools, the model and harness policies, the agents, and the
task template, because the tools resolve the repository root from their own location.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "sdlc" / "tools"))

SESSION_VARS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR",
                "CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "FACTORY_SESSION_ID",
                "FACTORY_PROJECT_DIR", "COPILOT_SESSION_ID")

GOOD_SPEC = """\
id: {id}
title: Add the health endpoint
covers: [UC-001]
role: developer
depends_on: [{deps}]
branch: feature/{id}-health-endpoint
goal: GET /health returns 200 with the build version.
context:
  - path: src/app.py
    why: the app factory where routes are registered
    lines: 1-20
change:
  - path: src/app.py
    action: modify
    what: register the /health route
  - path: tests/test_health.py
    action: create
    what: acceptance test for UC-001
contract: |
  GET /health -> 200 {{"status": "ok", "version": "string"}}
steps:
  - Write the failing test.
  - Add the route.
acceptance:
  - run: python -m pytest tests -q
    expect: all tests pass
  - check: README lists /health
out_of_scope:
  - authentication of the endpoint
limits:
  timeout_minutes: 5
notes: Keep the handler tiny.
"""


class ProjectCase(unittest.TestCase):
    """A temporary repository with sdlc/tools, the policies, the agents, and the task template."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "repo"
        self.outside = base / "outside"  # programs the runner may start live outside the repository
        self.outside.mkdir(parents=True)
        shutil.copytree(REPO / "sdlc" / "tools", self.root / "sdlc" / "tools",
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
        for name in ("models.json", "harnesses.json"):
            shutil.copy2(REPO / "sdlc" / name, self.root / "sdlc" / name)
        shutil.copytree(REPO / ".claude" / "agents", self.root / ".claude" / "agents")
        (self.root / "tasks").mkdir()
        shutil.copy2(REPO / "tasks" / "_template.yaml", self.root / "tasks" / "_template.yaml")
        self.write(".sdlc/flow.json", json.dumps({"collaboration": "solo", "ticket_pattern": "TA-\\d+"}))
        self.write("src/app.py", "def create_app():\n    return None\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, path: str, text: str) -> Path:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def backlog(self, task_id: str, status: str = "To Do", labels: tuple[str, ...] = ()) -> None:
        label_lines = "".join(f"  - {label}\n" for label in labels) or "  - phase:implementation\n"
        self.write(f"backlog/tasks/{task_id.lower()} - Item.md",
                   f"---\nid: {task_id}\ntitle: Item\nstatus: {status}\nlabels:\n{label_lines}---\n\nCovers: UC-001\n")

    def spec(self, task_id: str = "TA-7", deps: str = "", text: str | None = None) -> Path:
        return self.write(f"tasks/{task_id}.yaml", text if text is not None else GOOD_SPEC.format(id=task_id, deps=deps))

    def env(self, **extra: str) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in SESSION_VARS and not k.startswith("SDLC_")}
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(extra)
        return env

    def tool(self, name: str, *args: str, env: dict | None = None, timeout: int = 120) -> tuple[int, str]:
        p = subprocess.run([sys.executable, str(self.root / "sdlc" / "tools" / name), *args], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8", env=env or self.env(), timeout=timeout)
        return p.returncode, p.stdout + p.stderr


def dedent(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


# ---------- yamlish ----------

import yamlish  # noqa: E402


class YamlishTests(unittest.TestCase):
    def test_subset(self) -> None:
        doc = dedent('''
            # comment
            id: TA-1  # trailing comment
            title: "Quoted: yes"
            single: 'it''s'
            n: 5
            neg: -3
            f: 1.5
            yes: true
            no: false
            nothing: ~
            empty:
            url: http://x/y#frag
            covers: [UC-001, "BR-1, x", 3]
            none: []
            obj: {}
            items:
              - path: a.py
                why: because
              - plain
              -
                nested: 1
            seq_same_indent:
            - one
            - two  # c
            limits:
              max: 3
            ''')
        data = yamlish.parse(doc)
        self.assertEqual(data["id"], "TA-1")
        self.assertEqual(data["title"], "Quoted: yes")
        self.assertEqual(data["single"], "it's")
        self.assertEqual((data["n"], data["neg"], data["f"]), (5, -3, 1.5))
        self.assertIs(data["yes"], True)
        self.assertIs(data["no"], False)
        self.assertIsNone(data["nothing"])
        self.assertIsNone(data["empty"])
        self.assertEqual(data["url"], "http://x/y#frag")
        self.assertEqual(data["covers"], ["UC-001", "BR-1, x", 3])
        self.assertEqual((data["none"], data["obj"]), ([], {}))
        self.assertEqual(data["items"], [{"path": "a.py", "why": "because"}, "plain", {"nested": 1}])
        self.assertEqual(data["seq_same_indent"], ["one", "two"])
        self.assertEqual(data["limits"], {"max": 3})

    def test_block_scalars(self) -> None:
        doc = dedent('''
            lit: |
              def f(x):
                  return x

              end
            strip: |-
              a
              b


            keep: |+
              a

            fold: >
              one
              two

              three
                indented
              four
            foldstrip: >-
              x
              y
            digit: |2
                four spaces
            last: done
            ''')
        data = yamlish.parse(doc)
        self.assertEqual(data["lit"], "def f(x):\n    return x\n\nend\n")
        self.assertEqual(data["strip"], "a\nb")
        self.assertEqual(data["keep"], "a\n\n")
        self.assertEqual(data["fold"], "one two\nthree\n  indented\nfour\n")
        self.assertEqual(data["foldstrip"], "x y")
        self.assertEqual(data["digit"], "  four spaces\n")
        self.assertEqual(data["last"], "done")

    def test_errors_name_the_line(self) -> None:
        cases = {
            "a: 1\nb: &x 2": (2, "anchor"),
            "a: *x": (1, "alias"),
            "a: !!str x": (1, "tag"),
            "a: {b: 1}": (1, "flow mappings"),
            "a:\n\tb: 1": (2, "tab"),
            "a: 1\na: 2": (2, "duplicate key"),
            "a: b: c": (1, "quote it"),
            "a: x\n  y": (2, "multi-line plain"),
            "a: [[1]]": (1, "nested flow"),
            "a: [1, 2": (1, "unterminated flow list"),
            "---\na: 1\n---\nb: 2": (3, "several YAML documents"),
            "? a\n: b": (1, "complex keys"),
            'a: "x': (1, "unterminated quoted"),
            "a: 1\n  b: 2": (2, "multi-line plain"),
            "a:\n  - 1\n  b: 2": (3, "indentation"),
            "a: 'x' y": (1, "unexpected text"),
        }
        for text, (line, words) in cases.items():
            with self.subTest(text=text):
                with self.assertRaises(yamlish.YAMLError) as cm:
                    yamlish.parse(text)
                self.assertEqual(cm.exception.line, line, str(cm.exception))
                self.assertIn(words, str(cm.exception))
                self.assertTrue(str(cm.exception).startswith(f"line {line}:"))

    def test_dump_round_trip(self) -> None:
        data = {"a": [{"p": "x: y", "w": "multi\nline\n"}, {"q": 1}], "b": "#hash", "c": [], "d": None,
                "e": "true", "f": "plain text", "g": ["1", 2, False], "h": "no newline\nat end"}
        self.assertEqual(yamlish.parse(yamlish.dump(data)), data)

    def test_empty_document_and_bom(self) -> None:
        self.assertIsNone(yamlish.parse("# only a comment\n"))
        self.assertEqual(yamlish.parse("\ufeff---\na: 1\n"), {"a": 1})

    def test_template_parses(self) -> None:
        data = yamlish.parse((REPO / "tasks" / "_template.yaml").read_text(encoding="utf-8"))
        self.assertEqual(data["id"], "TASK-000")
        self.assertEqual(data["limits"]["max_changed_lines"], 200)
        self.assertIn("GET /api/example", data["contract"])


# ---------- spec.py ----------

class SpecValidateTests(ProjectCase):
    def test_good_spec_validates(self) -> None:
        self.backlog("TA-7")
        self.spec()
        code, out = self.tool("spec.py", "validate", "TA-7")
        self.assertEqual(code, 0, out)
        if shutil.which("backlog") is None:  # a machine without the backlog CLI (CI runner): one warning, nothing else
            self.assertEqual(out.strip().splitlines(),
                             ["TA-7: warn", "  warning: backlog CLI not found; task status read from backlog/ files"])
        else:
            self.assertIn("TA-7: ok", out)

    def test_errors(self) -> None:
        self.backlog("TA-8")
        bad = GOOD_SPEC.format(id="TA-8", deps="TA-99").replace("role: developer", "role: wizard") \
            .replace("feature/TA-8-health-endpoint", "feat/health") \
            .replace("GET /health returns 200 with the build version.", "x" * 201) \
            .replace("action: modify", "action: modify\n    extra: 1") + "colour: blue\n"
        bad = bad.replace("  - path: src/app.py\n    why", "  - path: src/missing.py\n    why")
        bad = bad.replace("acceptance:\n  - run: python -m pytest tests -q\n    expect: all tests pass\n"
                          "  - check: README lists /health\n", "acceptance: []\n")
        self.spec("TA-8", text=bad)
        code, out = self.tool("spec.py", "validate", "TA-8")
        self.assertEqual(code, 1, out)
        for words in ("unknown fields: colour", "role 'wizard'", "branch 'feat/health'", "goal is 201 characters",
                      "context[1]: src/missing.py does not exist", "change[1]: unknown keys extra",
                      "acceptance needs at least one", "depends_on: TA-99 is neither"):
            self.assertIn(words, out)

    def test_modify_of_missing_file_and_missing_backlog_task(self) -> None:
        self.write("backlog/tasks/.keep", "")
        text = GOOD_SPEC.format(id="TA-9", deps="").replace("path: src/app.py\n    action: modify",
                                                           "path: src/gone.py\n    action: delete")
        self.spec("TA-9", text=text)
        code, out = self.tool("spec.py", "validate", "TA-9")
        self.assertEqual(code, 1, out)
        self.assertIn("change[1]: src/gone.py does not exist (action delete)", out)
        self.assertIn("no Backlog task TA-9", out)

    def test_file_name_must_match_and_yaml_errors_have_lines(self) -> None:
        self.backlog("TA-7")
        self.spec("TA-10", text=GOOD_SPEC.format(id="TA-7", deps=""))
        code, out = self.tool("spec.py", "validate", "TA-10")
        self.assertEqual(code, 1)
        self.assertIn("does not match id TA-7", out)
        # invalid on line 2 for both parsers spec.py may use (PyYAML when installed, yamlish otherwise);
        # an anchor is not: PyYAML accepts it, so the test failed wherever PyYAML is installed
        self.spec("TA-11", text="id: TA-11\nrole: a: b\n")
        code, out = self.tool("spec.py", "validate", "TA-11")
        self.assertEqual(code, 1)
        self.assertIn("TA-11.yaml: line 2:", out)

    def test_too_big_warnings_and_strict(self) -> None:
        self.backlog("TA-12", labels=("phase:implementation",))
        text = GOOD_SPEC.format(id="TA-12", deps="").replace("covers: [UC-001]", "covers: [UC-001, UC-002]") \
            .replace("GET /health returns 200 with the build version.",
                     "Add login and logout and the session token refresh.") \
            .replace("steps:\n", "steps:\n" + "".join(f"  - step {n}\n" for n in range(8))) \
            .replace("  timeout_minutes: 5", "  timeout_minutes: 5\n  max_files: 9")
        self.spec("TA-12", text=text)
        code, out = self.tool("spec.py", "validate", "TA-12")
        self.assertEqual(code, 0, out)
        for words in ("covers 2 use cases", "' and ' twice", "10 steps", "max_files is 9", "review should be deep"):
            self.assertIn(words, out)
        code, out = self.tool("spec.py", "validate", "--strict", "TA-12")
        self.assertEqual(code, 1, out)
        self.assertIn("(strict)", out)

    def test_dependency_cycle(self) -> None:
        for sid, dep in (("TA-20", "TA-21"), ("TA-21", "TA-20")):
            self.backlog(sid)
            self.spec(sid, deps=dep)
        code, out = self.tool("spec.py", "validate")
        self.assertEqual(code, 1)
        self.assertIn("dependency cycle", out)

    def test_new_writes_from_template_and_refuses_overwrite(self) -> None:
        code, out = self.tool("spec.py", "new", "ta-30", "--role", "developer", "--branch",
                              "feature/TA-30-thing", "--title", "Do: the thing", "--covers", "UC-003", "BR-004")
        self.assertEqual(code, 0, out)
        data = yamlish.parse((self.root / "tasks" / "TA-30.yaml").read_text(encoding="utf-8"))
        self.assertEqual((data["id"], data["role"], data["branch"], data["title"], data["covers"]),
                         ("TA-30", "developer", "feature/TA-30-thing", "Do: the thing", ["UC-003", "BR-004"]))
        code, out = self.tool("spec.py", "new", "TA-30", "--role", "developer", "--branch", "feature/TA-30-thing")
        self.assertNotEqual(code, 0)
        self.assertIn("exists", out)


class SpecListReadyTests(ProjectCase):
    def test_ready_needs_todo_done_deps_and_no_running_run(self) -> None:
        self.backlog("TA-1", status="Done")
        self.backlog("TA-2")
        self.backlog("TA-3")
        self.backlog("TA-4", status="In Progress")
        self.spec("TA-2", deps="TA-1")
        self.spec("TA-3", deps="TA-2")
        self.spec("TA-4")
        code, out = self.tool("spec.py", "ready", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual([r["id"] for r in json.loads(out)], ["TA-2"])
        rows = {r["id"]: r for r in json.loads(self.tool("spec.py", "list", "--json")[1])}
        self.assertIn("waits for TA-2", rows["TA-3"]["why"])
        self.assertIn("status In Progress", rows["TA-4"]["why"])
        self.write(".sdlc/runs/TA-2-20260101T000000.json",
                   json.dumps({"id": "TA-2-20260101T000000", "task": "TA-2", "status": "running", "pid": os.getpid(),
                               "start": "2026-01-01T00:00:00+00:00"}))
        self.assertEqual(json.loads(self.tool("spec.py", "ready", "--json")[1]), [])
        self.write(".sdlc/runs/TA-2-20260101T000000.json",
                   json.dumps({"id": "TA-2-20260101T000000", "task": "TA-2", "status": "running", "pid": 999999,
                               "start": "2026-01-01T00:00:00+00:00"}))
        self.assertEqual([r["id"] for r in json.loads(self.tool("spec.py", "ready", "--json")[1])], ["TA-2"])

    def test_finished_run_is_not_ready_again(self) -> None:
        self.backlog("TA-2")
        self.spec("TA-2")
        run = {"id": "TA-2-20260101T000000", "task": "TA-2", "status": "error", "pid": 999999,
               "start": "2026-01-01T00:00:00+00:00", "end": "2026-01-01T00:10:00+00:00"}
        self.write(".sdlc/runs/TA-2-20260101T000000.json", json.dumps(run))
        # a failed run without an agent result may start again
        self.assertEqual([r["id"] for r in json.loads(self.tool("spec.py", "ready", "--json")[1])], ["TA-2"])
        for finished in ({"status": "ok"}, {"status": "error", "result": {"status": "blocked"}}):
            self.write(".sdlc/runs/TA-2-20260101T000000.json", json.dumps({**run, **finished}))
            self.assertEqual(json.loads(self.tool("spec.py", "ready", "--json")[1]), [], finished)
            rows = {r["id"]: r for r in json.loads(self.tool("spec.py", "list", "--json")[1])}
            self.assertIn("runner.py run --retry --tasks TA-2", rows["TA-2"]["why"])

    def test_captured_runs_are_not_runner_records(self) -> None:
        self.backlog("TA-2")
        self.spec("TA-2")
        capture = {"id": "test-20260101T000000", "kind": "capture", "label": "test", "status": "ok",
                   "start": "2026-01-01T00:00:00+00:00", "result_file": ".sdlc/runs/test-20260101T000000.json"}
        self.write(".sdlc/runs/test-20260101T000000.json", json.dumps(capture))
        code, out = self.tool("spec.py", "ready", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual([r["id"] for r in json.loads(out)], ["TA-2"])


class BriefTests(ProjectCase):
    def test_brief_is_compact_and_complete(self) -> None:
        self.backlog("TA-7")
        self.spec()
        code, out = self.tool("spec.py", "brief", "TA-7")
        self.assertEqual(code, 0, out)
        self.assertLess(len(out.encode("utf-8")), 6 * 1024, f"brief is {len(out.encode())} bytes")
        self.assertNotIn("tools: Read", out)  # no front matter of the role file
        self.assertIn("You are a senior developer", out)
        for words in ("# Task TA-7: Add the health endpoint", "Goal: GET /health", "Covers: UC-001",
                      "Branch: feature/TA-7-health-endpoint (switch to it if it exists, otherwise create it from origin/main)", "src/app.py (lines 1-20)",
                      "- create tests/test_health.py", '"status": "ok"', "run `python -m pytest tests -q`",
                      "Out of scope", "Do not run the backlog CLI", "do not edit backlog/", "Do not poll CI",
                      "github_setup.py check", "--type task.start --role developer --task TA-7 --ids UC-001",
                      '{"task": "TA-7", "status": "done|blocked|failed"'):
            self.assertIn(words, out)
        self.assertNotIn("SDLC_RUNNER_TASK is set", out)  # only runner sessions get the headless note
        self.assertNotIn("Review findings", out)

    def test_notes_file_is_appended_to_the_brief(self) -> None:
        self.backlog("TA-7")
        self.spec()
        notes = self.write("review.md", "- F1: the handler returns 500 on a missing version\n")
        code, out = self.tool("spec.py", "brief", "TA-7", "--notes-file", str(notes))
        self.assertEqual(code, 0, out)
        self.assertIn("## Review findings to fix\n- F1: the handler returns 500", out)
        self.assertLess(out.index("Review findings"), out.index("## Execution rules"))
        code, out = self.tool("spec.py", "brief", "TA-7", "--notes-file", str(self.root / "missing.md"))
        self.assertNotEqual(code, 0)
        self.assertIn("cannot read --notes-file", out)

    def test_runner_brief_has_the_headless_note(self) -> None:
        import spec  # noqa: PLC0415
        data = spec.normalized(yamlish.parse(GOOD_SPEC.format(id="TA-7", deps="")))
        self.assertIn("SDLC_RUNNER_TASK is set", spec.brief(data, runner=True))
        self.assertNotIn("SDLC_RUNNER_TASK is set", spec.brief(data))

    def test_long_role_file_is_cut_to_its_first_section(self) -> None:
        body = "Short intro of the role.\n\n## Details\n" + ("Long rule text. " * 400)
        self.write(".claude/agents/developer.md", "---\nname: developer\ntools: Read\n---\n\n" + body)
        self.backlog("TA-7")
        self.spec()
        out = self.tool("spec.py", "brief", "TA-7")[1]
        self.assertIn("Short intro of the role.", out)
        self.assertNotIn("Long rule text.", out)
        self.assertIn("full text: .claude/agents/developer.md", out)

    def test_template_brief_size(self) -> None:
        import spec  # noqa: PLC0415
        data = spec.normalized(yamlish.parse((REPO / "tasks" / "_template.yaml").read_text(encoding="utf-8")))
        self.assertLess(len(spec.brief(data).encode("utf-8")), 6 * 1024)


if __name__ == "__main__":
    unittest.main()
