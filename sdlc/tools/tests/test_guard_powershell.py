"""The guard reads the command of a PowerShell statement that does not start with it (TASK-487): behind an assignment,
behind the in of foreach, behind return, throw, or exit, and on a line continued with a backtick. Its refusal for
Python code that names a tool-only path says that text matched. The decisions themselves are data
(guard_cases/TASK-487.json); here are the reader's parts, its limit, its time, and the message of the hook. The
commands are only judged as text, never run. TASK-490 adds how PowerShell reads a redirect operator and its escape
character, and the limit of the reading with empty arguments."""
from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guard_command  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_guard_merge import LINEAR, cpu, growth  # noqa: E402

MERGE = "gh pr merge 3 --admin"
SPACED = {"$r=gh": ["$r", "=", "gh"], "$r+=gh": ["$r", "+=", "gh"], "$r??=gh": ["$r", "??=", "gh"],
          "[int]$r=gh": ["[int]$r", "=", "gh"], "$a,$b=gh": ["$a,$b", "=", "gh"], "$r=": ["$r", "="],
          "=gh": ["=", "gh"], "-=gh": ["-=", "gh"], "$u?a=b=c": ["$u?a", "=", "b=c"],
          "$a=$b=gh": ["$a", "=", "$b", "=", "gh"], "$a=$b+=": ["$a", "=", "$b", "+="],
          '$a="x=y"': ["$a", "=", '"x=y"'], "[int]$a=[int]$b=gh": ["[int]$a", "=", "[int]$b", "=", "gh"],
          # not PowerShell's assignment: one word, as before
          "=": ["="], "A=1": ["A=1"], "k0=v": ["k0=v"], "--flag=x": ["--flag=x"], "$a==b": ["$a==b"], "==": ["=="],
          '"$a=1"': ['"$a=1"'], "'$r=gh'": ["'$r=gh'"], "[a]=1": ["[a]=1"], "[x(y=$true)]": ["[x(y=$true)]"]}
BEHIND = [f"$r = {MERGE}", f"$r={MERGE}", f"$r ={MERGE}", f"[string] $r += {MERGE}", f"$a, $b = {MERGE}",
          f"$a = $b = {MERGE}", f"$l in {MERGE}", f"$l IN {MERGE}", f"return {MERGE}", f"Throw {MERGE}",
          f"EXIT {MERGE}", f"A=1 {MERGE}", f"$a=$b={MERGE}"]
NOT_BEHIND = [f"A={MERGE}", f"--flag={MERGE}", f"= {MERGE}", f"echo {MERGE}", f"$r == {MERGE}",
              f"$r '=' {MERGE}", "$r = 'gh' pr merge 3 --admin", '$r = "gh" pr merge 3 --admin',
              f"for f in {MERGE}", f"case $x in {MERGE}", f"echo merged in {MERGE}", f"f in {MERGE}"]
BLOCK_ENDS = [("git push x }", 0, 3), ("git push x } main", 0, 3), ("gh @{ x = 1 } --admin", 0, 7),
              ("gh { } } --admin", 0, 3), ("gh -x:{ 1 } } y", 0, 4), ("gh '}' \"}\" a}b ${x} }", 0, 5),
              ("{ $r = gh x }", 3, 5), ("gh x", 0, 2), ("", 0, 0)]
# the words of a line, what is left when bash takes its redirects out, and what is left when PowerShell does
REDIRECTS = [("gh pr *>&1 merge 3", "gh pr * merge 3", "gh pr merge 3"),
             ("gh pr *>> log merge", "gh pr * merge", "gh pr merge"), ("gh *> $null pr", "gh * pr", "gh pr"),
             ("rm *>/dev/null", "rm *", "rm"), ("gh * > x y", "gh * y", "gh * y"),
             ("gh -b x> --admin", "gh -b x", "gh -b x> --admin"), ("gh a=> b x>y c", "gh a= x c", "gh a=> b x c"),
             ("gh x< y", "gh x", "gh x< y"), ("gh a*> b", "gh a*", "gh a*> b"), ("gh 2x> b", "gh 2x", "gh 2x> b"),
             ("gh x>&2 y", "gh x y", "gh x y"), ("gh 'x'> y z", "gh 'x' z", "gh 'x'> y z"),
             ("gh 2>&1 pr >out x", "gh pr x", "gh pr x"), ("gh &>f {fd}>g pr", "gh pr", "gh pr"),
             ("gh > x>y z", "gh z", "gh z"), ("gh >&- y", "gh y", "gh y"), ("gh 12> x y", "gh y", "gh 12> x y"),
             ("gh {fd}> x y", "gh y", "gh y"), ("gh &> x y", "gh y", "gh y"), ("gh > x> y", "gh", "gh y"),
             ("gh >x> y", "gh", "gh y"), ("gh x>y> z", "gh x", "gh x z"), ("gh 2>&1> x y", "gh y", "gh y"),
             ("gh 6>> x y", "gh y", "gh y"), ("gh 0> x y", "gh y", "gh 0> x y"), ("gh 7>> x", "gh", "gh 7>> x"),
             ("gh 2< x y", "gh y", "gh 2< x y"), ("gh *< x", "gh *", "gh *< x"), ("gh < x y", "gh y", "gh y")]


