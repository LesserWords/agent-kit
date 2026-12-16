# agent-kit

An open kit for agent work in any repo, with any agent tool and any model provider. It picks a model and effort for a task from its tags (type, size, complexity, risk), keeps code inside its egress class (`open`, `private`, `personal`), escalates when a task gets stuck, and checks what a machine can run.

- **[AGENT_MODELS.md](AGENT_MODELS.md)**: terms, how agents use it, per-user and per-repo settings, and the registry: providers, harnesses (Claude Code, agy, opencode, Codex, Pi, chat apps), egress classes, task tags, routing rules, escalation ladder and agent roles. Agents and knowledge bases read this page.
- `scripts/tools/agent_route.py`: the router (`doctor`, `route`, `escalate`, `labels`). Needs [uv](https://docs.astral.sh/uv/); dependencies are declared in the script.
- `scripts/install/`: puts `agent-route` on PATH (Windows: `install-agent-route.ps1`, Linux and macOS: `install-agent-route.sh`).

```
uv run scripts/tools/test_agent_route.py
agent-route doctor
agent-route route --type feature --size M --complexity medium --risk low
```

Planned: project setup for new and existing repos (`init`, `adopt`), local heavy checks and review with essential CI checks, and onboarding for contributors.

MIT licensed.
