Review the code in this repository against the client brief `docs/brief.md` (the contract){design_note}. Do not
edit any file.

Look for, in this order: contract violations (routes, status codes, error codes, check order, JSON shape, date,
timestamp and money format), wrong business rules (go through every rule of the brief, including rounding, time and
time-zone handling), security (authentication, authorization, other users' data), concurrency (simultaneous requests
the brief names), persistence across restarts, missing tests for business rules, and needless complexity (large
methods, speculative abstractions, duplication).

Severity: `blocker` = the contract or a rule is broken; `major` = a likely bug, security issue, or missing test of a
rule; `minor` = quality only.

Reply with JSON only, no other text, at most 15 findings, most important first:

{"findings": [{"severity": "blocker|major|minor", "file": "path", "issue": "what is wrong", "fix": "what to change"}]}
