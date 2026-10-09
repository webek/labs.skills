---
name: sdlc-platform-update
description: Manually-run maintenance skill that checks this factory's Claude Code, GitHub Copilot, and Factory Droid integration (agents, skills, adapters, tool and model names, hooks) against each platform's current official documentation and model lineup, applies safe updates, and flags anything that needs a human decision. Use when the user asks to update, refresh, audit, or modernize the factory, check for new platform features or models, or says things like "sprawdz najnowsze praktyki", "zaktualizuj skille i agentow", "is this still current". Not an SDLC phase; run it against the factory template repository itself, not a client project.
---

# Platform currency maintenance

You are auditing and updating the factory's own tooling (`.claude/`, `.github/agents/`,
`sdlc/tools/sync_adapters.py`, `sdlc/tools/guard_command.py`) — not a client's `docs/` or
`backlog/`. This is a manual, human-supervised pass: run it when asked, never as part of the
autonomous SDLC phases, and never let it block or replace a phase's Definition of Done.

## 1. Baseline

Read the current state before changing anything:
- `AGENTS.md`, `CLAUDE.md`, and the repository layout table in `AGENTS.md`.
- Every `.claude/agents/<name>.md`: `name`, `description`, `tools`, `model`.
- Every `.claude/skills/<name>/SKILL.md`: `name` matches the folder, `description` length.
- `sdlc/tools/sync_adapters.py`: `DROID_TOOL_MAP`, `COPILOT_TOOL_MAP`, generated paths.
- `sdlc/tools/guard_command.py`: the `RULES` list (one-way-door guards).
- `.github/workflows/sdlc-checks.yml`, `sdlc/hooks/`.
- `python sdlc/tools/platform_watch.py status` — age since each platform was last reviewed and
  the note left by the previous pass.

## 2. Check each platform against its current docs

Fetch the latest official documentation with web search/fetch; do not rely on training data,
these docs change often. Minimum per platform:

| Platform | Check |
|---|---|
| Claude Code | subagent file format (`.claude/agents/*.md` frontmatter fields, valid `model` values), Agent Skills (`SKILL.md` frontmatter, progressive disclosure), hooks (`.claude/settings.json`), currently supported model names/aliases |
| GitHub Copilot | Custom agents configuration (`.github/agents/*.agent.md` frontmatter, tool aliases, `target`/`disable-model-invocation`/`mcp-servers` fields), Agent Skills (`.github/skills`, `.claude/skills`, `.agents/skills`), supported models page |
| Factory Droid | Droid config and `AGENTS.md` usage, skills format, supported model names |

Start from `docs.claude.com` (Claude Code), `docs.github.com/en/copilot` (Custom agents
configuration, Add agent skills, Supported models), and `docs.factory.ai` (Droids, Skills). If a
page moved, web-search for its current location rather than guessing the URL.

## 3. Compare and classify every difference found

- **Safe to apply now**: a new or renamed frontmatter field, a corrected tool alias, clarified
  terminology, directory/path changes, a newer model release of the same vendor and tier already
  in use (e.g. a point upgrade that `inherit`/`opus`/`sonnet` already cover transparently). Apply
  directly.
- **One-way door — ask first** (`sdlc/standards/decisions.md`): switching the vendor or tier
  backing a role's default model, dropping support for a currently-used platform, or anything
  that implies new cost. Do not apply it. Put it in your final report as an open question for the
  human instead of writing to `.sdlc/decisions-pending.md` (this repository has no active client
  project state to attach it to).

## 4. Apply, regenerate, verify

- Edit only the canonical sources: `.claude/agents/*.md`, `.claude/skills/*/SKILL.md`,
  `sdlc/tools/sync_adapters.py`, `sdlc/tools/guard_command.py`, `AGENTS.md`, `CLAUDE.md`. Never
  hand-edit `.factory/` or `.github/agents/` — both are generated.
- `python sdlc/tools/sync_adapters.py` then `python sdlc/tools/sync_adapters.py --check`.
- `python -m unittest discover -s sdlc/tools/tests -v` — update or add tests for any behavior
  you changed (tool-alias maps, guard rules, frontmatter schema).
- `python sdlc/tools/trace_check.py` (stays a no-op outside a client project; just confirms you
  did not break it).

## 5. Record the pass

For every platform you actually reviewed in step 2, even if nothing changed:

```bash
python sdlc/tools/platform_watch.py touch <claude-code|github-copilot|factory-droid> \
  --note "<one line: what you checked and whether anything changed>"
```

Return: what changed and why (one line per change, citing the doc section it came from), which
platforms were reviewed, and any one-way-door questions left for the human to decide.
