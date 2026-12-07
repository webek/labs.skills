---
type: Added
ids: TASK-356
---
- Benchmark: `e2e.py run --like <manifest.json of another run>` and `--template-ref <commit>` take the factory template, the brief, the client's answers, and every text the agent receives from that commit while the benchmark scripts stay current; `--like` refuses to start when the brief, the answers, or the prompt would differ; the manifest records `template_ref` and `bench_commit`, the report shows both and lists the inputs in which compared runs differ; with `--like` the client files get the other run's start date; `probe` takes the same options and records the template in `summary.json`; `run-unattended.ps1` and `preflight-run.ps1` take `-Like` / `-TemplateRef`.
