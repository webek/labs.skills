# Local run script contract

Every application ships `run.sh` (Linux/macOS/Git Bash) and `run.ps1` (Windows PowerShell) in the repository root, with the same commands and behavior. Reason: any developer starts any project in this factory the same way, without reading setup docs.

Templates: `.claude/skills/sdlc-implementation/assets/run.sh` and `run.ps1`. The first implementation checkpoint (`CP-001`, walking skeleton) delivers them.

## Commands

| Command | Behavior |
|---|---|
| `setup` | Check prerequisites (print missing tools with install hints and exit non-zero), create `.env` from `.env.example` if missing, install dependencies, start infrastructure containers, apply migrations, seed demo data |
| `dev` | Start infrastructure (if not running) and all application parts in development mode with hot reload; print the URLs and demo credentials |
| `test` | Run unit, integration, and acceptance tests; exit non-zero on failure |
| `lint` | Format check, lint, type check |
| `seed` | (Re)load demo and test data — synthetic only |
| `reset` | Stop everything, delete local volumes and generated data, run `setup` again (asks for confirmation unless `--yes`) |
| `stop` | Stop application processes and infrastructure containers |
| `help` | List commands (default when no command is given) |

## Rules

- Idempotent: running `setup` twice is safe.
- Only prerequisites: Git, Docker (with Compose), and the language runtime(s) chosen in architecture; versions pinned in files the tools read (`.nvmrc`, `global.json`, `.python-version`, `.tool-versions`).
- Infrastructure (DB, cache, queue, mail catcher, object storage) runs from `docker-compose.yml`; no globally installed services.
- Configuration only through `.env` (git-ignored) based on `.env.example` (committed, no real secrets). A variable already set in the environment wins over `.env`, as in docker compose, so CI can set the project name and ports.
- Health check: `dev` waits until each service answers its health endpoint before printing "ready".
- Ports configurable in `.env`; defaults documented in README. Every host port a compose file publishes comes from such a variable (`"${DB_PORT:-5432}:5432"`).
- Non-UI projects (libraries, CLIs, workers) implement the same commands; `dev` runs the CLI/worker with sample input.
- Mobile: `dev` starts the backend and the bundler/emulator instructions; desktop: `dev` launches the app.
- CI runs `./run.sh setup` and `./run.sh test` on a clean runner to prove the contract, isolated per run (next section).

## CI isolation (compose state and ports)

A GitHub-hosted runner gives every job a fresh machine. A self-hosted runner does not: all jobs of all branches, and of every repository registered on the machine, share one Docker daemon, whose containers, volumes, and networks outlive the job (`sdlc/standards/self-hosted-runner.md`). A fixed compose project then carries a database from one run to the next: migrations of a PR branch stay behind, and `main` fails with `relation "…" already exists`. So every CI workflow follows these rules, on any runner:

- **One compose project per run.** Every job that starts containers sets `COMPOSE_PROJECT_NAME` at job level to `ci-${{ github.run_id }}-${{ github.run_attempt }}-<job>` (lowercase letters, digits, `-`, `_`). It overrides a top-level `name:` in the compose file. The run scripts never set it and never let `.env` override it.
- **Always tear down with volumes.** The job's last step is `docker compose -p "$COMPOSE_PROJECT_NAME" down -v --remove-orphans` with `if: always()`, so failed and cancelled runs clean up too. `./run.sh stop` (`docker compose stop`) keeps the volumes and is never the CI teardown.
- **No host port collisions.** Before `setup`, the job sets every published-port variable of `.env.example` to a free port of the machine, so jobs running at the same time on one Docker host do not collide. Tests reach services through those variables, never through a hard-coded port.
- **No global names.** Compose files have no `container_name:` and no fixed `name:` on volumes or networks: such names are global on the daemon and defeat the project name.

```yaml
jobs:
  build-test:
    runs-on: ${{ vars.SDLC_RUNS_ON || 'ubuntu-latest' }}
    env:
      COMPOSE_PROJECT_NAME: ci-${{ github.run_id }}-${{ github.run_attempt }}-build-test
    steps:
      - uses: actions/checkout@v4
      - name: Free host ports
        run: |
          for v in DB_PORT API_PORT; do   # STACK: every published-port variable of .env.example
            p=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
            echo "$v=$p" >> "$GITHUB_ENV"
          done
      - run: ./run.sh setup
      - run: ./run.sh lint
      - run: ./run.sh test
      - name: Tear down containers and volumes
        if: always()
        run: docker compose -p "$COMPOSE_PROJECT_NAME" down -v --remove-orphans
```

`down` with `-p` finds the project by name and needs no compose file. A workflow that calls `pwsh ./run.ps1` keeps the same `env`, port step, and teardown.

## Captured runs for agents

Agents never stream tests, lint, builds, or any other long local command into the conversation: every turn re-reads that output and burns tokens. They run it through `sdlc/tools/run_capture.py` and read a small JSON status instead:

```bash
python sdlc/tools/run_capture.py --id test -- ./run.sh test                    # Linux/macOS/Git Bash
python sdlc/tools/run_capture.py --id lint -- pwsh -NoProfile -File run.ps1 lint   # Windows
```

The tool prints two lines (status and the result file) and writes:

- `.sdlc/runs/<id>-<UTC yyyymmddTHHMMSS>.json` + `.log` — this run, the path the tool prints; history trimmed per id (`--keep`, default 20; `0` keeps all); next to the runner's records, so the dashboard lists these runs too (`spec.py` and `runner.py` skip them by `kind: capture`);
- `.sdlc/runs/latest/<id>.json` + `.log` — a copy of the newest run of an id, for people and scripts. Parallel sessions (developer worktrees) share `.sdlc/runs/`, so another session may replace `latest/` between your run and your read.

The JSON status carries `success`, `status` (`ok` | `error` | `timeout` | `killed`), `exit`, test counters summed over every recognized suite (pytest, unittest, Jest, Vitest, Maven/Surefire, dotnet, Go; `null` when none is recognized — then `success` and `summary_tail` decide), `error_excerpt` (only on failure: up to 25 lines that look like a failure, each `L<line>: <text>` with the log's line number), `summary_tail` (the last lines of the output), and the `log`/`result_file` paths of this run. Rules:

- Run the command through `run_capture.py`, read the result file it printed, and decide from that file alone.
- Open the full log only on failure, in bounded line ranges around the `error_excerpt` numbers — never whole-file.
- The tool exits with the command's exit code (124 on timeout, 127 when the command cannot start), so plain exit-code checks keep working.
- Use `--timeout SECONDS` for anything that must not run forever; on expiry the process tree is killed and the status says `timeout`.
- Records always land in the main checkout's `.sdlc/runs/`, also when the tool is invoked from a subagent worktree.
