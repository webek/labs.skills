"""Preflight of the CI runners (sdlc/tools/ci_preflight.py). GitHub is never called: gh answers come from a table."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ci_preflight as pre  # noqa: E402

FACTS = {"host": "github.com", "repo": "acme/app", "public": False, "org": True, "label": "", "enabled": True,
         "hosted": ["unknown", "not known"], "runners": []}
SETUP = ".\\sdlc\\actions-runner\\setup-runner.ps1 -GhHost github.com -Org acme"
USE_LOCAL = "gh variable set SDLC_RUNS_ON --body self-hosted -R github.com/acme/app"
USE_HOSTED = "gh variable set SDLC_RUNS_ON --body ubuntu-latest -R github.com/acme/app"
LABEL_PATH = "repos/acme/app/actions/variables/SDLC_RUNS_ON"
SHARED_LABELS = "repos/acme/app/actions/organization-variables"
OWN_RUNNERS = "repos/acme/app/actions/runners"
SHARED_RUNNERS = "orgs/acme/actions/runners"
GROUPS = "orgs/acme/actions/runner-groups"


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

    def test_labels_are_compared_without_case(self) -> None:
        for label in ("Self-Hosted", "linux"):
            self.assertEqual(self.decide(hosted=["unused", ""], label=label, runners=[runner("online", "Linux")]),
                             ("confirm", "self-hosted", []))
        self.assertEqual(self.decide(label="Ubuntu-24.04")[1], "hosted")


class GitHubCase(unittest.TestCase):
    """`self.answers`: path (without the query) -> answer or (HTTP status, answer); a missing path is a 404."""

    def setUp(self) -> None:
        self.answers: dict = {
            "repos/acme/app": {"visibility": "private", "default_branch": "main", "owner": {"type": "Organization"}},
            SHARED_LABELS: {"variables": []}, OWN_RUNNERS: {"runners": []}, SHARED_RUNNERS: {"runners": []},
            GROUPS: {"runner_groups": []}, "repos/acme/app/actions/runs": {"workflow_runs": []},
            "repos/acme/app/actions/permissions": {"enabled": True}}
        self.calls: list[tuple[str, dict | None]] = []
        for name, value in (("api", self.api), ("repository", lambda: ("github.com", "acme/app"))):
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

    def api(self, host: str, path: str, body: dict | None = None) -> tuple[int, dict | list]:
        self.calls.append((path, body))
        answer = self.answers.get(path.split("?")[0], (404, {}))
        if callable(answer):
            answer = answer()
        return answer if isinstance(answer, tuple) else (200, answer)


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

    def test_other_runs_say_nothing(self) -> None:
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
                                *(f"{self.RUNS}/{number}/jobs?per_page=100" for number in (3, 2, 1, 0))])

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
        self.answers["organizations/acme/settings/billing/budgets"] = {"budgets": [{**budget}]}
        self.assertEqual(pre.check()["facts"]["hosted"][1], "the Actions budget of acme is used up (50 of 50 USD)")
        self.answers["repos/acme/app"]["visibility"] = "public"  # hosted runners are free there
        self.assertEqual(pre.check()["status"], "confirm")
        self.answers["repos/acme/app"].update(visibility="private", owner={"type": "User"})  # no organization
        self.assertEqual(pre.check()["status"], "confirm")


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

    def test_every_command_only_reads(self) -> None:
        answers = {"nameWithOwner,url": {"nameWithOwner": "acme/app", "url": "https://github.com/acme/app"},
                   "repos/acme/app": {"visibility": "private", "default_branch": "main",
                                      "owner": {"type": "Organization"}},
                   LABEL_PATH: {"value": "self-hosted"}}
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
