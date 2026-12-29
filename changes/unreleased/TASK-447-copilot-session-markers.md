---
type: Security
ids: TASK-447
---
- autopilot.py run and runner.py run refuse to start inside a GitHub Copilot CLI session (COPILOT_CLI, COPILOT_AGENT_SESSION_ID) and inside any session that sets AI_AGENT; presence.py reads the session ID of the Copilot CLI from COPILOT_AGENT_SESSION_ID.
