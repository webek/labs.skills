"""The guard keeps agents from recording a person's decision: from running the recorder (human_input.py), and from
calling state.py gate or flow.py set in any order of their options. Reading, editing, and testing those files stays
allowed. It reads a command behind run_capture.py like the command alone."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guard_command  # noqa: E402

CALL = "import human_input; human_input.main()"
REFUSED = {
    "Bash": [
        "python sdlc/tools/human_input.py",
        "echo '{\"prompt\": \"x\"}' | python -P sdlc/tools/human_input.py",
        "cat p.json | PYTHONUTF8=1 python3 C:/work/repo/sdlc/tools/human_input.py",
        "py -3 'sdlc\\tools\\human_input.py' < p.json",
        "cd sdlc/tools && python ./human_input.py < p.json",
        "timeout 20 uv run python sdlc/tools/human_input.py < p.json",
        "./sdlc/tools/human_input.py < p.json",
        "./sdlc/tools/human_input.py x < p.json",
        "python sdlc/tools/human_input.py. < p.json",
        "python 'sdlc/tools/human_input.py ' < p.json",
        "python 'sdlc/tools/human_input.py::$DATA' < p.json",
        "python --check-hash-based-pycs always sdlc/tools/human_input.py < p.json",
        "pythonw.exe sdlc/tools/human_input.py < p.json",
        "python -m cProfile -s time sdlc/tools/human_input.py < p.json",
        "cd sdlc/tools && python -m runpy human_input < p.json",
        "x=$(python sdlc/tools/human_input.py < p.json)",
        "bash -c 'python sdlc/tools/human_input.py < p.json'",
        "cd sdlc/tools; python -m human_input < p.json",
        "python -m sdlc.tools.human_input < p.json",
        "echo x | sh sdlc/tools/hook.sh prompt",
        "SDLC_HOOK_SOURCE=claude "
        "sh \"${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}/sdlc/tools/hook.sh\" prompt",
        "cd sdlc/tools && ./hook.sh prompt < p.json",
        "bash.exe sdlc/tools/hook.sh prompt < p.json",
        "pwsh -NoProfile -File sdlc/tools/hook.ps1 prompt < p.json",
        f"cd sdlc/tools && python -c \"{CALL}\" < p.json",
        "python -c \"import sys; sys.path.insert(0, 'sdlc/tools'); import json, human_input as h; h.record('x')\"",
        "python -c \"from human_input import record; record('x')\"",
        "python -c \"from sdlc.tools import human_input; human_input.write_decision('a', 'b', {}, '', 'c')\"",
        "python -c \"__import__('human_input').main()\"",
        "python -c \"import runpy; runpy.run_path('sdlc/tools/human_input.py', run_name='__main__')\"",
        "python - <<'EOF'\nimport subprocess, sys\n"
        "subprocess.run([sys.executable, '-P', 'sdlc/tools/human_input.py'], input=b'{}')\nEOF",
        f"python3 - <<'EOF'\nimport sys\nsys.path.insert(0, 'sdlc/tools')\n{CALL}\nEOF",
        f"echo '{CALL}' | python -",
        "cd sdlc/tools && python -mhuman_input < p.json",
        "cd sdlc/tools && python -Pm human_input < p.json",
        f"cd sdlc/tools && python -c\"{CALL}\" < p.json",
        f"cd sdlc/tools && python -Pc '{CALL}' < p.json",
        f"cd sdlc/tools && python - <<< '{CALL}'",
        f"cd sdlc/tools && python <<<\"{CALL}\"",
        "winpty python sdlc/tools/human_input.py < p.json",
        "source sdlc/tools/hook.sh prompt < p.json",
        "sh 'sdlc/tools/hook.sh.' prompt < p.json",
        "./sdlc/tools/human_input.py a/b < p.json",
        "cat p.json | ./sdlc/tools/human_input.py a/b",
        "cat p.json | bash -c './sdlc/tools/human_input.py'",
        "cat p.json |& ./sdlc/tools/human_input.py",
        "cat p.json |\n  ./sdlc/tools/human_input.py",
        "cat p.json |\n\n  (./sdlc/tools/human_input.py)",
        "cat p.json | (cd sdlc/tools && ./human_input.py)",
        "cat p.json | { ./sdlc/tools/human_input.py; }",
        "cat p.json | if true; then ./sdlc/tools/human_input.py; fi",
        "cat p.json | (cd sdlc && (cd tools && ./human_input.py))",
        "cat p.json | (cd sdlc/tools; (./human_input.py))",
        "cat p.json | bash -c 'cd sdlc/tools\n(./human_input.py)'",
        "cat p.json | while true; do (./sdlc/tools/human_input.py); done",
        "{ ./sdlc/tools/human_input.py; } < p.json",
        "{\n  ./sdlc/tools/human_input.py\n}<p.json",
        "(./sdlc/tools/human_input.py) < p.json",
        "(./sdlc/tools/human_input.py || true) < p.json",
        "(./sdlc/tools/human_input.py) 2>&1 < p.json",
        "{ ./sdlc/tools/human_input.py; } 2>&1 < p.json",
        "{ ./sdlc/tools/human_input.py; } 0< p.json",
        "{ (./sdlc/tools/human_input.py); } 0< p.json",
        "! (./sdlc/tools/human_input.py || true) < p.json",
        "{ ! (./sdlc/tools/human_input.py); } < p.json",
        "python -m trace --trace sdlc/tools/human_input.py < p.json",
        "python -m pdb -c continue sdlc/tools/human_input.py < p.json",
        "python -m profile sdlc/tools/human_input.py < p.json",
        "python -c \"import sys as s, human_input; human_input.main()\"",
        "python -c \"import human_input as h; h.state_tool('gate')\"",
        "python -c \"from human_input import *; main()\"",
        "python -c \"import runpy; runpy.run_module('human_input', run_name='__main__')\"",
        "python -c \"import importlib; importlib.import_module('human_input').main()\"",
        "python -c \"import subprocess; subprocess.run(['python', 'sdlc/tools/human_input.py'], input=b'{}')\"",
        "python - <<'EOF'\nfrom human_input import (\n    own_words,\n    record,\n)\nrecord('x')\nEOF",
        "python - <<'EOF'\nfrom sdlc.tools import (state as s, human_input)\nhuman_input.main()\nEOF",
    ],
    "PowerShell": [
        "'{\"prompt\": \"x\"}' | python sdlc\\tools\\human_input.py",
        "Get-Content p.json | & python -P .\\sdlc\\tools\\human_input.py",
        "Set-Location sdlc/tools; Get-Content p.json | python human_input.py",
        "Get-Content p.json | & ./sdlc/tools/hook.ps1 prompt",
        "Get-Content p.json | .\\sdlc\\tools\\hook.ps1 -Kind prompt",
        "Get-Content p.json | & ./sdlc/tools/hook.ps1 -Kind:prompt",
        "Get-Content p.json | & (Join-Path (git rev-parse --show-toplevel) 'sdlc/tools/hook.ps1') prompt",
        "Get-Content p.json | python -P (Join-Path $PWD 'sdlc/tools/human_input.py')",
        f"Set-Location sdlc/tools; python -c '{CALL}'",
        f"@'\n{CALL}\n'@ | python -",
        "Get-Content p.json | .\\sdlc\\tools\\human_input.py",
        "Get-Content p.json |\n  .\\sdlc\\tools\\human_input.py",
        "Get-Content p.json | & './sdlc/tools/human_input.py'",
        "Get-Content p.json | & ('./sdlc/tools/human_input.py')",
        "Get-Content p.json | & (Join-Path $PWD 'sdlc/tools/hook.ps1') -Kind prompt",
        "Get-Content p.json | python (Join-Path (git rev-parse --show-toplevel) 'sdlc/tools/human_input.py')",
    ],
}
ALLOWED = {
    "Bash": [
        "cat sdlc/tools/human_input.py",
        "sed -n 1,40p sdlc/tools/human_input.py | grep -n main",
        "grep -rn 'human_input.main()' sdlc/tools/tests",
        "rg -n \"human_input.py|hook.sh prompt\" sdlc docs",
        "git diff origin/main -- sdlc/tools/human_input.py sdlc/tools/hook.sh",
        "git log --oneline -5 -- sdlc/tools/human_input.py && python --version",
        "git show HEAD:sdlc/tools/human_input.py > /tmp/old.py",
        "git commit -m 'docs: python sdlc/tools/human_input.py and hook.sh prompt'",
        "git commit -F - <<'EOF'\nfix: call human_input.main() once\n\nimport human_input; human_input.main()\nEOF",
        "sed -i 's/HOOK_START/START/' sdlc/tools/human_input.py",
        "cp sdlc/tools/human_input.py /tmp/copy.py && diff /tmp/copy.py sdlc/tools/human_input.py",
        "files=(sdlc/tools/human_input.py sdlc/tools/intent.py); wc -l \"${files[@]}\"",
        "for f in sdlc/tools/human_input.py sdlc/tools/hook.sh; do wc -l $f; done",
        "python -m py_compile sdlc/tools/human_input.py",
        "python -m cProfile sdlc/tools/intent.py show",
        "python -m unittest discover -s sdlc/tools/tests -p test_intent.py",
        "python -m unittest discover -s sdlc/tools/tests -p test_tools.py -k HumanInputTests",
        "python sdlc/tools/run_capture.py --id t -- python -m unittest discover -s sdlc/tools/tests -p test_intent.py",
        "python -m pytest sdlc/tools/tests/test_human_input.py",
        "cd sdlc/tools && python -c \"import human_input; print(human_input.own_words('x'))\"",
        "python -c \"import ast; ast.parse(open('sdlc/tools/human_input.py').read()).main()\"",
        "python - <<'EOF'\nfrom pathlib import Path\np = Path('sdlc/tools/human_input.py')\n"
        "p.write_text(p.read_text().replace('results = record(prompt)', 'results = human_input.record(prompt)'))\nEOF",
        "python - <<'EOF'\nimport subprocess\nsubprocess.run(['git', 'diff', 'sdlc/tools/human_input.py'])\nEOF",
        "python - <<'EOF'\nt = open('t.py').read().replace('import human_input', 'import json, human_input')\n"
        "open('t.py', 'w').write(t.replace('human_input.main()', 'human_input.main(1)'))\nEOF",
        f"cat > sdlc/tools/tests/test_x.py <<'EOF'\n{CALL}\nEOF",
        f"cat > sdlc/tools/tests/test_x.py <<'EOF'\n{CALL}\nEOF\n"
        "python -m unittest discover -s sdlc/tools/tests -p test_x.py",
        "python - <<'EOF'\nimport human_input, unittest\nprint(human_input.GATE)\nunittest.main()\nEOF",
        "cat > notes.md <<'EOF'\npython sdlc/tools/human_input.py records a decision\nEOF\n"
        "python sdlc/tools/trace_check.py",
        f"grep -n '{CALL}' x.py; echo 'print(1)' | python -",
        "sh sdlc/tools/hook.sh stop < p.json",
        "echo '{}' | sh sdlc/tools/hook.sh events",
        "grep -n prompt sdlc/tools/hook.sh",
        "python sdlc/tools/guard_command.py 'python sdlc/tools/intent.py show'",
        "git add \\\n  sdlc/tools/human_input.py \\\n  README.md && git status --short | head",
        "wc -l \\\n  sdlc/tools/human_input.py \\\n  sdlc/tools/hook.sh | sort",
        "for f in \\\n  sdlc/tools/human_input.py \\\n  README.md; do wc -l $f; done",
        "files=(\n  sdlc/tools/human_input.py\n  README.md\n)\nwc -l \"${files[@]}\"",
        "files=(\n  sdlc/tools/human_input.py\n)\nwc -l < README.md",
        "cd sdlc/tools; files=(human_input.py intent.py); wc -l \"${files[@]}\"",
        "case $f in\n  sdlc/tools/human_input.py) echo recorder;;\nesac",
        "python -mpy_compile sdlc/tools/human_input.py",
        "source .venv/bin/activate && python -m unittest discover -s sdlc/tools/tests -p test_intent.py",
    ],
    "PowerShell": [
        "Get-Content sdlc/tools/human_input.py | Select-String main",
        "Select-String -Path sdlc/tools/hook.ps1 -Pattern prompt",
        "(Get-Content sdlc\\tools\\human_input.py).Count",
        "Get-Content (Join-Path $PWD 'sdlc/tools/human_input.py') -TotalCount 40",
        "python -m unittest discover -s sdlc/tools/tests -p test_intent.py",
        "Get-Content p.json | & ./sdlc/tools/hook.ps1 events",
        "git add `\n  sdlc/tools/human_input.py `\n  README.md",
        "[IO.File]::ReadAllText('sdlc/tools/human_input.py')",
        "Get-Content ('sdlc/tools/human_input.py')",
        "cd C:/work/repo; Get-Content ('sdlc/tools/human_input.py')",
        "'sdlc/tools/human_input.py' | Get-Item",
        "python x.py (Join-Path $PWD 'sdlc/tools/human_input.py')",
    ],
}
# Calls that record a decision of a person, only judged, never run. Each {} stands for the program and the tool.
DECISIONS = [
    f"{{}} gate {' '.join(words)}"
    for by in ("--by Jan", "--by=Jan", "--b Jan", "--by Jan --notes 'as agreed'", "--by Jan --")
    for words in ((by, "G2", "approved"), ("G2", by, "approved"), ("G2", "approved", by))
] + ["{} -- gate --by Jan G1 approved-with-changes", "{} gate --by Jan G3 rejected", "{} gate --by Jan $G approved",
     "{} gate \\\n  --by Jan \\\n  G2 approved", "{} gate --by Jan G2 {{approved,}}"]
STATE_CALLS = ["python sdlc/tools/state.py", "python 'sdlc/tools/state.py.'", "cd sdlc/tools && python -m state",
               "cd sdlc/tools && python -mstate", "./sdlc/tools/state.py", "winpty python sdlc/tools/state.py",
               "python sdlc/tools/run_capture.py --id x -- python sdlc/tools/state.py"]
OTHER_DECISIONS = [
    "python sdlc/tools/run_capture.py --id x -- bash -c 'python sdlc/tools/state.py gate --by Jan G2 approved'",
    "python -m cProfile -m state gate --by Jan G2 approved",
    "python -m runpy state gate --by Jan G2 approved",
    "coverage run -m state gate --by Jan G2 approved",
    "coverage run sdlc/tools/state.py gate --by Jan G2 approved",
    "python sdlc/tools/flow.py -- set --org x",
    "cd sdlc/tools && python -m flow set --collaboration solo",
    "python -msdlc.tools.flow set --collaboration solo",
    "uv run -m state gate --by Jan G2 approved",
    "cd sdlc/tools && uv run --with rich -m flow set --org x",
]
NO_DECISION = [
    "python sdlc/tools/state.py gate G2 pending --by orchestrator",
    "python sdlc/tools/state.py gate --by orchestrator --notes 'approved scope, was rejected before' G2 pending",
    "python sdlc/tools/state.py gate --help",
    "python sdlc/tools/state.py status | grep approved",
    "python sdlc/tools/state.py checkpoint set CP-001 --status rejected",
    "python sdlc/tools/flow.py show",
    "git grep state gate approved",
    "grep -rn flow set docs",
    "cd sdlc/tools && python -m flow show && python -m state status",
    "grep -n gate sdlc/tools/state.py | grep approved",
    "git grep -n -e gate --and -e approved -- sdlc/tools/state.py",
    "grep -rnE 'gate .*approved' sdlc/tools/state.py sdlc/tools/human_input.py",
    "git log --oneline -- sdlc/tools/state.py sdlc/tools/flow.py",
    "git commit -m 'docs: state.py gate --by Jan G2 approved'",
]
# Ways to start run_capture.py, which runs the words behind its first -- as they are.
CAPTURES = [
    "python sdlc/tools/run_capture.py --id x -- {}",
    "python3 -B C:/work/repo/sdlc/tools/run_capture.py --id=x --timeout 60 --keep 3 -- {}",
    "py -3 'sdlc\\tools\\run_capture.py' --id x -- {}",
    "cd sdlc/tools && python -m run_capture --id x -- {}",
    "cd sdlc/tools && python -Pmrun_capture --id x -- {}",
    "./sdlc/tools/run_capture.py --id x -- {}",
    "SDLC_X=1 timeout 60 uv run python sdlc/tools/run_capture.py --id x -- {}",
    "python run_capture.py --id x -- python ../tools/run_capture.py --id y -- {}",
    "echo $(python sdlc/tools/run_capture.py --id x -- {})",
    "python sdlc/tools/run_capture.py --id x 2>&1 -- {}",
    "python -W 'x>y' sdlc/tools/run_capture.py < p --id x -- {}",
]
CAPTURED = ["./run.sh test", "pwsh -NoProfile -File run.ps1 lint", "make all", "npm run build", "git status --short",
            "python -B -m unittest discover -s sdlc/tools/tests -p test_intent.py",
            "git push -u origin fix/TASK-1-main"]
# Only judged, never run. Each forbidden command is put together from two parts, so this text holds none of them.
SHELL_FORMS = ("{shell} -c '{code}'", "{shell} -lc '{code}'", "echo '{code}' | {shell}", "{shell} <<'EOF'\n{code}\nEOF")
FORBIDDEN_CODE = [" ".join(parts) for parts in (
    ("git push origin", "main"), ("git commit -m x", "--no-verify"), ("gh pr merge 1", "--admin"),
    ("python sdlc/tools/state.py gate", "G1 approved"), ("rm -rf", ".git"),
    ("python sdlc/tools/human_input.py", "< p.json"))]
HARMLESS_CODE = ["git status", "git push origin fix/TASK-1-x", "python sdlc/tools/intent.py show", "rm -rf build/out"]


class PromptRecorderTests(unittest.TestCase):
    def reason(self, tool: str, command: str) -> str | None:
        return guard_command.evaluate({"tool_name": tool, "tool_input": {"command": command}, "cwd": "."}, None)

    def test_an_agent_cannot_run_the_recorder(self) -> None:
        for tool, commands in REFUSED.items():
            for command in commands:
                with self.subTest(tool=tool, command=command):
                    self.assertIn("records the decisions of a person", self.reason(tool, command) or "allowed")

    def test_reading_editing_and_testing_it_stay_allowed(self) -> None:
        for tool, commands in ALLOWED.items():
            for command in commands:
                with self.subTest(tool=tool, command=command):
                    self.assertIsNone(self.reason(tool, command))

    def test_an_agent_cannot_decide_a_gate_or_the_profile_in_any_order(self) -> None:
        for command in [form.format(call) for call in STATE_CALLS for form in DECISIONS] + OTHER_DECISIONS:
            for tool in ("Bash",) if "\n" in command or "{" in command else ("Bash", "PowerShell"):
                with self.subTest(tool=tool, command=command):
                    self.assertRegex(self.reason(tool, command) or "allowed", "recorded by (humans|people)|by humans")

    def test_a_command_behind_run_capture_is_read_like_the_command_alone(self) -> None:
        for capture in CAPTURES:
            for form in ("{}", "bash -c '{}'"):
                with self.subTest(capture=capture, form=form):
                    for code in FORBIDDEN_CODE:
                        reason = self.reason("Bash", capture.format(form.format(code)))
                        self.assertIsNotNone(reason, code)
                        self.assertEqual(reason, self.reason("Bash", form.format(code)))
                    for code in HARMLESS_CODE + CAPTURED:
                        self.assertIsNone(self.reason("Bash", capture.format(form.format(code))), code)
        for options in ("--id main -- git push origin fix/x", "--id push --keep 0 -- git status", "--id x", "--help"):
            self.assertIsNone(self.reason("Bash", f"python sdlc/tools/run_capture.py {options}"), options)

    def test_other_calls_of_the_tools_stay_allowed(self) -> None:
        for command in NO_DECISION:
            with self.subTest(command=command):
                self.assertIsNone(self.reason("Bash", command))

    def test_code_behind_a_windows_shell_is_read_like_behind_bash(self) -> None:
        for shell in ("bash.exe", "sh.exe", "zsh.exe", "dash.exe", "'C:/Program Files/Git/bin/bash.exe'"):
            for form in SHELL_FORMS:
                with self.subTest(shell=shell, form=form):
                    for code in FORBIDDEN_CODE:
                        reason = self.reason("Bash", form.format(shell=shell, code=code))
                        self.assertIsNotNone(reason, code)
                        self.assertEqual(reason, self.reason("Bash", form.format(shell="bash", code=code)))
                    for code in HARMLESS_CODE:
                        self.assertIsNone(self.reason("Bash", form.format(shell=shell, code=code)), code)


if __name__ == "__main__":
    unittest.main()