class GuardPowerShellTests(unittest.TestCase):
    def refusal(self, command: str) -> str:
        """What the guard prints when it refuses command, given as its argument."""
        printed = io.StringIO()
        with mock.patch.object(sys, "argv", ["guard_command.py", command]), mock.patch.object(sys, "stderr", printed), \
                mock.patch.dict("os.environ", {"SDLC_PLATFORM": ""}), self.assertRaises(SystemExit) as stop:
            guard_command.main()
        self.assertEqual(stop.exception.code, 2, command)
        return printed.getvalue()

    def test_spaced_cuts_only_an_assignment_of_powershell(self) -> None:
        for word, words in SPACED.items():
            self.assertEqual(guard_command.spaced([word]), words, word)

    def test_the_command_behind_a_lead_word_is_a_reading(self) -> None:
        for line in BEHIND:
            self.assertIn(MERGE.split(), guard_command.commands(guard_command.lex(line)), line)
        for line in NOT_BEHIND:
            self.assertNotIn(MERGE.split(), guard_command.commands(guard_command.lex(line)), line)

    def test_the_words_behind_a_lead_word_end_with_the_block_that_holds_them(self) -> None:
        """Braces as words, as in the reading that takes them as text: the } of the block that holds the statement
        is no argument, a block or a hash literal behind the command is one, and so is a flag behind it."""
        for words, start, end in BLOCK_ENDS:
            self.assertEqual(guard_command.block_end(words.split(), start), end, words)
        push = "git push -u origin feature/x".split()
        self.assertIn(push, guard_command.commands(["{", "$r", "=", *push, "}"]))
        self.assertIn(push, guard_command.commands(["{", "$r", "=", *push, "}", "else", "{", "x", "}"]))
        for tail in ("@{ x = 1 } --admin", "{ } --admin", "-x:{ 1 } --admin", "'}' --admin"):
            words = MERGE.split()[:-1] + tail.split()
            self.assertIn(list(map(guard_command.unquote, words)), guard_command.commands(["$r", "=", *words]), tail)
        self.assertIn(["1"], guard_command.commands(["$r", "=", "gh", "@{", "x", "=", "1", "}", "--admin"]))

    def test_a_backtick_before_a_line_break_is_white_space_in_one_reading(self) -> None:
        self.assertIn("gh pr   merge 3   --admin", guard_command.readings("gh pr `\n merge 3 `\r\n --admin"))
        self.assertEqual(guard_command.readings("git status"), ["git status"])  # no reading more without one

    def test_one_reading_is_without_the_escape_character_of_powershell(self) -> None:
        """TASK-490. A backtick before another character gives that character, so g`h runs gh and `--admin is the
        flag. Bash writes the character itself with a backslash before it: both go, and the text stays in its quotes."""
        self.assertIn(MERGE, guard_command.readings("g`h pr mer`ge 3 `--admin"))
        self.assertEqual(guard_command.readings("gh pr `\n merge 3 `--admin")[-1], "gh pr   merge 3 --admin")
        self.assertEqual(guard_command.readings('echo "run \\`git push\\` first"')[-1], 'echo "run git push first"')
        self.assertEqual(guard_command.readings("echo `date`"), ["echo `date`", "echo date"])

    def test_powershell_takes_a_redirect_only_where_a_word_starts(self) -> None:
        """TASK-490. plain_words(raw, True): * or one of the streams 1 to 6 before > is a redirect, and an operator
        that ends a word behind anything else is text (x>, 12>, 2<), so the next word is an argument, also when
        that word is the target of a redirect (> x> y). Bash's reading is the one from before."""
        for line, bash, powershell in REDIRECTS:
            self.assertEqual(" ".join(guard_command.plain_words(line.split())), bash, line)
            self.assertEqual(" ".join(guard_command.plain_words(line.split(), True)), powershell, line)
        self.assertIn(MERGE.split(), guard_command.commands("gh pr *>&1 merge 3 --admin".split()))
        flag = "gh pr merge 3 -b x> --admin".split()
        self.assertIn(flag, guard_command.commands(["$r", "=", *flag]))
        self.assertNotIn(flag[:-1] + ["--squash"], guard_command.commands([*flag[:-1], "--squash"])[1:])

    def test_too_many_options_in_the_reading_with_empty_arguments_are_refused(self) -> None:
        """TASK-490. An empty argument is a word in the second reading of check_raw, so a wrapper has one option
        more for each: over the limit the answer is the sentence, as in the first reading, and no traceback."""
        for lead in ("", "$r = "):
            self.assertIsNone(guard_command.check_command(lead + "sudo " + '-x "" ' * 15 + "ls"), lead)
            self.assertEqual(guard_command.check_command(lead + "sudo " + '-x "" ' * 16 + "ls"),
                             guard_command.HUMAN_WRAPPERS, lead)
        self.assertIn(guard_command.HUMAN_WRAPPERS, self.refusal("sudo " + '-x "" ' * 16 + "ls"))

    def test_more_assignments_than_readings_are_refused_unchecked(self) -> None:
        limit = guard_command.WRAPPED_LIMIT  # each operator gives one more reading
        for lead in ("$a = ", "$a += ", "$a="):
            self.assertIsNone(guard_command.check_command("echo " + lead * limit + "git status"), lead)
            self.assertEqual(guard_command.check_command("echo " + lead * (limit + 1) + "git status"),
                             guard_command.HUMAN_WRAPPERS, lead)
        wrapped = "$r = " * 16 + "sudo " + "-x y " * 8  # the readings behind all operators count together
        self.assertIsNone(guard_command.check_command(wrapped[:-10] + "ls"))
        self.assertEqual(guard_command.check_command(wrapped * 2 + "ls"), guard_command.HUMAN_WRAPPERS)
        glued = "& {" + "$a=" * (limit + 1) + "1}"  # prompt_hook gets the word without its braces: no traceback
        self.assertEqual(guard_command.check_command(glued), guard_command.HUMAN_WRAPPERS)
        self.assertEqual(guard_command.prompt_hook((glued[3:-1],), False), guard_command.HUMAN_WRAPPERS)

        def refused(cmd: str) -> None:  # before a reading is made for every operator: linear, not quadratic
            self.assertEqual(guard_command.check_command(cmd), guard_command.HUMAN_WRAPPERS)
        self.assertLess(growth(refused, lambda n: "echo " + "a = " * n + "b", 16000), LINEAR)
        self.assertIn("too many assignment operators like = stand before a command", guard_command.HUMAN_WRAPPERS)

    def test_the_powershell_readings_stay_in_time(self) -> None:
        """CPU time, caches cleared, as in test_guard_merge.py and with its growth(): one check of 2000 statements
        or words costs less than LINEAR times eight checks of 250, and a check of 250 stays below BUDGET_SECONDS,
        the time after which the watchdog refuses. The last family has what TASK-490 reads: text before an
        operator, every stream, and the escape character."""
        def check(cmd: str) -> None:
            self.assertIsNone(guard_command.check_command(cmd), cmd[:30])

        def words(count: int) -> str:
            return " ".join(f"w{i}" for i in range(count))

        families = {"statements": lambda n: "; ".join(f"$r{i} = git status" for i in range(n)),
                    "glued": lambda n: "; ".join(f"$r{i}=git status" for i in range(n)),
                    "words behind =": lambda n: "$r = echo " + words(n),
                    "words behind in": lambda n: "foreach ($w in echo " + words(n) + ") { $w }",
                    "continued lines": lambda n: "git log" + " `\n -n 1" * n,
                    "redirects": lambda n: "$r = gh pr view 3 " + "x> `w *>&1 " * n}
        for name, make in families.items():
            self.assertLess(cpu(check, make(250)), guard_command.BUDGET_SECONDS, name)
            self.assertLess(growth(check, make), LINEAR, name)

    def test_python_text_that_names_a_tool_only_path_gets_a_true_reason(self) -> None:
        code = "import json; s = json.load(open('.sdlc/state.json')); open('docs/phase.txt', 'w').write(s['phase'])"
        reason = guard_command.check_command(f'python -c "{code}"')
        self.assertEqual(reason, "Python code with a write call names .sdlc/state.json, and .sdlc/state.json is not "
                                 "edited directly: use sdlc/tools/state.py. " + guard_command.TEXT_MATCH)
        self.assertIn("the Edit or Write tool", guard_command.TEXT_MATCH)
        printed = self.refusal(f'python -c "{code}"')
        self.assertEqual(printed, f"Blocked by factory guard: {reason}.\n")
        self.assertNotIn("Q-###", printed)

    def test_every_other_refusal_keeps_the_question_sentence(self) -> None:
        for command in (MERGE, f"$r = {MERGE}", "python sdlc/tools/flow.py set solo"):
            printed = self.refusal(command)
            self.assertTrue(printed.startswith("Blocked by factory guard: "), command)
            self.assertTrue(printed.endswith(". If this is required, add a Q-### entry to .sdlc/decisions-pending.md "
                                             "and continue with work that does not depend on it.\n"), command)
