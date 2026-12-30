#!/usr/bin/env python3
"""Can CI run for this repository, and on which runner? Asked before the factory starts work (stdlib and gh).

  ci_preflight.py check [--json]           exit 0 ready, 1 blocked (somebody has to act first), 3 test run needed,
                                           4 not known (GitHub did not answer)
  ci_preflight.py confirm [--timeout 480]  one run of .github/workflows/ci-preflight.yml and its result, all within
                                           the timeout: 0 green, 1 blocked, 4 not known (GitHub did not answer, or
                                           the run may be green when it is tried again)
  ci_preflight.py switch [--back]          let the self-hosted runner of this private repository take the jobs while
                                           GitHub refuses them (--back: undo it), then the same test run and exit codes

GitHub-hosted runners are used while the variable SDLC_RUNS_ON is not set and GitHub starts jobs on them; otherwise
the self-hosted runner whose label the variable names (sdlc/standards/self-hosted-runner.md). Registering a runner is
a human action, so the tool prints its command. `switch` is the only way an agent changes the variable; its conditions
are in barrier(), and .sdlc/usage/ci-runner.json keeps the value from before for `switch --back`. Whether hosted
minutes are left is not in any API for every account; the tool reports a refusal it can see (a job GitHub did not
start for a billing reason, a used-up Actions budget of the organization) and says so when it cannot know; the test
run then gives the proof. A green test run counts for 24 hours (SDLC_CI_PREFLIGHT_HOURS); it is saved in
.sdlc/usage/ci-preflight.json. `check` is read-only; `confirm` starts one workflow run and cancels it at the deadline.
A runner that works on a job right now needs no test run, which would only wait behind that job: `check` says ready.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from events import emit_event  # noqa: E402
from paths import SDLC_DIR, TREE  # noqa: E402

VARIABLE = "SDLC_RUNS_ON"
WORKFLOW = "ci-preflight.yml"
RESULT = SDLC_DIR / "usage" / "ci-preflight.json"
RECORD = SDLC_DIR / "usage" / "ci-runner.json"  # what `switch` changed: the value before, when, and why
LOCAL = "self-hosted"  # the label every self-hosted runner has; the only value `switch` sets
SWITCH = "python sdlc/tools/ci_preflight.py switch"
HOSTED_LABEL = re.compile(r"(?:ubuntu|macos|windows)-", re.I)
DEFAULT_LABEL = "ubuntu-latest"  # the workflows ask for it while the variable is not set; setup-runner.ps1 gives it
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")  # one runner label; any other value is refused
NO_ACCESS = re.compile(r"HTTP 40[134]\b|could not resolve to a repository|saml enforcement", re.I)
MAX_AGE_HOURS = 24  # older runs say nothing about the minutes left now
HOSTED_GROUP = "GitHub Actions"  # runner_group_name of a job that ran on a GitHub-hosted runner
# annotation of a job never started: phrases, because other annotations contain names of branches and environments
REFUSED = re.compile(r"payments have failed|spending limit|billing issue|Actions budget", re.I)
MAX_REASONS = 5  # never started jobs whose annotations one check reads
STANDARD = re.compile(r"(ubuntu|windows|macos)-(?:latest|[\d.]+)", re.I)  # labels of these SKUs; others have their own
SKUS = {"ubuntu": "actions_linux", "windows": "actions_windows", "macos": "actions_macos"}
EXIT = {"ready": 0, "blocked": 1, "confirm": 3, "unknown": 4}
CALL_SECONDS = 30  # one gh call
CONFIRM_SECONDS = 480  # all of confirm; fits into one command of an agent session (10 minutes)
RESERVE = 60  # its last part: cancel the run and read why it did not finish
MAX_HOURS = 8760  # a larger SDLC_CI_PREFLIGHT_HOURS (or a negative one) is a mistake: the default counts
TEST_MINUTES = 2  # the test takes seconds: a job that ran longer when the time was up hangs
JOB_HOURS = 6  # GitHub's default limit of a job; an older one says nothing about the runner now
UNPROVEN = ("never started", "timeout")  # ends of a test run that say nothing about the runner
# ends that speak against it; the next test run may still be green. GitHub ends a job at its time limit as cancelled
FAILED = ("failure", "timed_out", "cancelled", "hung")
_end: float | None = None  # while confirm runs: the time.monotonic() at which it has to be finished


class Unreachable(Exception):
    """No answer from GitHub: offline, a server error, or a rate limit."""


class NeedsPerson(Exception):
    """Something a person has to set up first: the reason, then the commands."""


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def stamp(at: dt.datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def git_remote(*args: str) -> str:
    """What `git remote` prints, read as UTF-8 also on Windows; "" when git does not answer."""
    try:
        return subprocess.run(["git", "remote", *args], cwd=TREE, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=CALL_SECONDS, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def origin_host() -> str:
    """Host in the address of the remote origin, for the commands a person gets."""
    host = re.match(r"(?:\w+://)?(?:[^@/]+@)?([\w.-]+)[:/]", git_remote("get-url", "origin"))
    return host[1] if host else "<host>"


def is_remote(url: str) -> bool:
    """A git remote of this checkout is the repository of the workflow run at `url`; answered without GitHub."""
    run = re.match(r"https://([^/]+)/([^/]+/[^/]+)/", url)
    if not run:
        return False
    host, slug = re.escape(run[1]), re.escape(run[2])
    address = rf"\t(?:\w+://)?(?:[^@/\s]+@)?(?:ssh\.)?{host}(?::\d+)?[:/]/?{slug}(?:\.git)?/?\s"
    return bool(re.search(address, git_remote("-v"), re.I))


def left() -> float:
    """Seconds until confirm has to be finished; without a limit outside of confirm."""
    return float("inf") if _end is None else _end - time.monotonic()


def run_gh(args: list[str], stdin: str | None = None) -> tuple[int, str, str]:
    try:
        p = subprocess.run(["gh", *args], input=stdin, cwd=TREE, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=max(1.0, min(CALL_SECONDS, left())), check=False)
    except OSError as e:
        raise NeedsPerson(f"the GitHub CLI does not start: {e}", "install gh: https://cli.github.com",
                          "gh auth login") from e
    except subprocess.TimeoutExpired:
        return 124, "", "gh did not answer in time"
    if p.returncode == 4:  # gh's exit code for "not signed in"
        raise NeedsPerson("the GitHub CLI is not signed in", f"gh auth login --hostname {origin_host()}")
    return p.returncode, p.stdout, p.stderr


def shown(text: str) -> str:
    """Text from GitHub that is safe to print: no character that a shell or a terminal could act on."""
    return re.sub(r"[^A-Za-z0-9._-]", "?", text)[:40]


def runner_name(name: object) -> str:
    """The name of a runner, safe to print; its blanks stay ("GitHub Actions 1")."""
    return " ".join(shown(word) for word in str(name or "?").split(" ")[:10])


def sign_in(host: str) -> tuple[str, str]:
    return (f"gh auth login --hostname {host}",
            f"or add the missing rights: gh auth refresh --hostname {host} --scopes repo,workflow")


def first_line(err: str) -> str:
    if "rate limit" in err.lower():  # GitHub's own text names the user ID of the account
        return "GitHub's API rate limit is reached; ask again after its reset"
    lines = ("".join(filter(str.isprintable, line)).strip() for line in err.splitlines())  # no control characters
    return next(filter(None, lines), "gh failed")


def api(host: str, path: str, body: dict | None = None, method: str = "POST") -> tuple[int, dict | list]:
    """(HTTP status, answer) of a GitHub API call: GET, or `method` with a body. Unreachable: no HTTP answer."""
    post = ["--method", method, "--input", "-"] if body is not None else []
    code, out, err = run_gh(["api", "--hostname", host, path, *post], json.dumps(body) if post else None)
    if code == 0:
        return 200, json.loads(out) if out.strip() else {}
    status = re.search(r"HTTP (\d{3})", err)
    if not status or status[1] == "429" or int(status[1]) >= 500 or "rate limit" in err.lower():
        raise Unreachable(first_line(err))
    return int(status[1]), {}


def try_api(host: str, path: str) -> tuple[int, dict | list]:
    """api() that answers (0, {}) when GitHub does not: what was read before this call must not get lost."""
    try:
        return api(host, path)
    except Unreachable:
        return 0, {}


def repository() -> tuple[str, str]:
    """(host, owner/name) of this checkout."""
    code, out, err = run_gh(["repo", "view", "--json", "nameWithOwner,url"])
    if "none of the git remotes" in err:  # "... point to a known GitHub host": gh does not know the host of origin
        host = origin_host()
        raise NeedsPerson(f"the GitHub CLI is not signed in to {host}", f"gh auth login --hostname {host}")
    if "no git remotes found" in err:
        raise NeedsPerson("this checkout has no repository on GitHub yet",
                          "gh repo create <owner>/<name> --private --source . --remote origin --push")
    if "unknown flag" in err:
        raise NeedsPerson("the GitHub CLI is too old", "install the newest gh: https://cli.github.com")
    if NO_ACCESS.search(err) and "rate limit" not in err.lower():
        raise NeedsPerson("the GitHub CLI has no access to the repository of this checkout", *sign_in(origin_host()))
    if code != 0:
        raise Unreachable(first_line(err))
    data = json.loads(out)
    return data["url"].split("/")[2], data["nameWithOwner"]


# ---------- facts ----------

def entries(data: object, key: str) -> list:
    """The list `key` of an answer. A null or missing list is an error: it must not pass for an empty one."""
    found = data.get(key) if isinstance(data, dict) else None
    if not isinstance(found, list):
        raise ValueError(f"GitHub sent an answer without the list {key}")
    return found


def listed(host: str, path: str, key: str, size: int = 100) -> tuple[int, list[dict]]:
    """(200, entries) of a whole list, or another code without entries. size: the most GitHub puts on one page of it."""
    found, page, total = [], 1, 1
    while (page - 1) * size < total:
        code, data = api(host, f"{path}{'&' if '?' in path else '?'}per_page={size}&page={page}")
        if code != 200:
            return code, []
        found += entries(data, key)
        total, page = data.get("total_count", 0), page + 1
    whole = len(found) >= total and (len(found) < size or "total_count" in data)
    return (200, found) if whole else (0, [])  # the list changed while it was read, or its length is not known


def runner_label(host: str, slug: str, org: bool) -> str | None:
    """Value of SDLC_RUNS_ON as the workflows get it: the repository's, else the organization's; "" when it is not set,
    None when this account may not read it."""
    code, data = api(host, f"repos/{slug}/actions/variables/{VARIABLE}")
    if code == 200:
        return str(data.get("value", ""))
    if code != 404:
        return None
    if not org:
        return ""
    code, shared = listed(host, f"repos/{slug}/actions/organization-variables", "variables", 30)
    if code != 200:  # also a 404: an organization always has this list
        return None
    return next((str(v.get("value", "")) for v in shared if v.get("name") == VARIABLE), "")


def local_facts(host: str, slug: str, org: bool) -> dict:
    """The self-hosted runners that may serve the repository, and in `hidden` whose runners this account cannot see."""
    owner, name = slug.split("/")
    code, own = listed(host, f"repos/{slug}/actions/runners", "runners")
    hidden, shared = [] if code == 200 else ["the repository"], []
    if org:
        code, shared = listed(host, f"orgs/{owner}/actions/runners", "runners")
        hidden += [] if code == 200 else ["the organization"]
    if org and code == 200:
        code, groups = listed(host, f"orgs/{owner}/actions/runner-groups?visible_to_repository={name}", "runner_groups")
        if code == 200:  # a runner in a group closed to the repository cannot serve it; None: the answer names no group
            shared = [r for r in shared if r.get("runner_group_id") in (None, *(g["id"] for g in groups))]
        if code != 200 or any(g.get("inherited") for g in groups):  # a group of the enterprise, or not known
            hidden.append("the enterprise")
    code, data = api(host, f"repos/{slug}/actions/permissions/fork-pr-workflows-private-repos")
    record = load(RECORD)
    return {"runners": [*own, *shared], "hidden": hidden, "own": own,
            "shared": None if "the organization" in hidden else shared,  # None: not known
            "forks": data.get("run_workflows_from_fork_pull_requests") if code == 200 else None,  # None: not known
            "tried": record.get("at", "?") if record.get("repo") == slug else ""}  # when a `switch` was tried here


def visible_runners(host: str, slug: str, org: bool) -> dict:
    """local_facts(); without an answer the runners are not known, and what was read before stays."""
    try:
        return local_facts(host, slug, org)
    except Unreachable:
        return {"runners": [], "hidden": ["the repository", *["the organization"] * org]}


def workflow_state(host: str, slug: str) -> str | None:
    """State of the test workflow; "" when it is missing on the default branch, None when GitHub does not say."""
    code, data = try_api(host, f"repos/{slug}/actions/workflows/{WORKFLOW}")
    if code not in (0, 200, 404):
        raise NeedsPerson(f"this account may not read the workflows of {slug} (HTTP {code})", *sign_in(host))
    if code == 200 and not (isinstance(data.get("state"), str) and data["state"]):
        raise ValueError("GitHub sent a workflow without its state")
    return "" if code == 404 else data.get("state")


def never_started(job: dict) -> bool:
    return job.get("conclusion") == "failure" and not job.get("steps")


def refusal(host: str, slug: str, job: dict) -> str | None:
    """Why GitHub did not start a job; "" when it started or the reason is not billing, None when it may not be read."""
    if not never_started(job):
        return ""
    code, notes = api(host, f"repos/{slug}/check-runs/{job['id']}/annotations")
    if code != 200 or not isinstance(notes, list):
        return None
    text = " ".join(str(n.get("message") or "") for n in notes)
    return " ".join(shown(word) for word in text.split()[:50]) if REFUSED.search(text) else ""


def hosted_status(host: str, slug: str, since: str) -> tuple[str, str]:
    """("ok" | "refused" | "unknown" | "unread", detail) of GitHub-hosted runners, from the newest run since `since`
    that shows it. One refused job counts more than those of the same run that ran. unread: a refusal may be hidden."""
    asked = 0
    code, data = api(host, f"repos/{slug}/actions/runs?status=completed&per_page=10&created=%3E%3D{since}")
    if code != 200:
        return "unread", f"this account cannot read the workflow runs (HTTP {code})"
    runs, total = entries(data, "workflow_runs"), data.get("total_count") or 0
    for run in runs:
        if run.get("conclusion") in ("startup_failure", "skipped", "cancelled") or run.get("event") == "dynamic":
            continue  # a workflow file error, no job started, or a run of GitHub itself (Dependabot and Pages are free)
        code, data = api(host, f"repos/{slug}/actions/runs/{run['id']}/jobs?per_page=100")
        if code != 200:
            return "unread", f"this account cannot read the jobs of a recent run (HTTP {code})"
        jobs = entries(data, "jobs")
        for job in filter(never_started, jobs):
            text, asked = refusal(host, slug, job), asked + 1
            if text:
                return "refused", text
            if text is None or asked == MAX_REASONS:
                return "unread", "GitHub did not start jobs lately, and this account can read no billing reason"
        for job in jobs:
            if job.get("steps") and job.get("runner_group_name") == HOSTED_GROUP:
                return "ok", f"job {shown(job['name'])} ran on a GitHub-hosted runner at {job.get('completed_at')}"
    if total > len(runs):
        return "unread", "the newest runs show nothing about hosted jobs, and older runs were not read"
    return "unknown", "no recent job shows whether GitHub starts hosted jobs, and no API tells the minutes left"


def at_work(host: str, slug: str, label: str) -> str:
    """The runner that works on a job of this repository for `label` now, "" when none is seen. Whoever can read the
    repository sees these jobs, also those on runners that this account may not list."""
    with contextlib.suppress(Unreachable, ValueError):  # only evidence: without it the test run decides
        for run in entries(api(host, f"repos/{slug}/actions/runs?status=in_progress&per_page=10")[1], "workflow_runs"):
            if run.get("event") == "dynamic" or WORKFLOW in str(run.get("path")):
                continue  # GitHub's own runs are free, and a test run that hangs must not prove its runner
            for job in entries(api(host, f"repos/{slug}/actions/runs/{run['id']}/jobs?per_page=100")[1], "jobs"):
                asked = [str(name).lower() for name in job.get("labels") or []]
                recent = written(job.get("started_at")) >= hours_ago(JOB_HOURS)
                if job.get("status") == "in_progress" and recent and label.lower() in asked:
                    return runner_name(job.get("runner_name"))
    return ""


def spent_budget(host: str, owner: str, label: str) -> str:
    """Text about a used-up budget of the organization that stops the jobs of `label`: the one of all of Actions or of
    the SKU of a standard runner; "" otherwise or without access."""
    standard = STANDARD.fullmatch(label)
    counted = {"actions", *([SKUS[standard[1].lower()]] if standard else [])}
    try:
        code, data = api(host, f"organizations/{owner}/settings/billing/budgets?per_page=100")
    except Unreachable:  # like an account without access: the runs still show a refusal
        return ""
    for b in entries(data, "budgets") if code == 200 else []:
        products = b.get("budget_product_skus") or [b.get("budget_product_sku")]
        amount, used = b.get("budget_amount") or 0, b.get("consumed_amount") or 0
        if b.get("prevent_further_usage") and b.get("budget_scope") in ("organization", "enterprise") \
                and counted.intersection(products) and used >= amount > 0:
            return f"the Actions budget of {owner} is used up ({used:g} of {amount:g} USD)"
    return ""


def gather(host: str, slug: str, since: str) -> dict:
    """Everything decide() needs, read from GitHub."""
    code, repo = api(host, f"repos/{slug}")
    if code != 200:
        raise NeedsPerson(f"no access to {slug} on {host} (HTTP {code})", *sign_in(host))
    org = repo["owner"]["type"] == "Organization"
    facts = {"host": host, "repo": slug, "public": repo["visibility"] == "public", "org": org,
             "private": repo["visibility"] == "private", "branch": repo["default_branch"],
             "label": runner_label(host, slug, org), "hosted": ["unused", ""]}
    facts["workflow"] = workflow_state(host, slug)
    code, data = try_api(host, f"repos/{slug}/actions/permissions")
    facts["enabled"] = data.get("enabled") if code == 200 else None  # None: not an admin of the repository
    facts["allowed"] = data.get("allowed_actions")
    if facts["label"] is None and (has_hosted(host) or not facts["public"]):  # else no value can be right
        facts["hosted"] = ["unknown", f"this account may not read {VARIABLE}, so the runner is not known"]
    elif facts["label"] and not LABEL.fullmatch(facts["label"]):
        raise NeedsPerson(f"{VARIABLE} is not one runner label: {shown(facts['label'])}", *usable_values(facts))
    elif is_hosted(facts["label"]) and has_hosted(host):
        label = facts["label"] or DEFAULT_LABEL
        try:
            spent = spent_budget(host, slug.split("/")[0], label) if org and not facts["public"] else ""
            facts["hosted"] = ["refused", spent] if spent else list(hosted_status(host, slug, since))
        except (Unreachable, ValueError) as e:  # only evidence: the test run decides without it
            facts["hosted"] = ["unread", f"GitHub did not say whether it starts hosted jobs: {e}"]
    if facts["hosted"][0] in ("unused", "refused"):
        return {**facts, **visible_runners(host, slug, org)}
    return {**facts, "runners": []}


# ---------- decision ----------

def is_hosted(label: str) -> bool:
    return not label or bool(HOSTED_LABEL.match(label))


def has_hosted(host: str) -> bool:
    """GitHub-hosted runners exist on github.com and GHE.com, not on GitHub Enterprise Server."""
    return host == "github.com" or host.endswith(".ghe.com")


def usable_values(f: dict) -> list[str]:
    """What a person runs to give the variable a value this repository may use. The repository's value wins over the
    organization's, so this also helps when the wrong value comes from there."""
    target = f"{f['host']}/{f['repo']}"
    labels = [DEFAULT_LABEL] * has_hosted(f["host"]) + ["self-hosted"] * (not f["public"])
    commands = [f"gh variable set {VARIABLE} --body {label} -R {target}" for label in labels]
    return [*commands[:1], *(f"or: {c}" for c in commands[1:])] or [
        f"make the repository private: https://{target}/settings"]


