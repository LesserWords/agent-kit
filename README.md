# agent-kit

An open kit for agent work in any repo, with any agent tool and any model provider. It picks a model and effort for a task from its tags (type, size, complexity, risk), keeps code inside its egress class (`open`, `private`, `personal`), escalates when a task gets stuck, and checks what a machine can run.

- **[AGENT_MODELS.md](AGENT_MODELS.md)**: terms, how agents use it, per-user and per-repo settings, and the registry: providers, harnesses (Claude Code, agy, opencode, Codex, Pi, chat apps), egress classes, task tags, routing rules, escalation ladder and agent roles. Agents and knowledge bases read this page.
- `scripts/tools/agent_route.py`: the router (`doctor`, `route`, `escalate`, `labels`). Needs [uv](https://docs.astral.sh/uv/); dependencies are declared in the script.
- `scripts/kit/agent-kit-rules.tmpl`: the rules `agent-route adopt` copies into a repo as `.agents/rules/agent-kit.md`.
- `scripts/kit/gate.py`: the two-place gate `agent-route adopt --gate` copies into a repo as `.agents/gate.py`. Heavy checks (and a review, if the repo sets one) run on the developer's machine before each push; the pre-push hook posts a receipt as the commit status `agent-kit/gate`. CI (`scripts/kit/agent-kit-ci.yml.tmpl`, seeded once as `.github/workflows/agent-kit.yml`) runs the essential checks on every ready PR and only the touched areas the receipt does not cover; `release/*` PRs run every touched area and deep checks run by manual dispatch. Settings and areas: `.agents/project.yaml`, documented at the top of `gate.py`.
- `scripts/install/`: puts `agent-route` on PATH (Windows: `install-agent-route.ps1`, Linux and macOS: `install-agent-route.sh`).

```
uv run scripts/tools/test_agent_route.py
uv run --with pyyaml scripts/kit/test_gate.py
agent-route doctor
agent-route route --type feature --size M --complexity medium --risk low
```

Set up a repo, new or existing: `agent-route adopt --repo . [--egress open] [--gate]` shows what it would write; add `--write` to apply. Then `agent-route check --level essential|heavy|deep` runs the repo's checks, and with the gate, `python .agents/gate.py install-hook` once per clone.

Planned: onboarding for contributors.

MIT licensed.
