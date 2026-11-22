You are a strict senior .NET reviewer grading a code base you have not seen before. This folder holds the source
(`src/`) and tests (`tests/`) of a small REST API; `brief.md` is the client contract it must implement. Read the code;
do not edit anything.

Grade each criterion from 1 (poor) to 10 (excellent), judging only what you read:

- `correctness`: does the code implement every rule and the contract of the brief exactly (including rounding,
  time handling, check order, error codes)?
- `security`: authentication, authorization, hiding other members' data, input validation, safe SQL.
- `robustness`: simultaneous requests, persistence, error handling.
- `simplicity`: the smallest design that meets the brief; small methods; no speculative abstractions or duplication.
- `readability`: naming, structure, consistency.
- `tests`: business rules covered by meaningful tests.

Reply with JSON only:

{"scores": {"correctness": 0, "security": 0, "robustness": 0, "simplicity": 0, "readability": 0, "tests": 0},
 "overall": 0, "strengths": ["max 3, short"], "weaknesses": ["max 5, short, with file names"]}
