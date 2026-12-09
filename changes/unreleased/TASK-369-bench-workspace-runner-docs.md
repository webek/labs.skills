---
type: Fixed
ids: TASK-369
---
- Benchmark: the selftest row `workspace without the benchmark` passes again, so the CI job `factory` is green. `wsl-distro.ps1` and the self-hosted runner standard named the benchmark's runner scripts, and both files are copied into the application workspace; they now name only the factory's own scripts. The row names each of its conditions, and the files that mention the benchmark, when it fails.
