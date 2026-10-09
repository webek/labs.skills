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
- Configuration only through `.env` (git-ignored) based on `.env.example` (committed, no real secrets).
- Health check: `dev` waits until each service answers its health endpoint before printing "ready".
- Ports configurable in `.env`; defaults documented in README.
- Non-UI projects (libraries, CLIs, workers) implement the same commands; `dev` runs the CLI/worker with sample input.
- Mobile: `dev` starts the backend and the bundler/emulator instructions; desktop: `dev` launches the app.
- CI runs `./run.sh setup` and `./run.sh test` on a clean runner to prove the contract.