def label_name(label: str | None) -> str:
    """The label the jobs ask for; None: this account may not read it."""
    return "unknown" if label is None else label or DEFAULT_LABEL


def decision(status: str, facts: dict, reason: str, *fix: str, owner: str = "person", retry: bool = False) -> dict:
    """retry: the evidence is an old run, so a new test run may prove that the block is gone."""
    label = facts.get("label")
    known = label is not None
    hosted = known and is_hosted(label) and facts.get("hosted", [""])[0] != "unused"  # unused: Enterprise Server
    return {"status": status, "runner": "unknown" if not known else "hosted" if hosted else "self-hosted",
            "label": label_name(label), "reason": reason, "fix": list(fix),
            "owner": owner if fix else "", "retry": retry, "facts": facts}


def not_known(e: Exception) -> dict:
    """No decision: GitHub did not answer, or answered something this tool does not expect. Ask again later."""
    detail = str(e) if isinstance(e, Unreachable) else f"{type(e).__name__}: {e}"
    return decision("unknown", {}, f"GitHub cannot be asked: {detail}", "gh auth status")


def carries_local(runner: dict) -> bool:
    return LOCAL in [x["name"].lower() for x in runner.get("labels", [])]  # GitHub ignores the case of a label


def barrier(f: dict) -> str:  # noqa: PLR0911 - one condition per line; what is not known counts as no
    """Why an agent must not let the self-hosted runner take the jobs; "" when it may."""
    if f["label"] is None:
        return f"this account may not read {VARIABLE}"
    if not is_hosted(f["label"]):
        return f"{VARIABLE} already names a self-hosted runner"
    if f.get("tried"):
        return f"the switch of {f['tried']} failed or was undone; a person deletes .sdlc/usage/{RECORD.name} to retry"
    if not f.get("private"):  # internal: readable for a whole enterprise
        return "an agent switches only a private repository, never a public or internal one"
    if f.get("forks") is None:
        return "this account cannot see whether pull requests from forks may start workflows"
    if f["forks"]:
        return "pull requests from forks may start workflows"
    if not any(r["status"] == "online" and carries_local(r) for r in f.get("own") or []):
        return "no self-hosted runner registered for this repository is online"
    if f["org"] and f.get("shared") is None:
        return "this account cannot see whether runners of the organization would take the jobs"
    if any(carries_local(r) for r in f.get("shared") or []):
        return f"a runner of the organization has the label {LOCAL} too and could take the jobs"
    if "the enterprise" in (f.get("hidden") or []):
        return "this account cannot see whether runners of the enterprise would take the jobs"
    return ""


