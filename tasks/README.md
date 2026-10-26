# Task specs

One YAML file per small Backlog task: `tasks/<BACKLOG-ID>.yaml` (for example `TASK-345.yaml`). Each spec is run
in a fresh headless agent session by `python sdlc/tools/runner.py run` (started by a person).

- Format and rules: [sdlc/standards/task-spec.md](../sdlc/standards/task-spec.md)
- Template: [_template.yaml](_template.yaml) (files starting with `_` are not specs)
- New spec: `python sdlc/tools/spec.py new TASK-345 --role developer --branch feature/TASK-345-slug`
- Check: `python sdlc/tools/spec.py validate TASK-345`, preview the prompt: `python sdlc/tools/spec.py brief TASK-345`
- What can run now: `python sdlc/tools/spec.py ready`
