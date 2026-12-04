---
type: Fixed
ids: TASK-335
---
- Dashboard: `opentelemetry-api` is pinned to 1.45.3 in `sdlc/dashboard/requirements.txt`. It is a dependency of FastAPI that was not pinned, and FastAPI 0.165.0 calls `get_logger` in a way that opentelemetry-api 1.46.0 no longer accepts, so on a new install every request to the dashboard server failed with `TypeError: get_logger() takes 1 positional argument ...` and the `dashboard` check was red. An existing dashboard environment is reinstalled on the next `python sdlc/tools/dashboard.py up`.
