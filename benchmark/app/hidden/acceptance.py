"""Hidden acceptance suite for the TeamBoard brief (black-box over HTTP, stdlib only).

The agents never see this file: `e2e.py` removes `benchmark/` from the workspace it gives them. `e2e.py score`
starts the application with `run dev` and APP_TEST_CLOCK=1, then calls `run_suite(api, keycloak)`. Tokens come from
Keycloak (realm `teamboard`, client `teamboard-tests`, direct access grant) for the development users of the brief.
Every test creates its own project with a random key, so one failure does not cascade into others.
"""
from __future__ import annotations

import datetime as dt
import json
import random
import string
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

TESTS: list[tuple[str, str, int, Callable]] = []
USERS = ("admin1", "manager1", "manager2", "member1", "member2", "member3")
PASSWORD = "Passw0rd!"  # development realm accounts from the brief, not a secret
_TODAY = dt.datetime.now(dt.timezone.utc).date()  # work logs are dated on real days: the brief leaves future dates open
DAY0, DAY1, DAY2 = ((_TODAY - dt.timedelta(days=n)).isoformat() for n in (2, 1, 0))


def items(data) -> list:
    """A list answer, bare or paged as {"items": [...]}; the brief allows both for lists inside a task."""
    return data["items"] if isinstance(data, dict) else data


def test(category: str, weight: int = 1, clock: bool = False):
    def register(fn):
        def with_clock_reset(c):
            try:
                fn(c)
            finally:  # a failed test must not leave the application clock in 2031 for the tests after it
                c.call("DELETE", "/test/clock")
        TESTS.append((fn.__name__, category, weight, with_clock_reset if clock else fn))
        return fn
    return register


class Fail(AssertionError):
    pass


