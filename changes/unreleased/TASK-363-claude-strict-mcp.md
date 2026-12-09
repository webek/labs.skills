---
type: Fixed
ids: TASK-363
---
- Benchmark: `e2e.py probe|run --tool claude` starts Claude Code with `--strict-mcp-config`, so a session loads no MCP servers or claude.ai connectors of the person who runs it. Before, their tools and instructions were sent to the model in every session and raised the measured usage of the Claude Code run; the factory itself uses no MCP server.
