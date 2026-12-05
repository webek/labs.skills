#!/bin/sh
# Runs a factory hook for Claude Code (.claude/settings.json). Usage:
#   hook.sh guard [--only-write <prefix>...]   PreToolUse: fails CLOSED (exit 2) if Python cannot run
#   hook.sh events | stop | prompt | usage     logging and helper hooks: fail OPEN, never block the agent
#   hook.sh route pre | post                    model router for delegations (Claude Code): fail OPEN
#   hook.sh statusline                         status line: prints model, 5-hour/weekly limits, cost
# Hook commands run in Git Bash on Windows; Python 3.11+ is required (python3, python, or py): every script
# starts with -P, so a module planted next to it or in the working directory never replaces the standard library.
# Claude Code sends UTF-8 JSON; without this Python on Windows reads stdin in the legacy code page.
export PYTHONUTF8=1
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PY=""
for c in python3 python py; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -P -c "import sys; sys.exit(sys.version_info < (3, 11))" >/dev/null 2>&1; then
    PY=$c
    break
  fi
done

# A refusal this wrapper words itself: stderr and exit 2. GitHub Copilot shows the agent only the decision a
# preToolUse hook prints on stdout, so under SDLC_PLATFORM=copilot (set by .github/hooks/sdlc.json) the reason also
# goes there as one JSON object; the two texts hold no character that JSON escapes.
refuse() {
  echo "Blocked by factory guard: $1" >&2
  if [ "${SDLC_PLATFORM:-}" = copilot ]; then
    printf '{"permissionDecision": "deny", "permissionDecisionReason": "Blocked by factory guard: %s"}\n' "$1"
  fi
  exit 2
}

kind=$1
shift
case "$kind" in
  guard)
    [ -z "$PY" ] && refuse "Python 3.11+ not found, so the command cannot be checked."
    "$PY" -P "$DIR/guard_command.py" "$@"
    rc=$?
    [ "$rc" -eq 0 ] && exit 0
    [ "$rc" -ne 2 ] && refuse "the guard failed (exit $rc)."
    exit 2
    ;;
  events) script=events.py; set -- hook ;;
  stop) script=stop_check.py ;;
  prompt) script=human_input.py ;;
  usage) script=usage.py; set -- hook ;;
  route) script=model_route.py ;;
  statusline) script=usage.py; set -- statusline ;;
  *) echo "hook.sh: unknown hook '$kind'" >&2; exit 0 ;;
esac
if [ -z "$PY" ]; then
  [ "$kind" = statusline ] && echo "Claude"
  exit 0
fi
"$PY" -P "$DIR/$script" "$@"
exit 0
