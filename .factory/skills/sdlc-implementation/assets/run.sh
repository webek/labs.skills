#!/usr/bin/env bash
# Local run script. Contract: sdlc/standards/run-script.md
# Adapt the functions marked STACK to the technology chosen in the architecture ADRs.
set -euo pipefail
cd "$(dirname "$0")"

REQUIRED_TOOLS=(git docker)          # STACK: add runtimes, e.g. node dotnet python3
APP_URLS="http://localhost:8080"     # STACK: printed by 'dev'
DEMO_LOGIN="demo@example.com / Demo123!demo"

info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

load_env() {
  [ -f .env ] || { cp .env.example .env; info "created .env from .env.example"; }
  # Read KEY=VALUE lines without executing the file (values may contain spaces, $, or quotes).
  # A variable already set in the environment wins (as in docker compose): CI sets COMPOSE_PROJECT_NAME and ports.
  local key value
  while IFS='=' read -r key value || [ -n "$key" ]; do
    key="${key%$'\r'}"; value="${value%$'\r'}"
    [[ "$key" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*$ ]] || continue
    key="${BASH_REMATCH[1]}"
    [ -n "${!key+x}" ] && continue
    value="${value#"${value%%[![:space:]]*}"}"; value="${value%"${value##*[![:space:]]}"}"
    [[ "$value" =~ ^\"(.*)\"$ || "$value" =~ ^\'(.*)\'$ ]] && value="${BASH_REMATCH[1]}"
    export "$key=$value"
  done < .env
}

check_prereqs() {
  local missing=()
  for t in "${REQUIRED_TOOLS[@]}"; do command -v "$t" >/dev/null 2>&1 || missing+=("$t"); done
  docker compose version >/dev/null 2>&1 || missing+=("docker-compose-plugin")
  if [ ${#missing[@]} -gt 0 ]; then
    fail "missing tools: ${missing[*]} (see README.md#prerequisites)"
  fi
}

infra_up() {
  [ -f docker-compose.yml ] || return 0
  docker compose up -d --wait
}

install_deps() { :; }   # STACK: npm ci / dotnet restore / pip install -r requirements.txt
migrate()      { :; }   # STACK: apply database migrations
seed_data()    { :; }   # STACK: load synthetic demo data (never real personal data)
start_apps()   { :; }   # STACK: start all app parts with hot reload; wait for health endpoints
run_tests()    { :; }   # STACK: unit + integration + acceptance; non-zero exit on failure
run_lint()     { :; }   # STACK: format check, lint, type check
stop_apps()    { :; }   # STACK: stop app processes started by start_apps

cmd_setup() { check_prereqs; load_env; install_deps; infra_up; migrate; seed_data; info "setup complete"; }
cmd_dev()   { load_env; infra_up; start_apps; info "ready: $APP_URLS  (demo: $DEMO_LOGIN)"; }
cmd_test()  { load_env; infra_up; run_tests; }
cmd_lint()  { run_lint; }
cmd_seed()  { load_env; infra_up; seed_data; }
cmd_stop()  { stop_apps; [ -f docker-compose.yml ] && docker compose stop; info "stopped"; }
cmd_reset() {
  if [ "${1:-}" != "--yes" ]; then
    read -r -p "Delete local volumes and data, then run setup? [y/N] " a
    [ "$a" = "y" ] || [ "$a" = "Y" ] || exit 1
  fi
  stop_apps
  [ -f docker-compose.yml ] && docker compose down -v
  cmd_setup
}
cmd_help() {
  cat <<'EOF'
Usage: ./run.sh <command>
  setup   check prerequisites, install, start infrastructure, migrate, seed
  dev     start everything in development mode and print URLs
  test    run all automated tests
  lint    format check, lint, type check
  seed    reload synthetic demo data
  reset   delete local data and run setup again (--yes to skip confirmation)
  stop    stop application and infrastructure
EOF
}

case "${1:-help}" in
  setup|dev|test|lint|seed|stop|help) "cmd_$1" ;;
  reset) shift; cmd_reset "${1:-}" ;;
  *) cmd_help; exit 1 ;;
esac
