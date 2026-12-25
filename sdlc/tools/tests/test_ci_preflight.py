"""Preflight of the CI runners (sdlc/tools/ci_preflight.py). GitHub is never called: gh answers come from a table."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ci_preflight as pre  # noqa: E402

FACTS = {"host": "github.com", "repo": "acme/app", "public": False, "org": True, "label": "", "enabled": True,
         "hosted": ["unknown", "not known"], "runners": []}
SETUP = ".\\sdlc\\actions-runner\\setup-runner.ps1 -GhHost github.com -Org acme"
USE_LOCAL = "gh variable set SDLC_RUNS_ON --body self-hosted -R github.com/acme/app"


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
        self.assertEqual(self.decide(**local, runners=None)[0], "confirm")  # the test run gives the proof
        self.assertEqual(self.decide(**local, runners=[runner("offline")])[2], [f"{SETUP} -KeepAliveOnly"])
        self.assertEqual(self.decide(**local)[2], [f"{SETUP} -Repo app"])
        self.assertEqual(self.decide(**{**local, "label": "ci"}, runners=[runner("online")])[2],
                         [f"{SETUP} -Repo app -Labels ubuntu-latest,ci"])
        self.assertEqual(self.decide(**local, public=True, runners=[runner("online")]),
                         ("blocked", "self-hosted", ["gh variable delete SDLC_RUNS_ON -R github.com/acme/app"]))


class GitHubCase(unittest.TestCase):
    """`self.answers`: path (without the query) -> answer or (HTTP status, answer); a missing path is a 404."""

    def setUp(self) -> None:
        self.answers: dict = {
            "repos/acme/app": {"visibility": "private", "default_branch": "main", "owner": {"type": "Organization"}},
            "repos/acme/app/actions/permissions": {"enabled": True}}
        self.calls: list[tuple[str, dict | None]] = []
        for name, value in (("api", self.api), ("repository", lambda: ("github.com", "acme/app"))):
            patch = mock.patch.object(pre, name, value)
            patch.start()
            self.addCleanup(patch.stop)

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
        self.answers["repos/acme/app/actions/variables/SDLC_RUNS_ON"] = {"value": "ubuntu-latest"}
        self.assertEqual(pre.check()["runner"], "hosted")

    def test_a_user_repository_without_rights(self) -> None:
        self.answers["repos/acme/app"]["owner"]["type"] = "User"
        self.answers["repos/acme/app/actions/permissions"] = (403, {})
        self.answers["repos/acme/app/actions/organization-variables"] = (422, {})
        self.assertEqual(pre.check()["status"], "confirm")

    def test_only_reads(self) -> None:
        pre.check()
        self.assertEqual({body for _, body in self.calls}, {None})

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
        for err in ("gh: Bad Gateway (HTTP 502)", "gh: API rate limit exceeded (HTTP 403)"):
            with self.assertRaises(pre.Unreachable):
                answer(1, "", err)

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
