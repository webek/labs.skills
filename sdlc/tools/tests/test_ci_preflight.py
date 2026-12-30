"""Preflight of the CI runners (sdlc/tools/ci_preflight.py). GitHub is never called: gh answers come from a table."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ci_preflight as pre  # noqa: E402

API = pre.api  # the real one; GitHubCase replaces it

FACTS = {"host": "github.com", "repo": "acme/app", "public": False, "org": True, "label": "", "enabled": True,
         "hosted": ["unknown", "not known"], "runners": [], "branch": "main", "workflow": "active"}
SETUP = ".\\sdlc\\actions-runner\\setup-runner.ps1 -GhHost github.com -Org acme"
USE_LOCAL = "gh variable set SDLC_RUNS_ON --body self-hosted -R github.com/acme/app"
USE_HOSTED = "gh variable set SDLC_RUNS_ON --body ubuntu-latest -R github.com/acme/app"
LABEL_PATH = "repos/acme/app/actions/variables/SDLC_RUNS_ON"
SHARED_LABELS = "repos/acme/app/actions/organization-variables"
OWN_RUNNERS = "repos/acme/app/actions/runners"
SHARED_RUNNERS = "orgs/acme/actions/runners"
GROUPS = "orgs/acme/actions/runner-groups"
WORKING = "runs in progress"  # key of the answer about them; the other runs have their path as the key


def runner(status: str, *labels: str) -> dict:
    return {"name": "pc-wsl", "status": status, "labels": [{"name": n} for n in ("self-hosted", *labels)]}


class DecideTests(unittest.TestCase):
    def decide(self, **facts: object) -> tuple[str, str, list[str]]:
        found = pre.decide({**FACTS, **facts})
        return found["status"], found["runner"], found["fix"]

    def test_github_hosted(self) -> None:
        self.assertEqual(self.decide(), ("confirm", "hosted", []))
        self.assertEqual(self.decide(enabled=None, label="ubuntu-24.04"), ("confirm", "hosted", []))  # not an admin
        self.assertEqual(self.decide(enabled=False),
                         ("blocked", "hosted", ["https://github.com/acme/app/settings/actions"]))
        self.assertEqual(pre.decide({**FACTS, "workflow": ""})["owner"], "agent")  # merges the workflow first
        disabled = pre.decide({**FACTS, "workflow": "disabled_manually"})
        self.assertEqual((disabled["status"], disabled["owner"], disabled["fix"]),
                         ("blocked", "person", ["gh workflow enable ci-preflight.yml -R github.com/acme/app"]))
        self.assertEqual(pre.decide({**FACTS, "workflow": None})["status"], "confirm")  # not known

    def test_refused_hosted_jobs_lead_to_the_local_runner(self) -> None:
        refused = ["refused", "spending limit"]
        billing = "https://github.com/organizations/acme/settings/billing"
        restore = f"or restore the hosted runners: {billing}"
        self.assertEqual(self.decide(hosted=refused), ("blocked", "hosted", [f"{SETUP} -Repo app", USE_LOCAL, restore]))
        self.assertEqual(self.decide(hosted=refused, runners=[runner("offline")])[2][0], f"{SETUP} -Repo app")
        self.assertEqual(self.decide(hosted=refused, runners=[runner("online")])[2], [USE_LOCAL, restore])
        self.assertEqual(self.decide(hosted=refused, public=True)[2], [billing])  # never a local runner
        self.assertEqual(self.decide(hosted=refused, public=True, org=False)[2],
                         ["https://github.com/settings/billing"])
        self.assertTrue(pre.decide({**FACTS, "hosted": refused})["retry"])

    def test_self_hosted(self) -> None:
        local = {"hosted": ["unused", ""], "label": "self-hosted"}
        self.assertEqual(self.decide(**local, runners=[runner("offline"), runner("online")]),
                         ("confirm", "self-hosted", []))
        self.assertEqual(self.decide(**local, hidden=["the organization"])[0], "confirm")  # the test run decides
        self.assertEqual(self.decide(**local, runners=[runner("offline")])[2], [f"{SETUP} -KeepAliveOnly"])
        self.assertEqual(self.decide(**local)[2], [f"{SETUP} -Repo app"])
        register = f"{SETUP} -Repo app -Labels 'ubuntu-latest,ci'"  # quoted: PowerShell makes an array of a,b
        self.assertEqual(self.decide(**{**local, "label": "ci"}), ("confirm", "self-hosted", []))  # a larger runner?
        local["org"] = False  # a user has none
        self.assertEqual(self.decide(**{**local, "label": "ci"})[2], [register])
        self.assertEqual(self.decide(**{**local, "label": "ci"}, runners=[runner("online")])[2],  # one is registered
                         ["add the label ci to a runner: https://github.com/acme/app/settings/actions/runners",
                          f"or, on a machine without a runner: {register}"])
        named = {**runner("offline"), "name": "x; $(calc)\n"}
        self.assertEqual(pre.decide({**FACTS, **local, "runners": [named]})["reason"],
                         "the self-hosted runner x????calc?? is offline")
        self.assertEqual(pre.decide({**FACTS, **local, "runners": [{**named, "status": "online"}]})["reason"],
                         "the self-hosted runner x????calc?? is online")
        self.assertEqual(self.decide(**local, public=True, runners=[runner("online")]),
                         ("blocked", "self-hosted", [USE_HOSTED]))  # right for a value of the organization too

    def test_the_page_of_a_registered_runner(self) -> None:
        server = {"host": "ghe.acme.com", "hosted": ["unused", ""], "label": "ci", "runners": [runner("online")]}
        for own, page in ((server["runners"], "acme/app"), ([], "organizations/acme")):
            self.assertEqual(self.decide(**server, own=own)[2][0],
                             f"add the label ci to a runner: https://ghe.acme.com/{page}/settings/actions/runners")

    def test_labels_are_compared_without_case(self) -> None:
        for label in ("Self-Hosted", "linux"):
            self.assertEqual(self.decide(hosted=["unused", ""], label=label, runners=[runner("online", "Linux")]),
                             ("confirm", "self-hosted", []))
        self.assertEqual(self.decide(label="Ubuntu-24.04")[1], "hosted")


    def test_a_busy_runner_needs_no_test_run(self) -> None:
        local, busy = {"hosted": ["unused", ""], "label": "self-hosted"}, {**runner("online"), "busy": True}
        for runners, change, status in (
                ([runner("online"), busy], {}, "ready"), ([{**busy, "busy": False}], {}, "confirm"),
                ([{**busy, "status": "offline"}], {}, "blocked"),
                ([busy], {"label": "ci", "org": False}, "blocked"),  # it does not carry the label
                ([busy], {"hidden": ["the enterprise"]}, "confirm"),  # its group may be closed to the repository
                ([busy], {"failed": True}, "confirm"),  # the newest test run failed: jobs start, but do not succeed
                ([busy], {"forks": True}, "blocked"), ([busy], {"public": True}, "blocked")):
            self.assertEqual(self.decide(**{**local, **change}, runners=runners)[0], status, (runners, change))


class GitHubCase(unittest.TestCase):
    """`self.answers`: path (without the query) -> answer or (HTTP status, answer); a missing path is a 404."""

    def setUp(self) -> None:
        self.answers: dict = {
            "repos/acme/app": {"visibility": "private", "default_branch": "main", "owner": {"type": "Organization"}},
            SHARED_LABELS: {"variables": []}, OWN_RUNNERS: {"runners": []}, SHARED_RUNNERS: {"runners": []},
            GROUPS: {"runner_groups": []}, "repos/acme/app/actions/runs": {"workflow_runs": []},
            WORKING: {"workflow_runs": []}, "repos/acme/app/actions/permissions": {"enabled": True},
            "repos/acme/app/actions/workflows/ci-preflight.yml": {"state": "active"}}
        self.calls: list[tuple[str, dict | None]] = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in (("api", self.api), ("repository", lambda: ("github.com", "acme/app")),
                            ("is_remote", lambda url: url.startswith("https://github.com/acme/app/")),
                            ("RESULT", Path(tmp.name) / "usage" / "ci-preflight.json"),
                            ("RECORD", Path(tmp.name) / "usage" / "ci-runner.json"), ("emit_event", mock.Mock())):
            patch = mock.patch.object(pre, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def pages(self, path: str, key: str, entries: list[dict], most: int) -> None:
        """Answer `path` like GitHub: never more than `most` entries on a page, whatever per_page asks for."""
        def answer() -> dict:
            query = dict(parse_qsl(self.calls[-1][0].partition("?")[2]))
            size = min(int(query["per_page"]), most)
            start = size * (int(query.get("page", 1)) - 1)
            return {"total_count": len(entries), key: entries[start:start + size]}
        self.answers[path] = answer

    def api(self, host: str, path: str, body: dict | None = None, method: str = "POST") -> tuple[int, dict | list]:
        self.calls.append((path, body))
        if "/actions/variables" in path and body is not None:
            return self.write(method, path, body)
        answer = self.answers.get(WORKING if "status=in_progress" in path else path.split("?")[0], (404, {}))
        if callable(answer):
            answer = answer()
        return answer if isinstance(answer, tuple) else (200, answer)


    def write(self, method: str, path: str, body: dict) -> tuple[int, dict]:
        raise AssertionError(f"{method} {path}: only SwitchTests may write a variable")


class CheckTests(GitHubCase):
    def test_label_of_the_repository_wins_over_the_organization(self) -> None:
        shared = {"variables": [{"name": "OTHER", "value": "x"}, {"name": "SDLC_RUNS_ON", "value": "self-hosted"}]}
        self.answers["repos/acme/app/actions/organization-variables"] = shared
        self.answers["orgs/acme/actions/runners"] = {"runners": [runner("online")]}
        found = pre.check()
        self.assertEqual((found["status"], found["label"]), ("confirm", "self-hosted"))
        self.assertIn("is online", found["reason"])  # the runner of the organization was found
        self.answers["repos/acme/app/actions/variables/SDLC_RUNS_ON"] = {"value": "ubuntu-latest"}
        self.assertEqual(pre.check()["runner"], "hosted")

    def test_a_user_repository_without_rights(self) -> None:
        self.answers["repos/acme/app"]["owner"]["type"] = "User"
        self.answers["repos/acme/app/actions/permissions"] = (403, {})
        found = pre.check()
        self.assertEqual((found["status"], found["runner"]), ("confirm", "hosted"))
        self.answers[LABEL_PATH] = {"value": "self-hosted"}
        found = pre.check()  # no organization, so no list is missing
        self.assertEqual((found["status"], found["fix"]), ("blocked", [f"{SETUP} -Repo app"]))
        self.assertFalse([path for path, _ in self.calls if path.startswith(("orgs/", SHARED_LABELS))])

    def test_only_reads(self) -> None:
        pre.check()
        self.assertEqual({body for _, body in self.calls}, {None})

    def test_a_label_on_a_later_page_counts(self) -> None:
        self.answers["repos/acme/app"]["visibility"] = "public"
        others = [{"name": f"A{n}", "value": "x"} for n in range(60)]
        for shared, status, pages in (([*others, {"name": "SDLC_RUNS_ON", "value": "self-hosted"}], "blocked", 3),
                                      (others, "confirm", 2)):  # exactly two full pages
            self.calls.clear()
            self.pages(SHARED_LABELS, "variables", shared, 30)
            self.assertEqual(pre.check()["status"], status)
            self.assertEqual(sum(path.startswith(SHARED_LABELS) for path, _ in self.calls), pages)

    def test_a_list_that_is_not_whole_is_not_read(self) -> None:
        full = [{"name": f"A{n}", "value": "x"} for n in range(30)]
        for pages in ([{"total_count": 31, "variables": full}, (403, {})],  # the second page may not be read
                      [{"total_count": 70, "variables": full}, {"total_count": 70, "variables": []},
                       {"total_count": 70, "variables": []}],
                      [{"variables": full}], [(404, {})]):  # a full page without its total; no list at all
            answers = iter(pages)
            self.answers[SHARED_LABELS] = lambda: next(answers)  # noqa: B023 - used in this round only
            self.assertEqual(pre.check()["runner"], "unknown")

    def test_a_runner_on_a_later_page_counts(self) -> None:
        self.answers[LABEL_PATH] = {"value": "ci"}
        for path in (OWN_RUNNERS, SHARED_RUNNERS):
            self.pages(path, "runners", [runner("online")] * 100 + [runner("online", "ci")], 100)
            self.assertIn("is online", pre.check()["reason"])
            self.answers[path] = {"runners": []}

    def test_a_list_of_runners_that_cannot_be_read_never_blocks(self) -> None:
        self.answers[LABEL_PATH] = {"value": "self-hosted"}
        none, on, off = ({"runners": found} for found in ([], [runner("online")], [runner("offline")]))
        for own, shared, status, reason in (
                (none, (403, {}), "confirm", "runners of the organization"),
                (none, (404, {}), "confirm", "runners of the organization"),
                ((403, {}), none, "confirm", "runners of the repository"),
                ((403, {}), (403, {}), "confirm", "runners of the repository and the organization"),
                (off, (403, {}), "confirm", "runners of the organization"),
                ((403, {}), off, "confirm", "runners of the repository"),
                (on, (403, {}), "confirm", "is online"), ((403, {}), on, "confirm", "is online"),
                (off, none, "blocked", "is offline"), (none, none, "blocked", "no self-hosted runner has the label")):
            self.answers[OWN_RUNNERS], self.answers[SHARED_RUNNERS] = own, shared
            found = pre.check()
            self.assertEqual((found["status"], bool(found["fix"])), (status, status == "blocked"), (own, shared))
            self.assertIn(reason, found["reason"])
        for groups in ({"runner_groups": [{"id": 1}, {"id": 7, "inherited": True}]}, (403, {})):
            self.answers[GROUPS] = groups
            self.assertIn("runners of the enterprise", pre.check()["reason"])

    def test_a_runner_in_a_group_closed_to_the_repository_does_not_count(self) -> None:
        self.answers[LABEL_PATH] = {"value": "self-hosted"}
        self.answers[SHARED_RUNNERS] = {"runners": [{**runner("online"), "runner_group_id": 2}]}
        for groups, status in (({"runner_groups": [{"id": 1}]}, "blocked"),
                               ({"runner_groups": [{"id": 1}, {"id": 2}]}, "confirm"), ((403, {}), "confirm")):
            self.answers[GROUPS] = groups
            self.assertEqual(pre.check()["status"], status, groups)
        self.assertIn("orgs/acme/actions/runner-groups?visible_to_repository=app&per_page=100&page=1",
                      [path for path, _ in self.calls])

    def test_a_value_that_is_no_label_is_refused_and_not_printed(self) -> None:
        for value, shown in (("ci; Write-Output X\n  person: forged", "ci??Write-Output?X???person??forged"),
                             ('["self-hosted","linux"]', "??self-hosted???linux??"), ("$(calc)", "??calc?"),
                             (" self-hosted", "?self-hosted"), ("ci\n", "ci?"), ("a" * 101, "a" * 40)):
            self.answers[LABEL_PATH] = {"value": value}
            found = pre.check()
            self.assertEqual((found["status"], found["label"], found["reason"], found["fix"]),
                             ("blocked", "unknown", f"SDLC_RUNS_ON is not one runner label: {shown}",
                              [USE_HOSTED, f"or: {USE_LOCAL}"]))
        self.answers["repos/acme/app"]["visibility"] = "public"
        self.assertEqual(pre.check()["fix"], [USE_HOSTED])
        self.answers["repos/acme/app"]["visibility"] = "private"
        self.answers[LABEL_PATH] = {"value": "a" * 100}  # the longest label
        self.assertIn("no self-hosted runner has the label", pre.check()["reason"])
        del self.answers[LABEL_PATH]  # the value of the organization follows the same rule
        self.answers[SHARED_LABELS] = {"variables": [{"name": "SDLC_RUNS_ON", "value": "ci "}]}
        self.assertEqual(pre.check()["reason"], "SDLC_RUNS_ON is not one runner label: ci?")

    def test_json_is_safe_to_print(self) -> None:
        names = ["a\x9b2J", "\u202eb", "\ud800"]
        found, out = pre.decision("confirm", {"label": "ci", "runners": names}, "x"), io.StringIO()
        with mock.patch.object(pre, "check", lambda: found), contextlib.redirect_stdout(out), \
                mock.patch.object(sys, "argv", ["ci_preflight.py", "check", "--json"]), \
                self.assertRaises(SystemExit):
            pre.main()
        self.assertTrue(out.getvalue().isascii())
        self.assertEqual(json.loads(out.getvalue())["facts"]["runners"], names)

    def test_enterprise_server_has_no_hosted_runners(self) -> None:
        setup = SETUP.replace("github.com", "ghe.acme.com") + " -Repo app"
        with mock.patch.object(pre, "repository", lambda: ("ghe.acme.com", "acme/app")):
            found = pre.check()
            self.assertEqual((found["status"], found["runner"], found["label"], found["fix"]),
                             ("blocked", "self-hosted", "ubuntu-latest", [setup]))
            self.answers["repos/acme/app/actions/runners"] = {"runners": [runner("online", "ubuntu-latest")]}
            self.assertEqual(pre.check()["status"], "confirm")
            self.answers["repos/acme/app"]["visibility"] = "public"
            self.assertEqual(pre.check()["fix"],
                             ["make the repository private: https://ghe.acme.com/acme/app/settings"])
            self.answers[LABEL_PATH] = (403, {})  # no value of the variable could be right
            self.assertEqual((pre.check()["status"], pre.check()["label"]), ("blocked", "unknown"))
            self.answers["repos/acme/app"]["visibility"] = "private"
            self.assertIn("may not read SDLC_RUNS_ON", pre.check()["reason"])
            del self.answers[LABEL_PATH]
        with mock.patch.object(pre, "repository", lambda: ("acme.ghe.com", "acme/app")):
            self.assertEqual(pre.check()["runner"], "hosted")
        self.assertFalse(pre.has_hosted("acmeghe.com"))

    def test_a_policy_without_actions_checkout_blocks(self) -> None:
        for allowed, status in (("local_only", "blocked"), ("selected", "confirm"), ("all", "confirm")):
            self.answers["repos/acme/app/actions/permissions"] = {"enabled": True, "allowed_actions": allowed}
            self.assertEqual(pre.check()["status"], status)
        server = {**FACTS, "host": "ghe.acme.com", "allowed": "local_only"}  # there the test run decides
        self.assertEqual(pre.decide(server)["status"], "confirm")

    def test_a_variable_that_may_not_be_read_is_not_an_unset_one(self) -> None:
        for path in ("variables/SDLC_RUNS_ON", "organization-variables"):
            self.answers[f"repos/acme/app/actions/{path}"] = (403, {})
            found = pre.check()
            self.assertEqual((found["status"], found["runner"], found["label"]), ("confirm", "unknown", "unknown"))
            self.assertIn("may not read SDLC_RUNS_ON", found["reason"])
            self.answers["repos/acme/app"]["visibility"] = "public"
            self.assertIn("may not read SDLC_RUNS_ON", pre.check()["reason"])
            self.answers["repos/acme/app"]["visibility"] = "private"
            del self.answers[f"repos/acme/app/actions/{path}"]

    def test_no_answer_from_github(self) -> None:
        for status in (401, 403, 404):
            self.answers["repos/acme/app"] = (status, {})
            found = pre.check()
            self.assertEqual((found["status"], found["owner"]), ("blocked", "person"))
            self.assertEqual(found["reason"], f"no access to acme/app on github.com (HTTP {status})")
            self.assertEqual(found["fix"][0], "gh auth login --hostname github.com")
        for error in (pre.Unreachable("no network"), KeyError("url")):
            with mock.patch.object(pre, "repository", side_effect=error):
                found = pre.check()
            self.assertEqual((pre.EXIT[found["status"]], found["fix"]), (4, ["gh auth status"]))


class HostedEvidenceTests(GitHubCase):
    RUNS = "repos/acme/app/actions/runs"
    REFUSED = ("The job was not started because recent account payments have failed or your spending limit needs to "
               "be increased.")

    def run_with(self, number: int, conclusion: str, *steps: dict, group: str = "GitHub Actions",
                 event: str = "push") -> None:
        """Add a run with one job; the newest run is added first."""
        self.answers.setdefault(self.RUNS, {"workflow_runs": []})["workflow_runs"].append(
            {"id": number, "conclusion": conclusion, "event": event})
        self.answers[f"{self.RUNS}/{number}/jobs"] = {"jobs": [
            {"id": number, "name": "tests", "conclusion": conclusion, "steps": list(steps), "runner_group_name": group,
             "completed_at": "2026-01-01T10:00:00Z"}]}

    def note(self, number: int, message: str) -> None:
        self.answers[f"repos/acme/app/check-runs/{number}/annotations"] = [{"message": message}]

    def test_a_job_that_ran_is_the_proof_also_when_it_failed(self) -> None:
        self.run_with(1, "failure", {"name": "test"})
        found = pre.check()
        self.assertEqual((found["status"], found["facts"]["hosted"][0]), ("confirm", "ok"))
        self.assertIn("job tests ran on a GitHub-hosted runner", found["reason"])
        self.answers[f"{self.RUNS}/1/jobs"]["jobs"][0]["name"] = "x; $(calc)\n"
        self.assertIn("job x????calc?? ran on", pre.check()["reason"])

    def test_the_newest_refusal_blocks(self) -> None:
        self.run_with(2, "failure")
        self.note(2, self.REFUSED)
        self.run_with(1, "success", {"name": "test"})
        found = pre.check()
        self.assertEqual((found["status"], found["retry"]), ("blocked", True))
        self.assertIn("spending limit", found["reason"])
        self.assertEqual({body for _, body in self.calls}, {None})  # only reads
        self.note(2, "Billing issue; $(calc)\n  person: `forged`\x1b[2J " + "a " * 99)
        self.assertEqual(pre.check()["facts"]["hosted"][1], "Billing issue? ??calc? person? ?forged???2J" + " a" * 45)

    def test_only_a_billing_reason_is_a_refusal(self) -> None:
        self.run_with(1, "failure")
        start = "The job was not started because "
        for message, status in (  # texts that people quoted in public issues
                (start + "recent account payments have failed.", "blocked"),
                (start + "your spending limit needs to be increased.", "blocked"),
                (start + "your account is locked due to a billing issue.", "blocked"),
                (start + "an Actions budget is preventing further use.", "blocked"),
                ('Branch "billing-page" is not allowed to deploy to budget due to environment rules.', "confirm")):
            self.note(1, message)
            self.answers["repos/acme/app/check-runs/1/annotations"].insert(0, {"message": None})  # each one counts
            self.assertEqual(pre.check()["status"], status, message)

    def test_every_job_of_a_run_counts(self) -> None:
        self.run_with(1, "failure", {"name": "test"})
        jobs = self.answers[f"{self.RUNS}/1/jobs"]["jobs"]
        jobs.append({"id": 2, "name": "refused", "conclusion": "failure", "steps": []})
        self.note(2, self.REFUSED)
        self.assertEqual(pre.check()["status"], "blocked")
        self.note(2, "The deployment was rejected.")
        self.assertEqual(pre.check()["facts"]["hosted"][0], "ok")

    def test_reasons_are_read_only_a_few_times(self) -> None:
        for number in (3, 2, 1):
            self.run_with(number, "failure")
            self.answers[f"{self.RUNS}/{number}/jobs"]["jobs"] *= 3
        for answer, asked in (([{"message": "other"}], 5), ((403, {}), 1)):
            self.calls.clear()
            for number in (3, 2, 1):
                self.answers[f"repos/acme/app/check-runs/{number}/annotations"] = answer
            found = pre.check()
            self.assertEqual((found["status"], found["facts"]["hosted"][0]), ("confirm", "unread"))
            self.assertIn("this account can read no billing reason", found["reason"])
            self.assertEqual(sum("/annotations" in path for path, _ in self.calls), asked)

    def test_runs_or_jobs_that_may_not_be_read_can_hide_a_refusal(self) -> None:
        self.run_with(2, "failure")
        self.run_with(1, "success", {"name": "test"})
        for path, text in ((f"{self.RUNS}/2/jobs", "the jobs of a recent run"), (self.RUNS, "the workflow runs")):
            for code in (403, 404):
                self.answers[path] = (code, {})
                self.assertEqual(pre.check()["facts"]["hosted"],
                                 ["unread", f"this account cannot read {text} (HTTP {code})"])

    def test_the_evidence_is_not_needed(self) -> None:
        def down() -> None:
            raise pre.Unreachable("HTTP 500")
        self.answers["organizations/acme/settings/billing/budgets"] = down
        self.assertEqual(pre.check()["facts"]["hosted"][0], "unknown")
        self.run_with(1, "failure")
        self.note(1, self.REFUSED)
        self.assertEqual(pre.check()["status"], "blocked")  # the runs are read without the budgets
        self.answers[self.RUNS] = down
        for visibility in ("private", "public"):
            self.answers["repos/acme/app"]["visibility"] = visibility
            found = pre.check()
            self.assertEqual((found["status"], found["facts"]["hosted"]),
                             ("confirm", ["unread", "GitHub did not say whether it starts hosted jobs: HTTP 500"]))

    def test_runs_that_say_nothing_can_hide_an_older_refusal(self) -> None:
        for number in range(10, 0, -1):
            self.run_with(number, "skipped" if number % 2 else "success", {"name": "test"},
                          event="push" if number % 2 else "dynamic")
        for total, evidence in ((10, "unknown"), (None, "unknown"), (11, "unread")):
            self.answers[self.RUNS]["total_count"] = total
            self.assertEqual(pre.check()["facts"]["hosted"][0], evidence, total)
        self.answers[self.RUNS]["workflow_runs"].pop()
        self.run_with(1, "success", {"name": "test"})
        self.assertEqual(pre.check()["facts"]["hosted"][0], "ok")  # the newest run that shows it

    def test_other_runs_say_nothing(self) -> None:
        self.run_with(8, "failure", event="dynamic")  # refused, but it does not use the minutes of the workflows
        self.note(8, self.REFUSED)
        self.run_with(7, "success", {"name": "test"}, event="dynamic")  # Dependabot: free, so no proof
        self.run_with(6, "skipped")
        self.run_with(5, "cancelled")
        self.run_with(4, "startup_failure")
        self.run_with(3, "failure")
        self.note(3, "The self-hosted runner lost communication with the server.")
        self.run_with(2, "success", {"name": "test"}, group="Default")  # ran on a self-hosted runner
        self.run_with(1, "failure", {"name": "test"}, group="Default")  # it had steps, so it was started
        self.run_with(0, "success")
        for number in (1, 0):
            self.note(number, self.REFUSED)
        with mock.patch.object(pre, "utcnow", lambda: pre.dt.datetime(2026, 1, 2, 10, tzinfo=pre.dt.timezone.utc)):
            self.assertEqual(pre.check()["facts"]["hosted"][0], "unknown")
        read = [path for path, _ in self.calls if path.startswith(self.RUNS)]
        self.assertEqual(read, [f"{self.RUNS}?status=completed&per_page=10&created=%3E%3D2026-01-01T10:00:00Z",
                                *(f"{self.RUNS}/{number}/jobs?per_page=100" for number in (3, 2, 1, 0)),
                                f"{self.RUNS}?status=in_progress&per_page=10"])

    def test_a_used_up_budget_blocks(self) -> None:
        budget = {"budget_product_sku": "actions", "budget_scope": "organization", "budget_amount": 50,
                  "consumed_amount": 50, "prevent_further_usage": True}
        for change, status in (({}, "blocked"), ({"consumed_amount": 49.9}, "confirm"),
                               ({"prevent_further_usage": False}, "confirm"),
                               ({"budget_scope": "repository"}, "confirm"),
                               ({"budget_scope": "enterprise"}, "blocked"),
                               ({"budget_amount": 0, "consumed_amount": 0}, "confirm"),  # included minutes may be left
                               ({"budget_product_sku": "copilot"}, "confirm"),
                               ({"budget_product_sku": "actions_linux"}, "blocked"),  # the SKU of ubuntu-latest
                               ({"budget_product_sku": "actions_storage"}, "confirm"),
                               ({"budget_product_sku": "actions_windows"}, "confirm"),
                               ({"budget_product_sku": "actions_macos"}, "confirm"),
                               ({"budget_product_sku": "actions_linux_4_core"}, "confirm"),
                               ({"budget_product_sku": None, "budget_product_skus": ["actions"]}, "blocked")):
            self.answers["organizations/acme/settings/billing/budgets"] = {"budgets": [{**budget, **change}]}
            self.assertEqual(pre.check()["status"], status, change)
        linux, windows = ({**budget, "budget_product_sku": f"actions_{name}"} for name in ("linux", "windows"))
        self.answers["organizations/acme/settings/billing/budgets"] = {"budgets": [windows, linux]}
        for label, status in (("ubuntu-24.04", "blocked"), ("Windows-latest", "blocked"), ("macos-15", "confirm"),
                              ("ubuntu-24.04-arm", "confirm"), ("ubuntu-latest-4-cores", "confirm")):  # other SKUs
            self.answers[LABEL_PATH] = {"value": label}
            self.assertEqual(pre.check()["status"], status, label)
        macos = {**budget, "budget_product_sku": "actions_macos"}
        self.answers["organizations/acme/settings/billing/budgets"] = {"budgets": [macos]}
        for label, status in (("macos-15", "blocked"), ("macOS-latest", "blocked"), ("windows-2025", "confirm"),
                              ("macos-latest-xlarge", "confirm")):  # a larger runner has its own SKU
            self.answers[LABEL_PATH] = {"value": label}
            self.assertEqual(pre.check()["status"], status, label)
        self.answers["organizations/acme/settings/billing/budgets"] = {"budgets": [{**budget}]}
        self.assertEqual(pre.check()["facts"]["hosted"][1], "the Actions budget of acme is used up (50 of 50 USD)")
        self.answers["repos/acme/app"]["visibility"] = "public"  # hosted runners are free there
        self.assertEqual(pre.check()["status"], "confirm")
        self.answers["repos/acme/app"].update(visibility="private", owner={"type": "User"})  # no organization
        self.assertEqual(pre.check()["status"], "confirm")


class RunCase(GitHubCase):
    """One test run with a clock that only moves when the tool sleeps."""
    RUN = "repos/acme/app/actions/runs/7"
    DISPATCH = "repos/acme/app/actions/workflows/ci-preflight.yml/dispatches"
    LISTED = "repos/acme/app/actions/workflows/ci-preflight.yml/runs"

    def setUp(self) -> None:
        super().setUp()
        self.answers[self.DISPATCH] = {"workflow_run_id": 7}
        self.answers[self.LISTED] = {"workflow_runs": []}
        self.finish("success")
        self.clock = 0.0
        clock = mock.patch.object(pre, "time", mock.Mock(monotonic=lambda: self.clock, sleep=self.pass_time))
        clock.start()
        self.addCleanup(clock.stop)

    @staticmethod
    def down() -> None:
        raise pre.Unreachable("HTTP 502")

    def pass_time(self, seconds: float) -> None:
        self.clock += seconds

    def finish(self, conclusion: str, /, **job: object) -> None:
        self.answers[self.RUN] = {"status": "completed", "conclusion": conclusion}
        self.answers[f"{self.RUN}/jobs"] = {
            "jobs": [{"id": 9, "runner_name": "GitHub Actions 1", "steps": [{}], **job}]}


    def save(self, hours_ago: float, **change: str) -> None:
        at = pre.stamp(pre.utcnow() - pre.dt.timedelta(hours=hours_ago))
        url = f"https://github.com/{change.get('repo', 'acme/app')}/actions/runs/7"
        pre.RESULT.parent.mkdir(exist_ok=True)
        pre.RESULT.write_text(json.dumps({"repo": "acme/app", "label": "ubuntu-latest", "conclusion": "success",
                                          "runner": "r1", "at": at, "url": url, **change}), encoding="utf-8")


class ConfirmTests(RunCase):

    def test_a_green_run_makes_the_next_check_ready(self) -> None:
        self.assertEqual(pre.check()["status"], "confirm")
        self.assertEqual(pre.confirm()["status"], "ready")
        self.assertIn((self.DISPATCH, {"ref": "main", "return_run_details": True}), self.calls)
        saved = json.loads(pre.RESULT.read_text(encoding="utf-8"))
        self.assertEqual({k: saved[k] for k in ("repo", "label", "conclusion", "runner", "url")}, {
            "repo": "acme/app", "label": "ubuntu-latest", "conclusion": "success", "runner": "GitHub Actions 1",
            "url": "https://github.com/acme/app/actions/runs/7"})
        self.assertEqual(pre.check()["status"], "ready")
        self.assertNotIn((f"{self.RUN}/cancel", {}), self.calls)
        self.assertEqual(pre.left(), float("inf"))  # the deadline is only for confirm

    def test_when_a_saved_run_counts(self) -> None:
        for args, status in (((23, {}), "ready"), ((25, {}), "confirm"), ((1, {"conclusion": "failure"}), "confirm"),
                             ((1, {"repo": "acme/other"}), "confirm"), ((1, {"label": "self-hosted"}), "confirm")):
            self.save(args[0], **args[1])
            self.assertEqual(pre.check()["status"], status, args)
        self.save(2)
        self.calls.clear()
        self.assertEqual(pre.check()["status"], "ready")
        at = json.loads(pre.RESULT.read_text(encoding="utf-8"))["at"]
        self.assertTrue([path for path, _ in self.calls if path.endswith(f"created=%3E%3D{at}")])  # newer runs only
        self.assertFalse([path for path, _ in self.calls if "status=in_progress" in path])  # not needed
        with mock.patch.dict(self.answers, {LABEL_PATH: (403, {})}):  # this account may not read the label
            self.save(2, label="unknown")
            self.assertEqual(pre.check()["status"], "ready")
            self.save(2)
        for evidence, status in (("unknown", "ready"), ("ok", "ready"), ("unread", "confirm")):
            with mock.patch.object(pre, "hosted_status", return_value=(evidence, "")):
                self.assertEqual(pre.check()["status"], status, evidence)  # unread: a refusal may be hidden
        for hours, age, status in (("1", 2, "confirm"), ("0", 2, "confirm"), ("48", 30, "ready"),
                                   *((wrong, age, status)
                                     for wrong in ("nan", "inf", "-inf", "1e12", "8761", "-5", "x", "")
                                     for age, status in ((23, "ready"), (25, "confirm")))):  # the default
            with mock.patch.dict(pre.os.environ, {"SDLC_CI_PREFLIGHT_HOURS": hours}):
                self.save(age)
                self.assertEqual(pre.check()["status"], status, (hours, age))

    def test_a_saved_time_that_cannot_be_right_does_not_count(self) -> None:
        now = pre.stamp(pre.utcnow())
        future = pre.stamp(pre.utcnow() + pre.dt.timedelta(hours=48))
        for at in (None, 5, [now], "", "zzz", f"{now[:-1]}+", f"{now}\n", future):
            self.save(1, at=at)
            self.assertEqual(pre.check()["status"], "confirm", at)
        with mock.patch.object(pre, "utcnow", lambda: pre.dt.datetime(2026, 1, 2, tzinfo=pre.dt.timezone.utc)):
            for at, status in (("2026-01-02T00:00:00Z", "ready"), ("2026-01-02T00:00:01Z", "confirm"),
                               ("2026-01-01T00:00:01Z", "ready"), ("2026-01-01T00:00:00Z", "confirm")):
                self.save(1, at=at)
                self.assertEqual(pre.check()["status"], status, at)

    def test_github_not_reachable(self) -> None:
        with mock.patch.object(pre, "repository", side_effect=pre.Unreachable("no network")):
            self.assertEqual(pre.confirm()["status"], "unknown")
            self.save(1)
            self.assertEqual(pre.check()["status"], "ready")
            self.assertEqual(pre.confirm()["status"], "ready")
        self.assertEqual(self.calls, [])

    def test_which_result_counts_while_github_is_not_reachable(self) -> None:
        results = (((1, {}), "ready"), ((25, {}), "unknown"), ((1, {"conclusion": "failure"}), "unknown"),
                   ((1, {"repo": "acme/other"}), "unknown"), ((1, {"at": None}), "unknown"))
        for args, status in results:
            self.save(args[0], **args[1])
            with mock.patch.object(pre, "repository", side_effect=pre.Unreachable("no network")):
                self.assertEqual(pre.check()["status"], status, args)
            for path in ("repos/acme/app", LABEL_PATH):  # gh knows the repository, but the first answers are missing
                with mock.patch.dict(self.answers, {path: self.down}):
                    self.assertEqual(pre.check()["status"], status, (path, args))

    def test_what_was_read_is_not_lost_when_a_later_call_fails(self) -> None:
        permissions = "repos/acme/app/actions/permissions"
        workflow = "repos/acme/app/actions/workflows/ci-preflight.yml"
        self.save(1)
        for path in (permissions, workflow):
            with mock.patch.dict(self.answers, {path: self.down}):
                self.assertEqual(pre.check()["status"], "ready", path)  # everything that was read still fits
        for answer, owner in (((404, {}), "agent"), ({"state": "disabled_manually"}, "person")):
            with mock.patch.dict(self.answers, {workflow: answer, permissions: self.down}):
                found = pre.check()
                self.assertEqual((found["status"], found["owner"]), ("blocked", owner))
        for path in (permissions, workflow, OWN_RUNNERS, SHARED_RUNNERS, GROUPS):  # another label than the saved one
            with mock.patch.dict(self.answers, {LABEL_PATH: {"value": "self-hosted"},
                                                OWN_RUNNERS: {"runners": [runner("online")]}, path: self.down}):
                self.assertEqual(pre.check()["status"], "confirm", path)
        run = {"id": 3, "conclusion": "failure", "event": "push"}
        self.answers["repos/acme/app/actions/runs"] = {"workflow_runs": [run]}
        self.answers["repos/acme/app/actions/runs/3/jobs"] = {"jobs": [{**run, "steps": []}]}
        self.answers["repos/acme/app/check-runs/3/annotations"] = [{"message": "account payments have failed"}]
        for path in (permissions, workflow, OWN_RUNNERS, SHARED_RUNNERS, GROUPS):
            with mock.patch.dict(self.answers, {path: self.down}):
                found = pre.check()
                self.assertEqual((found["status"], found["retry"]), ("blocked", True), path)
                self.assertIn("payments have failed", found["reason"])
        with mock.patch.dict(self.answers, {OWN_RUNNERS: self.down}):
            pre.ensure()
        self.assertIn(self.DISPATCH, [path for path, _ in self.calls])  # the green run did not stand in

    def test_an_old_green_result_does_not_survive_a_newer_run(self) -> None:
        def stopped() -> None:
            self.answers[self.RUN] = {"status": "queued"}
            with mock.patch.object(pre.time, "sleep", side_effect=KeyboardInterrupt), \
                    self.assertRaises(KeyboardInterrupt):
                pre.confirm()

        def without_jobs() -> None:
            self.finish("failure")
            self.answers[f"{self.RUN}/jobs"] = self.down
            self.assertEqual(pre.confirm()["status"], "unknown")

        def never_found() -> None:
            self.answers[self.DISPATCH] = {}
            self.assertIn("lists no new run", pre.confirm()["reason"])
        for new_run in (stopped, without_jobs, never_found):
            self.save(3)
            self.assertEqual(pre.check()["status"], "ready")
            new_run()
            self.assertEqual(pre.check()["status"], "confirm", new_run.__name__)

    def test_an_old_result_that_another_process_reads_does_not_survive(self) -> None:
        self.save(3)
        self.answers[f"{self.RUN}/jobs"] = self.down  # the new run ends without a result
        with pre.RESULT.open(encoding="utf-8"), mock.patch.object(Path, "unlink", side_effect=PermissionError):
            self.assertEqual(pre.confirm()["reason"], "GitHub cannot be asked: HTTP 502")
        self.assertEqual(pre.check()["status"], "confirm")

    def test_a_dispatch_that_starts_nothing_keeps_the_result(self) -> None:
        for answer in ((403, {}), (404, {}), self.down):
            self.save(3)
            self.answers[self.DISPATCH] = answer
            self.assertNotEqual(pre.confirm()["status"], "ready")
            self.assertEqual(pre.check()["status"], "ready")

    def test_a_failed_run_is_saved(self) -> None:
        self.finish("failure")
        self.assertEqual(pre.confirm()["status"], "unknown")
        self.assertEqual(json.loads(pre.RESULT.read_text(encoding="utf-8"))["conclusion"], "failure")

    def test_the_name_of_the_runner_is_safe_to_print(self) -> None:
        self.finish("success", runner_name="GitHub Actions 1\x1b[2J\x9b\n")
        self.assertIn("green on GitHub Actions 1??2J??: https", pre.confirm()["reason"])
        self.assertNotIn("\\u", pre.RESULT.read_text(encoding="utf-8"))
        self.save(1, runner="a b\x1b[2J")  # saved by an older version or by hand
        self.assertTrue(pre.check()["reason"].endswith("green on a b??2J"))
        self.save(1, runner=None)
        self.assertTrue(pre.check()["reason"].endswith("green on ?"))

    def test_only_404_means_that_the_workflow_is_missing(self) -> None:
        for code, owner, text in ((404, "agent", "is missing on the branch main"),
                                  (403, "person", "may not read the workflows of acme/app (HTTP 403)"),
                                  (401, "person", "may not read the workflows of acme/app (HTTP 401)")):
            self.answers["repos/acme/app/actions/workflows/ci-preflight.yml"] = (code, {})
            found = pre.check()
            self.assertEqual((found["status"], found["owner"]), ("blocked", owner))
            self.assertIn(text, found["reason"])
        self.assertIn("gh auth refresh --hostname github.com --scopes repo,workflow", found["fix"][1])
        self.save(1)
        for answer in ({}, {"state": None}, {"state": ""}, {"state": 5}):
            self.answers["repos/acme/app/actions/workflows/ci-preflight.yml"] = answer
            self.assertEqual(pre.check()["status"], "unknown", answer)  # GitHub did answer: the green run is no proof

    def test_the_default_branch_is_tested(self) -> None:
        self.answers["repos/acme/app"]["default_branch"] = "develop"
        self.assertEqual(pre.confirm()["status"], "ready")
        self.assertEqual([body["ref"] for path, body in self.calls if path == self.DISPATCH], ["develop"])

    def test_a_cancel_that_fails_keeps_the_answer(self) -> None:
        self.answers[self.RUN] = {"status": "queued"}
        self.answers[f"{self.RUN}/cancel"] = self.down
        found = pre.confirm()
        self.assertEqual((found["status"], found["reason"]), ("unknown", "the test run ended with: never started"))
        self.assertEqual(self.calls.count((f"{self.RUN}/cancel", {})), 2)  # one more attempt, or the run stays queued

    def test_a_run_that_never_starts_is_cancelled(self) -> None:
        for state, conclusion in (("queued", "never started"), ("in_progress", "timeout")):
            self.answers[self.RUN] = {"status": state, "conclusion": None}
            self.clock = 0.0
            found = pre.confirm()
            self.assertLessEqual(self.clock, pre.CONFIRM_SECONDS - pre.RESERVE + 10)  # the rest is for the cancel
            self.assertEqual(found["status"], "unknown")
            self.assertIn(conclusion, found["reason"])
            self.assertIn((f"{self.RUN}/cancel", {}), self.calls)

    def test_a_label_that_no_runner_has_names_what_a_person_can_do(self) -> None:
        self.answers[LABEL_PATH] = {"value": "ci"}
        register = f"{SETUP} -Repo app -Labels 'ubuntu-latest,ci'"
        page = "https://github.com/acme/app/settings/actions/runners"
        for runners, options in (([], [register]), ([runner("online")], [
                f"add the label ci to a runner: {page}", f"or, on a machine without a runner: {register}"])):
            self.answers[OWN_RUNNERS] = {"runners": runners}
            self.assertEqual(pre.check()["fix"], [])  # not before the test run
            for state, status, named in (("queued", "blocked", options),
                                         ("in_progress", "unknown", [])):  # a runner has the label
                self.answers[self.RUN] = {"status": state, "conclusion": None}
                self.clock = 0.0
                found = pre.confirm()
                self.assertEqual((found["status"], found["fix"][2:]), (status, named))

    def test_slow_answers_stay_within_the_deadline(self) -> None:
        limits: list[float] = []

        def slow(*_: object, timeout: float, **__: object) -> None:
            limits.append(timeout)
            self.clock += timeout
            raise subprocess.TimeoutExpired("gh", timeout)
        found = pre.decide({**FACTS, "hosted": ["unknown", ""]})
        with mock.patch.object(pre, "api", API), mock.patch.object(pre.subprocess, "run", slow):
            self.assertEqual(pre.confirm(found=found)["status"], "unknown")  # nothing was started
            self.assertEqual(limits, [pre.CALL_SECONDS])
            with mock.patch.object(pre, "dispatch", return_value=7):
                pre.confirm(found=found)
        self.assertLessEqual(self.clock, pre.CALL_SECONDS + pre.CONFIRM_SECONDS + 5)
        self.assertGreater(limits[-3], 1)  # the cancel still has time

    def test_no_run_is_started_without_time_to_watch_it(self) -> None:
        self.assertEqual(pre.confirm(timeout=2 * pre.RESERVE - 1)["status"], "unknown")
        self.assertNotIn(self.DISPATCH, [path for path, _ in self.calls])

    def test_a_short_network_failure_does_not_end_the_wait(self) -> None:
        answers = iter([(502, {}), (200, {"status": "completed", "conclusion": "success"})])

        def flaky() -> tuple[int, dict]:
            code, run = next(answers)
            if code != 200:
                raise pre.Unreachable("HTTP 502")
            return code, run
        self.answers[self.RUN] = flaky
        self.assertEqual(pre.confirm()["status"], "ready")

    def test_the_run_is_cancelled_when_the_person_stops_the_command(self) -> None:
        self.answers[self.RUN] = {"status": "queued"}
        with mock.patch.object(pre.time, "sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            pre.confirm()
        self.assertIn((f"{self.RUN}/cancel", {}), self.calls)

    def test_a_refused_run_names_the_way_to_the_local_runner(self) -> None:
        self.finish("failure", conclusion="failure", steps=[])
        self.answers["repos/acme/app/check-runs/9/annotations"] = [{"message": "your spending limit was reached"}]
        found = pre.confirm()
        self.assertEqual(found["status"], "blocked")
        self.assertEqual(found["fix"][:2], [f"{SETUP} -Repo app", USE_LOCAL])
        self.answers[OWN_RUNNERS] = {"runners": [runner("online")]}
        self.assertEqual(pre.confirm()["fix"][0], USE_LOCAL)  # one is registered already
        self.answers[OWN_RUNNERS] = self.down
        self.assertIn("spending limit", pre.confirm()["reason"])  # the refusal is not lost

    def test_a_failed_run_on_the_local_runner_names_its_check(self) -> None:
        self.answers[LABEL_PATH] = {"value": "self-hosted"}
        self.answers[OWN_RUNNERS] = {"runners": [runner("online")]}
        self.finish("failure")
        self.assertEqual(pre.confirm()["fix"], [
            "https://github.com/acme/app/actions/runs/7",
            ".\\sdlc\\actions-runner\\check-runner.ps1 -Org acme -Repo app -SkipRunnerTest"])

    def test_the_commands(self) -> None:
        for command, code, text in (("check", 3, "then: python sdlc/tools/ci_preflight.py confirm"),
                                    ("confirm", 0, "the test run was green"), ("check", 0, "READY")):
            with mock.patch.object(sys, "argv", ["ci_preflight.py", command]), \
                    mock.patch("builtins.print") as printed, self.assertRaises(SystemExit) as end:
                pre.main()
            self.assertEqual(end.exception.code, code)
            self.assertIn(text, str(printed.call_args_list))
        with mock.patch.object(sys, "argv", ["ci_preflight.py", "confirm", "--timeout", "7"]), \
                mock.patch.object(pre, "confirm", return_value=pre.decide(FACTS)) as asked, \
                mock.patch("builtins.print"), self.assertRaises(SystemExit):
            pre.main()
        asked.assert_called_once_with(7.0)

    def test_ensure_runs_only_when_it_has_to(self) -> None:
        self.save(1)
        self.assertEqual(pre.ensure()["status"], "ready")
        self.assertNotIn(self.DISPATCH, [path for path, _ in self.calls])
        refused = pre.decide({**FACTS, "hosted": ["refused", "spending limit"]})
        with mock.patch.object(pre, "check", return_value=refused):  # a person may have restored the budget
            self.assertEqual(pre.ensure()["status"], "ready")
        self.answers["repos/acme/app/actions/permissions"] = {"enabled": False}
        self.calls.clear()
        self.assertEqual(pre.ensure()["status"], "blocked")
        self.assertNotIn(self.DISPATCH, [path for path, _ in self.calls])

    def test_dispatch_on_an_older_server(self) -> None:
        answers = iter([(422, {}), (200, {})])
        self.answers[self.DISPATCH] = lambda: next(answers)
        listed = iter([6, 6, 7])  # the newest run before the dispatch, not yet listed, listed
        self.answers[self.LISTED] = lambda: {"workflow_runs": [{"id": next(listed)}]}
        self.assertEqual(pre.confirm()["status"], "ready")
        self.answers[self.LISTED] = {"workflow_runs": []}
        self.answers[self.DISPATCH] = (403, {})
        self.assertIn("did not start ci-preflight.yml (HTTP 403)", pre.confirm()["reason"])

    def test_an_old_run_is_never_taken_for_the_new_one(self) -> None:
        self.answers[self.DISPATCH] = {}  # the server names no run
        for answer in ({"workflow_runs": None}, {}, (403, {})):
            self.answers[self.LISTED] = answer
            self.assertEqual(pre.confirm()["status"], "unknown", answer)
        self.assertNotIn(self.DISPATCH, [path for path, _ in self.calls])  # nothing was started
        listed = iter([{"workflow_runs": [{"id": 6}]}, {"workflow_runs": None}, None, {"workflow_runs": [{"id": 7}]}])

        def answer() -> dict:
            found = next(listed)
            if found is None:
                raise pre.Unreachable("HTTP 502")
            return found
        self.answers[self.LISTED] = answer
        self.assertEqual(pre.confirm()["status"], "ready")
        self.answers[self.LISTED] = {"workflow_runs": [{"id": 6}]}
        self.clock = 0.0
        self.assertIn("lists no new run", pre.confirm()["reason"])
        self.assertLessEqual(self.clock, pre.CONFIRM_SECONDS - pre.RESERVE)

    def test_an_answer_without_its_list_is_no_proof(self) -> None:
        runs, refused = "repos/acme/app/actions/runs", {"id": 3, "conclusion": "failure", "steps": []}
        self.answers[runs] = {"workflow_runs": [{"id": 3, "conclusion": "failure", "event": "push"}]}
        self.answers[f"{runs}/3/jobs"] = {"jobs": [refused]}
        self.answers["repos/acme/app/check-runs/3/annotations"] = []
        self.answers["organizations/acme/settings/billing/budgets"] = {"budgets": []}
        self.save(1)
        self.assertEqual(pre.check()["status"], "ready")
        for path, key, status in ((runs, "workflow_runs", "confirm"), (f"{runs}/3/jobs", "jobs", "confirm"),
                                  ("organizations/acme/settings/billing/budgets", "budgets", "confirm"),
                                  ("repos/acme/app/check-runs/3/annotations", "", "confirm"),
                                  (SHARED_LABELS, "variables", "unknown")):
            for answer in ({key: None}, {}, None):
                with mock.patch.dict(self.answers, {path: answer}):
                    self.assertEqual(pre.check()["status"], status, (path, answer))
        self.answers[LABEL_PATH] = {"value": "self-hosted"}
        self.answers[OWN_RUNNERS] = {"runners": [runner("online")]}
        self.save(1, label="self-hosted")
        self.assertEqual(pre.check()["status"], "ready")
        for path, key in ((OWN_RUNNERS, "runners"), (SHARED_RUNNERS, "runners"), (GROUPS, "runner_groups")):
            for answer in ({key: None}, {}):
                with mock.patch.dict(self.answers, {path: answer}):
                    self.assertEqual(pre.check()["status"], "unknown", (path, answer))


class BusyRunnerTests(RunCase):
    """The jobs ask for `self-hosted`, and a test run would wait behind the job that the runner works on."""

    def setUp(self) -> None:
        super().setUp()
        self.answers[LABEL_PATH] = {"value": "self-hosted"}
        self.runners([runner("online")])

    def runners(self, found: list[dict] | None) -> None:
        """What the account sees; None: it may not list the runners."""
        self.answers[OWN_RUNNERS] = (403, {}) if found is None else {"runners": found}
        self.answers[SHARED_RUNNERS] = (403, {}) if found is None else {"runners": []}

    def work(self, run: dict | None = None, **job: object) -> None:
        """One run in progress, with a job that waits and one that a runner works on."""
        self.answers[WORKING] = {"workflow_runs": [
            {"id": 5, "event": "pull_request", "path": ".github/workflows/sdlc-checks.yml", **(run or {})}]}
        self.answers["repos/acme/app/actions/runs/5/jobs"] = {"jobs": [
            {"id": 1, "status": "queued", "labels": ["self-hosted"], "runner_name": None},
            {"id": 2, "status": "in_progress", "labels": ["Self-Hosted", "linux"], "runner_name": "pc-wsl",
             "started_at": pre.hours_ago(1), **job}]}

    def hang(self, hours: float | None) -> None:
        """The next test run is in progress at the deadline; its job started so long ago (None: not known)."""
        self.finish("", started_at=None if hours is None else pre.hours_ago(hours))
        self.clock, self.answers[self.RUN] = 0.0, {"status": "in_progress", "conclusion": None}

    def started(self) -> int:
        return [path for path, _ in self.calls].count(self.DISPATCH)

    def test_a_job_in_progress_needs_no_test_run(self) -> None:
        self.answers[LABEL_PATH] = {"value": "SELF-hosted"}
        self.runners(None)
        self.work()
        found = pre.ensure()
        self.assertEqual((found["status"], found["reason"], self.started()),
                         ("ready", "the runner pc-wsl works on a job of this repository now", 0))
        for run, job in (({}, {"status": "queued"}), ({}, {"status": "completed"}), ({}, {"labels": ["gpu"]}),
                         ({}, {"labels": None}), ({"event": "dynamic"}, {}),
                         ({"path": ".github/workflows/ci-preflight.yml"}, {})):  # a test run that hangs
            self.work(run, **job)
            self.assertEqual(pre.check()["status"], "confirm", (run, job))
        for answer in (self.down, (403, {}), {}, {"workflow_runs": None}):  # only evidence
            self.answers[WORKING] = answer
            self.assertEqual(pre.check()["status"], "confirm", answer)

    def test_a_busy_runner_needs_no_test_run(self) -> None:
        self.runners([{**runner("online"), "busy": True}])  # maybe with a job of another repository
        self.assertEqual((pre.ensure()["status"], self.started()), ("ready", 0))
        self.runners([{**runner("offline"), "busy": True}])
        self.work()  # GitHub notices a lost runner late
        self.assertEqual((pre.ensure()["status"], self.started()), ("blocked", 0))

    def test_no_test_run_waits_behind_a_job_when_older_runs_are_unread(self) -> None:
        self.answers[LABEL_PATH] = {"value": "ubuntu-latest"}
        self.answers["repos/acme/app/actions/runs"] = {"total_count": 11, "workflow_runs": []}
        self.save(1)
        self.assertEqual(pre.check()["status"], "confirm")
        self.work(labels=["ubuntu-latest"])
        self.assertEqual((pre.ensure()["status"], self.started()), ("ready", 0))

    def test_a_test_run_without_the_time_to_end(self) -> None:
        idle, busy = runner("online"), {**runner("online"), "busy": True}
        look, wake = "https://github.com/acme/app/actions/runs/7", f"{SETUP} -KeepAliveOnly"
        for state, runners, status, fix in (  # runners: what GitHub lists after the run was started
                ("queued", [busy], "ready", None), ("queued", [idle], "unknown", look),
                ("in_progress", [idle], "unknown", look), ("in_progress", [busy], "unknown", look),  # with this run?
                ("queued", None, "unknown", look), ("queued", [runner("offline")], "blocked", wake),
                ("in_progress", [runner("offline")], "blocked", wake), ("queued", [], "blocked", f"{SETUP} -Repo app")):
            self.calls.clear()
            self.clock, self.answers[self.RUN] = 0.0, {"status": state, "conclusion": None}
            self.runners([idle])
            self.answers[self.DISPATCH] = lambda after=runners: self.runners(after) or {"workflow_run_id": 7}
            found = pre.ensure()
            self.assertEqual((found["status"], next(iter(found["fix"]), None)), (status, fix), (state, runners))
            self.assertEqual((self.started(), self.calls.count((f"{self.RUN}/cancel", {}))), (1, 1))
            if status == "unknown":
                self.assertRegex(found["reason"], "ended with: (never started|timeout); .*(online|works on a job)")
            self.assertEqual(look in found["fix"], status != "ready")  # a person sees the link of the run

    def test_a_failed_test_run_is_tried_again(self) -> None:
        link = "https://github.com/acme/app/actions/runs/7"
        for label in ("ubuntu-latest", "self-hosted", "ci"):
            self.answers[LABEL_PATH] = {"value": label}
            for conclusion, status in (("failure", "unknown"), ("timed_out", "unknown"), ("cancelled", "unknown"),
                                       ("startup_failure", "blocked"), ("action_required", "blocked")):
                self.finish(conclusion)
                self.calls.clear()
                found = pre.ensure()
                self.assertEqual((found["status"], found["owner"], found["fix"][0], self.started()),
                                 (status, "person", link, 1), (label, conclusion))
                self.assertIn(f"ended with: {conclusion}", found["reason"])
        self.answers[LABEL_PATH] = {"value": "self-hosted"}
        self.finish("failure")
        found = pre.check()
        self.runners([runner("offline")])  # the machine went to sleep during the test run
        found = pre.confirm(found=found)
        self.assertEqual((found["status"], found["fix"]), ("blocked", [f"{SETUP} -KeepAliveOnly", link]))

    def test_a_job_at_work_does_not_outweigh_a_failed_test_run(self) -> None:
        idle, busy = [runner("online")], [{**runner("online"), "busy": True}]
        self.finish("failure")
        found = pre.check()
        self.work()  # it began after the check
        self.assertEqual(pre.confirm(found=found)["status"], "unknown")
        for state in ("queued", "in_progress"):  # the next test runs wait behind the job: the failure still counts
            self.clock, self.answers[self.RUN] = 0.0, {"status": state, "conclusion": None}
            for runners in (idle, busy):
                self.runners(runners)
                self.assertEqual(pre.check()["status"], "confirm", runners)
                self.assertEqual(pre.ensure()["status"], "unknown", (state, runners))
        self.finish("success")
        self.assertEqual((pre.ensure()["status"], pre.check()["status"]), ("ready", "ready"))
        for change, status in (({}, "confirm"), ({"conclusion": "timed_out"}, "confirm"),
                               ({"conclusion": "cancelled"}, "confirm"), ({"conclusion": "hung"}, "confirm"),
                               ({"label": "ubuntu-latest"}, "ready"),
                               ({"repo": "acme/other"}, "ready"), ({"at": "2026-01-01T00:00:00Z"}, "ready")):
            self.save(1, **{"conclusion": "failure", "label": "self-hosted", **change})
            self.assertEqual(pre.check()["status"], status, change)
        self.runners(idle)
        self.save(1, conclusion="failure", label="self-hosted")
        self.finish("cancelled")
        self.assertEqual(pre.ensure()["status"], "unknown")  # GitHub ends a job at its time limit like this

    def test_a_cancelled_test_run_needs_a_green_one(self) -> None:
        self.finish("cancelled")
        self.assertEqual(pre.ensure()["status"], "unknown")
        self.work()  # the same runner takes the next job
        self.assertEqual(pre.check()["status"], "confirm")
        self.finish("success")
        self.assertEqual((pre.ensure()["status"], pre.check()["status"]), ("ready", "ready"))

    def test_a_test_run_that_hangs_at_the_deadline_is_a_failure(self) -> None:
        now = pre.utcnow()
        with mock.patch.object(pre, "utcnow", lambda: now):
            for seconds, end, status in ((119, "timeout", "ready"), (120, "timeout", "ready"), (121, "hung", "confirm"),
                                         (None, "timeout", "ready")):
                pre.RESULT.unlink(missing_ok=True)
                self.answers[WORKING] = {"workflow_runs": []}
                self.hang(None if seconds is None else seconds / 3600)
                found = pre.ensure()
                self.assertEqual(found["status"], "unknown", seconds)
                self.assertIn(f"ended with: {end};", found["reason"])
                self.work()
                self.assertEqual(pre.check()["status"], status, seconds)
            pre.RESULT.unlink(missing_ok=True)
            self.answers[WORKING] = {"workflow_runs": []}
            self.hang(1)
            self.answers[self.RUN]["status"] = "queued"  # the time of a job that waits is not its start on a runner
            self.assertIn("ended with: never started;", pre.ensure()["reason"])

    def test_a_job_counts_for_six_hours(self) -> None:
        now = pre.utcnow()
        with mock.patch.object(pre, "utcnow", lambda: now):
            for at, status in ((pre.hours_ago(5.9), "ready"), (pre.hours_ago(6), "ready"),
                               (pre.hours_ago(6.1), "confirm"), (pre.hours_ago(-0.01), "ready"),  # the clock of this computer is behind
                               (None, "confirm"), ("", "confirm"), (5, "confirm"), ("yesterday", "confirm")):
                self.work(started_at=at)
                self.assertEqual(pre.check()["status"], status, at)

    def test_a_runner_that_hangs_is_never_ready(self) -> None:
        """Each answer is unknown, and three in a row end the loop of the caller (AutopilotTests in test_tools.py)."""
        for end in (lambda: self.finish("cancelled"), lambda: self.hang(0.1)):
            pre.RESULT.unlink(missing_ok=True)
            self.answers[WORKING] = {"workflow_runs": []}
            self.calls.clear()
            for tries in (1, 2, 3):
                end()
                self.answers[self.DISPATCH] = lambda: self.work() or {"workflow_run_id": 7}  # it takes the next job too
                self.assertEqual((pre.ensure()["status"], self.started()), ("unknown", tries))

    def test_a_failed_test_run_counts_for_24_hours_with_any_setting(self) -> None:
        self.runners([{**runner("online"), "busy": True}])
        for hours in ("0", "1", "24", "48", "x"):  # the setting is only for green runs
            with mock.patch.dict(pre.os.environ, {"SDLC_CI_PREFLIGHT_HOURS": hours}):
                for age, status in ((0, "confirm"), (2, "confirm"), (23, "confirm"), (25, "ready")):
                    self.save(age, conclusion="failure", label="self-hosted")
                    self.assertEqual(pre.check()["status"], status, (hours, age))

    def test_a_test_run_that_waited_behind_a_job(self) -> None:
        self.answers[self.RUN] = {"status": "queued", "conclusion": None}
        for label in ("self-hosted", "ubuntu-latest", "ci"):  # ci: maybe a larger GitHub-hosted runner
            self.answers[LABEL_PATH], self.answers[WORKING] = {"value": label}, {"workflow_runs": []}
            self.clock, found = 0.0, pre.check()
            self.assertEqual(found["status"], "confirm")
            self.work(labels=[label])  # it began after the check
            found = pre.confirm(found=found)
            self.assertEqual(found["status"], "ready", label)
            self.assertIn("never started; the runner pc-wsl works", found["reason"])


class SwitchTests(RunCase):
    VARIABLE = "repos/acme/app/actions/variables/SDLC_RUNS_ON"
    FORKS = "repos/acme/app/actions/permissions/fork-pr-workflows-private-repos"
    RUNNERS = "repos/acme/app/actions/runners"
    SHARED = "orgs/acme/actions/runners"

    def setUp(self) -> None:
        super().setUp()
        self.written: list[tuple[str, str | None]] = []
        self.status, self.answered = 200, True  # what a write does, and whether the tool hears of it
        self.local, self.hosted = "success", "refused"
        self.answers[self.FORKS] = {"run_workflows_from_fork_pull_requests": False}
        self.answers[self.RUNNERS] = {"runners": [runner("online")]}
        self.answers[self.SHARED] = {"runners": []}
        self.answers["repos/acme/app/check-runs/9/annotations"] = [{"message": "your spending limit was reached"}]
        self.answers[self.DISPATCH] = self.start_run

    def start_run(self) -> dict:
        local = self.answers.get(self.VARIABLE) == {"value": "self-hosted"}
        result = self.local if local else self.hosted  # success, failure, refused, or unreachable
        if result == "unreachable":
            raise pre.Unreachable("no network")
        conclusion = "success" if result == "success" else "failure"
        self.finish(conclusion, conclusion=conclusion, steps=[] if result == "refused" else [{}])
        return {"workflow_run_id": 7}

    def write(self, method: str, path: str, body: dict) -> tuple[int, dict]:
        self.assertEqual(path, self.VARIABLE.rsplit("/", 1)[0] if method == "POST" else self.VARIABLE)
        self.written.append((method, body.get("value")))
        if self.status == 200:
            self.answers.pop(self.VARIABLE, None)
            if method != "DELETE":
                self.answers[self.VARIABLE] = {"value": body["value"]}
        if not self.answered:
            raise pre.Unreachable("HTTP 502")
        return self.status, {}

    def run_switch(self, step: object = None) -> dict:
        self.clock = 0.0
        return pre.bounded(pre.CONFIRM_SECONDS, step or pre.switch)

    def test_switch_and_back(self) -> None:
        for before, there, back in ((None, "POST", ("DELETE", None)),
                                    ("ubuntu-24.04", "PATCH", ("PATCH", "ubuntu-24.04"))):
            self.written.clear()
            pre.RESULT.unlink(missing_ok=True)
            self.hosted = "refused"
            if before:  # and a repository of a user: there is no organization whose runners could take the jobs
                self.answers[self.VARIABLE] = {"value": before}
                self.answers["repos/acme/app"]["owner"] = {"type": "User"}
                del self.answers[self.SHARED]
            self.assertEqual((pre.confirm()["owner"], self.written), ("agent", []))  # only names the command
            found = self.run_switch()
            self.assertEqual((found["status"], found["label"]), ("ready", "self-hosted"))
            record = json.loads(pre.RECORD.read_text(encoding="utf-8"))
            self.assertEqual((record["repo"], record["before"]), ("acme/app", before))
            self.assertIn("spending limit", record["why"])
            self.assertIn(f"{before or 'not set'} -> self-hosted (your spending", pre.emit_event.call_args[1]["note"])
            self.hosted = "success"
            self.assertEqual(self.run_switch(pre.switch_back)["runner"], "hosted")
            self.assertEqual(self.written, [(there, "self-hosted"), back])
            self.assertFalse(pre.RECORD.exists())
            self.assertEqual(self.run_switch(pre.switch_back)["owner"], "person")  # nothing to undo
            self.assertEqual(len(self.written), 2)
        for args, self.hosted, text in ((["confirm"], "refused", f"agent: {pre.SWITCH}'"),
                                        (["switch"], "refused", f"{pre.SWITCH} --back"),
                                        (["switch", "--back"], "success", "READY (hosted runner")):
            self.clock = 0.0
            with mock.patch.object(sys, "argv", ["ci_preflight.py", *args]), \
                    mock.patch("builtins.print") as printed, self.assertRaises(SystemExit):
                pre.main()
            self.assertIn(text, str(printed.call_args_list))
            self.assertNotIn("then: ", str(printed.call_args_list))  # switch ends with the test run itself

    def test_no_switch(self) -> None:
        self.local, repo = "refused", self.answers["repos/acme/app"]
        offline, shared = {"runners": [runner("offline")]}, {"runners": [runner("online")]}
        for reason, change in (
                ("only a private repository", {"repos/acme/app": {**repo, "visibility": "public"}}),
                ("only a private repository", {"repos/acme/app": {**repo, "visibility": "internal"}}),
                ("from forks may start", {self.FORKS: {"run_workflows_from_fork_pull_requests": True}}),
                ("cannot see whether", {self.FORKS: (403, {})}),
                ("is online", {self.RUNNERS: offline}),
                ("is online", {self.RUNNERS: {"runners": [{**runner("online"), "labels": []}]}}),
                ("is online", {self.RUNNERS: {"runners": []}, self.SHARED: shared}),
                ("a runner of the organization", {self.SHARED: shared}),  # it could take the jobs, now or later
                ("a runner of the organization", {self.SHARED: offline}),
                ("a runner of the organization", {self.SHARED: {"runners": [
                    {**runner("online"), "labels": [{"name": "Self-Hosted"}]}]}}),  # GitHub ignores the case
                ("whether runners of the organization", {self.SHARED: (403, {})}),
                ("whether runners of the enterprise", {GROUPS: {"runner_groups": [{"id": 1, "inherited": True}]}}),
                ("whether runners of the enterprise", {GROUPS: (403, {})}),
                ("already names a self-hosted", {self.VARIABLE: {"value": "self-hosted"}}),
                ("may not read SDLC_RUNS_ON", {self.VARIABLE: (403, {})})):
            for step in (pre.ensure, pre.switch):  # neither names the command nor runs it
                with self.subTest(change=change, step=step), mock.patch.dict(self.answers, change):
                    found = self.run_switch(step)
                    self.assertEqual((found["status"], found["owner"]), ("blocked", "person"))
                    self.assertIn(reason, found["reason"])
                    self.assertEqual("switch off 'Run workflows" in found["fix"][0], reason == "from forks may start")
        self.assertEqual((self.written, pre.RECORD.exists()), ([], False))

    def test_no_switch_without_a_new_refusal(self) -> None:
        self.hosted = "success"  # the budget is back
        old = pre.decide({**FACTS, "hosted": ["refused", "spending limit"]})
        with mock.patch.object(pre, "check", return_value=old):
            self.assertEqual(self.run_switch()["status"], "ready")
        pre.RESULT.unlink()
        self.hosted = "refused"
        with mock.patch.object(pre, "own_value", return_value="self-hosted"):  # another session was faster
            self.run_switch()
        self.assertFalse(pre.RECORD.exists())
        self.answers["repos/acme/app"] = mock.Mock(side_effect=pre.Unreachable("no network"))
        self.assertEqual(self.run_switch()["status"], "unknown")
        self.assertEqual(self.written, [])

    def test_the_variable_is_read_again_after_the_test_run(self) -> None:
        for path, answer, reason, written in (
                (SHARED_LABELS, {"variables": [{"name": "SDLC_RUNS_ON", "value": "Self-Hosted"}]},
                 "already names a self-hosted runner", []),
                (SHARED_LABELS, (403, {}), "may not read SDLC_RUNS_ON", []),
                (self.VARIABLE, (403, {}), "may not read SDLC_RUNS_ON (HTTP 403)", []),
                (SHARED_LABELS, {"variables": [{"name": "SDLC_RUNS_ON", "value": "ubuntu-24.04"}]}, "was green",
                 [("POST", "self-hosted")])):
            def start(path: str = path, answer: object = answer) -> dict:
                """The first test run: meanwhile a person changes something."""
                self.answers[self.DISPATCH] = self.start_run
                self.answers[path] = answer
                return self.start_run()
            with self.subTest(path=path, answer=answer), mock.patch.dict(self.answers, {self.DISPATCH: start}):
                found = self.run_switch()
                self.assertIn(reason, found["reason"])
                self.assertEqual((self.written, pre.RECORD.exists()), (written, bool(written)))

    def test_a_record_of_another_repository_does_not_count(self) -> None:
        pre.RECORD.parent.mkdir(exist_ok=True)
        pre.RECORD.write_text(json.dumps({"repo": "acme/other", "before": None, "at": "2026-01-01T10:00:00Z", "why": "",
                                          "changed": True}), encoding="utf-8")
        self.assertEqual(self.run_switch()["status"], "ready")
        self.assertEqual(self.written, [("POST", "self-hosted")])

    def test_a_value_that_a_person_set_is_never_undone(self) -> None:
        for self.status, self.answered in ((403, True), (502, False), (200, False)):  # 200: only the answer is lost
            with self.subTest(status=self.status):
                self.answers.pop(self.VARIABLE, None)
                pre.RECORD.unlink(missing_ok=True)
                self.run_switch()
                self.assertTrue(pre.RECORD.exists())  # no second attempt
                self.answers[self.VARIABLE] = {"value": "self-hosted"}  # as the tool asks
                self.written.clear()
                with mock.patch("builtins.print") as printed:
                    pre.show(pre.check())
                self.assertNotIn("switched to this runner", str(printed.call_args_list))
                self.assertEqual(self.run_switch(pre.switch_back)["owner"], "person")
                self.assertEqual(self.written, [])

    def test_a_lost_answer_names_the_change(self) -> None:
        self.answered = False
        for error in (None, OSError("disk full")):  # a log that fails does not hide the lost answer
            self.answers.pop(self.VARIABLE, None)
            pre.RECORD.unlink(missing_ok=True)
            with self.subTest(error=error), mock.patch.object(pre, "emit_event", side_effect=error) as logged:
                found = self.run_switch()
                self.assertEqual(found["status"], "unknown")  # the next check reads the variable
                self.assertIn("no answer to the change of SDLC_RUNS_ON (not set -> self-hosted)", found["reason"])
                logged.assert_called_once()
                self.assertIn("not set -> self-hosted, asked for, not confirmed", logged.call_args.kwargs["note"])
                self.assertEqual(pre.check()["label"], "self-hosted")

    def test_a_local_file_that_fails_does_not_hide_the_change(self) -> None:
        def locked(name: str) -> object:
            real = getattr(Path, name)

            def step(path: Path, *args: str, **options: object) -> object:
                if path == pre.RECORD and (name == "unlink" or "changed" in args[0]):
                    raise PermissionError("locked")
                return real(path, *args, **options)
            return step
        for place, name, step, undone in ((pre, "emit_event", mock.Mock(side_effect=OSError("disk full")), True),
                                          (Path, "write_text", locked("write_text"), False),
                                          (Path, "unlink", locked("unlink"), True)):
            self.answers.pop(self.VARIABLE, None)
            pre.RECORD.unlink(missing_ok=True)
            pre.RESULT.unlink(missing_ok=True)
            self.hosted = "refused"
            with self.subTest(name), mock.patch.object(place, name, step), mock.patch("builtins.print") as printed:
                self.assertEqual(self.run_switch()["label"], "self-hosted")
                self.hosted = "success"
                self.assertEqual(self.run_switch(pre.switch_back)["runner"], "hosted" if undone else "unknown")
                self.assertIn("after the change of SDLC_RUNS_ON: ", str(printed.call_args_list))
            self.assertEqual(self.VARIABLE in self.answers, not undone)

    def test_a_refused_undo_keeps_the_value_from_before(self) -> None:
        self.answers[self.VARIABLE] = {"value": "ubuntu-24.04"}
        self.run_switch()
        self.status, self.hosted = 403, "success"
        found = self.run_switch(pre.switch_back)
        self.assertEqual((found["owner"], found["fix"]), ("person", [USE_HOSTED.replace("latest", "24.04")]))
        self.status = 200
        self.assertEqual(self.run_switch(pre.switch_back)["status"], "ready")
        self.assertEqual(self.written[-1], ("PATCH", "ubuntu-24.04"))

    def test_a_failed_switch_ends_with_a_person(self) -> None:
        self.status = 403
        found = self.run_switch()
        self.assertEqual((found["owner"], found["fix"]), ("person", [USE_LOCAL]))
        pre.emit_event.assert_not_called()
        for step in (pre.ensure, pre.switch):  # what autopilot asks before the next round, and a second attempt
            found = self.run_switch(step)
            self.assertEqual((found["status"], found["owner"], found["fix"][0]), ("blocked", "person", USE_LOCAL))
            self.assertRegex(found["reason"], r"failed or was undone; a person deletes \.sdlc/usage/ci-runner\.json")
        self.assertEqual(len(self.written), 1)
        pre.RECORD.unlink()  # a person allows a new attempt
        self.status, self.local = 200, "failure"
        for _ in range(2):  # the second one changes nothing: the jobs are on the runner already
            found = self.run_switch()
            self.assertEqual((found["status"], found["owner"], found["runner"]), ("unknown", "person", "self-hosted"))
        self.assertEqual(self.written, [("POST", "self-hosted")] * 2)

    def test_a_refusal_on_the_self_hosted_runner_keeps_the_record(self) -> None:
        self.answers[self.VARIABLE] = {"value": "ubuntu-24.04"}
        self.local = "refused"
        for step in (pre.switch, pre.ensure, pre.switch):
            found = self.run_switch(step)
            self.assertEqual((found["owner"], found["fix"]),
                             ("person", ["https://github.com/organizations/acme/settings/billing"]))
            self.assertIn("GitHub does not start jobs: your spending", found["reason"])
        self.assertEqual(self.written, [("PATCH", "self-hosted")])
        self.hosted = "success"
        self.assertEqual(self.run_switch(pre.switch_back)["status"], "ready")
        self.assertEqual(self.written[-1], ("PATCH", "ubuntu-24.04"))

    def test_a_failure_after_the_write_says_what_changed(self) -> None:
        self.local = "unreachable"
        found = self.run_switch()
        self.assertEqual((found["status"], found["label"]), ("unknown", "self-hosted"))
        self.assertIn("SDLC_RUNS_ON is now self-hosted; ", found["reason"])

    def test_back_only_restores_what_switch_changed(self) -> None:
        self.answers[self.VARIABLE] = {"value": "self-hosted"}  # set by a person: no record
        self.assertEqual(self.run_switch(pre.switch_back)["owner"], "person")
        pre.RECORD.parent.mkdir(exist_ok=True)
        for record in ({"repo": "acme/other", "before": None}, {"repo": "acme/app", "before": "other-machine"}):
            pre.RECORD.write_text(json.dumps({**record, "at": "", "why": "", "changed": True}), encoding="utf-8")
            self.assertEqual(self.run_switch(pre.switch_back)["owner"], "person")
        pre.RECORD.write_text(json.dumps({"repo": "acme/app", "before": None, "at": "", "why": "", "changed": True}),
                              encoding="utf-8")
        self.answers[self.VARIABLE] = {"value": "ubuntu-24.04"}  # a person changed it after the switch
        self.assertEqual(self.run_switch(pre.switch_back)["owner"], "person")
        self.assertEqual(self.written, [])

    def test_forks_block_a_runner_that_is_in_use(self) -> None:
        self.answers[self.VARIABLE] = {"value": "self-hosted"}
        self.answers[self.FORKS] = {"run_workflows_from_fork_pull_requests": True}
        found = pre.check()
        self.assertEqual((found["status"], found["fix"][0].split()[-1]),
                         ("blocked", "https://github.com/acme/app/settings/actions"))


class ApiTests(unittest.TestCase):
    def test_http_status_and_missing_answers(self) -> None:
        def answer(code: int, out: str, err: str) -> object:
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=code, stdout=out, stderr=err)):
                return pre.api("github.com", "x")
        self.assertEqual(answer(0, '{"a": 1}', ""), (200, {"a": 1}))
        self.assertEqual(answer(0, "", ""), (200, {}))  # 204
        self.assertEqual(answer(1, "", "gh: Not Found (HTTP 404)"), (404, {}))
        with self.assertRaises(pre.Unreachable):
            answer(1, "", "error connecting to api.github.com")
        for err in ("gh: Bad Gateway (HTTP 502)", "gh: Too Many (HTTP 429)", "gh: API rate limit exceeded (HTTP 403)"):
            with self.assertRaises(pre.Unreachable):
                answer(1, "", err)

    def test_only_a_body_makes_a_post(self) -> None:
        for body, method, stdin in ((None, [], None), ({}, ["--method", "POST", "--input", "-"], "{}"),
                                    ({}, ["--method", "DELETE", "--input", "-"], "{}")):
            done = mock.Mock(returncode=0, stdout="", stderr="")
            with mock.patch.object(subprocess, "run", return_value=done) as run:
                pre.api("github.com", "x", body, *method[1:2])
            self.assertEqual(run.call_args.args[0], ["gh", "api", "--hostname", "github.com", "x", *method])
            self.assertEqual(run.call_args.kwargs["input"], stdin)

    def test_a_write_whose_answer_is_no_json_names_the_change(self) -> None:
        for before, value in ((None, "self-hosted"), ("ci", "self-hosted"), ("self-hosted", None)):
            change = f"{before or 'not set'} -> {value or 'not set'}"
            with self.subTest(change), mock.patch.object(pre, "emit_event") as logged, \
                    mock.patch.object(pre, "run_gh", lambda *_: (0, "<html>", "")):
                with self.assertRaisesRegex(pre.Unreachable, f"SDLC_RUNS_ON \\({change}\\), so GitHub may have"):
                    pre.set_value("github.com", "acme/app", before, value, "why")
                logged.assert_called_once()
                self.assertIn(f"{change}, asked for, not confirmed (why)", logged.call_args.kwargs["note"])

    def test_a_remote_names_the_repository(self) -> None:
        remotes = ("up\tgit@ghe.acme.com:acme/lib (fetch)\norigin\thttps://jan:x@github.com/Acme/app.git (push)\n"
                   "a\tssh://git@ssh.github.com:443/acme/web.git (fetch)\nb\tC:/x/github.com/acme/disk (fetch)\n"
                   "c\tgit@github-com:acme/alias (fetch)\n")
        run = "https://{}/actions/runs/7".format
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout=remotes)):
            for place, there in (("github.com/acme/app", True), ("ghe.acme.com/acme/lib", True),
                                 ("github.com/acme/web", True), ("github.com/acme/lib", False),  # on another host
                                 ("ghe.acme.com/acme/app", False), ("hub.com/acme/app", False),
                                 ("github.com/acme/ap", False), ("github.com/cme/app", False),
                                 ("github.com/acme/disk", False), ("github.com/acme/alias", False)):  # not known
                self.assertEqual(pre.is_remote(run(place)), there, place)
            self.assertFalse(pre.is_remote("None"))  # a saved result without an address
        with mock.patch.object(subprocess, "run", side_effect=OSError):
            self.assertFalse(pre.is_remote(run("github.com/acme/app")))

    def test_the_address_of_a_remote_can_hold_any_byte(self) -> None:
        program, start = "import sys; sys.stdout.buffer.write(bytes.fromhex(sys.argv[1]))", subprocess.run
        for folder in ("C:/x/\u0141u/r".encode(), b"C:/x/\x81\x9d/r"):  # UTF-8, and bytes that no code page knows
            text = (b"old\t" + folder + b" (fetch)\norigin\tgit@github.com:acme/app (fetch)\n").hex()
            with mock.patch.object(subprocess, "run", lambda _, given=text, **options: start(
                    [sys.executable, "-c", program, given], **options)):
                self.assertTrue(pre.is_remote("https://github.com/acme/app/actions/runs/7"), folder)
                self.assertEqual(pre.origin_host(), "<host>")

    def test_the_error_text_has_no_control_characters(self) -> None:
        for err, line in (("\x1b[31mno\tnetwork\x07\x9b2J\u202e\nmore", "[31mnonetwork2J"),
                          ("\x1b\r\n second", "second"), (" \x1b \n", "gh failed"), ("", "gh failed")):
            self.assertEqual(pre.first_line(err), line)

    def test_every_command_only_reads(self) -> None:
        answers = {"nameWithOwner,url": {"nameWithOwner": "acme/app", "url": "https://github.com/acme/app"},
                   "repos/acme/app": {"visibility": "private", "default_branch": "main",
                                      "owner": {"type": "Organization"}},
                   LABEL_PATH: {"value": "self-hosted"},
                   "repos/acme/app/actions/workflows/ci-preflight.yml": {"state": "active"}}
        sent = []

        def run(cmd: list[str], **options: object) -> mock.Mock:
            sent.append((cmd, options.get("input")))
            return mock.Mock(returncode=0, stdout=pre.json.dumps(answers.get(cmd[-1], {})), stderr="")
        with mock.patch.object(subprocess, "run", run):
            pre.check()
            self.assertEqual(sent[0][0], ["gh", "repo", "view", "--json", "nameWithOwner,url"])
            self.assertGreater(len(sent), 5)
            for cmd, _ in sent[1:]:  # no --method and no --input: gh sends a GET
                self.assertEqual(cmd[:-1], ["gh", "api", "--hostname", "github.com"])
            self.assertEqual({given for _, given in sent}, {None})
            pre.api("github.com", "x", {"a": 1})
        self.assertEqual(sent[-1], (["gh", "api", "--hostname", "github.com", "x", "--method", "POST", "--input", "-"],
                                    '{"a": 1}'))

    def test_why_gh_does_not_see_the_repository(self) -> None:
        for err, status, reason in (
                ("HTTP 401: Bad credentials (https://api.github.com/graphql)", "blocked", "has no access"),
                ("HTTP 403: Resource not accessible by personal access token", "blocked", "has no access"),
                ("HTTP 404: Not Found (https://ghe.acme.com/api/graphql)", "blocked", "has no access"),
                ("GraphQL: Could not resolve to a Repository with the name 'acme/app'.", "blocked", "has no access"),
                ("GraphQL: Resource protected by organization SAML enforcement.", "blocked", "has no access"),
                ("unknown flag: --json\n\nUsage:  gh repo view", "blocked", "too old"),
                ("HTTP 403: API rate limit exceeded for user ID 1234567.", "unknown", "rate limit is reached"),
                ("HTTP 502: Bad Gateway", "unknown", "HTTP 502")):
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr=err)):
                found = pre.check()
            self.assertEqual(found["status"], status, err)
            self.assertIn(reason, found["reason"])
            self.assertNotIn("1234567", str(found))

    def test_what_a_person_sets_up_first(self) -> None:
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError("gh")):
            found = pre.check()
        self.assertEqual((found["status"], found["fix"][0]), ("blocked", "install gh: https://cli.github.com"))
        unknown_host = "none of the git remotes configured for this repository point to a known GitHub host."
        for code, err, fix in ((1, "no git remotes found", "gh repo create <owner>/<name> --private --source . "
                                "--remote origin --push"),
                               (1, unknown_host, "gh auth login --hostname ghe.acme.com"),
                               (4, "please run:  gh auth login", "gh auth login --hostname ghe.acme.com")):
            for url in ("git@ghe.acme.com:acme/app.git", "https://jan@ghe.acme.com/acme/app"):
                def run(cmd: list[str], **_: object) -> mock.Mock:
                    if cmd[0] == "git":
                        return mock.Mock(returncode=0, stdout=url + "\n", stderr="")
                    return mock.Mock(returncode=code, stdout="", stderr=err)
                with mock.patch.object(subprocess, "run", run):
                    found = pre.check()
                self.assertEqual((found["status"], found["owner"], found["fix"]), ("blocked", "person", [fix]))


if __name__ == "__main__":
    unittest.main()
