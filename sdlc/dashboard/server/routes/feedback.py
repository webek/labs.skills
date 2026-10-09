"""Mockup feedback FB-### pinned on prototype screens (sdlc-ux-mockups skill)."""
from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..common import author, header_attrs, run_tool, sections, settings, slugify, title_of, today, tool
from ..config import Settings

router = APIRouter(prefix="/api", tags=["feedback"])
STATUSES = ("open", "in-progress", "fixed", "rejected", "closed")
FB_FILE = re.compile(r"^(FB-\d{3})")


class NewFeedback(BaseModel):
    screen: str = Field(min_length=1, max_length=300)
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100)
    comment: str = Field(min_length=3, max_length=10_000)
    title: str = Field(default="", max_length=120)
    covers: list[str] = Field(default_factory=list)


class FeedbackChange(BaseModel):
    status: Literal["open", "in-progress", "fixed", "rejected", "closed"] | None = None
    reply: str = Field(default="", max_length=10_000)


def feedback_dir(root: Path) -> Path:
    return root / "docs" / "04-ux" / "feedback"


def screens(s: Settings) -> list[dict]:
    base = s.prototype_dir
    out = []
    for path in sorted(base.rglob("*.htm*")) if base.is_dir() else []:
        text = path.read_text(encoding="utf-8", errors="ignore")
        title = re.search(r"<title>(.*?)</title>", text, re.S | re.I)
        out.append({"path": f"prototype/{path.relative_to(base).as_posix()}",
                    "title": html.unescape(title[1].strip()) if title else path.stem,
                    "ucs": sorted(set(re.findall(r"data-uc=\"(UC-\d{3})\"", text)))})
    return out


def parse(root: Path, path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    attrs, parts = header_attrs(text), sections(text)
    anchor = [float(v) for v in re.findall(r"[\d.]+", attrs.get("Anchor", ""))[:2]] or [50.0, 50.0]
    title = title_of(text, path.stem)
    return {"id": FB_FILE.match(path.name)[1], "title": re.sub(r"^FB-\d{3}\s*[—:-]*\s*", "", title),
            "screen": attrs.get("Screen", ""), "x": anchor[0], "y": anchor[-1],
            "covers": re.findall(r"\b[A-Z]+-\d{3,4}\b", attrs.get("Covers", "")),
            "status": attrs.get("Status", "open").split()[0] if attrs.get("Status") else "open",
            "author": attrs.get("Author", ""), "created": attrs.get("Created", ""),
            "comment": parts.get("Comment", ""), "resolution": parts.get("Resolution", ""),
            "file": path.relative_to(root).as_posix()}


def find(root: Path, fb_id: str) -> Path:
    if not re.fullmatch(r"FB-\d{3}", fb_id):
        raise HTTPException(400, "invalid feedback ID")
    match = next(iter(sorted(feedback_dir(root).glob(f"{fb_id}-*.md"))), None)
    if match is None:
        raise HTTPException(404, f"{fb_id} not found")
    return match


@router.get("/feedback")
def list_feedback(s: Settings = Depends(settings)) -> dict:
    folder = feedback_dir(s.root)
    items = [parse(s.root, p) for p in sorted(folder.glob("FB-*.md")) if FB_FILE.match(p.name)]
    return {"items": items, "screens": screens(s), "prototype_url": s.proto_origins[0] + "/",
            "statuses": list(STATUSES)}


@router.post("/feedback")
def create_feedback(fb: NewFeedback, s: Settings = Depends(settings)) -> dict:
    known = {sc["path"]: sc for sc in screens(s)}
    if fb.screen not in known:
        raise HTTPException(400, "unknown prototype screen")
    covers = [c.strip().upper() for c in fb.covers if c.strip()] or known[fb.screen]["ucs"]
    if any(not re.fullmatch(r"[A-Z]+-\d{3,4}", c) for c in covers):
        raise HTTPException(400, "covers must be factory IDs such as UC-007")
    fb_id = run_tool(s.root, "state.py", "next-id", "FB").splitlines()[-1].strip()
    title = (fb.title or fb.comment.splitlines()[0])[:80].strip()
    who = author(s.root)
    path = feedback_dir(s.root) / f"{fb_id}-{slugify(title)}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"# {fb_id} — {title}\n\n- Screen: {fb.screen}\n- Anchor: {fb.x:.1f}%, {fb.y:.1f}%\n"
        f"- Covers: {', '.join(covers)}\n- Status: open\n- Author: {who}\n- Created: {today()}\n\n"
        f"## Comment\n\n{fb.comment.strip()}\n\n## Resolution\n\n", encoding="utf-8")
    tool(s.root, "events").emit_event("feedback.created", ids=[fb_id, *covers], by=who, platform="dashboard",
                                      note=title)
    return {"id": fb_id, "file": path.relative_to(s.root).as_posix()}


@router.patch("/feedback/{fb_id}")
def change_feedback(fb_id: str, change: FeedbackChange, s: Settings = Depends(settings)) -> dict:
    path = find(s.root, fb_id)
    text = path.read_text(encoding="utf-8")
    who = author(s.root)
    if change.status:
        text = re.sub(r"^(\s*-\s+Status:).*$", rf"\g<1> {change.status}", text, count=1, flags=re.M)
    if change.reply.strip():
        reply = "\n".join(f"> {line}" for line in change.reply.strip().splitlines())
        entry = f"> **{who}** ({today()}):\n{reply}\n\n"
        text = text.replace("## Resolution", entry + "## Resolution", 1) if "## Resolution" in text \
            else text.rstrip() + "\n\n" + entry
    if not change.status and not change.reply.strip():
        raise HTTPException(400, "nothing to change")
    path.write_text(text, encoding="utf-8")
    tool(s.root, "events").emit_event("feedback.updated", ids=[fb_id], by=who, platform="dashboard",
                                      note=change.status or "reply")
    return parse(s.root, path)
