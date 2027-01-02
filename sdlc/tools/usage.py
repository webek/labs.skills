#!/usr/bin/env python3
"""Token usage, models, and account limits of Claude Code sessions (stdlib only).

  usage.py statusline                 Claude Code statusLine command: saves the live account snapshot
                                      (.sdlc/usage/live.json) and prints one status line
  usage.py hook                       StopFailure / Notification hook: records usage-limit stops and resumes
  usage.py limits [--json]            5-hour and weekly limits, reset times, and whether work is paused
  usage.py report [--days 7] [--json] tokens, models, and estimated cost per session, agent role, and model
  usage.py wait-reset [--max-hours 170]  sleep until the recorded usage limit resets (exit 0), for autopilot.py

Sources, all written by Claude Code itself:
  - transcripts in ~/.claude/projects/<project>/ (main session and subagents/agent-*.jsonl): the real
    model and token counts of every API call;
  - the statusLine input (claude.ai Pro/Max only): rate_limits.five_hour / seven_day with used % and reset
    time, and the session cost. Claude Code runs the status line in terminal sessions only;
  - the StopFailure hook (error `rate_limit`) and the "You've hit your … limit · resets …" message.
  - OpenAI Codex session files ~/.codex/sessions/**/rollout-*.jsonl whose working directory is this project:
    model, tokens per turn, and the plan's rate_limits (primary/secondary window) when Codex reports them.
Cost is an estimate at API list prices (Claude models only); on a subscription it shows the value of the work,
not a bill. Copilot does not write such files, so its sessions are not counted.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import models  # noqa: E402
from paths import SDLC_DIR, STATE_ROOT  # noqa: E402

USAGE_DIR = SDLC_DIR / "usage"
LIVE = USAGE_DIR / "live.json"
MAX_SESSIONS = 20
UNKNOWN_RESET_PAUSE = dt.timedelta(hours=5)  # a pause without a reset time expires after one 5-hour window
CLEAR_GRACE = dt.timedelta(minutes=2)  # a status line update this long after a pause means the session works
WINDOWS = {"five_hour": dt.timedelta(hours=5), "seven_day": dt.timedelta(days=7)}
STALE_TMP_SECONDS = 3600
MODEL_FAMILIES = ("opus", "sonnet", "haiku", "fable", "mythos")

# USD per million tokens: input, output, cache read. Cache writes cost 1.25x input (5 min) or 2x (1 hour).
# Longest matching prefix wins, so every version needs its own row: without one it gets the price of an older model.
# Source: Anthropic API list prices (5.x: pricing page, 2026-12-24; older: claude-api skill, 2026-10).
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-fable-5-2": (8.0, 40.0, 0.20),
    "claude-fable-5-1": (10.0, 50.0, 0.25), "claude-mythos-5-1": (10.0, 50.0, 0.25),
    "claude-fable-5": (10.0, 50.0, 1.0), "claude-mythos": (10.0, 50.0, 1.0),
    "claude-opus-5-6": (4.0, 20.0, 0.20), "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-opus-5": (5.0, 25.0, 0.50),
    "claude-opus-4-8": (5.0, 25.0, 0.50), "claude-opus-4-7": (5.0, 25.0, 0.50),
    "claude-opus-4-6": (5.0, 25.0, 0.50), "claude-opus-4-5": (5.0, 25.0, 0.50),
    "claude-opus-4": (15.0, 75.0, 1.50),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10), "claude-sonnet-5-5": (2.0, 10.0, 0.10),
    "claude-sonnet-5": (2.0, 10.0, 0.20),
    "claude-sonnet-4": (3.0, 15.0, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-haiku-5": (0.10, 0.50, 0.01),
    "claude-haiku-4-5": (1.0, 5.0, 0.10),
    "claude-3-5-haiku": (0.80, 4.0, 0.08),
}
HAIKU_LONG_PROMPT = 100_000  # above this prompt length every price of a Haiku 5 call is five times as high
TOKEN_KEYS = ("input", "output", "cache_read", "cache_write")
LIMIT_TEXT = re.compile(r"hit your (?P<kind>[\w -]+?) limit", re.I)
RESETS = re.compile(r"resets\s+(?:(?P<mon>[A-Z][a-z]{2})\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?,?\s+(?:(?P<year>\d{4})\s+)?"
                    r"(?:at\s+)?)?"
                    r"(?P<h>\d{1,2})(?![\d-])(?::(?P<m>\d{2}))?\s*(?P<ap>am|pm)?\s*(?:\((?P<tz>[^)]+)\))?", re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], 1)}


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def parse_iso(text: str) -> dt.datetime | None:
    try:
        value = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


# ---------- prices ----------

def price_of(model: str) -> tuple[float, float, float] | None:
    best = max((p for p in PRICES if model.startswith(p)), key=len, default=None)
    return PRICES[best] if best else None


def cost_of(model: str, usage: dict) -> float:
    price = price_of(model)
    if not price:
        return 0.0
    inp, out, read = price
    w5, w1h = usage.get("cache_write_5m", 0), usage.get("cache_write_1h", 0)
    total = (usage.get("input", 0) * inp + usage.get("output", 0) * out + usage.get("cache_read", 0) * read
             + w5 * inp * 1.25 + w1h * inp * 2.0) / 1_000_000
    prompt = usage.get("input", 0) + usage.get("cache_read", 0) + w5 + w1h
    if model.startswith("claude-haiku-5") and prompt > HAIKU_LONG_PROMPT:
        total *= 5
    return total * (2.0 if usage.get("fast") else 1.0)


def model_family(model: str) -> str:
    text = model.lower()
    return next((f for f in MODEL_FAMILIES if f in text), "")


def model_matches(configured: str, used: str) -> bool | None:
    """Whether a role used the model it is configured for. Transcripts name exact versions
    (claude-sonnet-5-5) where the policy names an alias (opus) or a version prefix (claude-sonnet-5).
    None when there is nothing to compare (inherit, no calls)."""
    configured, used = (configured or "").strip().lower(), (used or "").strip().lower()
    if not configured or not used or configured == "inherit":
        return None
    if used == configured or used.startswith(configured + "-") or configured.startswith(used + "-"):
        return True
    if configured in MODEL_FAMILIES:
        return model_family(used) == configured
    if configured.startswith("claude-") and used.startswith("claude-"):
        return False
    return model_family(configured) != "" and model_family(configured) == model_family(used)


# ---------- transcripts ----------

def projects_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def encode(path: Path) -> str:
    """Claude Code names a project's transcript folder after its path with every other character as '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def transcript_dirs(root: Path = STATE_ROOT, base: Path | None = None) -> list[Path]:
    """The project's folder plus folders of sessions started in its worktrees (.claude/worktrees/...)."""
    base = base or projects_dir()
    name = encode(root)
    if not base.is_dir():
        return []
    return sorted(d for d in base.iterdir() if d.is_dir()
                  and (d.name.lower() == name.lower() or d.name.lower().startswith(f"{name}--claude-worktrees-".lower())))


