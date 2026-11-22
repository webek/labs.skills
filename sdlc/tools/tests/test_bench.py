"""Tests of the model benchmark (sdlc/bench/bench.py) without model calls or a .NET SDK.

A fake `claude` and a fake `dotnet` stand in for the real programs; the hidden suite runs against the Python
reference implementation of the brief.
"""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BENCH = ROOT / "sdlc" / "bench" / "bench.py"


def load_bench():
    spec = importlib.util.spec_from_file_location("bench_under_test", BENCH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    return module


FAKE_CLAUDE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, sys, subprocess, pathlib
    if "--version" in sys.argv:
        print("0.0.0 (fake)"); sys.exit(0)
    prompt = sys.stdin.read(); stage = os.environ.get("BENCH_STAGE"); ws = pathlib.Path.cwd()
    model = sys.argv[sys.argv.index("--model") + 1]
    def commit(msg):
        subprocess.run(["git", "add", "-A"], cwd=ws); subprocess.run(["git", "commit", "-qm", msg], cwd=ws)
    reply = "done"
    if stage == "design":
        (ws / "docs" / "design.md").write_text("# Design\\n")
        (ws / "tasks").mkdir(exist_ok=True)
        for i in range(1, 4):
            (ws / f"tasks/T0{i}.yaml").write_text(
                f"id: T0{i}\\ntitle: Task {i}\\ngoal: g\\nchange:\\n  - path: src/x.cs\\n    action: create\\n"
                "    what: w\\nacceptance:\\n  - run: dotnet test\\n    expect: ok\\n")
        commit("design")
    elif stage == "implement":
        tid = prompt.split("tasks/")[1][:3]
        d = ws / "src" / "DeskBooking.Api"; d.mkdir(parents=True, exist_ok=True)
        (d / f"{tid}.cs").write_text("namespace X;\\npublic static class C\\n{\\n    public static int Run(int x)\\n"
                                    "    {\\n        if (x > 1) { x++; }\\n        return x;\\n    }\\n}\\n")
        if tid == "T02":
            (ws / "FAIL_ONCE").write_text("x")
        commit(tid)
    elif stage == "review":
        reply = '```json\\n{"findings": [{"severity": "major", "file": "a.cs", "issue": "i", "fix": "f"}]}\\n```'
    elif stage == "judge":
        reply = '{"scores": {"correctness": 7, "security": 6, "robustness": 5, "simplicity": 8, ' \\
                '"readability": 7, "tests": 4}, "overall": 6.5}'
    if os.environ.get("FAKE_LIMIT") and stage == "implement":
        print(json.dumps({"type": "result", "is_error": True, "result": "Claude AI usage limit reached"}))
        sys.exit(1)
    u = {"inputTokens": 1000, "outputTokens": 500, "cacheReadInputTokens": 20000, "cacheCreationInputTokens": 3000,
         "costUSD": 0.05}
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 7, "result": reply,
                      "total_cost_usd": 0.05, "modelUsage": {model: u}}))
    ''')

FAKE_DOTNET = textwrap.dedent('''\
    #!/usr/bin/env python3
    import sys, pathlib
    a = sys.argv[1:]
    if "--version" in a:
        print("10.0.100"); sys.exit(0)
    cwd = pathlib.Path.cwd()
    if (cwd / "FAIL_ONCE").exists() and a[0] == "build":
        (cwd / "FAIL_ONCE").unlink(); print("Program.cs(3,1): error CS1002: ; expected"); sys.exit(1)
    if a[0] == "build" and any("AnalysisMode" in x for x in a):
        print("/w/src/DeskBooking.Api/T01.cs(4,5): warning CA1502: too complex")
    if a[0] == "test" and "--results-directory" in a:
        d = pathlib.Path(a[a.index("--results-directory") + 1]); d.mkdir(parents=True, exist_ok=True)
        (d / "t.trx").write_text('<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010">'
                                 '<ResultSummary><Counters total="5" passed="5" failed="0"/></ResultSummary></TestRun>')
    sys.exit(0)
    ''')


@unittest.skipIf(os.name == "nt", "fake programs are POSIX scripts")
class BenchEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        for name, body in (("claude", FAKE_CLAUDE), ("dotnet", FAKE_DOTNET)):
            p = tmp / name
            p.write_text(body)
            p.chmod(p.stat().st_mode | stat.S_IEXEC)
        cfg = json.loads((ROOT / "sdlc" / "bench" / "bench.json").read_text())
        cfg["out_dir"] = str(tmp / "out")
        cfg["reps"] = 1
        (tmp / "bench.json").write_text(json.dumps(cfg))
        ref = ROOT / "sdlc" / "bench" / "tasks" / "deskbooking" / "hidden" / "reference_app.py"
        cls.env = {"BENCH_CONFIG": str(tmp / "bench.json"), "BENCH_CLAUDE": str(tmp / "claude"),
                   "BENCH_DOTNET": str(tmp / "dotnet"),
                   "BENCH_APP_CMD": "\x1f".join([sys.executable, str(ref), "--port", "{port}", "--db", "{db}"])}
        cls.out = tmp / "out"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_bench(self, *args, extra=None):
        old = dict(os.environ)
        os.environ.update(self.env)
        os.environ.update(extra or {})
        try:
            bench = load_bench()
            return bench, bench.main(list(args))
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_run_resume_and_report(self):
        bench, code = self.run_bench("run", "--name", "t1", "--task", "deskbooking", "--variants", "fable-opus,opus-sonnet")
        self.assertEqual(code, 0)
        m = json.loads((self.out / "t1" / "fable-opus" / "rep-1" / "metrics.json").read_text())
        self.assertTrue(m["complete"])
        self.assertEqual(m["quality"]["hidden"]["score"], 100.0)
        self.assertEqual(m["corrections"]["build_fix_sessions"], 1)
        self.assertEqual(m["corrections"]["review"]["major"], 1)
        self.assertEqual([s["stage"] for s in m["sessions"]][:2], ["design", "implement"])
        self.assertEqual(m["sessions"][0]["model"], "claude-fable-5-2")
        self.assertEqual(m["sessions"][1]["model"], "claude-opus-5-5")
        review = [s for s in m["sessions"] if s["stage"] == "review"][0]
        self.assertEqual(review["model"], "claude-fable-5-2")
        self.assertEqual(m["reviewer"], "claude-fable-5-2")
        self.assertEqual(m["quality"]["own_tests"]["total"], 5)
        self.assertEqual(m["quality"]["warnings"]["complexity"]["CA1502"], 1)
        self.assertEqual(m["quality"]["warnings"]["important"], 1)
        self.assertEqual(m["task"], "deskbooking")
        self.assertNotIn("judge", m["totals"]["by_stage"])
        self.assertGreater(m["totals"]["cost_calc"], 0)
        report = (self.out / "t1" / "report.md").read_text()
        self.assertIn("fable-opus", report)
        _, code = self.run_bench("run", "--name", "t1", "--variants", "fable-opus,opus-sonnet")
        self.assertEqual(code, 0)  # resume: nothing left to run
        with self.assertRaises(SystemExit):  # a run keeps its task
            self.run_bench("run", "--name", "t1", "--task", "stayengine", "--variants", "fable-opus")

    def test_usage_limit_stops_and_resumes(self):
        _, code = self.run_bench("run", "--name", "t2", "--task", "deskbooking", "--variants", "opus-opus",
                                 extra={"FAKE_LIMIT": "1"})
        self.assertEqual(code, 1)
        m = json.loads((self.out / "t2" / "opus-opus" / "rep-1" / "metrics.json").read_text())
        self.assertFalse(m["complete"])
        _, code = self.run_bench("run", "--name", "t2", "--variants", "opus-opus")
        self.assertEqual(code, 0)


class BenchSelftest(unittest.TestCase):
    def test_hidden_suites_pass_reference_and_catch_seeded_bugs(self):
        bench = load_bench()
        for task in ("deskbooking", "stayengine"):
            with self.subTest(task=task):
                self.assertEqual(bench.main(["selftest", "--task", task]), 0)


class BenchUnits(unittest.TestCase):
    def setUp(self):
        self.bench = load_bench()

    def test_tasks_load(self):
        for name in ("deskbooking", "stayengine"):
            task = self.bench.load_task(name)
            self.assertTrue(task["brief"].exists())
            self.assertTrue((task["hidden"] / "acceptance.py").exists())
            self.assertTrue(task["project"].startswith("src/"))
        self.assertEqual(self.bench.load_task("stayengine")["app_env"], {"APP_TEST_CLOCK": "1"})
        with self.assertRaises(SystemExit):
            self.bench.load_task("nope")

    def test_reviewer_role(self):
        cfg = json.loads((ROOT / "sdlc" / "bench" / "bench.json").read_text())
        task = self.bench.load_task("stayengine")
        variants = {v["name"]: v for v in cfg["variants"]}
        with tempfile.TemporaryDirectory() as tmp:
            def models(name):
                rep = self.bench.Rep(cfg, task, Path(tmp), variants[name], 1, judge=False)
                return [rep.model(r) for r in ("planner", "coder", "reviewer")]
            self.assertEqual(models("fable-plan"), ["claude-fable-5-2", "claude-opus-5-5", "claude-opus-5-5"])
            self.assertEqual(models("fable-review"), ["claude-opus-5-5", "claude-opus-5-5", "claude-fable-5-2"])
            legacy = {k: v for k, v in variants["fable-opus"].items() if k != "reviewer"}
            rep = self.bench.Rep(cfg, task, Path(tmp), legacy, 1, judge=False)
            self.assertEqual(rep.model("reviewer"), "claude-fable-5-2")  # defaults to the planner

    def test_extract_json_from_fenced_reply(self):
        text = 'Sure.\n```json\n{"findings": [{"severity": "blocker", "file": "a"}]}\n```\nBye {x}'
        self.assertEqual(self.bench.extract_json(text, "findings")["findings"][0]["severity"], "blocker")
        self.assertIsNone(self.bench.extract_json("no json", "findings"))

    def test_method_metrics(self):
        src = textwrap.dedent("""\
            public class A
            {
                public int Big(int x)
                {
                    if (x > 1 && x < 5) { return 1; }
                    foreach (var i in new[] { 1 }) { x += i; }
                    return x ?? 0;
                }

                private static string Arrow(string s) => s.Trim();
            }
            """)
        spans = self.bench.method_spans("A.cs", src.splitlines())
        names = {n.split(":")[1]: (length, cx) for n, length, cx in spans}
        self.assertIn("Big", names)
        self.assertIn("Arrow", names)
        self.assertEqual(names["Big"][1], 5)  # 1 + if + && + foreach + ??

    def test_price_and_pareto(self):
        cfg = json.loads((ROOT / "sdlc" / "bench" / "bench.json").read_text())
        u = {"input": 1_000_000, "output": 1_000_000, "cache_read": 0, "cache_write": 0}
        self.assertAlmostEqual(self.bench.price(cfg, "claude-opus-5-5", u), 24.0)
        summary = {"a": {"hidden": 90, "cost": 5}, "b": {"hidden": 80, "cost": 2}, "c": {"hidden": 70, "cost": 3}}
        self.assertEqual(self.bench.pareto(summary), {"a", "b"})


if __name__ == "__main__":
    unittest.main()
