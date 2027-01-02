"""Tests for runner.py: fresh harness sessions per task spec, with a fake harness (a small Python script).

Run: python -m pytest sdlc/tools/tests/test_runner.py -q
"""
from __future__ import annotations

import json
import random
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_spec import REPO, ProjectCase  # noqa: E402

sys.path.insert(0, str(REPO / "sdlc" / "tools"))
import runner  # noqa: E402

FAKE = r'''
import json, os, sys, time
mode = os.environ.get("FAKE_MODE", "ok")
args = sys.argv[1:]
prompt = args[-1] if args and not args[-1].startswith("-") else sys.stdin.read()
model = args[args.index("--model") + 1] if "--model" in args else ""
task = os.environ.get("SDLC_RUNNER_TASK")
def out(o):
    print(json.dumps(o), flush=True)
out({"type": "system", "subtype": "init", "session_id": "s1", "model": model, "cwd": os.getcwd(),
     "env": {k: os.environ.get(k) for k in ("SDLC_PLATFORM", "SDLC_RUNNER_TASK", "SDLC_RUN_ID")},
     "prompt_chars": len(prompt)})
if mode == "sleep":
    time.sleep(120)
if mode == "limit":
    out({"type": "result", "subtype": "error", "is_error": True, "session_id": "s1",
         "result": "You've hit your usage limit. Try again in 2 hours."})
    sys.exit(1)
if mode == "crash":
    print("Traceback: boom", flush=True)
    sys.exit(3)
for i in range(3):
    out({"type": "assistant", "message": {"id": f"m{i}", "content": [{"type": "text", "text": f"step {i}"}],
         "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100,
                   "cache_creation_input_tokens": 20}}})
final = "Done.\n" + json.dumps({"task": task, "status": "blocked", "pr": None, "branch": "feature/TA-7-x",
                                "notes": "spec wrong"})
out({"type": "result", "subtype": "success", "is_error": False, "result": final, "num_turns": 3,
     "total_cost_usd": 0.25, "session_id": "s1",
     "usage": {"input_tokens": 30, "output_tokens": 15, "cache_read_input_tokens": 300,
               "cache_creation_input_tokens": 60}})
'''

FIELDS = {"id", "task", "title", "role", "harness", "model", "tier", "status", "start", "end", "pid", "cwd", "exit",
          "tokens", "cost_usd", "calls", "last_message", "log"}


class RunnerCase(ProjectCase):
    def setUp(self) -> None:
        super().setUp()
        self.fake = self.outside / "fake_harness.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.harnesses(task_command=[sys.executable, str(self.fake), "--model", "{model}", "{prompt}"])
        self.backlog("TA-7")
        self.spec()

    def harnesses(self, **cfg: object) -> None:
        config = {"order": ["fake"], "harnesses": {"fake": {
            "enabled": True, "command": [sys.executable, str(self.fake), "{prompt}"], "models": "claude",
            "output": "json-result", "env": {"SDLC_PLATFORM": "claude-code"}, **cfg}}}
        self.config = self.outside / "harnesses.json"
        self.config.write_text(json.dumps(config), encoding="utf-8")

    def renv(self, **extra: str) -> dict:
        return self.env(SDLC_HARNESSES=str(self.config), SDLC_WORKTREES=str(self.outside / "wt"), **extra)

    def records(self) -> list[dict]:
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((self.root / ".sdlc" / "runs").glob("*.json"))]