def transcript_files(root: Path = STATE_ROOT, base: Path | None = None) -> list[tuple[Path, str, str | None]]:
    """(file, session id, agent id or None) for every main and subagent transcript."""
    out = []
    for d in transcript_dirs(root, base):
        for f in d.glob("*.jsonl"):
            out.append((f, f.stem, None))
        for f in d.glob("*/subagents/agent-*.jsonl"):
            out.append((f, f.parent.parent.name, f.stem.removeprefix("agent-")))
    return out


_cache: dict[Path, tuple[float, int, dict]] = {}


def scan_file(path: Path) -> dict:
    """Calls (deduplicated by message id), limit messages, and the session title of one transcript."""
    try:
        st = path.stat()
    except OSError:
        return {"calls": [], "limits": [], "title": ""}
    hit = _cache.get(path)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    calls: dict[str, dict] = {}
    limits: list[dict] = []
    title = ""
    agent_type = ""
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"usage"' not in line and "limit" not in line and '"agentType"' not in line and "title" not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            if e.get("type") in ("custom-title", "summary") and (e.get("customTitle") or e.get("summary")):
                title = str(e.get("customTitle") or e.get("summary"))[:120]
            agent_type = agent_type or str(e.get("agentType") or e.get("subagent_type") or "")
            msg = e.get("message") if isinstance(e.get("message"), dict) else {}
            if e.get("type") != "assistant" or not msg:
                continue
            model = str(msg.get("model") or "")
            if model == "<synthetic>" or e.get("isApiErrorMessage") or e.get("error"):
                text = " ".join(c.get("text", "") for c in msg.get("content") or [] if isinstance(c, dict))
                m = LIMIT_TEXT.search(text)
                if m:
                    limits.append({"ts": e.get("timestamp", ""), "kind": m["kind"].strip().lower(),
                                   "message": text.strip()[:300]})
                continue
            u = msg.get("usage") or {}
            if not model or not u:
                continue
            cc = u.get("cache_creation") or {}
            w1h = int(cc.get("ephemeral_1h_input_tokens") or 0)
            write = int(u.get("cache_creation_input_tokens") or 0)
            calls[str(msg.get("id") or e.get("uuid"))] = {
                "ts": e.get("timestamp", ""), "model": model, "input": int(u.get("input_tokens") or 0),
                "output": int(u.get("output_tokens") or 0), "cache_read": int(u.get("cache_read_input_tokens") or 0),
                "cache_write": write, "cache_write_1h": w1h, "cache_write_5m": max(0, write - w1h),
                "fast": u.get("speed") == "fast"}
    result = {"calls": sorted(calls.values(), key=lambda c: c["ts"]), "limits": limits, "title": title,
              "agent_type": agent_type}
    _cache[path] = (st.st_mtime, st.st_size, result)
    return result


