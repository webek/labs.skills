---
type: Fixed
ids: TASK-491
---
- Autopilot and the runner read the date that Codex gives for a usage limit that does not end today (for example: Try again at Jan 20th, 2027 3:45 PM, in the time of the machine) and wait until then; before, that wait was a guess that started at 30 minutes. A date that is over, or that does not exist, is no reset time. The Codex error Quota exceeded. Check your plan and billing details. is a billing error and no longer a usage limit: Codex stays off until a person starts autopilot again. A line of Codex output that is JSON but no event no longer ends autopilot with an error. One test now gives the same Codex events to autopilot and to the runner and requires the same verdict.
