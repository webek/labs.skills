#!/usr/bin/env python3
"""Run a local command with its console output captured to files (stdlib only).

Agents never stream long build/test/lint output into the conversation: every turn
re-reads it and burns tokens. This tool runs the command, writes the raw output to
a log file and a compact JSON status, and prints only two lines of its own.

  run_capture.py --id test -- ./run.sh test
  run_capture.py --id lint -- pwsh -NoProfile -File run.ps1 lint        (Windows)
  run_capture.py --id build --timeout 1800 -- make all

Records (next to the runner's, so the dashboard lists them too; spec.py and
runner.py skip them by kind), always in the main checkout, also when invoked from
a worktree (paths.py):
  .sdlc/runs/<id>-<UTC yyyymmddTHHMMSS>.json + .log   this run; the path the tool prints
  .sdlc/runs/latest/<id>.json + .log                  copy of the newest run of an id
History is trimmed per id (--keep, default 20). Parallel sessions (developer
worktrees) share .sdlc/runs/, so an agent reads the result file the tool printed,
not latest/, which another session may have replaced in the meantime.

The JSON status has: success, status (ok | error | timeout | killed), exit,
command, cwd, start, end, duration_ms, timeout, tests (counters summed over every
recognized summary: pytest, unittest, Jest, Vitest, Maven/Surefire, dotnet, Go),
error_excerpt (only on failure: up to 25 lines matching a failure, each
"L<line>: <text>" with the log's line number, so the full log can be read in
bounded ranges around them), summary_tail (the last lines of the output) and the
log/result_file paths.

Exit code: the command's exit code; 124 on timeout; 127 when it cannot start.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import STATE_ROOT  # noqa: E402

RUNS = STATE_ROOT / ".sdlc" / "runs"
LATEST = RUNS / "latest"
MAX_EXCERPT_LINES = 25
MAX_TAIL_LINES = 12
MAX_LINE_CHARS = 200
MAX_SCAN_CHARS = 2000  # longer lines (minified bundles, progress bars) are matched on their start only

LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# pytest: "==== 2 failed, 10 passed, 1 skipped in 1.2s ====" or, with -q, the same line without the banner
PYTEST = re.compile(r"^(?:=+\s+)?\d+\s+(?:x?failed|x?passed|errors?|skipped|warnings?|deselected|rerun)\b"
                    r".*\bin\s+[\d.]+s\b")
PYTEST_PAIR = re.compile(r"(\d+)\s+(x?failed|x?passed|errors?|skipped)\b")
JEST = re.compile(r"^Tests:\s+(.*?)(\d+)\s+total\b")                  # Tests:  1 failed, 2 passed, 3 total
VITEST = re.compile(r"^Tests\s+(\d+\s+\w+(?:\s*\|\s*\d+\s+\w+)*)\s+\((\d+)\)$")  # Tests  1 failed | 2 passed (3)
JS_PAIR = re.compile(r"(\d+)\s+(failed|passed|skipped|todo)\b")
MAVEN = re.compile(r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+),\s*Skipped:\s*(\d+)")
DOTNET = re.compile(r"(?:Passed|Failed)!\s*-\s*Failed:\s*(\d+),\s*Passed:\s*(\d+),"
                    r"\s*Skipped:\s*(\d+),\s*Total:\s*(\d+)")
DOTNET_SUMMARY = re.compile(r"Test summary:\s*total:\s*(\d+),\s*failed:\s*(\d+),\s*succeeded:\s*(\d+),"
                            r"\s*skipped:\s*(\d+)", re.I)
UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in [\d.]+s$")
UNITTEST_END = re.compile(r"^(?:OK|FAILED)(?: \((.*)\))?$")         # FAILED (failures=1, errors=2, skipped=3)
UNITTEST_PAIR = re.compile(r"(failures|errors|skipped|expected failures|unexpected successes)=(\d+)")
GO = {"failed": re.compile(r"^--- FAIL:"), "passed": re.compile(r"^--- PASS:"),
      "skipped": re.compile(r"^--- SKIP:")}
# Failure lines in two tiers: what names a failing test or a coded compiler error first, generic
# "error" lines only in the slots left, so log noise does not crowd out the failures the agent needs.
STRONG_ERRORS = (
    re.compile(r"^(?:FAILED|ERROR)\b"),                       # pytest short summary, unittest
    re.compile(r"^E {3}\S"),                                  # pytest assertion detail
    re.compile(r"^Traceback \(most recent call last\)"),
    re.compile(r"AssertionError|Assertion Failed", re.I),
    re.compile(r"^--- FAIL:"),                                 # go test
    re.compile(r"^FAIL(?:$|[\s:])"),                           # go, jest file header, unittest
    re.compile(r"^\s*●\s"),                                    # jest failing test
    re.compile(r"^\s*Failed\s+\S+\s+\[[\d.]+\s*m?s\]"),          # dotnet test
    re.compile(r"\berror (?:TS|CS|NU|MSB)\d+"),                 # tsc, C#, NuGet, MSBuild
    re.compile(r"error\[E\d{3,4}\]"),                           # rustc
    re.compile(r"MSBUILD : error"),                             # MSBuild
    re.compile(r"\*\*\* \[.+\] Error \d"),                      # make
)
WEAK_ERRORS = (
    re.compile(r"^(?:ERROR|error)[:\s]"),                       # pip, rust, generic line-initial
    re.compile(r": (?:fatal )?error(?::|\b)"),                  # gcc/clang and friends
    re.compile(r"\bcompilation failed\b", re.I),
    re.compile(r"[✖✗]"),
)


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def clip(line: str) -> str:
    return line.strip()[:MAX_LINE_CHARS]


def summary_tail(lines: list[str]) -> list[str]:
    """The last lines of the output, clipped, without trailing blanks."""
    out = [clip(line) for line in lines[-MAX_TAIL_LINES:]]
    while out and not out[-1]:
        out.pop()
    return out


class Excerpt:
    """Up to MAX_EXCERPT_LINES failure lines as "L<line>: <text>", strong ones first, in log order."""

    def __init__(self) -> None:
        self.strong: list[tuple[int, str]] = []
        self.weak: list[tuple[int, str]] = []

    def feed(self, no: int, line: str) -> None:
        if len(self.strong) >= MAX_EXCERPT_LINES:
            return
        if any(p.search(line) for p in STRONG_ERRORS):
            self.strong.append((no, clip(line)))
        elif len(self.weak) < MAX_EXCERPT_LINES and any(p.search(line) for p in WEAK_ERRORS):
            self.weak.append((no, clip(line)))

    def result(self) -> list[str]:
        picked = sorted(self.strong + self.weak[:MAX_EXCERPT_LINES - len(self.strong)])
        return [f"L{no}: {text}" for no, text in picked]


def excerpt_errors(lines: list[str]) -> list[str]:
    """Failure lines of the output, as "L<line>: <text>" for bounded log reads."""
    excerpt = Excerpt()
    for no, line in enumerate(lines, 1):
        excerpt.feed(no, line)
    return excerpt.result()


class Counters:
    """Test counters summed over every summary line of every recognized framework.

    A run script often runs several suites (backend + mobile, one dotnet project after another),
    so the first summary alone would hide the failures of the others."""

    KINDS = ("passed", "failed", "errors", "skipped", "total")

    def __init__(self) -> None:
        self.by_parser: dict[str, collections.Counter] = {}
        self.unittest_ran: int | None = None  # "Ran N tests" waits for its OK/FAILED line

    def add(self, parser: str, passed: int = 0, failed: int = 0, errors: int = 0, skipped: int = 0,
            total: int | None = None) -> None:
        c = self.by_parser.setdefault(parser, collections.Counter())
        c.update(passed=passed, failed=failed, errors=errors, skipped=skipped,
                 total=passed + failed + errors + skipped if total is None else total)

    def feed(self, line: str) -> None:
        line = line.strip()
        if PYTEST.match(line):
            nums = collections.Counter()
            for n, kind in PYTEST_PAIR.findall(line):
                nums[kind.rstrip("s")] += int(n)
            if nums:
                self.add("pytest", nums["passed"], nums["failed"], nums["error"], nums["skipped"],
                         sum(nums.values()))
            return
        m = JEST.match(line) or VITEST.match(line)
        if m:
            nums = collections.Counter()
            for n, kind in JS_PAIR.findall(m.group(1)):
                nums[kind] += int(n)
            self.add("jest" if m.re is JEST else "vitest", nums["passed"], nums["failed"], 0,
                     nums["skipped"] + nums["todo"], int(m.group(2)))
            return
        m = MAVEN.search(line)
        if m and "Time elapsed" not in line:  # per-class lines carry the time; module totals do not
            run, fail, err, skip = (int(g) for g in m.groups())
            self.add("maven", run - fail - err - skip, fail, err, skip, run)
            return
        m = DOTNET.search(line)
        if m:
            fail, passed, skip, total = (int(g) for g in m.groups())
            self.add("dotnet", passed, fail, 0, skip, total)
            return
        m = DOTNET_SUMMARY.search(line)
        if m:
            total, fail, passed, skip = (int(g) for g in m.groups())
            self.add("dotnet", passed, fail, 0, skip, total)
            return
        m = UNITTEST_RAN.match(line)
        if m:
            self.unittest_ran = int(m.group(1))
            return
        m = UNITTEST_END.match(line)
        if m and self.unittest_ran is not None:
            nums = {k: int(v) for k, v in UNITTEST_PAIR.findall(m.group(1) or "")}
            run, fail, err, skip = (self.unittest_ran, nums.get("failures", 0), nums.get("errors", 0),
                                    nums.get("skipped", 0))
            self.add("unittest", run - fail - err - skip, fail, err, skip, run)
            self.unittest_ran = None
            return
        for kind, rx in GO.items():
            if rx.match(line):
                self.add("go", **{kind: 1})
                return

    def result(self) -> dict | None:
        if not self.by_parser:
            return None
        total = sum(self.by_parser.values(), collections.Counter())
        return {"parser": "+".join(self.by_parser), **{k: total[k] for k in self.KINDS}}


def parse_counters(text: str) -> dict | None:
    """Test counters when a known framework's summary is in the output, else None."""
    counters = Counters()
    for line in text.splitlines():
        counters.feed(ANSI.sub("", line))
    return counters.result()


