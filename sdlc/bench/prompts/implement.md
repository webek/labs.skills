You implement one task in this repository. Client brief: `docs/brief.md`. Design: `docs/design.md`. Earlier tasks
are already committed; do not redo them.

Your task is `{task_file}`:

```yaml
{task_body}
```

Rules:
- Implement exactly this task. Follow the design and the brief's technical contract.
- Before you write a larger piece of logic, check whether existing code already covers it and whether a smaller,
  simpler solution exists.
- Add the tests the task names. Run `dotnet build` and `dotnet test` from the repository root and fix every failure.
  Never weaken or delete a test to make it pass.
- Finish with `git add -A` and `git commit -m "{task_id}: {task_title}"`. Reply with one line: `done`, or what is
  not finished and why.
