"""The guard reads gh api as the request it sends: what it refuses as a gh command (approve, merge, release, deploy,
change the repository or its protection) it refuses through the API too. Reading and ordinary writes stay allowed. The
commands are only judged as text, never run."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guard_command  # noqa: E402

PROTECTION, MERGE, RELEASE = "through the API is for humans", "squash-merged only", "GitHub Releases are created"
APPROVAL, RUNS, FILE = "never approve", "deployments are triggered by humans", "GraphQL from a file"
RULES = "repos/o/r/rulesets/5"
WORKFLOWS = "repos/o/r/actions/workflows"


def graphql(text: str) -> str:
    return "gh api graphql -f query='mutation { %s }'" % text


REFUSED = {
    PROTECTION: [
        # the method in every form gh takes, before and behind the path
        f"gh api -X DELETE {RULES}", f"gh api {RULES} -X DELETE", f"gh api --method DELETE {RULES}",
        f"gh api --method=DELETE {RULES}", f"gh api -XDELETE {RULES}", f"gh api -X=DELETE {RULES}",
        f"gh api -iX DELETE {RULES}", f"gh api -iXDELETE {RULES}", f"gh api -X delete {RULES}",
        f"gh api -iiX DELETE {RULES}",
        f"gh api -X GET -X DELETE {RULES}", f'gh api -X "$METHOD" {RULES}',
        f"gh api --paginate --silent -X DELETE {RULES}",
        "gh api -X PATCH repos/o/r/actions/variables/SDLC_RUNS_ON -f value=x",
        # a field or a body makes a POST
        "gh api -f name=x repos/o/r/rulesets", "gh api repos/o/r/actions/variables -fname=A -fvalue=b",
        "gh api repos/o/r/actions/variables -Fname=A", "gh api repos/o/r/actions/variables -f=name=A",
        "gh api repos/o/r/actions/variables -if name=A", "gh api repos/o/r/actions/variables --field=name=A",
        "gh api repos/o/r/actions/variables --field name=A", "gh api repos/o/r/actions/variables --raw-field=name=A",
        "gh api repos/o/r/actions/variables --raw-field name=A", "gh api repos/o/r/actions/variables --input=v.json",
        "gh api repos/o/r/actions/variables --input v.json", "gh api repos/o/r/actions/variables -F value=@v.txt",
        # every protected path
        "gh api -X PUT repos/o/r/environments/production", "gh api -X DELETE repos/o/r/branches/main/protection",
        "gh api -X PUT repos/o/r/collaborators/eve", "gh api repos/o/r/hooks -f name=web",
        "gh api repos/o/r/keys -f title=x", "gh api -X PUT repos/o/r/actions/secrets/TOKEN -f encrypted_value=x",
        "gh api -X PUT orgs/o/teams/t/repos/o/r", "gh api repos/o/r/merges -f base=main -f head=x",
        "gh api repos/o/r/merge-upstream -f branch=main", "gh api -X DELETE repos/o/r/git/refs/heads/x",
        "gh api repos/o/r/branches/main/rename -f new_name=x",
        "gh api -X PUT repos/o/r/actions/permissions -F enabled=true",
        "gh api -X PUT repos/o/r/contents/README.md -f message=x -f content=eA== -f branch=main",
        "gh api repos/o/r/transfer -f new_owner=eve",
        # an organization, its members, and invitations
        "gh api -X PATCH orgs/o -f default_repository_permission=admin", "gh api -X DELETE orgs/o",
        "gh api -X DELETE organizations/5", "gh api -X PUT orgs/o/memberships/eve -f role=admin",
        "gh api -X DELETE orgs/o/members/eve", "gh api orgs/o/invitations -f email=x",
        "gh api -X PATCH repos/o/r/invitations/5 -f permissions=admin",
        # the repository itself, also by its number, behind an address, or in variables
        "gh api -X DELETE repos/o/r", "gh api -X DELETE repos/o/r/", "gh api -X DELETE //repos/o/r",
        "gh api -X PATCH 'repos/{owner}/{repo}' -f visibility=public", "gh api repos/o/r -f name=x",
        "gh api -X DELETE repositories/12345", 'gh api -X DELETE "repos/$REPO"',
        'gh api -X DELETE "repos/$OWNER/$REPO"',
        "gh api -X DELETE https://api.github.com/repos/o/r", "gh api -X DELETE https://ghe.acme.com/api/v3/repos/o/r",
        "gh api -X DELETE 'repos/o/r?x=1'", "gh api -X DELETE 'repos/o/r#x'",
        # GraphQL
        *map(graphql, ("mergePullRequest(input: {})", "mergeBranch(input: {})", "createCommitOnBranch(input: {})",
                       "updateRepository(input: {})", "updateRepositoryWebCommitSignoffSetting(input: {})",
                       "archiveRepository(input: {})", "approveDeployments(input: {})", "updateRefs(input: {})",
                       "createDeployment(input: {})", "updateOrganizationWebCommitSignoffSetting(input: {})",
                       "createRef(input: {})", "updateRef(input: {})", "deleteRef(input: {})",
                       "createRelease(input: {})", "deleteBranchProtectionRule(input: {})",
                       "deleteRepositoryRuleset(input: {})", "updateEnvironment(input: {})")),
        "gh api https://api.github.com/graphql -f query='mutation { mergePullRequest(input: {}) }'",
        "gh api /graphql -f query='mutation { mergePullRequest(input: {}) }'",
        # behind another program, in another shell, in $( ), with a redirect
        f"python sdlc/tools/run_capture.py --id x -- gh api -X DELETE {RULES}",
        f"bash -c 'gh api -X DELETE {RULES}'", f"echo $(gh api -XDELETE {RULES})", f"gh.exe api -XDELETE {RULES}",
        f"gh api -X DELETE > out.json {RULES}", f"gh api -X DELETE \\\n  {RULES}",
    ],
    MERGE: ["gh api -X PUT repos/o/r/pulls/3/merge", "gh api repos/o/r/pulls/3/merge -f merge_method=merge",
            'gh api -X PUT "repos/$REPO/pulls/$PR/merge"', "gh api -X PUT repos/o/r/pulls/3/merge/",
            "gh api -X PUT 'repos/o/r/pulls/3/merge?x=1'", "gh api -X PUT 'repos/o/r/pulls/3/merge#x'"],
    RELEASE: ["gh api repos/o/r/releases -f tag_name=v1.0.0", "gh api -X PATCH repos/o/r/releases/12 -f draft=false",
              "gh api -X DELETE repos/o/r/releases/12"],
    APPROVAL: [
        "gh api repos/o/r/pulls/3/reviews -f event=APPROVE", 'gh api repos/o/r/pulls/3/reviews -F event="approve"',
        "gh api repos/o/r/pulls/3/reviews -f=event=APPROVE",
        "gh api repos/o/r/pulls/3/reviews/9/events -f event=APPROVE",
        'gh api "repos/$REPO/pulls/$PR/reviews" -f body=ok -f event=APPROVE',
        "gh api -X POST 'repos/o/r/pulls/3/reviews?event=APPROVE'",
        "gh api 'repos/o/r/pulls/3/reviews?x=1&event=approve#x' -f body=ok",
        "gh api repos/o/r/pulls/3/reviews --input review.json", "gh api repos/o/r/pulls/3/reviews -F event=@e.txt",
        graphql("addPullRequestReview(input: {event: APPROVE})"),
        graphql("submitPullRequestReview(input: {event: APPROVE})"),
        graphql("addPullRequestReview(input: {event: $e})") + " -f e=APPROVE"],
    RUNS: [f"gh api {WORKFLOWS}/release-tag.yml/dispatches -f ref=main",
           f"gh api {WORKFLOWS}/deploy-production.yml/dispatches -f ref=main",
           f"gh api {WORKFLOWS}/12345678/dispatches -f ref=main",
           "gh api repos/o/r/actions/runs/5/pending_deployments -F 'environment_ids[]=1' -f state=approved",
           "gh api repos/o/r/deployments -f ref=main", 'gh api "repos/$O/$R/deployments" -f ref=main',
           "gh api repos/o/r/dispatches -f event_type=x", "gh api -X POST repositories/12345/dispatches/"],
    FILE: ["gh api graphql --input q.json", "gh api graphql -F query=@q.graphql",
           graphql("addPullRequestReview(input: {event: $e})") + " -F e=@e.txt"],
}
ALLOWED = [
    # reading, also what may not be changed, and with every form of GET
    "gh api repos/o/r", "gh api repos/o/r/rulesets", "gh api 'repos/o/r/rulesets?per_page=9'",
    "gh api repos/o/r/rulesets --jq '.[] | .name'",
    "gh api --jq .name " + RULES, "gh api -X GET repos/o/r/actions/variables -f per_page=100",
    "gh api --method=GET repos/o/r/actions/variables", "gh api -XGET repos/o/r/actions/variables",
    "gh api -X=GET repos/o/r/actions/variables", "gh api -X get repos/o/r/rulesets",
    "gh api -X HEAD repos/o/r/rulesets",
    "gh api -H 'Accept: application/vnd.github+json' repos/o/r/branches/main/protection",
    "gh api repos/o/r/git/refs/heads/main --jq .object.sha", "gh api repos/o/r/contents/README.md",
    "gh api repos/o/r/releases/latest --jq .tag_name", "gh api repos/o/r/pulls/3/reviews --jq '.[].state'",
    "gh api --paginate 'repos/o/r/actions/runs?per_page=100' --jq '.workflow_runs[].id'",
    "gh api https://api.github.com/repos/o/r", "gh api user --jq .login", "gh api --help",
    "gh api graphql -f query='query { viewer { login } }'",
    "gh api graphql -F owner=o -f query='query($owner: String!) { user(login: $owner) { login } }'",
    # what reviewers and the factory write
    "gh api 'repos/{owner}/{repo}/statuses/abc' -f state=success -f context=sdlc/review -f description='approve: ok'",
    "gh api -X POST repos/o/r/statuses/abc -f state=failure -f context=sdlc/review",
    "gh api repos/o/r/issues/3/comments -f body=ok", "gh api repos/o/r/issues/3/comments -F body=@review.md",
    "gh api repos/o/r/issues/3/comments --input body.json", "gh api -X PATCH repos/o/r/issues/comments/5 -f body=ok",
    "gh api repos/o/r/pulls -f title=t -f head=feature/x -f base=main", "gh api -X PATCH repos/o/r/pulls/3 -f body=x",
    "gh api repos/o/r/pulls/3/reviews -f event=COMMENT -F body=@review.md",
    "gh api repos/o/r/pulls/3/reviews -f event=COMMENT -f body='never send event=approve here'",
    f"gh api {WORKFLOWS}/ci-preflight.yml/dispatches -f ref=main", "gh api -X POST repos/o/r/actions/runs/5/cancel",
    "gh api repos/o/transfer-app/statuses/abc -f state=success",
    "gh api repos/o/r/deployments", "gh api orgs/o/members",
    "gh api -X GET 'repos/o/r/pulls/3/reviews?event=APPROVE'",
    "gh api repos/o/r/deployments/5/statuses -f state=success",
    "gh api repos/o/r/issues/3/labels -f 'labels[]=members'",
    graphql("resolveReviewThread(input: {})"), graphql("addPullRequestReview(input: {event: COMMENT})"),
    graphql("addComment(input: {body: $b})") + " -f b=@alice",  # -f sends the text itself, only -F reads a file
]


class GhApiTests(unittest.TestCase):
    def reason(self, command: str, tool: str = "Bash") -> str | None:
        with mock.patch.object(guard_command, "current_branch", return_value="fix/x"):
            return guard_command.evaluate({"tool_name": tool, "tool_input": {"command": command}, "cwd": "."}, None)

    def test_a_write_that_is_for_people_is_refused(self) -> None:
        for says, commands in REFUSED.items():
            for command in commands:
                with self.subTest(command=command):
                    self.assertIn(says, self.reason(command) or "allowed")

    def test_reading_and_ordinary_writes_stay_allowed(self) -> None:
        for command in ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(self.reason(command))

    def test_the_value_of_an_option_is_not_the_path(self) -> None:
        for option in ("-H", "--header", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"):
            for form in (f"{option} x", f"{option}=x", f"{option}x" if len(option) == 2 else f"{option} 'x y'"):
                with self.subTest(form=form):
                    self.assertIn(PROTECTION, self.reason(f"gh api {form} -X DELETE {RULES}") or "allowed")
                    self.assertIsNone(self.reason(f"gh api {form} {RULES}"))
                    self.assertIsNone(self.reason(f"gh api {form} repos/o/r/statuses/abc -f state=success"))

    def test_the_value_of_a_bare_short_option_is_the_sign(self) -> None:
        for option in ("-t=", "-p=", "-q=", "-H=", "-f=", "-F=", "-it=", "-iif="):  # gh takes = and not the next word
            with self.subTest(option=option):
                self.assertIn(PROTECTION, self.reason(f"gh api {RULES} {option} -X DELETE") or "allowed")
                self.assertIn(PROTECTION, self.reason(f"gh api {option} -X DELETE {RULES}") or "allowed")
                self.assertIsNone(self.reason(f"gh api {option} -X GET {RULES}"))
        for form in ("--template= -X DELETE", "--method= -X DELETE", "-t== -X DELETE", "-X="):
            with self.subTest(form=form):
                self.assertIn(PROTECTION, self.reason(f"gh api {RULES} {form}") or "allowed")
                self.assertIn(PROTECTION, self.reason(f"gh api {form} {RULES}") or "allowed")

    def test_powershell(self) -> None:
        for command in (f"gh api -XDELETE {RULES}", f"& gh api --method=DELETE {RULES}",
                        'gh api -X DELETE "repos/$o/$r"'):
            with self.subTest(command=command):
                self.assertIn(PROTECTION, self.reason(command, "PowerShell") or "allowed")
        self.assertIsNone(self.reason("gh api repos/o/r/rulesets | ConvertFrom-Json", "PowerShell"))


if __name__ == "__main__":
    unittest.main()
