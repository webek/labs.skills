#!/usr/bin/env python3
"""GitHub configuration that enforces sdlc/standards/git.md for the project's collaboration profile.

  github_setup.py plan  [--repo owner/name] [--evaluate]   print every API call it would make (no changes)
  github_setup.py check [--repo owner/name]                compare GitHub with the profile (read-only)
  github_setup.py apply [--repo owner/name] [--evaluate]   apply it (repository admin; agents are blocked)
  github_setup.py codeowners                               write .github/CODEOWNERS (team profile)

What it sets (profile from .sdlc/flow.json, see flow.py):
  repository  squash merge only, PR title as the squash commit title, delete head branches,
              auto-merge allowed
  rulesets    protect-main      main: PR, approvals, stale approvals dismissed, conversations
                                resolved, squash only, required checks, no force-push or deletion
              protect-release   release/*: the same with the release approval count
              release-creation  release/*: only release managers create or delete the branch
              protect-tags      v*: only release managers and the release workflow create tags;
                                nobody moves or deletes them
  environments test (release/* branches), release-tagging (approved by release managers),
              production (v* tags only, required reviewers; team: prevent self-review)
  labels      type:checkpoint, type:bug, type:change-request, type:decision

team: approvals 1 on main (2 when regulated) and 2 on release/*, code owners and last-push approval,
      bypass for the release-managers team, production approved by prod-approvers.
solo: no required human approval; the `sdlc/review` status of the reviewer subagent is a required
      check; bypass for repository admins (you); you approve production deployments.
--evaluate creates rulesets in Evaluate mode (report only; GitHub Enterprise) before switching to Active.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow  # noqa: E402
from paths import TREE  # noqa: E402

ADMIN_ROLE_ID = 5          # RepositoryRole "admin" in ruleset bypass_actors
GITHUB_ACTIONS_APP_ID = 15368
LABELS = {"type:checkpoint": "0e8a16", "type:bug": "d73a4a", "type:change-request": "fbca04",
          "type:decision": "5319e7"}


class Actors:
    """Resolves team, user, and app IDs; in plan mode returns readable placeholders."""

    def __init__(self, cfg: dict, live: bool, org_owned: bool = False) -> None:
        self.cfg, self.live, self.org_owned = cfg, live, org_owned

    def team(self, key: str) -> dict:
        slug = self.cfg["teams"][key]
        if not self.cfg["org"]:
            sys.exit("the team profile needs the GitHub organization: python sdlc/tools/flow.py set --org <org>")
        team_id = gh("GET", f"/orgs/{self.cfg['org']}/teams/{slug}")["id"] if self.live else f"<team:{slug}>"
        return {"type": "Team", "id": team_id}

    def me(self) -> dict:
        return {"type": "User", "id": gh("GET", "/user")["id"] if self.live else "<you>"}


REVIEWERS_NOT_IN_PLAN = "billing plan supports the required reviewers"


def gh(method: str, path: str, body: dict | None = None, ok_status: tuple[int, ...] = (),
       soft: tuple[str, ...] = ()) -> dict:
    cmd = ["gh", "api", "--method", method, path, "-H", "Accept: application/vnd.github+json"]
    if body is not None:
        cmd += ["--input", "-"]
    p = subprocess.run(cmd, input=json.dumps(body) if body is not None else None, capture_output=True,
                       text=True, encoding="utf-8", check=False)
    if p.returncode != 0:
        if any(f"HTTP {s}" in p.stderr for s in ok_status):
            return {}
        if any(text in p.stderr or text in p.stdout for text in soft):
            raise PlanLimit(p.stderr.strip() or p.stdout.strip())
        sys.exit(f"gh api {method} {path} failed: {p.stderr.strip() or p.stdout.strip()}")
    return json.loads(p.stdout) if p.stdout.strip() else {}


class PlanLimit(Exception):
    """GitHub refused a setting because the account's plan does not include it."""


def detect_repo() -> str:
    p = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], cwd=TREE,
                       capture_output=True, text=True, check=False)
    if p.returncode != 0 or not p.stdout.strip():
        sys.exit("cannot detect the repository; pass --repo owner/name (and run `gh auth login`)")
    return p.stdout.strip()


