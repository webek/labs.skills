The previous work session in this repository ({context}) ended with a failing build or failing tests. Brief:
`docs/brief.md`.

Output of `{command}` (last lines):

```text
{output}
```

Find and fix the cause. Do not weaken or delete tests. Run `dotnet build` and `dotnet test` from the repository root
until both pass, then `git add -A` and `git commit -m "fix: build and tests"`. Reply with one line: `done`, or what is
still failing and why.
