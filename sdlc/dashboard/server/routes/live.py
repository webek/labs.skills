"""Live view: harness sessions working now (presence), the preferred harness, and harness runs (.sdlc/runs/)."""
from __future__ import annotations

import os
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..common import read_json, settings, tool
from ..config import Settings

router = APIRouter(prefix="/api", tags=["live"])
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
MAX_LOG_CHUNK = 64 * 1024
FINISHED = ("ok", "error", "limit", "timeout", "killed")


class Preferred(BaseModel):
    harness: str | None = Field(default=None, max_length=40)


def pid_alive(pid: object) -> bool:
    """True while the process runs. On Windows os.kill(pid, 0) would terminate it, so ask the kernel instead."""
    try:
        pid = int(pid)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes  # noqa: PLC0415
        kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def runs_dir(root: Path) -> Path:
    return root / ".sdlc" / "runs"


def normalize_run(record: dict) -> dict:
    """A running record whose process is gone counts as killed."""
    if record.get("status") == "running" and record.get("pid") and not pid_alive(record["pid"]):
        record = {**record, "status": "killed", "stale": True}
    return record


def load_run(root: Path, run_id: str) -> dict | None:
    if not RUN_ID.match(run_id):
        return None
    data = read_json(runs_dir(root) / f"{run_id}.json")
    if not isinstance(data, dict) or data.get("kind") == "capture":  # run_capture.py records are not harness runs
        return None
    return normalize_run({**data, "id": data.get("id") or run_id})


def list_runs(root: Path) -> list[dict]:
    """Run records, newest start first."""
    folder = runs_dir(root)
    if not folder.is_dir():
        return []
    out = []
    for path in folder.glob("*.json"):
        record = load_run(root, path.stem)
        if record:
            out.append(record)
    return sorted(out, key=lambda r: str(r.get("start") or ""), reverse=True)


def presence_data(root: Path) -> tuple[list[dict], str | None]:
    try:
        presence = tool(root, "presence")
        return presence.active(), presence.preferred()
    except HTTPException:
        return [], None


@router.get("/live")
def get_live(s: Settings = Depends(settings)) -> dict:
    sessions, preferred = presence_data(s.root)
    runs = list_runs(s.root)
    return {"presence": sessions, "preferred": preferred,
            "runs": [r for r in runs if r.get("status") == "running"],
            "recent_runs": [r for r in runs if r.get("status") != "running"][:20],
            "events": tool(s.root, "events").read_events()[-50:]}


@router.get("/runs")
def get_runs(limit: int = 50, s: Settings = Depends(settings)) -> list[dict]:
    return list_runs(s.root)[:max(1, min(limit, 500))]


@router.get("/runs/{run_id}")
def get_run(run_id: str, s: Settings = Depends(settings)) -> dict:
    record = load_run(s.root, run_id)
    if record is None:
        raise HTTPException(404, f"no run {run_id}")
    return record


def utf8_cut(data: bytes) -> bytes:
    """data without a multi-byte character cut at its end, so the next chunk starts on a character boundary."""
    for back in range(1, min(4, len(data)) + 1):
        byte = data[-back]
        if byte & 0xC0 == 0x80:
            continue
        if byte & 0x80 == 0:
            return data
        need = 2 if byte & 0xE0 == 0xC0 else 3 if byte & 0xF0 == 0xE0 else 4
        return data if back >= need else data[:-back]
    return data


@router.get("/runs/{run_id}/log")
def get_run_log(run_id: str, offset: int = 0, s: Settings = Depends(settings)) -> dict:
    record = load_run(s.root, run_id)
    if record is None:
        raise HTTPException(404, f"no run {run_id}")
    path = runs_dir(s.root) / f"{run_id}.log"
    offset = max(0, offset)
    data = b""
    size = 0
    try:
        with path.open("rb") as f:
            size = f.seek(0, os.SEEK_END)
            if offset > size:
                offset = 0
            f.seek(offset)
            data = f.read(MAX_LOG_CHUNK)
    except OSError:
        pass
    if offset + len(data) < size:
        data = utf8_cut(data)
    new_offset = offset + len(data)
    finished = record.get("status") in FINISHED
    return {"offset": new_offset, "text": data.decode("utf-8", errors="replace"),
            "done": finished and new_offset >= size}


@router.post("/presence/preferred")
def post_preferred(body: Preferred, s: Settings = Depends(settings)) -> dict:
    presence = tool(s.root, "presence")
    try:
        value = presence.set_preferred(body.harness or None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except OSError as e:  # in use, changed at the same moment, no access, or the disk is full: the page shows the reason
        raise HTTPException(503, f"active.json was not saved: {e.strerror or e}") from e
    return {"preferred": value}
