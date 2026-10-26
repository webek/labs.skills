"""Token usage per session, agent role, and model; account limits; harnesses and model policy.

Sources: sdlc/tools/usage.py (Claude Code and Codex transcripts, status line), autopilot.py (harness
availability), models.py (sdlc/models.json), handoff.py (last handoff between harnesses).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..common import read_json, settings, tool
from ..config import Settings

router = APIRouter(prefix="/api/usage", tags=["usage"])


def harnesses(s: Settings) -> list[dict]:
    try:
        pilot = tool(s.root, "autopilot")
        return pilot.overview(pilot.load_config(), pilot.load_state())
    except Exception:  # noqa: BLE001 - no harness config in older projects
        return []


def policy(s: Settings) -> dict | None:
    try:
        models = tool(s.root, "models")
        data = models.load()
    except Exception:  # noqa: BLE001
        return None
    roles = sorted(set(data["roles"]) | set(models.agent_names()))
    return {"tiers": {t: {"use": v.get("use", ""), **{p: v.get(p) for p in models.PLATFORMS}}
                      for t, v in data["tiers"].items()},
            "roles": [{"role": r, "tier": models.tier_of(r, data),
                       **{p: models.for_role(r, p, data=data) for p in models.PLATFORMS}} for r in roles]}


@router.get("")
def get_usage(days: int = 7, s: Settings = Depends(settings)) -> dict:
    """Transcripts live outside the repository (~/.claude, ~/.codex), so the UI polls this endpoint."""
    data = tool(s.root, "usage").report(s.root, max(1, min(days, 90)))
    data["autopilot"] = read_json(s.root / ".sdlc" / "usage" / "autopilot.json")
    data["harnesses"] = harnesses(s)
    data["policy"] = policy(s)
    data["handoff"] = tool(s.root, "handoff").status()
    return data


@router.get("/limits")
def get_limits(s: Settings = Depends(settings)) -> dict:
    data = tool(s.root, "usage").limits()
    data["autopilot"] = read_json(s.root / ".sdlc" / "usage" / "autopilot.json")
    data["harnesses"] = harnesses(s)
    return data
