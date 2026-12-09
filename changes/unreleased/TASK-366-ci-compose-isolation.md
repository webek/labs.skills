---
type: Fixed
ids: TASK-366
---
- CI on a self-hosted runner: the run-script standard, the self-hosted runner and quality standards, the devops-engineer agent, and the walking-skeleton step require one compose project per CI run (`COMPOSE_PROJECT_NAME` from `github.run_id`), a `docker compose down -v` teardown in an `if: always()` step, and host ports chosen per run; the `run.sh`/`run.ps1` templates let a variable set in the environment win over `.env`. Before, a fixed compose project kept the database volume between runs of all branches on one Docker host, so migrations of one branch broke CI for every other.
