#!/bin/sh
# Runs a factory hook for Claude Code (.claude/settings.json). Usage:
#   hook.sh guard [--only-write <prefix>...]   PreToolUse: fails CLOSED (exit 2) if Python cannot run
#   hook.sh events | stop | prompt             logging and helper hooks: fail OPEN, never block the agent
# Hook commands run in Git Bash on Windows; Python 3.10+ is required (python3, python, or py).
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PY=""
for c in python3 python py; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c "import sys; sys.exit(sys.version_info < (3, 10))" >/dev/null 2>&1; then
    PY=$c
    break
  fi
done

kind=$1
shift
case "$kind" in
  guard)
    if [ -z "$PY" ]; then
      echo "Blocked by factory guard: Python 3.10+ not found, so the command cannot be checked." >&2
      exit 2
    fi
    "$PY" "$DIR/guard_command.py" "$@"
    rc=$?
    [ "$rc" -eq 0 ] && exit 0
    [ "$rc" -ne 2 ] && echo "Blocked by factory guard: the guard failed (exit $rc)." >&2
    exit 2
    ;;
  events) script=events.py; set -- hook ;;
  stop) script=stop_check.py ;;
  prompt) script=human_input.py ;;
  *) echo "hook.sh: unknown hook '$kind'" >&2; exit 0 ;;
esac
[ -z "$PY" ] && exit 0
"$PY" "$DIR/$script" "$@"
exit 0