class RunnerDryRunTests(RunnerCase):
    def test_dry_run_shows_harness_model_cwd_and_prompt_length(self) -> None:
        code, out = self.tool("runner.py", "run", "--dry-run", "--parallel", "1", "--tasks", "TA-7",
                              env=self.renv())
        self.assertEqual(code, 0, out)
        standard = runner.models.load()["tiers"]["standard"]["claude"]
        self.assertIn(f"TA-7: harness fake, model {standard['model']}/{standard['effort']}", out)
        self.assertIn("(tier standard)", out)
        self.assertIn(f"cwd: {self.root}", out)
        self.assertRegex(out, r"<prompt: \d+ chars>")
        self.assertNotIn("Execution rules", out)  # the prompt itself is not printed
        self.assertFalse((self.root / ".sdlc" / "runs").exists())

    def test_dry_run_with_worktrees_and_skipped_tasks(self) -> None:
        code, out = self.tool("runner.py", "run", "--dry-run", "--parallel", "3", "--tasks", "TA-7,TA-99",
                              env=self.renv())
        self.assertEqual(code, 0, out)
        self.assertIn(str(self.outside / "wt" / "TA-7"), out)
        self.assertIn("skip TA-99: no spec", out)

    def test_refuses_inside_agent_session(self) -> None:
        for var in ("CLAUDECODE", "CODEX_THREAD_ID"):
            code, out = self.tool("runner.py", "run", "--tasks", "TA-7", env=self.renv(**{var: "1"}))
            self.assertNotEqual(code, 0, out)
            self.assertIn("started by a person from a terminal", out)
        self.assertFalse((self.root / ".sdlc" / "runs").exists())
        code, out = self.tool("runner.py", "run", "--dry-run", env=self.renv(CLAUDECODE="1"))
        self.assertEqual(code, 0, out)

    def test_retry_runs_a_finished_task_with_review_notes(self) -> None:
        self.write(".sdlc/runs/TA-7-20260101T000000.json", json.dumps(
            {"id": "TA-7-20260101T000000", "task": "TA-7", "status": "ok", "pid": 999999,
             "start": "2026-01-01T00:00:00+00:00", "end": "2026-01-01T00:10:00+00:00"}))
        self.backlog("TA-7", status="In Review")
        code, out = self.tool("runner.py", "run", "--dry-run", "--no-worktrees", "--tasks", "TA-7", env=self.renv())
        self.assertEqual(code, 0, out)
        self.assertIn("skip TA-7:", out)
        self.assertIn("--retry", out)
        self.assertIn("no ready task", out)
        code, plain = self.tool("runner.py", "run", "--dry-run", "--no-worktrees", "--retry", "--tasks", "TA-7",
                                env=self.renv())
        self.assertEqual(code, 0, plain)
        notes = self.write("review.md", "- F1: fix the missing version field\n" * 20)
        code, out = self.tool("runner.py", "run", "--dry-run", "--no-worktrees", "--retry", "--tasks", "TA-7",
                              "--notes-file", str(notes), env=self.renv())
        self.assertEqual(code, 0, out)
        chars = lambda text: int(runner.re.search(r"<prompt: (\d+) chars>", text)[1])  # noqa: E731
        self.assertGreater(chars(out), chars(plain) + 500)
        code, out = self.tool("runner.py", "run", "--dry-run", "--retry", env=self.renv())
        self.assertNotEqual(code, 0)
        self.assertIn("--retry needs --tasks", out)

    def test_refuses_bypass_flags(self) -> None:
        self.harnesses(task_command=[sys.executable, str(self.fake), "--dangerously-skip-permissions", "{prompt}"])
        code, out = self.tool("runner.py", "run", "--dry-run", env=self.renv())
        self.assertNotEqual(code, 0)
        self.assertIn("turns permission checks off", out)


