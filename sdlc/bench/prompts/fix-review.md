A reviewer checked this repository against the client brief `docs/brief.md`. Fix every `blocker` and `major`
finding below; fix a `minor` one only when it is trivial. When a finding is wrong, leave the code and say why in your
reply.

```json
{findings}
```

Add a test for every business rule you fix. Run `dotnet build` and `dotnet test` from the repository root until both
pass; never weaken or delete a test. Finish with `git add -A` and `git commit -m "fix: review findings"`. Reply with
one line per finding: fixed, or rejected and why.
