---
type: Fixed
ids: TASK-328
---
- Benchmark: `run --remote` accepts repositories on GitHub Enterprise hosts (`<tenant>.ghe.com`, GitHub Enterprise Server) as well as github.com; the host is stored in `manifest.json` and set as `GH_HOST` for the benchmark's `gh` calls, the scripted admin step, and the tool sessions, so no call falls back to github.com.