class RunnerRunTests(RunnerCase):
    def test_full_run_records_tokens_cost_and_result(self) -> None:
        code, out = self.tool("runner.py", "run", "--once", "--no-worktrees", "--tasks", "TA-7", env=self.renv())
        self.assertEqual(code, 0, out)
        [rec] = self.records()
        self.assertEqual(set(rec) - {"result"}, FIELDS)
        self.assertEqual(rec["status"], "ok")
        self.assertEqual((rec["task"], rec["role"], rec["harness"], rec["model"], rec["tier"]),
                         ("TA-7", "developer", "fake", runner.models.for_role("developer")["model"], "standard"))
        self.assertEqual(rec["tokens"], {"input": 30, "output": 15, "cache_read": 300, "cache_write": 60})
        self.assertEqual((rec["cost_usd"], rec["calls"], rec["exit"]), (0.25, 3, 0))
        self.assertEqual(rec["result"], {"status": "blocked", "pr": None, "branch": "feature/TA-7-x",
                                         "notes": "spec wrong"})
        self.assertTrue(rec["id"].startswith("TA-7-") and rec["end"])
        log = Path(rec["log"]).read_text(encoding="utf-8").splitlines()
        init = json.loads(log[0])
        self.assertEqual(init["env"], {"SDLC_PLATFORM": "claude-code", "SDLC_RUNNER_TASK": "TA-7",
                                       "SDLC_RUN_ID": rec["id"]})
        self.assertEqual(Path(init["cwd"]).resolve(), self.root.resolve())
        self.assertGreater(init["prompt_chars"], 500)
        self.assertEqual(len(log), 5)
        code, out = self.tool("runner.py", "status", "--json", env=self.renv())
        self.assertEqual(json.loads(out)["recent"][0]["id"], rec["id"])
        code, out = self.tool("runner.py", "logs", "TA-7", env=self.renv())
        self.assertEqual(code, 0, out)
        self.assertIn('"type": "result"', out)
        events = (self.root / ".sdlc" / "events").glob("*.jsonl")
        text = "".join(p.read_text(encoding="utf-8") for p in events)
        self.assertIn("run.", text)  # run.start/run.end (or notes, before the event types exist)
        # nothing is ready any more: the same task is not started twice in one invocation
        self.assertEqual(len(self.records()), 1)

    def test_once_runs_every_ready_task_with_one_slot(self) -> None:
        self.backlog("TA-8")
        self.spec("TA-8")
        code, out = self.tool("runner.py", "run", "--once", "--parallel", "1", "--no-worktrees", env=self.renv())
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(r["task"] for r in self.records()), ["TA-7", "TA-8"])
        self.assertIn("done: ok 2", out)

    def test_timeout_kills_the_session(self) -> None:
        code, out = self.tool("runner.py", "run", "--once", "--no-worktrees",
                              env=self.renv(FAKE_MODE="sleep", SDLC_RUNNER_TIMEOUT_SECONDS="2"), timeout=90)
        self.assertEqual(code, 1, out)
        [rec] = self.records()
        self.assertEqual(rec["status"], "timeout")
        self.assertIn("timeout", rec["last_message"])
        self.assertFalse(runner.specs.pid_alive(rec["pid"]))

    def test_usage_limit_marks_the_harness_and_requeues(self) -> None:
        code, out = self.tool("runner.py", "run", "--once", "--no-worktrees", env=self.renv(FAKE_MODE="limit"),
                              timeout=90)
        self.assertIn("re-queued", out)
        self.assertIn("every harness is limited", out)
        [rec] = self.records()
        self.assertEqual(rec["status"], "limit")
        state = json.loads((self.root / ".sdlc" / "usage" / "harnesses.json").read_text(encoding="utf-8"))
        self.assertEqual(state["fake"]["status"], "limited")
        self.assertGreater(state["fake"]["until"], 0)

    def test_crash_is_an_error(self) -> None:
        code, out = self.tool("runner.py", "run", "--once", "--no-worktrees", env=self.renv(FAKE_MODE="crash"))
        self.assertEqual(code, 1, out)
        [rec] = self.records()
        self.assertEqual((rec["status"], rec["exit"]), ("error", 3))

    def test_worktree_run_and_clean(self) -> None:
        git = lambda *a: subprocess.run(["git", *a], cwd=self.root, capture_output=True, text=True, check=True)  # noqa: E731
        git("init", "-q", "-b", "main")
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "init")
        code, out = self.tool("runner.py", "run", "--once", "--worktrees", env=self.renv())
        self.assertEqual(code, 0, out)
        [rec] = self.records()
        wt = self.outside / "wt" / "TA-7"
        self.assertEqual(Path(rec["cwd"]).resolve(), wt.resolve())
        self.assertTrue((wt / ".git").is_file())
        (wt / "dirty.txt").write_text("x", encoding="utf-8")
        code, out = self.tool("runner.py", "clean", env=self.renv())
        self.assertIn("uncommitted changes", out)
        self.assertTrue(wt.exists())
        (wt / "dirty.txt").unlink()
        code, out = self.tool("runner.py", "clean", env=self.renv())
        self.assertEqual(code, 0, out)
        self.assertIn(str(wt), out.split("removed:")[1].splitlines()[0])
        self.assertFalse(wt.exists())