def codex_sessions_dir() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"


def in_project(cwd: str, root: Path) -> bool:
    try:
        Path(cwd).resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def scan_codex_file(path: Path) -> dict:
    """Codex rollout: working directory, model, one call per turn (token_count deltas), latest rate limits."""
    try:
        st = path.stat()
    except OSError:
        return {"cwd": "", "calls": [], "rate_limits": None, "title": ""}
    hit = _cache.get(path)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    cwd, model, title, rate_limits, last_total = "", "", "", None, -1
    calls: list[dict] = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"turn_context"' not in line and '"token_count"' not in line and '"session_meta"' not in line \
                    and '"user_message"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            p = e.get("payload") if isinstance(e, dict) else None
            if not isinstance(p, dict):
                continue
            kind = p.get("type") or e.get("type")
            if e.get("type") in ("turn_context", "session_meta"):
                cwd = str(p.get("cwd") or cwd)
                model = str(p.get("model") or model)
            elif kind == "user_message" and not title:
                title = str(p.get("message") or "")[:120]
            elif kind == "token_count":
                if p.get("rate_limits"):
                    rate_limits = p["rate_limits"] | {"ts": e.get("timestamp", "")}
                info = p.get("info") or {}
                total = int((info.get("total_token_usage") or {}).get("total_tokens") or 0)
                last = info.get("last_token_usage") or {}
                if not last or total <= last_total:
                    continue  # the same count is reported again
                last_total = total
                cached = int(last.get("cached_input_tokens") or 0)
                calls.append({"ts": e.get("timestamp", ""), "model": model or "codex",
                              "input": max(0, int(last.get("input_tokens") or 0) - cached),
                              "output": int(last.get("output_tokens") or 0), "cache_read": cached, "cache_write": 0,
                              "cache_write_1h": 0, "cache_write_5m": 0, "fast": False})
    result = {"cwd": cwd, "calls": calls, "rate_limits": rate_limits, "title": title}
    _cache[path] = (st.st_mtime, st.st_size, result)
    return result


def codex_files(root: Path = STATE_ROOT, base: Path | None = None, since: str = "") -> list[tuple[Path, dict]]:
    base = base or codex_sessions_dir()
    if not base.is_dir():
        return []
    cutoff = (parse_iso(since).timestamp() if since and parse_iso(since) else 0) - 86400
    out = []
    for path in base.rglob("rollout-*.jsonl"):
        try:
            if path.stat().st_mtime < cutoff:
                continue
        except OSError:
            continue
        data = scan_codex_file(path)
        if data["cwd"] and in_project(data["cwd"], root):
            out.append((path, data))
    return out


def codex_limits(found: list[tuple[Path, dict]]) -> dict | None:
    """Latest Codex plan windows: primary (short, e.g. 5 h) and secondary (weekly), as used % and reset."""
    latest = max((d["rate_limits"] for _, d in found if d["rate_limits"]), key=lambda r: r.get("ts", ""),
                 default=None)
    if not latest:
        return None
    out = {"updated": latest.get("ts")}
    for key in ("primary", "secondary"):
        w = latest.get(key) or {}
        if not isinstance(w, dict) or w.get("used_percent") is None:
            continue
        resets = w.get("resets_at")
        if not resets and w.get("resets_in_seconds") is not None and parse_iso(latest.get("ts", "")):
            resets = parse_iso(latest["ts"]).timestamp() + float(w["resets_in_seconds"])
        out[key] = {"used_percentage": w.get("used_percent"), "resets_at": resets,
                    "window_minutes": w.get("window_minutes")}
    return out


