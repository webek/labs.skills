"""Questions for people (Q-### decisions, discovery interview) with draft answers handed to the agents."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..common import author, settings, tool
from ..config import Settings

router = APIRouter(prefix="/api/questions", tags=["questions"])


class Draft(BaseModel):
    answer: str = Field(min_length=1, max_length=5000)
    notes: str = Field(default="", max_length=10_000)


def hand_over(s: Settings) -> dict:
    q = tool(s.root, "questions")
    emit = tool(s.root, "events").emit_event
    return q.submit(s.root, author(s.root), emitter=emit)


@router.get("")
def list_questions(s: Settings = Depends(settings)) -> dict:
    return tool(s.root, "questions").summary(s.root)


@router.put("/{qid}/draft")
def save_draft(qid: str, draft: Draft, auto_submit: bool = False, s: Settings = Depends(settings)) -> dict:
    """Save one answer. With auto_submit, the answers are handed over once no open question is left unanswered."""
    q = tool(s.root, "questions")
    try:
        q.answer(s.root, qid, draft.answer, draft.notes, author(s.root))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    submitted = None
    if auto_submit and q.summary(s.root)["counts"]["unanswered"] == 0:
        submitted = hand_over(s)
    return {"saved": qid.upper(), "submitted": submitted}


@router.delete("/{qid}/draft")
def discard_draft(qid: str, s: Settings = Depends(settings)) -> dict:
    tool(s.root, "questions").discard(s.root, qid)
    return {"discarded": qid.upper()}


@router.post("/submit")
def submit(s: Settings = Depends(settings)) -> dict:
    result = hand_over(s)
    if not result["ids"]:
        raise HTTPException(400, "no draft answers to hand over")
    return result