def close_forks(f: dict) -> list[str]:
    page = f"https://{f['host']}/{f['repo']}/settings/actions"
    return [f"switch off 'Run workflows from fork pull requests': {page}"] if f.get("forks") else []


def decide_self_hosted(f: dict, setup: str) -> dict:
    """Only a self-hosted runner can take the jobs: one that carries the label has to be online. Blocked, or ready
    because the runner is busy, only when every list was read; else the test run decides."""
    label = (f["label"] or DEFAULT_LABEL).lower()  # GitHub compares labels without regard to case
    if f["public"]:
        return decision("blocked", f, "a self-hosted runner must not serve a public repository", *usable_values(f))
    if f.get("forks"):
        return decision("blocked", f, "pull requests from forks may start jobs on the self-hosted runner",
                        *close_forks(f))
    serving = [r for r in f["runners"] if label in [x["name"].lower() for x in r.get("labels", [])]]
    online = [r["name"] for r in serving if r["status"] == "online"]
    busy = [r["name"] for r in serving if r["status"] == "online" and r.get("busy")]
    if busy and not f.get("hidden") and not f.get("failed"):  # hidden: its group may be closed to the repository
        return decision("ready", f, f"the self-hosted runner {shown(busy[0])} works on a job now")
    if online:
        return decision("confirm", f, f"the self-hosted runner {shown(online[0])} is online")
    if f.get("hidden"):
        return decision("confirm", f, f"no online runner with the label {label} is visible, and this account cannot "
                        f"list the self-hosted runners of {' and '.join(f['hidden'])}")
    if serving:
        return decision("blocked", f, f"the self-hosted runner {shown(serving[0]['name'])} is offline",
                        f"{setup.split(' -Repo')[0]} -KeepAliveOnly")
    register = setup if label in ("self-hosted", DEFAULT_LABEL) else f"{setup} -Labels '{DEFAULT_LABEL},{label}'"
    options = [register]
    if f["runners"]:  # setup-runner.ps1 leaves the labels of a registered runner as they are
        place = f["repo"] if f.get("own") or not f["org"] else f"organizations/{f['repo'].split('/')[0]}"
        page = f"https://{f['host']}/{place}/settings/actions/runners"
        options = [f"add the label {label} to a runner: {page}", f"or, on a machine without a runner: {register}"]
    if f["org"] and has_hosted(f["host"]) and label != LOCAL:  # a larger GitHub-hosted runner: its name is its label
        return decision("confirm", {**f, "options": options}, f"no self-hosted runner has the label {label}; the test "
                        "run shows whether a larger GitHub-hosted runner has it")
    return decision("blocked", f, f"no self-hosted runner has the label {label}", *options)


