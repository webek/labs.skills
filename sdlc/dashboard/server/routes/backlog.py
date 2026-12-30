"""Task board: reads Backlog.md task files, writes through the Backlog.md CLI (sdlc/standards/backlog.md)."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..common import author, sections, settings, tool
from ..config import Settings

router = APIRouter(prefix="/api/backlog", tags=["backlog"])
TASK_ID = re.compile(r"^[A-Za-z]+-\d+(?:\.\d+)?$")
CHECK = re.compile(r"^- \[(?P<done>[ xX])\] (?:#\d+ )?(?P<text>.*)$")


class NewTask(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=20_000)
    covers: list[str] = Field(default_factory=list)
    phase: str
    role: str
    priority: Literal["Critical", "High", "Medium", "Low"] = "Medium"
    type: str = "feature"
    acceptance: list[str] = Field(default_factory=list, max_length=30)


class TaskChange(BaseModel):
    status: str | None = None
    priority: Literal["Critical", "High", "Medium", "Low"] | None = None
    add_labels: list[str] = Field(default_factory=list)
    remove_labels: list[str] = Field(default_factory=list)
    ordinal: int | None = Field(default=None, ge=0)
    comment: str | None = Field(default=None, max_length=10_000)


def cli_argv() -> list[str] | None:
    """Backlog.md CLI as an argument list; npm .cmd shims are bypassed so no cmd.exe parses user text."""
    exe = shutil.which("backlog")
    if not exe:
        return None
    if exe.lower().endswith((".cmd", ".bat")):
        script = Path(exe).parent / "node_modules" / "backlog.md" / "cli.js"
        node = shutil.which("node")
        return [node, str(script)] if node and script.exists() else None
    return [exe]


def cli(root: Path, *args: str) -> str:
    argv = cli_argv()
    if argv is None:
        raise HTTPException(503, "Backlog.md CLI not found; install it: npm i -g backlog.md")
    p = subprocess.run([*argv, *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=False)
    if p.returncode != 0:
        raise HTTPException(400, (p.stderr or p.stdout).strip()[-500:] or "backlog command failed")
    return p.stdout


def frontmatter(text: str) -> dict:
    meta: dict = {}
    if not text.startswith("---"):
        return meta
    key = None
    for line in text.split("\n---", 2)[0].splitlines()[1:]:
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item and key:
            meta.setdefault(key, []).append(item[1].strip().strip("'\""))
            continue
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if not m:
            continue
        key, raw = m[1], m[2].strip()
        if raw.startswith("[") and raw.endswith("]"):
            meta[key] = [v.strip().strip("'\"") for v in raw[1:-1].split(",") if v.strip()]
        elif raw:
            meta[key] = raw.strip("'\"")
    return meta


def checklist(body: str) -> dict:
    items = [m for m in (CHECK.match(line.strip()) for line in body.splitlines()) if m]
    return {"done": sum(1 for m in items if m["done"] != " "), "total": len(items),
            "items": [{"text": m["text"], "done": m["done"] != " "} for m in items]}


def read_tasks(root: Path) -> list[dict]:
    tasks = []
    for folder in ("tasks", "completed"):
        for path in sorted((root / "backlog" / folder).glob("*.md")):
            text = path.read_text(encoding="utf-8-sig")  # an editor may have put a byte order mark first
            meta, parts = frontmatter(text), sections(text)
            if "id" not in meta:
                continue
            description = re.sub(r"<!--.*?-->", "", parts.get("Description", ""), flags=re.S).strip()
            covers = re.search(r"Covers:\s*(.*)", description)
            tasks.append({
                "id": meta["id"].upper(), "title": meta.get("title", path.stem),
                "status": "Done" if folder == "completed" else meta.get("status", "To Do"),
                "priority": str(meta.get("priority", "")).capitalize(), "type": meta.get("type", ""),
                "labels": meta.get("labels", []), "assignees": meta.get("assignee", []),
                "milestone": meta.get("milestone", ""), "dependencies": meta.get("dependencies", []),
                "ordinal": int(meta["ordinal"]) if str(meta.get("ordinal", "")).isdigit() else None,
                "created": meta.get("created_date", ""), "updated": meta.get("updated_date", ""),
                "description": description,
                "covers": re.findall(r"\b[A-Z]+-\d{3,4}\b", covers[1]) if covers else [],
                "acceptance": checklist(parts.get("Acceptance Criteria", "")),
                "dod": checklist(parts.get("Definition of Done", "")),
                "file": path.relative_to(root).as_posix()})
    return tasks


def milestones(root: Path) -> list[dict]:
    out = []
    for path in sorted((root / "backlog" / "milestones").glob("*.md")):
        meta = frontmatter(path.read_text(encoding="utf-8"))
        if "id" in meta:
            out.append({"id": meta["id"], "title": meta.get("title", path.stem)})
    return out


@router.get("")
def get_backlog(s: Settings = Depends(settings)) -> dict:
    setup = tool(s.root, "backlog_setup")
    config = setup.read_config() if setup.CONFIG.exists() else {}
    return {"tasks": read_tasks(s.root), "milestones": milestones(s.root), "cli": cli_argv() is not None,
            "statuses": config.get("statuses") or setup.STATUSES, "priorities": setup.PRIORITIES,
            "types": config.get("types") or setup.TYPES, "labels": config.get("labels") or setup.LABELS,
            "phases": setup.PHASES, "roles": setup.ROLES, "configured": setup.CONFIG.exists()}


@router.post("/tasks")
def create_task(task: NewTask, s: Settings = Depends(settings)) -> dict:
    setup = tool(s.root, "backlog_setup")
    if task.phase not in setup.PHASES or task.role not in setup.ROLES:
        raise HTTPException(400, "unknown phase or role")
    covers = [c.strip().upper() for c in task.covers if c.strip()]
    if any(not re.fullmatch(r"[A-Z]+-\d{3,4}", c) for c in covers):
        raise HTTPException(400, "covers must be factory IDs such as UC-007")
    description = (f"Covers: {', '.join(covers)}\n\n" if covers else "") + task.description.strip()
    title = task.title.strip().lstrip("-").strip()
    if len(title) < 3:
        raise HTTPException(400, "title too short")
    args = ["task", "create", title, "--priority", task.priority.lower(), "--type", task.type,
            "-l", f"phase:{task.phase},role:{task.role},source:human", "--plain"]
    if description:
        args += ["-d", description]
    if task.phase != "intake":
        args += ["-m", setup.milestone_title(task.phase)]
    for criterion in task.acceptance:
        if criterion.strip():
            args += ["--ac", criterion.strip()]
    out = cli(s.root, *args)
    created = re.search(r"\b(TASK-\d+(?:\.\d+)?)\b", out, re.I)
    task_id = created[1].upper() if created else ""
    tool(s.root, "events").emit_event("task.created", task=task_id, ids=covers, by=author(s.root),
                                      phase=task.phase, platform="dashboard", note=task.title[:200])
    return {"id": task_id}


@router.patch("/tasks/{task_id}")
def change_task(task_id: str, change: TaskChange, s: Settings = Depends(settings)) -> dict:
    if not TASK_ID.match(task_id):
        raise HTTPException(400, "invalid task ID")
    setup = tool(s.root, "backlog_setup")
    statuses = (setup.read_config().get("statuses") if setup.CONFIG.exists() else None) or setup.STATUSES
    args = ["task", "edit", task_id, "--plain"]
    if change.status:
        if change.status not in statuses:
            raise HTTPException(400, f"status must be one of {', '.join(statuses)}")
        args += ["-s", change.status]
    if change.priority:
        args += ["--priority", change.priority.lower()]
    if change.add_labels:
        args += ["--add-label", ",".join(change.add_labels)]
    if change.remove_labels:
        args += ["--remove-label", ",".join(change.remove_labels)]
    if change.ordinal is not None:
        args += ["--ordinal", str(change.ordinal)]
    if change.comment and change.comment.strip():
        args += ["--comment", change.comment.strip(), "--comment-author", author(s.root)]
    if len(args) == 4:
        raise HTTPException(400, "nothing to change")
    cli(s.root, *args)
    tool(s.root, "events").emit_event("task.updated", task=task_id.upper(), by=author(s.root), platform="dashboard",
                                      note=change.status or "")
    return {"id": task_id.upper()}
