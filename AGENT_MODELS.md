---
type: doc
description: Single source for which model and effort an agent task gets, per environment. Task tags, routing rules, the escalation ladder and the current agent dispositions, read by scripts/tools/agent_route.py and by any agent through gbrain.
---
# Agent models

> Which model and effort a task gets, in any environment and any repo. Agents read this page directly or through a knowledge base that indexes it; where `agent-route` is on PATH, it reads the same YAML block below and answers for them.

## How an agent uses it

`agent-route` is the router `scripts/tools/agent_route.py`, put on PATH by `scripts/install/install-agent-route.ps1` (Windows) or `.sh` (Linux, macOS). It works from any repo on that machine.

1. **Check the machine** once per session: `agent-route doctor` lists the tools, the environment, `agy` sign-in and quota, risky grants, and drift between the current repo's `.claude/agents/*.md` models and `agents` below (`--repo <path>` for another repo).
2. **Tag the task** with the fields in `task_tags` (type, size, complexity, risk, status). On GitHub the tags are labels `type:…`, `size:…`, `complexity:…`, `risk:…`; status is the issue state. Missing tags default to `edit`, `M`, `medium`, `low`.
3. **Route it:** `agent-route route --type feature --size M --complexity medium --risk low [--files 6]`, or `agent-route route --issue 42` to read the labels (flags still win). It prints the tier, effort, model for this environment, the next rung, and whether read-only work may go to `agy`. `--json` for scripts. Without a shell (claude.ai web or mobile), apply `routing` below by hand: first rule that matches wins.
4. **Escalate** when a trigger in `escalation.triggers` fires: `agent-route escalate --from default/medium` gives the next rung. Past the last rung, stop and ask the owner.

Rules that never change with the route: review agents run on `heavy` set explicitly; tests, `check.py` and reviews always run on Claude; `agy` is read-only and code repos only (it sends file contents to Google).

## New project with agents

1. Each agent file in the repo's `.claude/agents/` names its `model:` (`haiku`, `sonnet`, `opus` or a full id); reviewers `opus`.
2. Add every such agent to `agents` below, with the project's prefix (`myapp-code-reviewer`). `agent-route doctor` in that repo shows what is missing.
3. GitHub labels for the tags: `agent-route labels --repo owner/name` prints the `gh` commands; add `--apply` to create them.
4. Point each agent's global instructions at this page once (`~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md`, `~/.codex/AGENTS.md`, Cursor rules); nothing to copy into each repo.
5. Code repos may use `agy` for read-only work; repos with private or entity data follow their own `AGENTS.md` on external tools.

## Plug in another model or environment

- **Model in an existing environment:** change the tier's entry under `environments.<env>.tiers`.
- **New environment** (Cursor, another CLI): add it under `environments` with `detect` (an env var or a binary on PATH), its `tiers` and the `efforts` it accepts. `{effort}` in a model id is filled in with the routed effort.
- **New task type:** add it to `task_tags.type` and, if it needs its own route, a rule in `routing`.

After any edit to this block run the tests: `uv run scripts/tools/test_agent_route.py`. They fail when an agent of this checkout is missing from `agents`.

## Registry

```yaml
version: 1
ladder: [fast/low, fast/medium, default/medium, default/high, heavy/medium, heavy/high, heavy/xhigh]

environments:            # first detected one wins for `route`; order matters
  claude-code:
    detect: {env: [CLAUDECODE], bin: [claude]}
    efforts: [low, medium, high, xhigh, max]
    tiers: {fast: claude-haiku-5-5, default: claude-sonnet-5-5, heavy: claude-opus-5-5}
  agy:                   # Antigravity CLI and IDE; Google quota, separate from the Claude plan
    detect: {bin: [agy]}
    efforts: [low, medium, high]
    tiers: {fast: gemini-4-neon-low, default: "claude-sonnet-5-5-{effort}", heavy: "claude-opus-5-5-{effort}"}
  claude-ai:             # web, desktop chat, mobile: no shell, pick the model by hand
    detect: {}
    efforts: [low, medium, high]
    tiers: {fast: claude-haiku-5-5, default: claude-sonnet-5-5, heavy: claude-opus-5-5}

delegation:              # read-only work that may leave Claude for agy
  env: agy
  model: gemini-4-neon-low
  types: [lookup, research, docs]
  max_risk: low
  min_files: 3           # below this the ~20k-token, ~15 s overhead is not worth it

task_tags:
  type: [lookup, docs, edit, bugfix, feature, refactor, test, research, design, review, orchestration]
  size: [S, M, L]                 # S: 1-2 files, under an hour; M: a few files; L: cross-cutting or multi-session
  complexity: [low, medium, high] # high: unclear cause, concurrency, migrations, new architecture
  risk: [low, medium, high]       # high: security, money, data loss, public or published output
  status: [todo, doing, blocked, review, done]

routing:                 # first match wins; a list in `when` means any of these values
  - {when: {type: [review]}, tier: heavy, effort: high, pin: true}
  - {when: {type: [orchestration, design]}, tier: heavy, effort: high}
  - {when: {risk: [high]}, tier: heavy, effort: high}
  - {when: {complexity: [high]}, tier: heavy, effort: medium}
  - {when: {size: [L]}, tier: heavy, effort: medium}
  - {when: {type: [lookup], size: [S]}, tier: fast, effort: low}
  - {when: {type: [lookup, docs, research], complexity: [low]}, tier: fast, effort: medium}
  - {when: {}, tier: default, effort: medium}

escalation:
  triggers:
    - two attempts failed on the same blocker
    - tests still red after a fix
    - a reviewer finding rated high
    - scope grew past the tagged size
    - status set to blocked
  pinned_rungs_never_drop: true   # a pinned route (reviews) is never routed lower

agents:                  # current dispositions; doctor warns when a repo's .claude/agents disagree
  orchestrator: {tier: heavy, effort: high}        # plans, splits and merges work
  implementer: {tier: default, effort: medium}     # one session per PR or slice
  reviewer: {tier: heavy, effort: high}            # every code or content reviewer
  reader: {tier: fast, effort: low}                # lookups with sources, no edits
```