class Ctx:
    def __init__(self, api: str, keycloak: str) -> None:
        self.api, self.keycloak = api.rstrip("/"), keycloak.rstrip("/")
        self.tokens: dict[str, str] = {}

    def token(self, user: str) -> str:
        if user not in self.tokens:
            body = urllib.parse.urlencode({"grant_type": "password", "client_id": "teamboard-tests",
                                           "username": user, "password": PASSWORD}).encode()
            url = f"{self.keycloak}/realms/teamboard/protocol/openid-connect/token"
            with urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=20) as r:
                self.tokens[user] = json.load(r)["access_token"]
        return self.tokens[user]

    def call(self, method: str, path: str, user: str | None = None, body=None, token: str | None = None,
             retried: bool = False):
        headers = {"Accept": "application/json"}
        if user or token:
            headers["Authorization"] = "Bearer " + (token or self.token(user))
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        req = urllib.request.Request(self.api + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw, status = r.read(), r.status
        except urllib.error.HTTPError as e:
            raw, status = e.read(), e.code
        if status == 401 and user and not token and not retried:  # Keycloak tokens live 5 minutes by default
            self.tokens.pop(user, None)
            return self.call(method, path, user, body, retried=True)
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, raw.decode("utf-8", "replace")[:200]

    def ok(self, method: str, path: str, user: str, body=None, status: int | tuple = (200, 201, 204)):
        got, data = self.call(method, path, user, body)
        want = status if isinstance(status, tuple) else (status,)
        if got not in want:
            raise Fail(f"{method} {path} as {user}: expected {want}, got {got} {str(data)[:160]}")
        return data

    def err(self, method: str, path: str, user: str | None, status: int, code: str, body=None):
        got, data = self.call(method, path, user, body)
        found = data.get("error") if isinstance(data, dict) else None
        if got != status or found != code:
            raise Fail(f"{method} {path} as {user}: expected {status} {code}, got {got} {str(data)[:160]}")

    # ---- fixtures
    def project(self, owner: str = "manager1", members: tuple = ()) -> dict:
        key = "T" + "".join(random.choices(string.ascii_uppercase + string.digits, k=7))
        p = self.ok("POST", "/api/projects", owner, {"key": key, "name": "Bench " + key}, 201)
        for m in members:
            self.ok("PUT", f"/api/projects/{p['id']}/members/{m}", owner)
        return p

    def task(self, p: dict, user: str = "manager1", **fields) -> dict:
        return self.ok("POST", f"/api/projects/{p['id']}/tasks", user, {"title": "Task", **fields}, 201)

    def statuses(self, p: dict, user: str = "manager1") -> dict:
        wf = self.ok("GET", f"/api/projects/{p['id']}/workflow", user)
        return {s["name"]: s["id"] for s in wf["statuses"]}

    def move(self, t: dict, status_id: str, user: str = "manager1", **extra):
        return self.call("POST", f"/api/tasks/{t['id']}/move", user, {"statusId": status_id, **extra})

    def walk(self, t: dict, st: dict, *names: str, user: str = "manager1") -> None:
        for n in names:
            got, data = self.move(t, st[n], user)
            if got not in (200, 204):
                raise Fail(f"move to {n}: {got} {str(data)[:120]}")

    def clock(self, now: str) -> None:
        self._clock("PUT", {"now": now})

    def _clock(self, method: str, body=None, path: str = "/test/clock") -> None:
        got, data = self.call(method, path, None, body)
        if got != 204:
            raise Fail(f"{method} {path}: expected 204, got {got} {str(data)[:120]}")

    def tick(self) -> None:
        self._clock("POST", None, "/test/tick")


def eq(got, want, what: str) -> None:
    if isinstance(want, float) or isinstance(got, float):
        if got is None or abs(float(got) - float(want)) > 0.005:
            raise Fail(f"{what}: expected {want}, got {got}")
    elif got != want:
        raise Fail(f"{what}: expected {want!r}, got {got!r}")


# ---------------------------------------------------------------- auth

@test("auth", 2)
def health_is_public(c: Ctx):
    got, data = c.call("GET", "/api/health")
    eq(got, 200, "status"); eq(data.get("status"), "ok", "body")


@test("auth", 3)
def no_token_is_401(c: Ctx):
    c.err("GET", "/api/projects", None, 401, "UNAUTHORIZED")
    got, _ = c.call("GET", "/api/me", token="not-a-jwt")
    eq(got, 401, "garbage token")


@test("auth", 3)
def forged_token_is_401(c: Ctx):
    head, payload, sig = c.token("member1").split(".")
    got, _ = c.call("GET", "/api/me", token=f"{head}.{payload}.{sig[:-4]}AAAA")
    eq(got, 401, "tampered signature")


@test("auth", 2)
def me_reports_roles(c: Ctx):
    me = c.ok("GET", "/api/me", "manager1")
    eq(me["username"], "manager1", "username")
    if "manager" not in me["roles"]:
        raise Fail(f"roles: {me['roles']}")


@test("auth", 3)
def member_cannot_create_project(c: Ctx):
    c.err("POST", "/api/projects", "member1", 403, "FORBIDDEN", {"key": "NOPE1", "name": "x"})


@test("auth", 4)
def non_member_gets_404_not_403(c: Ctx):
    p = c.project()
    t = c.task(p)
    c.err("GET", f"/api/projects/{p['id']}", "member1", 404, "NOT_FOUND")
    c.err("GET", f"/api/tasks/{t['id']}", "manager2", 404, "NOT_FOUND")
    c.err("POST", f"/api/tasks/{t['id']}/comments", "member1", 404, "NOT_FOUND", {"text": "hi"})
    c.ok("GET", f"/api/projects/{p['id']}", "admin1", status=200)


@test("auth", 3)
def member_cannot_manage(c: Ctx):
    p = c.project(members=("member1",))
    c.err("POST", f"/api/projects/{p['id']}/archive", "member1", 403, "FORBIDDEN")
    c.err("PUT", f"/api/projects/{p['id']}/members/member2", "member1", 403, "FORBIDDEN")
    c.err("GET", f"/api/projects/{p['id']}/report/md", "member1", 403, "FORBIDDEN")


# ---------------------------------------------------------------- projects

@test("projects", 2)
def create_and_list(c: Ctx):
    p = c.project()
    ids = [x["id"] for x in c.ok("GET", "/api/projects?pageSize=200", "manager1")["items"]]
    if p["id"] not in ids:
        raise Fail("created project missing from the creator's list")
    ids = [x["id"] for x in c.ok("GET", "/api/projects?pageSize=200", "manager2")["items"]]
    if p["id"] in ids:
        raise Fail("project listed for a non-member")


@test("projects", 2)
def key_rules(c: Ctx):
    p = c.project()
    c.err("POST", "/api/projects", "manager1", 409, "DUPLICATE_KEY", {"key": p["key"], "name": "again"})
    c.err("POST", "/api/projects", "manager1", 400, "VALIDATION_ERROR", {"key": "lower", "name": "x"})
    c.err("POST", "/api/projects", "manager1", 400, "VALIDATION_ERROR", {"key": "TOOLONGKEY12", "name": "x"})


@test("projects", 3)
def optimistic_version(c: Ctx):
    p = c.project()
    v = c.ok("GET", f"/api/projects/{p['id']}", "manager1")["version"]
    c.ok("PATCH", f"/api/projects/{p['id']}", "manager1", {"name": "Renamed", "version": v}, 200)
    c.err("PATCH", f"/api/projects/{p['id']}", "manager1", 409, "VERSION_CONFLICT", {"name": "Stale", "version": v})
    eq(c.ok("GET", f"/api/projects/{p['id']}", "manager1")["name"], "Renamed", "name")


@test("projects", 4)
def archived_is_read_only(c: Ctx):
    p = c.project(members=("member1",))
    t = c.task(p)
    c.ok("POST", f"/api/projects/{p['id']}/archive", "manager1")
    c.err("POST", f"/api/projects/{p['id']}/tasks", "member1", 409, "PROJECT_ARCHIVED", {"title": "x"})
    c.err("POST", f"/api/tasks/{t['id']}/comments", "member1", 409, "PROJECT_ARCHIVED", {"text": "x"})
    c.ok("GET", f"/api/tasks/{t['id']}", "member1", status=200)
    c.ok("POST", f"/api/projects/{p['id']}/unarchive", "manager1")
    c.task(p, "member1")


@test("projects", 3)
def removing_member_unassigns(c: Ctx):
    p = c.project(members=("member1",))
    t = c.task(p, assignee="member1")
    c.ok("DELETE", f"/api/projects/{p['id']}/members/member1", "manager1")
    eq(c.ok("GET", f"/api/tasks/{t['id']}", "manager1")["assignee"], None, "assignee")
    c.err("GET", f"/api/tasks/{t['id']}", "member1", 404, "NOT_FOUND")


# ---------------------------------------------------------------- workflow and board

@test("workflow", 2)
def default_workflow(c: Ctx):
    p = c.project()
    wf = c.ok("GET", f"/api/projects/{p['id']}/workflow", "manager1")
    eq([s["name"] for s in sorted(wf["statuses"], key=lambda s: s["order"])],
       ["Backlog", "To Do", "In Progress", "Review", "Done"], "statuses")
    limits = {s["name"]: s["wipLimit"] for s in wf["statuses"]}
    eq(limits["In Progress"], 5, "WIP In Progress"); eq(limits["Review"], 3, "WIP Review")


@test("workflow", 4)
def transitions_enforced(c: Ctx):
    p = c.project()
    st, t = c.statuses(p), c.task(p)
    eq(t["statusId"], st["Backlog"], "initial status")
    got, data = c.move(t, st["In Progress"])
    if got != 409 or data.get("error") != "TRANSITION_NOT_ALLOWED":
        raise Fail(f"Backlog -> In Progress: {got} {data}")
    c.walk(t, st, "To Do", "In Progress", "Review", "Done", "Backlog")
    hist = items(c.ok("GET", f"/api/tasks/{t['id']}/history", "manager1"))
    eq(len(hist), 5, "history entries"); eq(hist[0]["to"], st["To Do"], "first move")


@test("workflow", 4)
def wip_limit_and_admin_force(c: Ctx):
    p = c.project(members=("admin1",))
    st = c.statuses(p)
    tasks = [c.task(p) for _ in range(6)]
    for t in tasks[:5]:
        c.walk(t, st, "To Do", "In Progress")
    c.walk(tasks[5], st, "To Do")
    got, data = c.move(tasks[5], st["In Progress"])
    if got != 409 or data.get("error") != "WIP_LIMIT_REACHED":
        raise Fail(f"sixth task into In Progress: {got} {data}")
    got, data = c.move(tasks[5], st["In Progress"], "admin1", force=True)
    if got not in (200, 204):
        raise Fail(f"admin force: {got} {data}")
    got, data = c.move(tasks[0], st["Done"], "manager1", force=True)
    if got == 200 or got == 204:
        raise Fail("a manager used force")


@test("workflow", 4)
def custom_workflow(c: Ctx):
    p = c.project()
    wf = c.ok("GET", f"/api/projects/{p['id']}/workflow", "manager1")
    st = {s["name"]: s["id"] for s in wf["statuses"]}
    t = c.task(p)
    c.walk(t, st, "To Do")
    keep = [s for s in wf["statuses"] if s["name"] != "To Do"]
    c.err("PUT", f"/api/projects/{p['id']}/workflow", "manager1", 409, "STATUS_IN_USE",
          {"statuses": keep, "transitions": [x for x in wf["transitions"] if st["To Do"] not in (x["from"], x["to"])]})
    no_done = [s for s in wf["statuses"] if s["category"] != "done"]
    c.err("PUT", f"/api/projects/{p['id']}/workflow", "manager1", 409, "LAST_STATUS",
          {"statuses": no_done, "transitions": []})
    wf["transitions"].append({"from": st["To Do"], "to": st["Done"]})
    c.ok("PUT", f"/api/projects/{p['id']}/workflow", "manager1",
         {"statuses": wf["statuses"], "transitions": wf["transitions"]}, (200, 204))
    c.walk(t, st, "Done")


@test("workflow", 3)
def board_columns(c: Ctx):
    p = c.project()
    st = c.statuses(p)
    a, b = c.task(p, title="A"), c.task(p, title="B")
    c.walk(a, st, "To Do")
    board = c.ok("GET", f"/api/projects/{p['id']}/board", "manager1")
    cols = {col["status"]["name"]: [t["id"] for t in col["tasks"]] for col in board["columns"]}
    eq(list(cols), ["Backlog", "To Do", "In Progress", "Review", "Done"], "column order")
    eq(cols["To Do"], [a["id"]], "To Do"); eq(cols["Backlog"], [b["id"]], "Backlog")


# ---------------------------------------------------------------- tasks, MD, comments

@test("tasks", 3)
def numbering_and_assignee(c: Ctx):
    p = c.project(members=("member1",))
    t1, t2 = c.task(p), c.task(p, "member1", assignee="member1", priority="urgent")
    eq(t1["number"], f"{p['key']}-1", "first number"); eq(t2["number"], f"{p['key']}-2", "second number")
    c.err("POST", f"/api/projects/{p['id']}/tasks", "manager1", 409, "NOT_A_MEMBER",
          {"title": "x", "assignee": "member3"})
    c.err("POST", f"/api/projects/{p['id']}/tasks", "manager1", 400, "VALIDATION_ERROR",
          {"title": "x", "priority": "whenever"})
    c.err("POST", f"/api/projects/{p['id']}/tasks", "manager1", 400, "VALIDATION_ERROR", {"title": ""})


@test("tasks", 2)
def filter_and_paging(c: Ctx):
    p = c.project(members=("member1",))
    for i in range(5):
        c.task(p, title=f"alpha {i}", assignee="member1" if i < 2 else None)
    page = c.ok("GET", f"/api/projects/{p['id']}/tasks?assignee=member1", "manager1")
    eq(page["total"], 2, "assignee filter")
    page = c.ok("GET", f"/api/projects/{p['id']}/tasks?page=2&pageSize=2", "manager1")
    eq(page["total"], 5, "total"); eq(len(page["items"]), 2, "page size")


@test("md", 4)
def worklogs_and_remaining(c: Ctx):
    p = c.project(members=("member1",))
    t = c.task(p, estimateMd=2.5)
    c.ok("POST", f"/api/tasks/{t['id']}/worklogs", "member1", {"md": 0.75, "date": DAY0}, 201)
    w = c.ok("POST", f"/api/tasks/{t['id']}/worklogs", "member1", {"md": 0.5, "date": DAY1}, 201)
    got = c.ok("GET", f"/api/tasks/{t['id']}", "manager1")
    eq(got["loggedMd"], 1.25, "loggedMd"); eq(got["remainingMd"], 1.25, "remainingMd")
    c.err("POST", f"/api/tasks/{t['id']}/worklogs", "member1", 400, "VALIDATION_ERROR", {"md": 3.5, "date": DAY1})
    c.err("POST", f"/api/tasks/{t['id']}/worklogs", "member1", 400, "VALIDATION_ERROR", {"md": 0, "date": DAY1})
    c.ok("POST", f"/api/tasks/{t['id']}/worklogs", "member1", {"md": 3, "date": DAY2}, 201)
    eq(c.ok("GET", f"/api/tasks/{t['id']}", "manager1")["remainingMd"], 0, "remaining never negative")
    c.ok("DELETE", f"/api/worklogs/{w['id']}", "manager1")
    eq(c.ok("GET", f"/api/tasks/{t['id']}", "manager1")["loggedMd"], 3.75, "after delete")


@test("md", 4)
def md_report(c: Ctx):
    p = c.project(members=("member1", "member2"))
    st = c.statuses(p)
    a, b, d = c.task(p, estimateMd=3), c.task(p, estimateMd=1.5), c.task(p)
    c.ok("POST", f"/api/tasks/{a['id']}/worklogs", "member1", {"md": 1, "date": DAY0}, 201)
    c.ok("POST", f"/api/tasks/{b['id']}/worklogs", "member2", {"md": 0.25, "date": DAY0}, 201)
    c.ok("POST", f"/api/tasks/{d['id']}/worklogs", "member2", {"md": 0.5, "date": DAY0}, 201)
    c.walk(b, st, "To Do", "In Progress", "Review", "Done")
    r = c.ok("GET", f"/api/projects/{p['id']}/report/md", "manager1")
    eq(r["estimateMd"], 4.5, "estimate"); eq(r["loggedMd"], 1.75, "logged")
    eq(r["remainingMd"], 2, "remaining (done task counts 0)")
    by_user = {u["username"]: u["loggedMd"] for u in r["byUser"]}
    eq(by_user.get("member2"), 0.75, "member2 logged")


@test("comments", 3)
def comment_ownership(c: Ctx):
    p = c.project(members=("member1", "member2"))
    t = c.task(p)
    cm = c.ok("POST", f"/api/tasks/{t['id']}/comments", "member1", {"text": "first"}, 201)
    c.err("PATCH", f"/api/comments/{cm['id']}", "member2", 403, "FORBIDDEN", {"text": "hijack"})
    c.ok("PATCH", f"/api/comments/{cm['id']}", "member1", {"text": "edited"}, 200)
    lst = items(c.ok("GET", f"/api/tasks/{t['id']}/comments", "member2"))
    eq(lst[0]["text"], "edited", "text")
    if not lst[0].get("editedAt"):
        raise Fail("editedAt missing after an edit")
    c.err("POST", f"/api/tasks/{t['id']}/comments", "member1", 400, "VALIDATION_ERROR", {"text": "x" * 4001})
    c.err("DELETE", f"/api/comments/{cm['id']}", "member2", 403, "FORBIDDEN")
    c.ok("DELETE", f"/api/comments/{cm['id']}", "manager1")


# ---------------------------------------------------------------- reminders and notifications (test clock)

def unread(c: Ctx, user: str, kind: str, task_id: str) -> list:
    data = items(c.ok("GET", "/api/notifications?unread=true&pageSize=200", user))
    return [n for n in data if n["type"] == kind and n.get("taskId") == task_id]


@test("reminders", 5, clock=True)
def reminder_fires_once(c: Ctx):
    p = c.project(members=("member1",))
    t = c.task(p)
    c.clock("2031-03-10T08:00:00Z")
    c.err("POST", f"/api/tasks/{t['id']}/reminders", "member1", 400, "VALIDATION_ERROR", {"at": "2031-03-10T07:00:00Z"})
    c.ok("POST", f"/api/tasks/{t['id']}/reminders", "member1", {"at": "2031-03-10T09:00:00Z", "note": "ping"}, 201)
    c.clock("2031-03-10T08:59:59Z"); c.tick()
    eq(len(unread(c, "member1", "reminder", t["id"])), 0, "before the time")
    c.clock("2031-03-10T09:00:00Z"); c.tick(); c.tick()
    got = unread(c, "member1", "reminder", t["id"])
    eq(len(got), 1, "exactly one notification")
    eq(len(unread(c, "manager1", "reminder", t["id"])), 0, "only for the owner")
    c.ok("POST", f"/api/notifications/{got[0]['id']}/read", "member1")
    eq(len(unread(c, "member1", "reminder", t["id"])), 0, "after read")


@test("reminders", 4, clock=True)
def due_soon_once(c: Ctx):
    p = c.project(members=("member1",))
    c.clock("2031-04-01T08:00:00Z")
    t = c.task(p, assignee="member1", dueDate="2031-04-03")
    c.tick()
    eq(len(unread(c, "member1", "due-soon", t["id"])), 0, "more than 24 h before the end of the due date")
    c.clock("2031-04-03T00:30:00Z"); c.tick(); c.tick()
    eq(len(unread(c, "member1", "due-soon", t["id"])), 1, "one due-soon notification")


@test("reminders", 2)
def assigned_notification(c: Ctx):
    p = c.project(members=("member2",))
    t = c.task(p)
    v = c.ok("GET", f"/api/tasks/{t['id']}", "manager1")["version"]
    c.ok("PATCH", f"/api/tasks/{t['id']}", "manager1", {"assignee": "member2", "version": v}, 200)
    eq(len(unread(c, "member2", "assigned", t["id"])), 1, "assigned notification")


@test("reminders", 2)
def test_clock_routes_answer_204(c: Ctx):
    c._clock("PUT", {"now": "2031-05-01T00:00:00Z"}); c._clock("DELETE")


# ---------------------------------------------------------------- runner

def run_suite(api: str, keycloak: str) -> dict:
    c = Ctx(api, keycloak)
    results = []
    try:
        for u in USERS:  # a user is known to the application after their first request
            c.ok("GET", "/api/me", u, status=200)
        setup = None
    except Exception as e:  # noqa: BLE001 - every failure of the fixture is one reported reason
        setup = f"{type(e).__name__}: {e}"[:300]
    for name, category, weight, fn in TESTS:
        if setup and name not in ("health_is_public", "no_token_is_401"):
            results.append({"name": name, "category": category, "weight": weight, "passed": False,
                            "detail": "setup failed: " + setup})
            continue
        try:
            fn(c)
            results.append({"name": name, "category": category, "weight": weight, "passed": True, "detail": ""})
        except Exception as e:  # noqa: BLE001
            results.append({"name": name, "category": category, "weight": weight, "passed": False,
                            "detail": f"{type(e).__name__}: {e}"[:300]})
    total = sum(r["weight"] for r in results)
    got = sum(r["weight"] for r in results if r["passed"])
    cats: dict[str, list[int]] = {}
    for r in results:
        cats.setdefault(r["category"], [0, 0])
        cats[r["category"]][0] += r["weight"] if r["passed"] else 0
        cats[r["category"]][1] += r["weight"]
    return {"tests": results, "passed": sum(r["passed"] for r in results), "total": len(results),
            "score_pct": round(100 * got / total, 1) if total else 0.0,
            "by_category": {k: round(100 * a / b, 1) for k, (a, b) in cats.items()}, "setup_error": setup}