def decide(f: dict) -> dict:
    """Which runner takes the jobs, or what a person has to do first. status: ready (it is busy) | confirm (usable)
    | blocked."""
    owner, name = f["repo"].split("/")
    setup = f".\\sdlc\\actions-runner\\setup-runner.ps1 -GhHost {f['host']} -Org {owner} -Repo {name}"
    use_local = f"gh variable set {VARIABLE} --body self-hosted -R {f['host']}/{f['repo']}"
    billing = f"https://{f['host']}/" + (f"organizations/{owner}/settings/billing" if f["org"] else "settings/billing")
    settings = f"https://{f['host']}/{f['repo']}/settings/actions"
    if f["enabled"] is False:
        return decision("blocked", f, "GitHub Actions is switched off for the repository", settings)
    if f.get("allowed") == "local_only" and has_hosted(f["host"]):  # elsewhere the test run decides
        return decision("blocked", f, "only actions of the repository's owner may run, not actions/checkout", settings)
    if f["workflow"] == "":
        return decision("blocked", f, f"{WORKFLOW} is missing on the branch {f['branch']}",
                        f"merge .github/workflows/{WORKFLOW} to {f['branch']}", owner="agent")
    if f["workflow"] not in ("active", None):  # a merge does not enable it
        return decision("blocked", f, f"{WORKFLOW} is disabled ({f['workflow']})",
                        f"gh workflow enable {WORKFLOW} -R {f['host']}/{f['repo']}")
    status, detail = f["hosted"]
    if status == "unused":
        return decide_self_hosted(f, setup)
    if status != "refused":
        free = "standard GitHub-hosted runners are free for a public repository"
        return decision("confirm", f, free if f["public"] and f["label"] is not None else detail)
    reason = f"GitHub does not start {'hosted ' if is_hosted(f['label'] or '') else ''}jobs: {detail}"
    why = barrier(f)
    if not why:
        return decision("blocked", f, reason, SWITCH, owner="agent", retry=True)
    reason += f"; an agent may not switch the runner: {why}"
    if f["public"] or not is_hosted(f["label"] or ""):  # refused on the self-hosted runner too: only billing helps
        return decision("blocked", f, reason, billing, retry=True)
    online = any(r["status"] == "online" for r in f["runners"] or [])
    return decision("blocked", f, reason, *close_forks(f), *([] if online else [setup]), use_local,
                    f"or restore the hosted runners: {billing}", retry=True)