def pr_rule(cfg: dict, approvals: int) -> dict:
    return {"type": "pull_request", "parameters": {
        "required_approving_review_count": approvals,
        "dismiss_stale_reviews_on_push": True,
        "require_code_owner_review": cfg["require_code_owner_review"],
        "require_last_push_approval": cfg["require_last_push_approval"],
        "required_review_thread_resolution": True,
        "allowed_merge_methods": ["squash"]}}


def checks_rule(cfg: dict) -> dict:
    return {"type": "required_status_checks", "parameters": {
        "strict_required_status_checks_policy": False,
        "required_status_checks": [{"context": c} for c in cfg["required_checks"]]}}


def bypass(cfg: dict, actors: Actors, with_release_app: bool) -> list[dict]:
    if cfg["collaboration"] == "team":
        team = actors.team("release_managers")
        out = [{"actor_id": team["id"], "actor_type": "Team", "bypass_mode": "always"}]
        if with_release_app and cfg["release_app_id"]:
            out.append({"actor_id": int(cfg["release_app_id"]), "actor_type": "Integration", "bypass_mode": "always"})
        return out
    out = [{"actor_id": ADMIN_ROLE_ID, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
    if with_release_app:  # solo: the release-tag workflow tags with GITHUB_TOKEN unless an app is configured
        if cfg["release_app_id"]:
            out.append({"actor_id": int(cfg["release_app_id"]), "actor_type": "Integration", "bypass_mode": "always"})
        elif actors.org_owned:
            # GitHub rejects the built-in GitHub Actions app as a bypass actor on organization repositories
            # (422 "must be part of the ruleset source or owner organization"); tagging then needs a release app.
            print("warning: organization repository without release_app_id: protect-tags lets only admins create "
                  "v* tags; the release-tag workflow needs a GitHub App (vars.RELEASE_APP_ID, "
                  "secrets.RELEASE_APP_KEY, and release_app_id in .sdlc/flow.json)", file=sys.stderr)
        else:
            out.append({"actor_id": GITHUB_ACTIONS_APP_ID, "actor_type": "Integration", "bypass_mode": "always"})
    return out


def rulesets(cfg: dict, actors: Actors, enforcement: str) -> list[dict]:
    def ruleset(name: str, target: str, include: list[str], rules: list[dict], actors_: list[dict]) -> dict:
        return {"name": name, "target": target, "enforcement": enforcement, "bypass_actors": actors_,
                "conditions": {"ref_name": {"include": include, "exclude": []}}, "rules": rules}
    protected = [checks_rule(cfg), {"type": "non_fast_forward"}]
    return [
        ruleset("protect-main", "branch", ["~DEFAULT_BRANCH"],
                [pr_rule(cfg, cfg["approvals"]["main"]), *protected, {"type": "deletion"}], []),
        ruleset("protect-release", "branch", ["refs/heads/release/*"],
                [pr_rule(cfg, cfg["approvals"]["release"]), *protected], []),
        ruleset("release-creation", "branch", ["refs/heads/release/*"],
                [{"type": "creation"}, {"type": "deletion"}], bypass(cfg, actors, with_release_app=False)),
        ruleset("protect-tags", "tag", ["refs/tags/v*"],
                [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}],
                bypass(cfg, actors, with_release_app=True)),
    ]


def environments(cfg: dict, actors: Actors) -> list[tuple[str, dict, list[dict]]]:
    team = cfg["collaboration"] == "team"
    prod_reviewers = [actors.team("prod_approvers")] if team else [actors.me()]
    tag_reviewers = [actors.team("release_managers")] if team else []
    custom = {"protected_branches": False, "custom_branch_policies": True}
    return [
        ("test", {"deployment_branch_policy": custom}, [{"name": "release/*", "type": "branch"}]),
        ("release-tagging", {"reviewers": tag_reviewers, "prevent_self_review": False,
                             "deployment_branch_policy": custom}, [{"name": "main", "type": "branch"},
                                                                    {"name": "release/*", "type": "branch"}]),
        ("production", {"reviewers": prod_reviewers, "prevent_self_review": cfg["prevent_self_review"],
                        "deployment_branch_policy": custom}, [{"name": "v*", "type": "tag"}]),
    ]


REPO_SETTINGS = {"allow_squash_merge": True, "allow_merge_commit": False, "allow_rebase_merge": False,
                 "delete_branch_on_merge": True, "allow_auto_merge": True,
                 "squash_merge_commit_title": "PR_TITLE", "squash_merge_commit_message": "PR_BODY"}


def cmd_plan(a: argparse.Namespace) -> None:
    cfg = flow.load()
    repo = a.repo or "<owner/repo>"
    actors = Actors(cfg, live=False)
    enforcement = "evaluate" if a.evaluate else "active"
    print(f"# collaboration: {cfg['collaboration']} | repository: {repo}")
    if cfg["collaboration"] == "solo" and not cfg["release_app_id"]:
        print("# note: on an organization repository apply leaves the GitHub Actions bypass out of protect-tags "
              "(GitHub accepts only an installed app there); set release_app_id to let the release workflow tag")
    print(f"PATCH /repos/{repo}\n{json.dumps(REPO_SETTINGS, indent=2)}")
    for r in rulesets(cfg, actors, enforcement):
        print(f"\nPOST|PUT /repos/{repo}/rulesets  ({r['name']})\n{json.dumps(r, indent=2)}")
    for name, body, policies in environments(cfg, actors):
        print(f"\nPUT /repos/{repo}/environments/{name}\n{json.dumps(body, indent=2)}")
        for policy in policies:
            print(f"POST /repos/{repo}/environments/{name}/deployment-branch-policies {json.dumps(policy)}")
    for label in LABELS:
        print(f"POST /repos/{repo}/labels {{\"name\": \"{label}\"}}")
    if cfg["collaboration"] == "team":
        print("\n# also: python sdlc/tools/github_setup.py codeowners, then commit .github/CODEOWNERS through a PR")


def cmd_apply(a: argparse.Namespace) -> None:
    cfg = flow.load()
    if not cfg["configured"]:
        sys.exit("no .sdlc/flow.json: choose the profile first (python sdlc/tools/flow.py init --collaboration ...)")
    repo = a.repo or detect_repo()
    actors = Actors(cfg, live=True, org_owned=gh("GET", f"/repos/{repo}")["owner"]["type"] == "Organization")
    gh("PATCH", f"/repos/{repo}", REPO_SETTINGS)
    print("repository merge settings: squash only, auto-merge on, delete head branches")
    existing = {r["name"]: r["id"] for r in gh("GET", f"/repos/{repo}/rulesets?per_page=100") or []}
    for r in rulesets(cfg, actors, "evaluate" if a.evaluate else "active"):
        if r["name"] in existing:
            gh("PUT", f"/repos/{repo}/rulesets/{existing[r['name']]}", r)
        else:
            gh("POST", f"/repos/{repo}/rulesets", r)
        print(f"ruleset {r['name']}: {r['enforcement']}")
    for name, body, policies in environments(cfg, actors):
        put_environment(repo, cfg, name, body)
        have = {p["name"] for p in gh("GET", f"/repos/{repo}/environments/{name}/deployment-branch-policies")
                .get("branch_policies", [])}
        for policy in policies:
            if policy["name"] not in have:
                gh("POST", f"/repos/{repo}/environments/{name}/deployment-branch-policies", policy)
        print(f"environment {name}: ok")
    for label, color in LABELS.items():
        gh("POST", f"/repos/{repo}/labels", {"name": label, "color": color}, ok_status=(422,))
    print("labels: ok")


def put_environment(repo: str, cfg: dict, name: str, body: dict) -> None:
    """Creates or updates an environment; on a solo repository whose plan has no required reviewers, without them."""
    soft = (REVIEWERS_NOT_IN_PLAN,) if cfg["collaboration"] == "solo" else ()
    try:
        gh("PUT", f"/repos/{repo}/environments/{name}", body, soft=soft)
    except PlanLimit:
        # Required reviewers on private repositories need GitHub Enterprise; GitHub Pro and Team refuse them.
        body = {k: v for k, v in body.items() if k not in ("reviewers", "prevent_self_review")}
        gh("PUT", f"/repos/{repo}/environments/{name}", body)
        print(f"warning: environment {name}: this GitHub plan has no required reviewers on private "
              "repositories; the human approval of production is the v* tag, which only admins can create "
              "(protect-tags)", file=sys.stderr)


def cmd_check(a: argparse.Namespace) -> None:
    cfg = flow.load()
    repo = a.repo or detect_repo()
    problems: list[str] = []
    settings = gh("GET", f"/repos/{repo}")
    for key, value in REPO_SETTINGS.items():
        if settings.get(key) != value:
            problems.append(f"repository setting {key} is {settings.get(key)!r}, expected {value!r}")
    existing = {r["name"]: r for r in gh("GET", f"/repos/{repo}/rulesets?per_page=100") or []}
    expected = {"protect-main": cfg["approvals"]["main"], "protect-release": cfg["approvals"]["release"]}
    for name in ("protect-main", "protect-release", "release-creation", "protect-tags"):
        if name not in existing:
            problems.append(f"ruleset {name} is missing")
            continue
        full = gh("GET", f"/repos/{repo}/rulesets/{existing[name]['id']}")
        if full.get("enforcement") != "active":
            problems.append(f"ruleset {name} is '{full.get('enforcement')}', not active")
        if name in expected:
            pr = next((r["parameters"] for r in full.get("rules", []) if r["type"] == "pull_request"), {})
            if pr.get("required_approving_review_count") != expected[name]:
                problems.append(f"ruleset {name} requires {pr.get('required_approving_review_count')} approval(s), "
                                f"the {cfg['collaboration']} profile expects {expected[name]}")
            checks = next((r["parameters"] for r in full.get("rules", []) if r["type"] == "required_status_checks"), {})
            have = {c["context"] for c in checks.get("required_status_checks", [])}
            missing = set(cfg["required_checks"]) - have
            if missing:
                problems.append(f"ruleset {name} does not require checks: {', '.join(sorted(missing))}")
    envs = {e["name"]: e for e in gh("GET", f"/repos/{repo}/environments").get("environments", [])}
    for name in ("test", "release-tagging", "production"):
        if name not in envs:
            problems.append(f"environment {name} is missing")
    prod = envs.get("production", {})
    rules = {r.get("type"): r for r in prod.get("protection_rules", [])}
    if prod and "required_reviewers" not in rules:
        if settings.get("private") and cfg["collaboration"] == "solo":
            print("warning: environment production has no required reviewers (not in this GitHub plan for private "
                  "repositories); production is approved by creating the v* tag, which protect-tags limits to admins",
                  file=sys.stderr)
        else:
            problems.append("environment production has no required reviewers")
    if prod and cfg["prevent_self_review"] and not rules.get("required_reviewers", {}).get("prevent_self_review"):
        problems.append("environment production must prevent self-review (team profile)")
    if (cfg["collaboration"] == "solo" and not cfg["release_app_id"]
            and settings.get("owner", {}).get("type") == "Organization"):
        print("warning: protect-tags has no release app: the release-tag workflow cannot create v* tags "
              "(set vars.RELEASE_APP_ID, secrets.RELEASE_APP_KEY and release_app_id)", file=sys.stderr)
    if problems:
        print(f"GitHub does not match the {cfg['collaboration']} profile ({repo}):")
        for p in problems:
            print(f"  - {p}")
        print("fix: a repository admin runs python sdlc/tools/github_setup.py apply")
        sys.exit(1)
    print(f"GitHub matches the {cfg['collaboration']} profile ({repo})")


def cmd_codeowners(_: argparse.Namespace) -> None:
    cfg = flow.load()
    if cfg["collaboration"] != "team" or not cfg["org"]:
        sys.exit("CODEOWNERS is part of the team profile and needs the organization (flow.py set --org <org>)")
    org, t = cfg["org"], cfg["teams"]
    lines = [
        "# Generated by sdlc/tools/github_setup.py codeowners (team profile). Review changes through a PR.",
        f"*                    @{org}/{t['developers']}",
        f"/.github/            @{org}/{t['release_managers']}",
        f"/infra/              @{org}/{t['release_managers']}",
        f"/config/clients/     @{org}/{t['release_managers']}",
        f"/sdlc/               @{org}/{t['release_managers']}",
        f"/.claude/            @{org}/{t['release_managers']}",
    ]
    target = TREE / ".github" / "CODEOWNERS"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {target.relative_to(TREE).as_posix()}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("plan", cmd_plan), ("apply", cmd_apply), ("check", cmd_check)):
        sp = sub.add_parser(name)
        sp.add_argument("--repo", help="owner/name; default: the current repository (gh repo view)")
        if name != "check":
            sp.add_argument("--evaluate", action="store_true", help="rulesets in Evaluate mode (Enterprise)")
        sp.set_defaults(fn=fn)
    sub.add_parser("codeowners").set_defaults(fn=cmd_codeowners)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
