---
type: Fixed
ids: TASK-488
---
- Autopilot no longer takes a failed Codex round for a usage limit or a billing error because Codex had tried a request again after a 429 or a 402 earlier in that turn: the error that ended the turn (turn.failed) decides, so three such rounds stop the run instead of thirteen rounds and a week of waits. A reset time in an error event of Codex wins over a time in its stderr. When the run stops because state.json could not be read, the message names the file and no longer a task that waits for a decision. A decision on a gate or a checkpoint made just before autopilot began to wait for people starts a round when that wait reaches its time limit, instead of stopping the run. The guide says when a decision starts no round (the run ends with that round), and that Ctrl+C during a CI test run can take up to 60 seconds.