def scan_log(path: Path) -> tuple[dict | None, list[str], list[str]]:
    """(test counters, error excerpt, tail) in one streaming pass over the log.

    Lines are split on \\n only, so "L<line>" matches what grep -n, sed -n, and editors show."""
    counters = Counters()
    excerpt = Excerpt()
    tail: collections.deque[str] = collections.deque(maxlen=MAX_TAIL_LINES)
    with path.open("rb") as f:
        for no, raw in enumerate(f, 1):
            line = ANSI.sub("", raw[:MAX_SCAN_CHARS * 4].decode("utf-8", "replace")[:MAX_SCAN_CHARS])
            line = line.rstrip("\r\n")
            tail.append(line)
            counters.feed(line)
            excerpt.feed(no, line)
    return counters.result(), excerpt.result(), summary_tail(list(tail))


def place(src: Path, dst: Path) -> None:
    """Put src at dst: a hardlink when the filesystem allows it, a copy otherwise."""
    try:
        dst.unlink()
    except OSError:
        pass
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def write_json(path: Path, data: dict) -> None:
    """Atomic write: readers see either the previous or the complete new record."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       capture_output=True, check=False)
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            proc.kill()


def trim_history(label: str, keep: int) -> None:
    """Drop the oldest captured runs of one label; records that are not ours stay."""
    if keep <= 0:
        return
    own = re.compile(rf"^{re.escape(label)}-\d{{8}}T\d{{6}}(?:-\d+)?\.json$")
    stamped = sorted(p for p in RUNS.glob("*.json") if own.match(p.name))
    for path in stamped[:-keep]:
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("kind") != "capture":
                continue  # a runner record whose task id happens to match the label
        except (OSError, ValueError):
            continue
        path.unlink(missing_ok=True)
        path.with_suffix(".log").unlink(missing_ok=True)


def split_command(argv: list[str]) -> tuple[list[str], list[str]]:
    """Arguments before -- are ours; the command after -- is passed through verbatim."""
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1:]
    return argv, []


def parse_args(argv: list[str]) -> argparse.Namespace:
    ours, command = split_command(argv)
    parser = argparse.ArgumentParser(
        prog="run_capture.py",
        description="Run a local command with its output captured to .sdlc/runs/ and a compact "
                    "JSON status file instead of streaming the console into the conversation.",
        epilog="The command follows -- verbatim (no shell syntax). Examples:\n"
               "  run_capture.py --id test -- ./run.sh test\n"
               "  run_capture.py --id lint -- pwsh -NoProfile -File run.ps1 lint\n"
               "  run_capture.py --id build --timeout 1800 -- make all\n",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--id", required=True,
                        help="short name of the run: file names and .sdlc/runs/latest/<id>.json")
    parser.add_argument("--keep", type=int, default=20, metavar="N",
                        help="timestamped runs of this id to keep (default 20; 0 keeps all)")
    parser.add_argument("--timeout", type=float, default=0, metavar="SECONDS",
                        help="kill the command after SECONDS (default: no timeout)")
    parsed = parser.parse_args(ours)
    parsed.command = command
    return parsed


def execute(cmd: list[str], log, timeout: float, record: dict) -> tuple[int, str, str]:
    """Run cmd with all output going to log; return (exit code, status, reason)."""
    started = time.monotonic()
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=os.name != "nt")
    except OSError as e:
        return 127, "error", f"could not start: {e}"
    record["pid"] = proc.pid
    try:
        while True:
            try:
                code = proc.wait(timeout=0.2)
                return code, ("ok" if code == 0 else "error"), ""
            except subprocess.TimeoutExpired:
                if timeout and time.monotonic() - started > timeout:
                    kill_tree(proc)
                    proc.wait()
                    record["timeout"] = True
                    return 124, "timeout", f"timeout after {timeout:g}s"
    except KeyboardInterrupt:
        kill_tree(proc)
        proc.wait()
        return 130, "killed", "interrupted"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if not args.command:
        print("error: no command: put it after --", file=sys.stderr)
        return 2
    label = args.id
    if not LABEL.match(label):
        print(f"error: --id {label!r} is not a safe file name (letters, digits, . _ -; max 50)",
              file=sys.stderr)
        return 2
    RUNS.mkdir(parents=True, exist_ok=True)
    LATEST.mkdir(parents=True, exist_ok=True)

    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    run_id = f"{label}-{stamp}"
    n = 1
    while (RUNS / f"{run_id}.json").exists():  # the same id twice within a second
        n += 1
        run_id = f"{label}-{stamp}-{n}"
    log_path, json_path = RUNS / f"{run_id}.log", RUNS / f"{run_id}.json"

    record = {"id": run_id, "kind": "capture", "label": label, "title": " ".join(args.command)[:120],
              "command": list(args.command), "cwd": str(Path.cwd()), "status": "running",
              "success": False, "exit": None, "timeout": False, "start": utcnow(), "end": None,
              "duration_ms": None, "tests": None, "error_excerpt": [], "summary_tail": [], "pid": None,
              "log": str(log_path), "result_file": str(json_path)}
    started = time.monotonic()
    with log_path.open("wb") as log:
        cmd = list(args.command)
        program = shutil.which(cmd[0])
        if program is None and (os.path.sep in cmd[0] or Path(cmd[0]).is_file()):
            program = cmd[0]
        if program is None:
            reason = f"could not start: program not found: {cmd[0]}"
            log.write(f"[run_capture] {reason}\n".encode("utf-8"))
            code, status = 127, "error"
        else:
            cmd[0] = program
            code, status, reason = execute(cmd, log, args.timeout, record)
    record.update(status=status, success=status == "ok", exit=code, end=utcnow(),
                  duration_ms=int((time.monotonic() - started) * 1000))
    if reason:
        record["reason"] = reason
    tests, excerpt, tail = scan_log(log_path)
    # On success the excerpt would be noise (logged errors of passing tests) the agent pays to read.
    record.update(tests=tests, error_excerpt=[] if status == "ok" else excerpt, summary_tail=tail)
    write_json(json_path, record)
    write_json(LATEST / f"{label}.json", record)
    place(log_path, LATEST / f"{label}.log")
    trim_history(label, args.keep)
    print(f"[run_capture] {label}: {status} exit={code} in {record['duration_ms'] / 1000:.1f}s")
    print(f"[run_capture] result: {json_path}  log: {log_path}")
    return code


if __name__ == "__main__":
    sys.exit(main())
