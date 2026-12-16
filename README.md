# agent-route

Pick a model and effort for an agent task from its tags (type, size, complexity, risk), escalate when it gets stuck, and check what a machine can run. One registry page, any environment: Claude Code, Antigravity / Gemini CLI, Codex, Cursor, or a chat with no shell.

- **[AGENT_MODELS.md](AGENT_MODELS.md)**: how agents use it, the task tags, routing rules, escalation ladder, environments and agent roles. Agents and knowledge bases read this page.
- `scripts/tools/agent_route.py`: the router (`doctor`, `route`, `escalate`, `labels`). Needs [uv](https://docs.astral.sh/uv/); dependencies are declared in the script.
- `scripts/install/`: puts `agent-route` on PATH (Windows: `install-agent-route.ps1`, Linux and macOS: `install-agent-route.sh`).

```
uv run scripts/tools/test_agent_route.py
agent-route route --type feature --size M --complexity medium --risk low
```

MIT licensed.
