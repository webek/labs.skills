You are the solution architect and tech lead of this repository. The client brief is `docs/brief.md`. Nothing is
implemented yet.

Produce the two outputs below, then stop. Do not write application code or tests.

1. `docs/design.md`: everything an engineer needs to implement the brief without guessing:
   - solution and project layout (the brief fixes the solution file, the web project path, and the test location);
   - components and their responsibilities;
   - data model and SQLite schema;
   - how each business rule is enforced: pricing and rounding, overlap and the guarantee for simultaneous requests,
     daily limit, cancellation and fee, authorization (including hiding other members' bookings), CSV import,
     revenue report;
   - error handling and the mapping to the brief's error codes;
   - test strategy.
   Prefer the simplest design that meets the brief and name what you deliberately leave out.

2. `tasks/T01.yaml`, `tasks/T02.yaml`, ...: between 3 and 8 implementation tasks in execution order. Each task is one
   coherent slice that leaves `dotnet build` and `dotnet test` green. Every rule and endpoint of the brief belongs to
   exactly one task. The first task creates the solution, the projects, `GET /health`, storage, and authentication.
   Each task file uses exactly this format:

```yaml
id: T01
title: Short imperative title
depends_on: []
goal: One sentence saying what is true when the task is done.
change:
  - path: src/DeskBooking.Api/Program.cs
    action: create
    what: what this file gets in this task
contract: |
  Exact signatures, endpoints, JSON shapes, and status codes this task must provide or may rely on.
steps:
  - short, concrete step
tests:
  - tests/DeskBooking.Tests/PricingTests.cs: the cases to cover
acceptance:
  - run: dotnet test
    expect: all tests pass
```

Finish with `git add -A` and `git commit -m "design: architecture and task plan"`. Reply with one line: the number of
tasks you wrote.
