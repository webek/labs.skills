#!/usr/bin/env python3
"""Can CI run for this repository, and on which runner? Asked before the factory starts work (stdlib and gh).

  ci_preflight.py check [--json]    exit 1 blocked (somebody has to act first), 3 usable, not proven by a test run,
                                    4 not known (GitHub did not answer)

GitHub-hosted runners are used while the variable SDLC_RUNS_ON is not set and GitHub starts jobs on them; otherwise
the self-hosted runner whose label the variable names (sdlc/standards/self-hosted-runner.md). The tool changes no
setting: registering a runner and setting the variable are human actions, so it prints their commands. Whether hosted
minutes are left is not in any API for every account, and the tool says so when it cannot know.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import TREE  # noqa: E402

VARIABLE = "SDLC_RUNS_ON"
HOSTED_LABEL = re.compile(r"(?:ubuntu|macos|windows)-")
EXIT = {"ready": 0, "blocked": 1, "confirm": 3, "unknown": 4}
CALL_SECONDS = 30  # one gh call


class Unreachable(Exception):
    """No answer from GitHub: offline, a server error, or a rate limit."""


class NeedsPerson(Exception):
    """Something a person has to set up first: the reason, then the commands."""


def origin_host() -> str:
    """Host in the address of the remote origin, for the commands a person gets."""
    try:
        p = subprocess.run(["git", "remote", "get-url", "origin"], cwd=TREE, capture_output=True, text=True,
                           timeout=CALL_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "<host>"
    host = re.match(r"(?:\w+://)?(?:[^@/]+@)?([\w.-]+)[:/]", p.stdout)
    return host[1] if host else "<host>"


def run_gh(args: list[str], stdin: str | None = None) -> tuple[int, str, str]:
    try:
        p = subprocess.run(["gh", *args], input=stdin, cwd=TREE, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=CALL_SECONDS, check=False)
    except OSError as e:
        raise NeedsPerson(f"the GitHub CLI does not start: {e}", "install gh: https://cli.github.com",
                          "gh auth login") from e
    except subprocess.TimeoutExpired:
        return 124, "", "gh did not answer in time"
    if p.returncode == 4:  # gh's exit code for "not signed in"
        raise NeedsPerson("the GitHub CLI is not signed in", f"gh auth login --hostname {origin_host()}")
    return p.returncode, p.stdout, p.stderr


def first_line(err: str) -> str:
    return err.strip().splitlines()[0] if err.strip() else "gh failed"


def api(host: str, path: str, body: dict | None = None) -> tuple[int, dict | list]:
    """(HTTP status, answer) of a GitHub API call: GET, or POST with a body. Unreachable: no HTTP answer."""
    post = ["--method", "POST", "--input", "-"] if body is not None else []
    code, out, err = run_gh(["api", "--hostname", host, path, *post], json.dumps(body) if post else None)
    if code == 0:
        return 200, json.loads(out) if out.strip() else {}
    status = re.search(r"HTTP (\d{3})", err)
    if not status or int(status[1]) >= 500 or "rate limit" in err.lower():
        raise Unreachable(first_line(err))
    return int(status[1]), {}


def repository() -> tuple[str, str]:
    """(host, owner/name) of this checkout."""
    code, out, err = run_gh(["repo", "view", "--json", "nameWithOwner,url"])
    if "none of the git remotes" in err:  # "... point to a known GitHub host": gh does not know the host of origin
        host = origin_host()
        raise NeedsPerson(f"the GitHub CLI is not signed in to {host}", f"gh auth login --hostname {host}")
    if "no git remotes found" in err:
        raise NeedsPerson("this checkout has no repository on GitHub yet",
                          "gh repo create <owner>/<name> --private --source . --remote origin --push")
    if code != 0:
        raise Unreachable(first_line(err))
    data = json.loads(out)
    return data["url"].split("/")[2], data["nameWithOwner"]


# ---------- facts ----------

def runner_label(host: str, slug: str) -> str | None:
    """Value of SDLC_RUNS_ON: the repository's, else the organization's; "" when it is not set, None when this account
    may not read it."""
    code, data = api(host, f"repos/{slug}/actions/variables/{VARIABLE}")
    if code == 200:
        return str(data.get("value", "")).strip()
    if code != 404:
        return None
    code, data = api(host, f"repos/{slug}/actions/organization-variables?per_page=100")
    if code not in (200, 404, 422):  # 422: a user's repository
        return None
    shared = data.get("variables", []) if code == 200 else []
    return next((str(v.get("value", "")).strip() for v in shared if v.get("name") == VARIABLE), "")


def runners(host: str, slug: str) -> list[dict] | None:
    """Self-hosted runners of the repository and its organization; None when neither list may be read."""
    scopes = (f"repos/{slug}", f"orgs/{slug.split('/')[0]}")
    answers = [api(host, f"{scope}/actions/runners?per_page=100") for scope in scopes]
    read = [data for code, data in answers if code == 200]
    return [r for data in read for r in data.get("runners", [])] if read else None


def gather(host: str, slug: str) -> dict:
    """Everything decide() needs, read from GitHub."""
    code, repo = api(host, f"repos/{slug}")
    if code != 200:
        raise NeedsPerson(f"no access to {slug} on {host} (HTTP {code})", f"gh auth login --hostname {host}",
                          f"or add the missing rights: gh auth refresh --hostname {host} --scopes repo,workflow")
    org = repo["owner"]["type"] == "Organization"
    facts = {"host": host, "repo": slug, "public": repo["visibility"] == "public", "org": org,
             "label": runner_label(host, slug), "hosted": ["unused", ""]}
    code, data = api(host, f"repos/{slug}/actions/permissions")
    facts["enabled"] = data.get("enabled") if code == 200 else None  # None: not an admin of the repository
    if facts["label"] is None:
        facts["hosted"] = ["unknown", f"this account may not read {VARIABLE}, so the runner is not known"]
    elif is_hosted(facts["label"]):
        facts["hosted"] = ["unknown", "whether GitHub-hosted minutes are left is not known"]
    facts["runners"] = runners(host, slug) if facts["hosted"][0] in ("unused", "refused") else []
    return facts


# ---------- decision ----------

def is_hosted(label: str) -> bool:
    return not label or bool(HOSTED_LABEL.match(label))


def decision(status: str, facts: dict, reason: str, *fix: str, owner: str = "person", retry: bool = False) -> dict:
    """retry: the evidence is an old run, so a new test run may prove that the block is gone."""
    label = facts.get("label")
    known = label is not None
    return {"status": status, "runner": "unknown" if not known else "hosted" if is_hosted(label) else "self-hosted",
            "label": (label or "ubuntu-latest") if known else "unknown", "reason": reason, "fix": list(fix),
            "owner": owner if fix else "", "retry": retry, "facts": facts}


def not_known(e: Exception) -> dict:
    """No decision: GitHub did not answer, or answered something this tool does not expect. Ask again later."""
    detail = str(e) if isinstance(e, Unreachable) else f"{type(e).__name__}: {e}"
    return decision("unknown", {}, f"GitHub cannot be asked: {detail}", "gh auth status")


def decide_self_hosted(f: dict, setup: str) -> dict:
    """The variable names a label of a self-hosted runner: one that carries it has to be online."""
    if f["public"]:
        return decision("blocked", f, "a self-hosted runner must not serve a public repository",
                        f"gh variable delete {VARIABLE} -R {f['host']}/{f['repo']}")
    if f["runners"] is None:
        return decision("confirm", f, "this account may not list the self-hosted runners")
    serving = [r for r in f["runners"] if f["label"] in [x["name"] for x in r.get("labels", [])]]
    online = [r["name"] for r in serving if r["status"] == "online"]
    if online:
        return decision("confirm", f, f"the self-hosted runner {online[0]} is online")
    if serving:
        return decision("blocked", f, f"the self-hosted runner {serving[0]['name']} is offline",
                        f"{setup.split(' -Repo')[0]} -KeepAliveOnly")
    labels = "" if f["label"] == "self-hosted" else f" -Labels ubuntu-latest,{f['label']}"
    return decision("blocked", f, f"no self-hosted runner has the label {f['label']}", setup + labels)


def decide(f: dict) -> dict:
    """Which runner takes the jobs, or what a person has to do first. status: confirm (usable) | blocked."""
    owner, name = f["repo"].split("/")
    setup = f".\\sdlc\\actions-runner\\setup-runner.ps1 -GhHost {f['host']} -Org {owner} -Repo {name}"
    use_local = f"gh variable set {VARIABLE} --body self-hosted -R {f['host']}/{f['repo']}"
    billing = f"https://{f['host']}/" + (f"organizations/{owner}/settings/billing" if f["org"] else "settings/billing")
    if f["enabled"] is False:
        return decision("blocked", f, "GitHub Actions is switched off for the repository",
                        f"https://{f['host']}/{f['repo']}/settings/actions")
    status, detail = f["hosted"]
    if status == "unused":
        return decide_self_hosted(f, setup)
    if status != "refused":
        free = "standard GitHub-hosted runners are free for a public repository"
        return decision("confirm", f, free if f["public"] and f["label"] is not None else detail)
    reason = f"GitHub does not start hosted jobs: {detail}"
    if f["public"]:
        return decision("blocked", f, reason, billing, retry=True)
    online = any(r["status"] == "online" for r in f["runners"] or [])
    return decision("blocked", f, reason, *([] if online else [setup]), use_local,
                    f"or restore the hosted runners: {billing}", retry=True)


# ---------- commands ----------

def check() -> dict:
    try:
        host, slug = repository()
        return decide(gather(host, slug))
    except NeedsPerson as e:
        return decision("blocked", {}, *e.args)
    except Exception as e:  # noqa: BLE001 - an unexpected answer is "not known", not a crash with exit code 1
        return not_known(e)


def show(d: dict) -> None:
    print(f"CI preflight: {d['status'].upper()} ({d['runner']} runner, label {d['label']}): {d['reason']}")
    for line in d["fix"]:
        print(f"  {d['owner']}: {line}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("check")
    sp.add_argument("--json", action="store_true")
    args = p.parse_args()
    found = check()
    print(json.dumps(found, ensure_ascii=False, indent=1)) if args.json else show(found)
    sys.exit(EXIT[found["status"]])


if __name__ == "__main__":
    main()