class RunnerUnitTests(unittest.TestCase):
    def test_cmd_shim_gets_the_prompt_through_stdin(self) -> None:
        cfg = {"task_command": ["claude", "-p", "{prompt}", "--model", "{model}", "--max-turns", "{max_turns}"],
               "command": ["claude"], "stdin_prompt": True}
        with mock.patch.object(runner.autopilot, "executable", return_value="C:/npm/claude.cmd"):
            cmd, stdin = runner.build_command(cfg, "line one\nline two", "claude-sonnet-5", "", 40)
        self.assertEqual(cmd, ["C:/npm/claude.cmd", "-p", "--model", "claude-sonnet-5", "--max-turns", "40"])
        self.assertEqual(stdin, "line one\nline two")
        with mock.patch.object(runner.autopilot, "executable", return_value="C:/bin/codex.exe"):
            cmd, stdin = runner.build_command({**cfg, "task_command": ["codex", "exec", "-m", "{model}", "-r",
                                                                      "{effort}", "{prompt}"]}, "p", "", "", 40)
        self.assertEqual((cmd, stdin), (["C:/bin/codex.exe", "exec", "p"], None))

    def test_model_of_the_spec_tier(self) -> None:
        tiers = runner.models.load()["tiers"]
        for family, tier in (("models", "deep"), ("models", "standard"), ("models", "frontier"), ("task_models", "light")):
            platform = "claude" if family == "models" else "codex"
            want = tiers[tier][platform]
            self.assertEqual(runner.model_for({family: platform}, tier), (want["model"], want["effort"]), tier)
        self.assertEqual(runner.model_for({}, "deep"), ("", ""))

    def test_parser_codex_and_claude(self) -> None:
        p = runner.StreamParser()
        for e in ({"type": "thread.started", "thread_id": "t"},
                  {"type": "item.completed", "item": {"id": "i1", "type": "command_execution"}},
                  {"type": "item.completed", "item": {"id": "i2", "type": "agent_message", "text": "ok\n"
                                                      '{"task": "TA-1", "status": "done", "pr": "u", "branch": "b"}'}},
                  {"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 80,
                                                       "output_tokens": 7}}):
            p.feed(json.dumps(e))
        self.assertEqual(p.totals(), {"input": 100, "output": 7, "cache_read": 80, "cache_write": 0})
        self.assertEqual((p.call_count(), p.result_line()["status"]), (2, "done"))
        live = runner.StreamParser()
        for i in range(2):
            live.feed(json.dumps({"type": "assistant", "message": {"id": "m", "usage": {"input_tokens": 5}}}))
        self.assertEqual((live.totals()["input"], live.call_count()), (5, 1))  # one message, streamed twice

    def classify(self, events: list, code: int) -> str:
        run = object.__new__(runner.Run)
        run.harness, run.cfg, run.limit_until = "fake", {}, None
        run.spec = {"id": "TA-1", "role": "developer"}
        run.parser = runner.StreamParser()
        for e in events:
            run.parser.feed(e if isinstance(e, str) else json.dumps(e))
        with mock.patch.object(runner.autopilot, "load_state", return_value={}), \
                mock.patch.object(runner.autopilot, "save_state") as save, mock.patch.object(runner, "emit"):
            status = run.classify(code)
        self.marked = save.call_args[0][0]["fake"]["status"] if save.called else None  # in the shared state
        self.until = run.limit_until
        return status

    def test_agent_text_about_limits_is_not_a_limit(self) -> None:
        talk = {"type": "assistant", "message": {"id": "m1", "content": [
            {"type": "text", "text": "I added handling for the usage limit reached error (429, try again in 2 hours)."}]}}
        done = {"type": "result", "subtype": "success", "is_error": False,
                "result": "The usage limit message is now shown. You've hit your usage limit is the copy."}
        self.assertEqual(self.classify([talk, done], 0), "ok")
        self.assertEqual(self.classify([talk, done], 1), "error")
        codex = {"type": "item.completed", "item": {"id": "i", "type": "agent_message",
                                                    "text": "Rate limit exceeded handling done."}}
        self.assertEqual(self.classify([codex, {"type": "turn.failed", "error": {"message": "tests failed"}}], 1),
                         "error")
        limited = {"type": "result", "subtype": "error", "is_error": True,
                   "result": "You've hit your usage limit. Try again in 2 hours."}
        self.assertEqual(self.classify([talk, limited], 1), "limit")
        self.assertEqual(self.classify([codex, "ERROR: You've hit your usage limit. Try again in 3 hours."], 1),
                         "limit")

    def test_the_error_that_ended_a_codex_turn_decides_the_run(self) -> None:
        limit, cause = "You've hit your usage limit. Try again in 3 hours.", "stream disconnected before completion"
        tried = "Reconnecting... 2/5 (unexpected status 429 Too Many Requests: slow down)"  # Codex asks again
        spent, paid = "exceeded retry limit, last status: 429 Too Many Requests", "402 Payment Required: no credits"
        done = {"type": "turn.completed", "usage": {"input_tokens": 9, "output_tokens": 1}}

        def failed(text: str) -> dict:
            return {"type": "turn.failed", "error": {"message": text}}

        def found(said: tuple, code: int) -> tuple:  # a text stands for an `error` event with that message
            events = [{"type": "error", "message": e} if isinstance(e, str) else e for e in said]
            return self.classify(events, code), self.marked
        for said, code, expected in (
                ((tried, done), 0, ("ok", None)),  # before: limit, and the task was queued again
                ((tried, {"type": "turn.completed"}), 0, ("ok", None)),
                (({"type": "error"}, done), 0, ("ok", None)),  # an error without a text is got over too
                ((tried, done), 1, ("error", None)),  # the exit code counts, the 429 that Codex got over does not
                ((tried, cause, failed(cause)), 1, ("error", None)),  # before: limit
                ((paid, failed(cause)), 1, ("error", None)),  # before: billing
                ((limit, failed(limit)), 1, ("limit", "limited")),  # a limit is still one, in every form
                ((failed(limit),), 0, ("limit", "limited")),  # turn.failed alone counts, whatever the exit code is
                (({**failed(limit), "message": "not this"},), 1, ("limit", "limited")),  # the error object comes first
                ((tried, spent, failed(spent)), 1, ("limit", "limited")),  # a 429 that used the retries up
                ((paid, failed(paid)), 1, ("error", "billing")),
                ((failed(""),), 1, ("error", None)),  # a failure without a text
                ((limit, failed("")), 1, ("limit", "limited")),  # and it replaces nothing
                ((limit, cause), 1, ("limit", "limited")),  # without turn.failed every error is read:
                ((limit, *[cause] * 39), 1, ("limit", "limited")),  # the last 40 of them
                ((limit, *[cause] * 40), 1, ("error", None)),
                ((tried,), 1, ("limit", "limited")),  # cut off without a final event: the errors are all there is
                ((done, limit), 0, ("limit", "limited")),  # an error after the turn counts
                ((done,), 3, ("error", None)),
                (({"type": "error", "error": {}, "message": limit},), 1, ("limit", "limited"))):  # before: error
            self.assertEqual(found(said, code), expected, (said, code))
        # a line that is no JSON (stderr, a log) stays after turn.completed, and is read after the events
        self.assertEqual(self.classify(["ERROR: " + limit, done], 1), "limit")
        self.assertEqual(self.classify(["ERROR: " + limit, failed(cause)], 1), "limit")  # and after turn.failed
        self.classify(["WARN retrying in 1 minute", failed(limit)], 1)
        self.assertAlmostEqual(self.until - runner.time.time(), 3 * 3600, delta=60)  # before: 1 minute
        found((limit, limit.replace("3 hours", "5 hours")), 1)
        self.assertAlmostEqual(self.until - runner.time.time(), 3 * 3600, delta=60)  # events in their order: the first
        lines = [f"log line {n}" for n in range(45)]
        self.assertEqual(self.classify([failed(limit), *lines], 1), "limit")  # before: error, 40 lines hid it
        again = runner.StreamParser()
        for event in ({"type": "error", "message": tried}, done):
            again.feed(json.dumps(event))
        self.assertEqual((again.totals()["input"], again.totals()["output"]), (9, 1))  # the turn's tokens count
        long = runner.StreamParser()
        long.feed(json.dumps(failed("usage limit and 20 more " * 45)))
        self.assertEqual(len(long.error_text()), 500)  # the text of an event is cut, as before

    def test_the_other_harnesses_are_read_as_before(self) -> None:
        p = runner.StreamParser()
        failed = {"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "API Error: 500"}
        for line in ("npm WARN old lockfile", json.dumps(failed), "Traceback: boom"):
            p.feed(line)
        self.assertEqual((p.is_error, p.error_text()), (True, "npm WARN old lockfile\nAPI Error: 500\nTraceback: boom"))

    def test_autopilot_and_the_runner_judge_the_same_codex_events_alike(self) -> None:
        """One rule in two parsers, autopilot.parse_output() for codex-jsonl and StreamParser: the same verdict."""
        limit, cause = "You've hit your usage limit. Try again in 3 hours.", "stream disconnected before completion"
        tried = "Reconnecting... 2/5 (unexpected status 429 Too Many Requests: slow down)"
        paid, quota = "402 Payment Required: no credits", "Quota exceeded. Check your plan and billing details."
        api = "You exceeded your current quota, please check your plan and billing details."  # the API, not Codex
        talk = {"type": "item.completed", "item": {"id": "i", "type": "agent_message", "text": "usage limit, 402"}}
        done = {"type": "turn.completed", "usage": {"input_tokens": 9, "output_tokens": 1}}

        def error(text: str) -> dict:
            return {"type": "error", "message": text}

        def failed(text: str) -> dict:
            return {"type": "turn.failed", "error": {"message": text}}

        def autopilot_says(events: list, code: int) -> tuple:  # a text is a line of stderr, the rest is stdout
            out = "\n".join(json.dumps(e) for e in events if not isinstance(e, str))
            err = "\n".join(e for e in events if isinstance(e, str))
            result = runner.autopilot.parse_output("codex-jsonl", out, err, code)
            if not result["is_error"]:
                return "ok", None
            if runner.autopilot.billing_error("fake", result):  # the order of autopilot's rounds, and of classify()
                return "error", "billing"
            return ("limit", "limited") if runner.autopilot.limit_of("fake", result)[0] else ("error", None)

        def both(events: list, code: int) -> tuple:
            verdict = self.classify(events, code), self.marked
            self.assertEqual(autopilot_says(events, code), verdict, (events, code))
            return verdict
        for events, code, expected in (
                ([error(tried), done], 0, ("ok", None)),
                ([error(tried), error(cause), failed(cause)], 1, ("error", None)),
                ([error(limit), failed(limit)], 1, ("limit", "limited")),
                ([error(paid), failed(paid)], 1, ("error", "billing")),
                ([talk, "ERROR: 429 Too Many Requests", done], 1, ("limit", "limited")),  # a line of stderr stays
                ([error(quota), failed(quota)], 1, ("error", "billing")),  # before: a limit without a reset time
                (["FAILED test_chat", f"openai.RateLimitError: {api}"], 1, ("limit", "limited")),  # as before
                ([3, None, [1], done], 0, ("ok", None)),  # JSON, but no event; before: autopilot raised an error
                ([{"type": "item.completed", "item": "x"}, done], 0, ("ok", None))):  # no item: the same
            self.assertEqual(both(events, code), expected, (events, code))
        text = runner.autopilot.parse_output("text", f"FAILED test_chat\n{api}", "", 1)  # a harness of plain text
        self.assertEqual((runner.autopilot.billing_error("fake", text), runner.autopilot.limit_of("fake", text)[0]),
                         (False, True))  # the text of a project's test turns no harness off: a limit, as before
        note = {"type": "item.completed", "item": {"id": "r", "type": "reasoning", "text": "a thought"}}
        kept = runner.autopilot.parse_output("codex-jsonl", "\n".join(json.dumps(e) for e in (note, talk)), "", 0)
        self.assertEqual(kept["text"], "usage limit, 402")  # of the items, only what the agent said is kept, as before
        pool = [error(limit), error(tried), error(paid), error(cause), error(quota), error(""), failed(limit),
                failed(cause), failed(paid), failed(""), done, {"type": "turn.completed"}, talk, 3, f"Error: {api}",
                {"type": "item.completed", "item": "x"},
                {"type": "error", "error": {}, "message": limit}, {"type": "thread.started", "thread_id": "t1"},
                "ERROR: 429 Too Many Requests", "a line of a log"]
        rng, seen = random.Random(491), set()
        for _ in range(400):  # the same 400 runs every time: up to 6 events and an exit code
            seen.add(both(rng.choices(pool, k=rng.randint(0, 6)), rng.choice((0, 1))))
        self.assertEqual(len(seen), 4)  # ok, limit, billing error, and error were all met

    def test_runner_session_env_turns_the_intent_check_off(self) -> None:
        run = object.__new__(runner.Run)
        run.cfg, run.harness, run.run_id, run.spec = {}, "fake", "TA-1-x", {"id": "TA-1"}
        env = run.env()
        self.assertEqual((env["SDLC_INTENT"], env["SDLC_RUNNER_TASK"], env["SDLC_RUN_ID"]), ("off", "TA-1", "TA-1-x"))

    def test_shipped_task_commands(self) -> None:
        config = json.loads((REPO / "sdlc" / "harnesses.json").read_text(encoding="utf-8"))
        for name, cfg in config["harnesses"].items():
            command = " ".join(runner.template(cfg))
            self.assertIsNone(runner.autopilot.BYPASS.search(command), name)
        self.assertIn("{max_turns}", config["harnesses"]["claude"]["task_command"])
        with mock.patch.object(runner.autopilot, "executable", return_value="C:/bin/claude.exe"):
            cmd, _ = runner.build_command(config["harnesses"]["claude"], "p", "m", "high", 40)
            self.assertEqual(cmd[cmd.index("--effort") + 1], "high")
            self.assertNotIn("--effort", runner.build_command(config["harnesses"]["claude"], "p", "m", "", 40)[0])
        self.assertEqual(config["order"], ["claude", "codex", "copilot"])
        self.assertEqual(set(config["harnesses"]), set(config["order"]))


if __name__ == "__main__":
    unittest.main()
