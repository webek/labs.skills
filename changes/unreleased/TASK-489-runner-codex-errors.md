---
type: Fixed
ids: TASK-489
---
- The runner no longer takes a Codex run for failed, or for a usage limit, because Codex had tried a request again: when the turn completes after such an error the run is ok, and when it fails, the error that ended the turn (turn.failed) decides whether it is a limit or a billing error. Before, a task whose session finished after a 429 that Codex got over ended with the status limit, Codex was marked limited for autopilot too, and the task was queued again. An error event whose error object is empty is read from its top-level message, the reset time of an event wins over a time in a line of stderr, and more than 40 later lines of output no longer hide the error of an event.
