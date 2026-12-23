"""autopilot.py: the limits of a round and what the next round is for."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import autopilot  # noqa: E402


def stand_in(beat: Path) -> str:
    """Code of a harness whose child writes to the file ten times a second for 30 s."""
    child = f"import time\nfor i in range(300):\n open({str(beat)!r}, 'w').write(str(i)); time.sleep(0.1)"
    return f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"


class RoundLimitTests(unittest.TestCase):
    def assert_stopped(self, beat: Path) -> None:
        time.sleep(1)
        last = beat.read_text()
        time.sleep(1)
        self.assertEqual(beat.read_text(), last)  # the child does not run on

    def test_a_hung_round_is_killed_with_its_children(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            beat = Path(tmp) / "beat"
            started = time.monotonic()
            out, err, code = autopilot.run_round([sys.executable, "-c", stand_in(beat)], {}, 8)
            self.assertLess(time.monotonic() - started, 40)
            self.assertEqual((out, code), ("", 124))
            self.assertIn("round_timeout_minutes", err)
            self.assertNotRegex(err, r"\d")  # 402 would read as a billing error, 429 as a usage limit
            self.assert_stopped(beat)

    @unittest.skipIf(os.name == "nt", "Windows ends all programs of a closed console")
    def test_a_closed_terminal_ends_the_harness_too(self) -> None:
        for sig in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(sig=sig), tempfile.TemporaryDirectory() as tmp:
                beat = Path(tmp) / "beat"
                code = (f"import signal, sys; sys.path.insert(0, {str(Path(autopilot.__file__).parent)!r}); "
                        "import autopilot; signal.signal(signal.SIGHUP, signal.SIG_DFL); autopilot.stop_on_signals(); "
                        f"autopilot.run_round([sys.executable, '-c', {stand_in(beat)!r}], {{}}, 60)")
                p = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.DEVNULL)
                for _ in range(200):
                    if beat.exists():
                        break
                    time.sleep(0.1)
                p.send_signal(sig)
                p.send_signal(signal.SIGTERM)  # a second signal does not interrupt the clean-up
                p.wait(timeout=20)
                self.assert_stopped(beat)

    @unittest.skipIf(os.name == "nt", "no SIGHUP on Windows")
    def test_only_the_first_signal_counts_and_nohup_stays_in_force(self) -> None:
        for sig in (signal.SIGHUP, signal.SIGTERM):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        autopilot.stop_on_signals()
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
        with self.assertRaises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGTERM)
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_IGN)  # the clean-up is not interrupted

    def test_a_child_that_holds_the_output_open_does_not_hold_the_round(self) -> None:
        parent = ("import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)']); "
                  "print('result')")
        started = time.monotonic()
        out, _, code = autopilot.run_round([sys.executable, "-c", parent], {}, 60)
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual((out.strip(), code), ("result", 0))

    def test_a_normal_round_returns_its_output(self) -> None:
        code = "import os, sys; print(os.environ['X'], os.environ['SDLC_INTENT']); sys.exit(3)"
        out, _, exit_code = autopilot.run_round([sys.executable, "-c", code], {"X": "1"}, 60)
        self.assertEqual((out.strip(), exit_code), ("1 off", 3))

    def test_limits_come_from_the_configuration(self) -> None:
        self.assertEqual(autopilot.round_limits({}), autopilot.LIMITS)
        self.assertEqual(autopilot.round_limits({"autopilot": {"wait_people_hours": 0.5}})["wait_people_hours"], 0.5)
        for own, message in (({"rounds": 1}, "autopilot.rounds is unknown"),
                             ({"wait_people_hours": 0}, "wait_people_hours must be a number above 0"),
                             ({"round_timeout_minutes": float("nan")}, "minutes must be a number above 0"),
                             ({"round_timeout_minutes": float("inf")}, "at most 10000"),
                             ([], "autopilot must be an object"), (None, "autopilot must be an object"),
                             ({"max_failed_rounds": True}, "max_failed_rounds must be a number above 0"),
                             ({"max_failed_rounds": "3"}, "max_failed_rounds must be a number above 0")):
            with self.assertRaisesRegex(ValueError, message):
                autopilot.round_limits({"autopilot": own})
        self.assertEqual(autopilot.round_limits(autopilot.load_config()), autopilot.LIMITS)  # the shipped file

    def test_a_round_at_its_own_limit_is_not_an_error(self) -> None:
        def parse(subtype: str) -> dict:
            line = json.dumps({"type": "result", "subtype": subtype, "is_error": True, "session_id": "s1"})
            return autopilot.parse_output("json-result", line, "", 1)
        for subtype in ("error_max_turns", "error_max_budget_usd"):
            result = parse(subtype)
            self.assertEqual((result["is_error"], result["session"]), (False, "s1"))
            self.assertIn(subtype, result["text"])
        self.assertTrue(parse("error_during_execution")["is_error"])


if __name__ == "__main__":
    unittest.main()