def configured_models(root: Path = STATE_ROOT) -> dict[str, dict]:
    """`model:` and `effort:` from the frontmatter of .claude/agents/*.md (what each role is set to use)."""
    out = {}
    for f in sorted((root / ".claude" / "agents").glob("*.md")):
        head = f.read_text(encoding="utf-8").split("---")
        meta = dict(re.findall(r"^(\w+):\s*(.+?)\s*$", head[1], re.M)) if len(head) > 2 else {}
        out[meta.get("name", f.stem)] = {"model": meta.get("model", "inherit"), "effort": meta.get("effort", "")}
    return out


def agent_roles(root: Path = STATE_ROOT) -> dict[str, str]:
    """agent id -> role, from the subagent.start events the hooks write (.sdlc/events/*.jsonl)."""
    roles: dict[str, str] = {}
    for path in sorted((root / ".sdlc" / "events").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if '"subagent.start"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and e.get("agent") and e.get("role"):
                roles[str(e["agent"])] = str(e["role"])
    return roles


def empty_totals() -> dict:
    return {k: 0 for k in TOKEN_KEYS} | {"calls": 0, "cost": 0.0}


def add(totals: dict, call: dict) -> None:
    for k in TOKEN_KEYS:
        totals[k] += call[k]
    totals["calls"] += 1
    totals["cost"] = round(totals["cost"] + cost_of(call["model"], call), 6)


def report(root: Path = STATE_ROOT, days: int = 7, base: Path | None = None, now: dt.datetime | None = None,
           codex_base: Path | None = None) -> dict:
    now = now or utcnow()
    since = iso(now - dt.timedelta(days=days))
    live = read_live()
    windows = {}
    for name, length in WINDOWS.items():
        resets = ((live.get("rate_limits") or {}).get(name) or {}).get("resets_at")
        if resets:
            windows[name] = iso(dt.datetime.fromtimestamp(resets, dt.timezone.utc) - length)
    roles = agent_roles(root)
    sessions: dict[str, dict] = {}
    agents: list[dict] = []
    per_role: dict[str, dict] = {}
    per_model: dict[str, dict] = {}
    per_day: dict[str, dict] = {}
    totals = empty_totals()
    in_window = {name: empty_totals() for name in windows}
    limit_hits: list[dict] = []
    sources = [(sid, aid, "claude", scan_file(path)) for path, sid, aid in transcript_files(root, base)]
    found_codex = codex_files(root, codex_base, since)
    sources += [(path.stem.removeprefix("rollout-")[-36:], None, "codex", data) for path, data in found_codex]
    for sid, aid, harness, data in sources:
        limit_hits += [h | {"session": sid} for h in data.get("limits", [])]
        calls = [c for c in data["calls"] if c["ts"] >= since]
        if not calls:
            continue
        role = (roles.get(aid or "") or data.get("agent_type") or "subagent") if aid else "orchestrator"
        row = {"session": sid, "agent": aid, "role": role, "harness": harness, "models": {},
               "first": calls[0]["ts"], "last": calls[-1]["ts"], **empty_totals()}
        for c in calls:
            add(row, c)
            row["models"].setdefault(c["model"], 0)
            row["models"][c["model"]] += 1
            add(per_role.setdefault(role, empty_totals() | {"models": {}}), c)
            per_role[role]["models"][c["model"]] = per_role[role]["models"].get(c["model"], 0) + 1
            add(per_model.setdefault(c["model"], empty_totals()), c)
            add(per_day.setdefault(c["ts"][:10], empty_totals()), c)
            add(totals, c)
            for name, start in windows.items():
                if c["ts"] >= start:
                    add(in_window[name], c)
        s = sessions.setdefault(sid, {"session": sid, "title": "", "harness": harness, "first": row["first"],
                                      "last": row["last"], "agents": 0, "models": {}, **empty_totals()})
        if not aid:
            s["title"] = data["title"]
        else:
            s["agents"] += 1
        s["first"], s["last"] = min(s["first"], row["first"]), max(s["last"], row["last"])
        for k in (*TOKEN_KEYS, "calls"):
            s[k] += row[k]
        s["cost"] = round(s["cost"] + row["cost"], 6)
        for m, n in row["models"].items():
            s["models"][m] = s["models"].get(m, 0) + n
        if aid:
            agents.append(row)
    for row in [*agents, *sessions.values(), *per_role.values()]:
        row["model"] = max(row["models"], key=row["models"].get) if row["models"] else ""
    configured = configured_models(root)
    try:
        policy = models.load()
        configured.setdefault("orchestrator", {k: models.for_role("orchestrator", "claude", data=policy)[k]
                                               for k in ("model", "effort")})
        tiers = {r: models.tier_of(r, policy) for r in set(configured) | set(per_role)}
    except Exception:  # noqa: BLE001 - the report works without a model policy
        tiers = {}
    roles_out = [{"role": r, "configured": configured.get(r, {}).get("model", ""), "tier": tiers.get(r, ""),
                  "effort": configured.get(r, {}).get("effort", ""), **v} for r, v in per_role.items()]
    for row in roles_out:
        row["matches"] = model_matches(row["configured"], row["model"])
    for name, cfg in configured.items():
        if name not in per_role:
            roles_out.append({"role": name, "configured": cfg["model"], "effort": cfg["effort"], "models": {},
                              "tier": tiers.get(name, ""), "model": "", "matches": None, **empty_totals()})
    limit_hits.sort(key=lambda h: h["ts"])
    return {"days": days, "since": since, "totals": totals, "windows": {n: {"since": windows[n], **in_window[n]}
                                                                        for n in windows},
            "sessions": sorted(sessions.values(), key=lambda s: s["last"], reverse=True),
            "agents": sorted(agents, key=lambda a: a["last"], reverse=True),
            "roles": sorted(roles_out, key=lambda r: -r["cost"]),
            "models": [{"model": m, **v} for m, v in sorted(per_model.items(), key=lambda kv: -kv[1]["cost"])],
            "per_day": per_day, "limit_hits": limit_hits[-10:], "limits": limits(now=now),
            "codex_limits": codex_limits(found_codex),
            "source": [str(d) for d in transcript_dirs(root, base)] + ([str(codex_base or codex_sessions_dir())]
                                                                        if found_codex else [])}


# ---------- live snapshot (status line) and limits ----------

def read_live() -> dict:
    try:
        data = json.loads(LIVE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def remove_stale_tmp(max_age: float = STALE_TMP_SECONDS) -> list[Path]:
    """Delete live.*.tmp files a killed status line process left behind."""
    removed = []
    for tmp in USAGE_DIR.glob(f"{LIVE.stem}.*.tmp") if USAGE_DIR.is_dir() else []:
        try:
            if time.time() - tmp.stat().st_mtime > max_age:
                tmp.unlink()
                removed.append(tmp)
        except OSError:
            continue
    return removed


def write_live(data: dict) -> None:
    USAGE_DIR.mkdir(parents=True, exist_ok=True)
    remove_stale_tmp()
    tmp = LIVE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, LIVE)


def save_statusline(payload: dict, now: dt.datetime | None = None) -> dict:
    now = now or utcnow()
    live = read_live()
    sid = str(payload.get("session_id", ""))[:36]
    model = payload.get("model") or {}
    if payload.get("rate_limits"):
        live["rate_limits"] = payload["rate_limits"]
        live["rate_limits_ts"] = iso(now)
    sessions = live.get("sessions") or {}
    if sid:
        sessions[sid] = {"ts": iso(now), "model": model.get("id", ""), "model_name": model.get("display_name", ""),
                         "cost_usd": (payload.get("cost") or {}).get("total_cost_usd"),
                         "context_pct": (payload.get("context_window") or {}).get("used_percentage"),
                         "name": payload.get("session_name", ""), "agent": (payload.get("agent") or {}).get("name", "")}
        sessions = dict(sorted(sessions.items(), key=lambda kv: kv[1]["ts"], reverse=True)[:MAX_SESSIONS])
    live["sessions"] = sessions
    live["ts"] = iso(now)
    full = any(isinstance(w, dict) and (w.get("used_percentage") or 0) >= 99
               for w in (live.get("rate_limits") or {}).values())
    for key in ("limit", "billing"):
        entry = live.get(key)
        if not isinstance(entry, dict):
            continue
        if key == "limit" and not active_limit(entry, now):
            live.pop(key)  # the window reset; a new statusline update means the session works again
        elif not entry.get("resets_at") and not full and since_of(entry) + CLEAR_GRACE <= now:
            live.pop(key)  # no known reset time, but the session is working again after the failure
    write_live(live)
    return live


def since_of(entry: dict) -> dt.datetime:
    try:
        value = dt.datetime.fromisoformat(str(entry.get("since", "")))
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def clear_stale_pauses() -> list[str]:
    """Drop a billing stop and a usage pause without a reset time; a pause with a known future reset stays."""
    live = read_live()
    cleared = []
    if live.pop("billing", None) is not None:
        cleared.append("billing")
    limit = live.get("limit")
    if isinstance(limit, dict) and not limit.get("resets_at"):
        live.pop("limit")
        cleared.append("limit without a reset time")
    if cleared:
        write_live(live)
    return cleared


def active_limit(limit: object, now: dt.datetime) -> dict | None:
    """The recorded usage-limit pause, or None once it reset (or, without a reset time, after one window)."""
    if not isinstance(limit, dict):
        return None
    if limit.get("resets_at"):
        return None if limit["resets_at"] <= now.timestamp() else limit
    return None if since_of(limit) + UNKNOWN_RESET_PAUSE <= now else limit


def window_info(live: dict, name: str, now: dt.datetime) -> dict | None:
    w = (live.get("rate_limits") or {}).get(name)
    if not isinstance(w, dict):
        return None
    resets = w.get("resets_at")
    if resets and resets <= now.timestamp():
        return {"used_percentage": 0, "resets_at": None, "expired": True}
    return {"used_percentage": w.get("used_percentage"), "resets_at": resets}


def limits(now: dt.datetime | None = None) -> dict:
    now = now or utcnow()
    live = read_live()
    limit = active_limit(live.get("limit"), now)
    billing = live.get("billing") if isinstance(live.get("billing"), dict) else None
    spend = (live.get("rate_limits") or {}).get("spend_limit")
    return {"five_hour": window_info(live, "five_hour", now), "seven_day": window_info(live, "seven_day", now),
            "spend_limit": spend if isinstance(spend, dict) else None,
            "updated": live.get("rate_limits_ts"), "paused": limit, "billing": billing,
            "sessions": live.get("sessions") or {}, "available": bool(live.get("rate_limits"))}


def parse_reset(text: str, now: dt.datetime | None = None) -> float | None:
    """Epoch seconds of 'resets 2:50am (Europe/Warsaw)' or 'resets Oct 14, 10am (…)', the next such moment. A date
    with its year, 'resets Jan 20th, 2027 3:45 PM' (Codex, in the time of this machine), is that moment, or None
    when it is over."""
    m = RESETS.search(text or "")
    if not m:
        return None
    tz = None
    if m["tz"]:
        try:
            from zoneinfo import ZoneInfo  # noqa: PLC0415
            tz = ZoneInfo(m["tz"].strip())
        except Exception:  # noqa: BLE001 - no tz database (Windows without tzdata): use local time
            tz = None
    now = (now or utcnow()).astimezone(tz) if tz else (now or utcnow()).astimezone()
    hour = int(m["h"]) % 12 + (12 if (m["ap"] or "").lower() == "pm" else 0) if m["ap"] else int(m["h"])
    minute = int(m["m"] or 0)
    try:
        if m["mon"] and m["mon"].lower() in MONTHS:
            candidate = now.replace(year=int(m["year"] or now.year), month=MONTHS[m["mon"].lower()], day=int(m["day"]),
                                    hour=hour, minute=minute, second=0, microsecond=0)
            if m["year"]:  # no year to guess; without a zone, the offset this machine has on that day, not today's
                candidate = candidate if tz else candidate.replace(tzinfo=None).astimezone()
                return candidate.timestamp() if candidate > now else None
            if candidate < now - dt.timedelta(days=1):
                candidate = candidate.replace(year=candidate.year + 1)
        else:
            candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate <= now:
                candidate += dt.timedelta(days=1)
    except (ValueError, OverflowError, OSError):  # "Feb 29" outside a leap year, "25:00", a year no clock has: none
        return None
    return candidate.timestamp()


def record_limit(payload: dict, now: dt.datetime | None = None) -> dict:
    now = now or utcnow()
    live = read_live()
    message = str(payload.get("last_assistant_message") or payload.get("error_details") or "")[:300]
    resets = parse_reset(message, now)
    if resets is None:  # a full window from the last status line
        full = [w.get("resets_at") for w in (live.get("rate_limits") or {}).values()
                if isinstance(w, dict) and (w.get("used_percentage") or 0) >= 99 and w.get("resets_at")]
        resets = max(full) if full else None
    entry = {"since": iso(now), "error": str(payload.get("error", ""))[:40], "message": message,
             "resets_at": resets, "session": str(payload.get("session_id", ""))[:36]}
    # a billing error does not reset with time: a separate state that a person resolves
    key = "billing" if entry["error"] == "billing_error" else "limit"
    if key == "billing":
        entry["resets_at"] = None
    live[key] = entry
    write_live(live)
    return entry


def last_assistant_text(transcript: str | None, limit: int = 3) -> str:
    """The last few real assistant messages of a Claude Code transcript (what the session was doing)."""
    if not transcript or not Path(transcript).is_file():
        return ""
    texts: list[str] = []
    with Path(transcript).open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"assistant"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            msg = e.get("message") if isinstance(e, dict) else None
            if e.get("type") != "assistant" or not isinstance(msg, dict) or msg.get("model") == "<synthetic>":
                continue
            text = " ".join(c.get("text", "") for c in msg.get("content") or [] if isinstance(c, dict)
                            and c.get("type") == "text").strip()
            if text:
                texts.append(text)
    return "\n\n".join(texts[-limit:])


def emit(event_type: str, **fields: str | None) -> None:
    try:
        import events  # noqa: PLC0415
        events.emit_event(event_type, **fields)
    except Exception:  # noqa: BLE001 - the activity log must never break a hook
        pass


def from_hook(payload: dict) -> None:
    name = payload.get("hook_event_name", "")
    session = str(payload.get("session_id", ""))[:12]
    if name == "StopFailure" and payload.get("error") in ("rate_limit", "billing_error"):
        limit = record_limit(payload)
        when = dt.datetime.fromtimestamp(limit["resets_at"]).strftime("%Y-%m-%d %H:%M") if limit["resets_at"] else "?"
        # only the kind and the reset time: assistant/CLI text never goes into the shared activity log
        note = ("billing_error: needs a person (billing or spend limit)" if limit["error"] == "billing_error"
                else f"{limit['error']}: resets {when}")
        emit("usage.limit", session=session, note=note)
        try:  # another harness can take over now (autopilot.py, or a person starting Codex); the handoff is local
            import handoff  # noqa: PLC0415
            handoff.write("claude-code", "Claude billing error" if limit["error"] == "billing_error"
                          else f"Claude usage limit until {when}",
                          last_assistant_text(payload.get("transcript_path")), str(payload.get("session_id", "")))
        except Exception:  # noqa: BLE001 - a hook must never fail
            pass
    elif name == "Notification" and str(payload.get("notification_type", "")).startswith("quota_auto_resume"):
        kind = payload["notification_type"]
        if kind == "quota_auto_resume_fired":
            live = read_live()
            live.pop("limit", None)
            write_live(live)
            emit("usage.resumed", session=session, note="Claude Code continued after the usage limit reset")
            try:  # the session that wrote the handoff continues: nobody else has to take it
                import handoff  # noqa: PLC0415
                handoff.take_if_open("claude-code")
            except Exception:  # noqa: BLE001 - a hook must never fail
                pass
        else:
            emit("usage.limit", session=session,
                 note=f"{kind}: automatic continue is off; run autopilot.py or press Enter in the session"[:200])


# ---------- formatting and commands ----------

def short_time(epoch: float | None) -> str:
    if not epoch:
        return "?"
    t = dt.datetime.fromtimestamp(epoch)
    return t.strftime("%H:%M") if t.date() == dt.date.today() else t.strftime("%a %H:%M")


def status_text(payload: dict) -> str:
    parts = [(payload.get("model") or {}).get("display_name") or "Claude"]
    rl = payload.get("rate_limits") or {}
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        w = rl.get(key)
        if isinstance(w, dict) and w.get("used_percentage") is not None:
            parts.append(f"{label} {w['used_percentage']:.0f}% ↻{short_time(w.get('resets_at'))}")
    cost = (payload.get("cost") or {}).get("total_cost_usd")
    if cost is not None:
        parts.append(f"${cost:.2f}")
    ctx = (payload.get("context_window") or {}).get("used_percentage")
    if ctx is not None:
        parts.append(f"ctx {ctx:.0f}%")
    return " · ".join(parts)


def cmd_statusline(_: argparse.Namespace) -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            payload = {}
        if (SDLC_DIR / "state.json").exists() or SDLC_DIR.exists():
            save_statusline(payload)
        print(status_text(payload))
    except Exception:  # noqa: BLE001 - a status line must always print something
        print("Claude")


def cmd_hook(_: argparse.Namespace) -> None:
    try:
        # UTF-8 with a leading byte order mark dropped: Windows PowerShell 5.1 can put one first (hook.ps1)
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}")
        if isinstance(payload, dict):
            from_hook(payload)
    except Exception:  # noqa: BLE001 - a logging hook must never block the agent
        pass