# ---------- the test run ----------

def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def hours_ago(hours: float) -> str:
    return stamp(utcnow() - dt.timedelta(hours=hours))


def oldest() -> str:
    """Runs before this time do not count."""
    try:
        hours = float(os.environ.get("SDLC_CI_PREFLIGHT_HOURS") or MAX_AGE_HOURS)
    except ValueError:
        hours = MAX_AGE_HOURS
    return hours_ago(hours if 0 <= hours <= MAX_HOURS else MAX_AGE_HOURS)


def written(at: object) -> str:
    """A time in the form of stamp(), which GitHub uses too; "" for anything else, which is before every time."""
    return at if isinstance(at, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", at) else ""


def still_counts(at: object, since: str) -> bool:
    """The time of a saved result: after `since` and not in the future."""
    return since < written(at) <= stamp(utcnow())


def newest_run(host: str, path: str) -> int:
    runs = entries(api(host, f"{path}/runs?event=workflow_dispatch&per_page=1")[1], "workflow_runs")
    return runs[0]["id"] if runs else 0


def dispatch(host: str, slug: str, branch: str) -> int:
    """Start the test workflow and return the ID of its run."""
    path = f"repos/{slug}/actions/workflows/{WORKFLOW}"
    before = newest_run(host, path)  # run IDs grow, so no clock is compared with GitHub's
    if left() < 2 * RESERVE:
        raise Unreachable("the answers take too long to start a test run")
    code, data = api(host, f"{path}/dispatches", {"ref": branch, "return_run_details": True})
    if code == 422:  # an older GitHub Enterprise Server does not know return_run_details
        code, data = api(host, f"{path}/dispatches", {"ref": branch})
    if code != 200:
        raise NeedsPerson(f"GitHub did not start {WORKFLOW} (HTTP {code})", f"https://{host}/{slug}/actions")
    if load(RESULT).get("conclusion") == "success":  # a newer run exists now: the old one is no proof any more
        RESULT.write_text("{}", encoding="utf-8")  # Windows does not delete a file that another process has open
    run_id = data.get("workflow_run_id") or 0
    while run_id <= before:
        if left() <= RESERVE:
            raise Unreachable(f"GitHub lists no new run of {WORKFLOW}")
        time.sleep(5)
        with contextlib.suppress(Unreachable, ValueError):  # the run is started: ask again
            run_id = newest_run(host, path)
    return run_id


def watch(host: str, slug: str, run_id: int) -> dict:
    """The finished run. A run that is not finished when the time is up, or when the person stops this command, is
    cancelled; its conclusion then says how far it came."""
    path, run = f"repos/{slug}/actions/runs/{run_id}", {}
    try:
        while run.get("status") != "completed" and (not run or left() > RESERVE):
            if run:
                time.sleep(10)
            with contextlib.suppress(Unreachable):  # a short network failure: ask again
                run = api(host, path)[1]
            run = run or {"status": "queued"}
    finally:
        if run.get("status") != "completed":
            for _ in range(2):  # a run that stays in the queue would take the runner later
                with contextlib.suppress(Unreachable):
                    api(host, f"{path}/cancel", {})
                    break
    if run["status"] == "completed":
        return run
    return {**run, "conclusion": "timeout" if run["status"] == "in_progress" else "never started"}


# ---------- commands ----------

def check() -> dict:
    """The decision; ready when a green test run on the same label still counts, or while a runner is at work."""
    saved = load(RESULT)
    green = saved.get("conclusion") == "success" and still_counts(saved.get("at"), oldest())
    try:
        host, slug = repository()
        green = green and saved.get("repo") == slug
        facts = gather(host, slug, saved["at"] if green else oldest())
        same = saved.get("repo") == slug and saved.get("label") == label_name(facts["label"])
        failed = same and saved.get("conclusion") in FAILED  # then only a test run is a proof, whatever the setting is
        facts["failed"] = failed and still_counts(saved.get("at"), hours_ago(MAX_AGE_HOURS))
        green = green and same and facts["hosted"][0] != "unread"  # unread: a newer refusal may be there
        found = decide(facts)
        needed = found["status"] == "confirm" and not green and not facts["failed"]
        runner = at_work(host, slug, found["label"]) if needed else ""
    except NeedsPerson as e:
        return decision("blocked", {}, *e.args)
    except Exception as e:  # noqa: BLE001 - an unexpected answer is "not known", not a crash with exit code 1
        # any other error: GitHub did answer, so nothing is proven
        if green and isinstance(e, Unreachable) and is_remote(str(saved.get("url"))):
            return decision("ready", saved, f"GitHub is not reachable ({e}); the run of {saved['at']} still counts")
        return not_known(e)
    if runner:
        return {**found, "status": "ready", "reason": f"the runner {runner} works on a job of this repository now"}
    if found["status"] == "confirm" and green:
        name = runner_name(saved.get("runner"))
        return {**found, "status": "ready", "reason": f"the test run of {saved['at']} was green on {name}"}
    return found


def confirm(timeout: float = CONFIRM_SECONDS, found: dict | None = None) -> dict:
    """Prove the decision with one test run, everything within `timeout` seconds. Status ready, blocked, or unknown."""
    return bounded(timeout, lambda: prove(found or check()))


def bounded(timeout: float, step: Callable[[], dict]) -> dict:
    """The result of `step`, with one deadline for all its gh calls."""
    global _end  # noqa: PLW0603 - one deadline for every gh call below
    _end = time.monotonic() + timeout
    try:
        return attempt(step)
    finally:
        _end = None


def attempt(step: Callable[[], dict]) -> dict:
    try:
        return step()
    except NeedsPerson as e:
        return decision("blocked", {}, *e.args)
    except Exception as e:  # noqa: BLE001 - as in check
        return not_known(e)


def prove(found: dict) -> dict:
    """The test run and what it says. A refusal seen in an old run (retry) is tried again, because a person may have
    restored the budget since then."""
    f = found["facts"]
    if (found["status"] == "blocked" and not found["retry"]) or "host" not in f:  # no host: no answer from GitHub
        return found
    host, slug = f["host"], f["repo"]
    run_id = dispatch(host, slug, f["branch"])
    run = watch(host, slug, run_id)
    job = (api(host, f"repos/{slug}/actions/runs/{run_id}/jobs")[1].get("jobs") or [{}])[0]
    why = refusal(host, slug, job)
    hung = run["conclusion"] == "timeout" and "" < written(job.get("started_at")) < hours_ago(TEST_MINUTES / 60)
    saved = {"repo": slug, "label": found["label"], "conclusion": "hung" if hung else run["conclusion"],
             "at": stamp(utcnow()), "runner": runner_name(job.get("runner_name")),
             "url": f"https://{host}/{slug}/actions/runs/{run_id}"}
    if saved["conclusion"] not in UNPROVEN:  # else a failed run before this one still counts
        RESULT.parent.mkdir(parents=True, exist_ok=True)
        RESULT.write_text(json.dumps(saved, indent=1), encoding="utf-8")
    if saved["conclusion"] == "success":
        return decision("ready", f, f"the test run was green on {saved['runner']}: {saved['url']}")
    if why:  # the newest evidence: check now names the billing reason and the way to the other runner
        return decide({**f, "hosted": ["refused", why], **visible_runners(host, slug, f["org"])})
    return not_green(found, saved["conclusion"], saved["url"])


def not_green(found: dict, conclusion: str, url: str) -> dict:
    """The decision after a test run that did not succeed, without a refusal: ready while a runner is at work and only
    had no time, blocked when a repeat cannot help, else unknown: ask again, which autopilot does only a few times."""
    f, reason = found["facts"], f"the test run ended with: {conclusion}"
    if conclusion in UNPROVEN and not f.get("failed") and (runner := at_work(f["host"], f["repo"], found["label"])):
        return decision("ready", f, f"{reason}; the runner {runner} works on a job of this repository")
    look, options = [], f.get("options", []) if conclusion == "never started" else []  # no runner has the label
    if found["runner"] == "self-hosted":
        owner, name = f["repo"].split("/")
        look = [f".\\sdlc\\actions-runner\\check-runner.ps1 -Org {owner} -Repo {name} -SkipRunnerTest"]
        now = decide({**f, **visible_runners(f["host"], f["repo"], f["org"])})
        if now["status"] == "blocked" or (now["status"] == "ready" and conclusion == "never started"):
            return {**now, "fix": [*now["fix"], url]} if now["fix"] else now
        reason += f"; {now['reason']}"  # ready: after another end the runner may be busy with this very test run
    again = conclusion in (*UNPROVEN, *FAILED) and not options
    return decision("unknown" if again else "blocked", f, reason, url, *look, *options)


def ensure() -> dict:
    """check, and the test run when one is needed: what autopilot asks before a round."""
    found = check()
    return found if found["status"] == "ready" else confirm(found=found)


def own_value(host: str, slug: str) -> str | None:
    """SDLC_RUNS_ON of the repository itself; None when it is not set there."""
    code, data = api(host, f"repos/{slug}/actions/variables/{VARIABLE}")
    if code not in (200, 404):
        raise NeedsPerson(f"this account may not read {VARIABLE} (HTTP {code})", f"gh variable list -R {host}/{slug}")
    return str(data["value"]) if code == 200 else None


def after_change(step: Callable[[], object]) -> None:
    """A local step after the change was sent to GitHub: when it fails, the result must still name the change."""
    try:
        step()
    except OSError as e:
        print(f"note: a local file could not be written after the change of {VARIABLE}: {e}", file=sys.stderr)


def set_value(host: str, slug: str, before: str | None, value: str | None, why: str) -> None:
    """Change SDLC_RUNS_ON of the repository (None: not set) and log it. Returns only when GitHub confirmed it."""
    path, body = f"repos/{slug}/actions/variables", {"name": VARIABLE, "value": value}
    change = f"{before or 'not set'} -> {value or 'not set'}"
    try:
        if value is None:
            code, _ = api(host, f"{path}/{VARIABLE}", {}, "DELETE")
        elif before is None:
            code, _ = api(host, path, body)
        else:
            code, _ = api(host, f"{path}/{VARIABLE}", body, "PATCH")
    except (Unreachable, ValueError) as e:  # ValueError: an answer that is no JSON, for example the page of a proxy
        after_change(lambda: emit_event("note", note=f"{VARIABLE} of {slug}: {change}, asked for, "
                                                     f"not confirmed ({why})"))
        raise Unreachable(f"no answer to the change of {VARIABLE} ({change}), so GitHub may have made it; "
                          f"the next check shows the value that counts ({e})") from e
    if code != 200:
        command = f"delete {VARIABLE}" if value is None else f"set {VARIABLE} --body {value}"
        raise NeedsPerson(f"GitHub did not change {VARIABLE} (HTTP {code})", f"gh variable {command} -R {host}/{slug}")
    after_change(lambda: emit_event("note", note=f"{VARIABLE} of {slug}: {change} ({why})"))


def switch() -> dict:
    """Let the self-hosted runner take the jobs when a new test run shows that GitHub still refuses them and nothing
    in barrier() speaks against it; then prove that runner. When that run fails, the variable stays: GitHub would
    refuse the jobs anyway, and the result names what a person has to look at. barrier() refuses while a record of
    this repository exists, so the value from before is never overwritten and a refused change is not tried again. Only
    a record with `changed` says that the value on GitHub comes from here."""
    found = ensure_now()
    f = found["facts"]
    if found["fix"] != [SWITCH]:
        return found
    host, slug, why = f["host"], f["repo"], f["hosted"][1]
    before = own_value(host, slug)
    label = runner_label(host, slug, f["org"]) if before is None else before  # the organization's value may be new too
    if label is None or not is_hosted(label):  # a person or another session was faster: keep its record
        return ensure_now()
    record = {"repo": slug, "before": before, "at": stamp(utcnow()), "why": why}
    RECORD.write_text(json.dumps(record, indent=1), encoding="utf-8")
    set_value(host, slug, before, LOCAL, why)
    after_change(lambda: RECORD.write_text(json.dumps({**record, "changed": True}, indent=1), encoding="utf-8"))
    return prove_change(LOCAL)


def switch_back() -> dict:
    """Undo `switch`: the value from before, then the test run. Refused when the variable is not what `switch` set."""
    host, slug = repository()
    record = load(RECORD)
    before = record.get("before")
    ours = record.get("changed") and record.get("repo") == slug and is_hosted(before or "")
    if not ours or own_value(host, slug) != LOCAL:
        raise NeedsPerson(f"{VARIABLE} was not set by `switch`, so a person decides about it",
                          f"gh variable delete {VARIABLE} -R {host}/{slug}")
    set_value(host, slug, LOCAL, before, "back to the runners of GitHub")
    after_change(RECORD.unlink)
    return prove_change(before)


def prove_change(value: str | None) -> dict:
    """The test run after the variable was changed to `value`; also without a result it says what changed."""
    found = attempt(ensure_now)
    if "host" in found["facts"]:
        return found
    changed = f"{VARIABLE} is now {value or 'not set'}"
    return decision(found["status"], {"label": value or ""}, f"{changed}; {found['reason']}", *found["fix"])


def ensure_now() -> dict:
    """ensure() within the deadline that already runs."""
    found = check()
    return found if found["status"] == "ready" else prove(found)


def show(d: dict) -> None:
    print(f"CI preflight: {d['status'].upper()} ({d['runner']} runner, label {d['label']}): {d['reason']}")
    for line in d["fix"]:
        print(f"  {d['owner']}: {line}")
    if d["status"] == "confirm" or (d["retry"] and d["fix"] != [SWITCH]):
        print("  then: python sdlc/tools/ci_preflight.py confirm")
    if d["label"] == LOCAL and (record := load(RECORD)).get("changed"):
        print(f"  note: switched to this runner on {record['at']} ({record['why']}); when GitHub starts jobs again: "
              f"{SWITCH} --back")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("check")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("confirm")
    sp.add_argument("--timeout", type=float, default=CONFIRM_SECONDS, help="seconds for all of it (default 480)")
    sp.set_defaults(json=False)
    sp = sub.add_parser("switch")
    sp.add_argument("--back", action="store_true", help="the value from before the switch")
    sp.set_defaults(json=False)
    args = p.parse_args()
    if args.cmd == "switch":
        found = bounded(CONFIRM_SECONDS, switch_back if args.back else switch)
    else:
        found = check() if args.cmd == "check" else confirm(args.timeout)
    print(json.dumps(found, indent=1)) if args.json else show(found)  # escaped: runner names come from outside
    sys.exit(EXIT[found["status"]])


if __name__ == "__main__":
    main()
