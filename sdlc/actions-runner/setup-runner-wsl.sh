#!/usr/bin/env bash
# Helper for setup-runner.ps1: installs and starts a GitHub Actions self-hosted runner inside WSL2 (Ubuntu).
# Started by setup-runner.ps1 through wsl.exe; each subcommand is one step. Run as root only where noted.
set -euo pipefail

RUNNER_DIR="${RUNNER_DIR:-$HOME/actions-runner}"
cmd="${1:-}"; shift || true

case "$cmd" in
  root-prep)            # as root: packages, systemd, docker group. Arg: the runner user.
    user="$1"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq curl tar git jq unzip ca-certificates python3 >/dev/null
    if ! command -v pwsh >/dev/null; then  # app CI runs pwsh ./run.ps1; GitHub's ubuntu-latest image ships it
      . /etc/os-release
      if [ "${ID:-}" = ubuntu ] || [ "${ID:-}" = debian ]; then
        deb=$(mktemp --suffix=.deb)
        if curl -fsSL "https://packages.microsoft.com/config/${ID:-}/${VERSION_ID:-}/packages-microsoft-prod.deb" -o "$deb" \
           && dpkg -i "$deb" >/dev/null && apt-get update -qq && apt-get install -y -qq powershell >/dev/null; then
          echo "pwsh installed"
        else
          echo "WARN: PowerShell install failed for ${ID:-} ${VERSION_ID:-} (app CI calls pwsh ./run.ps1)"
        fi
        rm -f "$deb"
      else
        echo "WARN: PowerShell not installed: unsupported distro ${ID:-} ${VERSION_ID:-} (app CI calls pwsh ./run.ps1)"
      fi
    fi
    if getent group docker >/dev/null; then usermod -aG docker "$user"; fi
    if [ "$(ps -p 1 -o comm= | tr -d ' ')" != "systemd" ]; then
      if ! grep -qs '^systemd=true' /etc/wsl.conf; then
        printf '\n[boot]\nsystemd=true\n' >> /etc/wsl.conf
      fi
      echo "NEED_RESTART: systemd was not running; enabled in /etc/wsl.conf"
      exit 10
    fi
    echo "prep ok"
    ;;
  download)             # as the runner user: latest runner release into $RUNNER_DIR
    if [ -x "$RUNNER_DIR/config.sh" ]; then echo "runner already downloaded in $RUNNER_DIR"; exit 0; fi
    tag=$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name)
    ver="${tag#v}"
    mkdir -p "$RUNNER_DIR"
    curl -fsSL "https://github.com/actions/runner/releases/download/${tag}/actions-runner-linux-x64-${ver}.tar.gz" \
      | tar -xz -C "$RUNNER_DIR"
    echo "downloaded runner $ver to $RUNNER_DIR"
    ;;
  root-deps)            # as root: the runner's own dependencies. Arg: runner dir.
    cd "$1" && ./bin/installdependencies.sh >/dev/null && echo "dependencies ok"
    ;;
  root-forget)          # as root: drop a registration that GitHub no longer lists. Args: runner dir, url, name.
    cd "$1"
    [ -f .runner ] || exit 0
    was="$(jq -r .gitHubUrl .runner)"; name="$(jq -r .agentName .runner)"
    if [ "${was,,}" != "${2,,}" ] || [ "$name" != "$3" ]; then echo "$1 is registered as $name for $was, not as $3 for $2: nothing removed" >&2; exit 3; fi
    echo "GitHub no longer lists the runner $name: removing its service and its local registration"
    if [ -f .service ]; then ./svc.sh uninstall; fi
    rm -f .runner .runner_migrated .credentials .credentials_migrated .credentials_rsaparams
    ;;
  config)               # as the runner user: register. Args: url name labels. Token on stdin (first line).
    url="$1"; name="$2"; labels="$3"
    IFS= read -r token || true
    token="${token#$'\xef\xbb\xbf'}"; token="${token%$'\r'}"
    cd "$RUNNER_DIR"
    if [ -f .runner ]; then echo "runner already configured ($(jq -r .agentName .runner)); skipping"; exit 0; fi
    [ -n "$token" ] || { echo "no registration token on stdin" >&2; exit 2; }
    # the runner reads the token from its environment: a command line is readable by every user of the distro
    ACTIONS_RUNNER_INPUT_TOKEN="$token" ./config.sh --unattended --url "$url" --name "$name" --labels "$labels" --replace --work _work
    ;;
  root-service)         # as root: install and start the systemd service. Args: runner dir, runner user.
    cd "$1"
    # svc.sh writes the unit name of this runner directory to .service; one service per runner directory
    if [ ! -f .service ] || [ ! -f "/etc/systemd/system/$(cat .service)" ]; then ./svc.sh install "$2"; fi
    ./svc.sh start || true
    ./svc.sh status | head -n 5
    ;;
  check)                # as the runner user: tools the factory's workflows and app CI use
    for t in git curl tar python3 jq pwsh; do printf '%-8s %s\n' "$t" "$(command -v $t || echo MISSING)"; done
    if docker version --format '{{.Server.Version}}' >/dev/null 2>&1; then
      echo "docker   $(docker version --format '{{.Server.Version}}')"
    else
      echo "docker   NOT REACHABLE for $(id -un) (enable Docker Desktop > Settings > Resources > WSL integration for this distro; then wsl --shutdown)"
    fi
    curl -fsS -o /dev/null https://api.github.com && echo "github.com reachable" || echo "github.com NOT reachable (setup-python/setup-node/gitleaks download from it)"
    ;;
  *)
    echo "usage: $0 root-prep <user> | download | root-deps <dir> | root-forget <dir> <url> <name> | config <url> <name> <labels> | root-service <dir> <user> | check" >&2
    exit 2
    ;;
esac