def fmt_window(w: dict | None, label: str) -> str:
    if not w:
        return f"{label}: unknown (no status line data yet)"
    return f"{label}: {w.get('used_percentage') or 0:.0f}% used, resets {short_time(w.get('resets_at'))}"


def cmd_limits(a: argparse.Namespace) -> None:
    info = limits()
    if a.json:
        print(json.dumps(info, ensure_ascii=False, indent=1))
        return
    print(fmt_window(info["five_hour"], "5-hour"))
    print(fmt_window(info["seven_day"], "weekly"))
    if info["paused"]:
        print(f"PAUSED by usage limit since {info['paused']['since']}, resets {short_time(info['paused']['resets_at'])}")
    if info["billing"]:
        print(f"STOPPED by a billing error since {info['billing']['since']}: a person checks billing or spend limits")
    print(f"updated: {info['updated'] or 'never'}")


def fmt_tokens(n: int) -> str:
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.1f}k" if n >= 1e3 else str(n)


def cmd_report(a: argparse.Namespace) -> None:
    r = report(days=a.days)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return
    t = r["totals"]
    print(f"last {a.days} days: {t['calls']} calls, in {fmt_tokens(t['input'])}, out {fmt_tokens(t['output'])}, "
          f"cache read {fmt_tokens(t['cache_read'])}, cache write {fmt_tokens(t['cache_write'])}, ~${t['cost']:.2f}")
    print("\nrole                 configured  used                      calls   output      ~$")
    for row in r["roles"]:
        used = (row['model'] or '-') + (" (!)" if row.get("matches") is False else "")
        print(f"{row['role']:<20} {row['configured'] or '-':<11} {used:<24} {row['calls']:>6} "
              f"{fmt_tokens(row['output']):>8} {row['cost']:>8.2f}")
    if unpriced := [m["model"] for m in r["models"] if not price_of(m["model"])]:
        print(f"\nno price, counted as $0: {', '.join(unpriced)}")


def cmd_wait_reset(a: argparse.Namespace) -> None:
    deadline = time.time() + a.max_hours * 3600
    while time.time() < deadline:
        paused = limits()["paused"]
        if not paused:
            print("no usage limit recorded")
            return
        resets = paused.get("resets_at")
        if not resets:
            print("usage limit without a known reset time; waiting 30 minutes", flush=True)
            time.sleep(1800)
            live = read_live()
            live.pop("limit", None)
            write_live(live)
            return
        delay = resets + 60 - time.time()
        if delay <= 0:
            return
        print(f"usage limit: waiting until {dt.datetime.fromtimestamp(resets + 60):%Y-%m-%d %H:%M}", flush=True)
        time.sleep(min(delay, 600))
    sys.exit("error: the limit did not reset within --max-hours")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy code page
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("statusline").set_defaults(fn=cmd_statusline)
    sub.add_parser("hook").set_defaults(fn=cmd_hook)
    sp = sub.add_parser("limits")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_limits)
    sp = sub.add_parser("report")
    sp.add_argument("--days", type=int, default=7)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_report)
    sp = sub.add_parser("wait-reset")
    sp.add_argument("--max-hours", type=float, default=170)
    sp.set_defaults(fn=cmd_wait_reset)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
