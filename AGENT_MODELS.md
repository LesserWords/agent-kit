---
type: doc
description: Single source for which model and effort an agent task gets, per environment. Task tags, routing rules, the escalation ladder and the current agent dispositions, read by scripts/tools/agent_route.py and by any agent through gbrain.
---
# Agent models

> Which model, provider and effort a task gets, in any agent tool and any repo, and where a repo's code may go. Agents read this page directly or through a knowledge base that indexes it; where `agent-route` is on PATH, it reads the same YAML block below and answers for them.

## Terms

- **Tier** (`fast`, `default`, `heavy`) and **effort** (`low` … `max`): how much model a task gets. The `ladder` orders them.
- **Provider:** who serves the model (`anthropic`, `openrouter`, `antigravity`, `local`). It maps each tier to a model id, names the API key's env variable (never its value) and has a **data policy**: `local`, `contract`, `zdr` (zero data retention) or `retains`.
- **Harness:** the tool the agent runs in (Claude Code, agy, opencode, Codex, Pi, a chat app). It lists the providers it can use, the ones its own sign-in covers (`signs_in`), how to launch it with a model and effort, and the version its adapter was checked on (`tested`).
- **Egress class** of a repo (`open`, `private`, `personal`): which data policies its code may reach. Set it in the repo's `.agents/project.yaml` (`egress: open`); without it the repo is `private`.

## How an agent uses it

`agent-route` is the router `scripts/tools/agent_route.py`, put on PATH by `scripts/install/install-agent-route.ps1` (Windows) or `.sh` (Linux, macOS). It works from any repo on that machine.

1. **Check the machine** once per session: `agent-route doctor` lists the tools, each installed harness against its `tested` version, the providers you can reach, the repo's egress class, `agy` sign-in and quota, risky grants, and drift between the repo's `.claude/agents/*.md` models and `agents` below (`--repo <path>` for another repo).
2. **Tag the task** with the fields in `task_tags` (type, size, complexity, risk, status). On GitHub the tags are labels `type:…`, `size:…`, `complexity:…`, `risk:…`; status is the issue state. Missing tags default to `edit`, `M`, `medium`, `low`.
3. **Route it:** `agent-route route --type feature --size M --complexity medium --risk low [--files 6]`, or `--issue 42` to read the labels (flags still win). It picks the first provider of the harness that the egress class allows, that you can reach and that has the tier, and prints the model, the launch command, the next rung and whether read-only work may be delegated. `--harness` and `--egress` override; `--json` for scripts. Without a shell, apply `routing` and `egress` below by hand.
4. **Escalate** when a trigger in `escalation.triggers` fires: `agent-route escalate --from default/medium` gives the next rung. Past the last rung, stop and ask the owner.
5. **Check how routing goes:** `route` and `escalate` add one line to a local log (`~/.local/state/agent-kit/routes.jsonl`, or `$AGENT_KIT_STATE`): tags, tier, tool, provider and the repo folder name, never task text. `AGENT_KIT_NO_LOG=1` turns it off. `agent-route stats [--days 30]` shows the escalation rate (routes start too low when high), the catch-all share (tasks untagged or rules too generic when high), the heavy share (cost) and the rungs that escalate most.

Rules that never change with the route: review agents run on `heavy` set explicitly; the project's checks and reviews run whatever model wrote the code; a delegate is read-only and only for code its egress class allows.

## Per user and per repo

- `~/.config/agent-kit/local.yaml` (or `$AGENT_KIT_LOCAL`), optional:
  ```
  providers: [anthropic, openrouter, local]   # the ones you can use, in order of preference
  harness: opencode                           # default tool when none is detected
  ```
- `.agents/project.yaml` in a repo: `egress: open | private | personal`, and `checks` with three levels: `essential` (before each commit and in CI), `heavy` (before each push) and `deep` (on request). `agent-route check --level <level>` runs them.
- Keys stay in your environment or your tools' own config. The kit only checks that the variable exists.
- **New machine or new collaborator:** in a clone of the kit, `uv run scripts/tools/agent_route.py onboard` shows what it would set up and runs `doctor`; `--write` creates `local.yaml` (detected tool, reachable providers) and adds a short pointer to the global rules of each agent tool set up there (`~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md`, `~/.codex/AGENTS.md`). It names the PATH installer and, when gbrain is installed, the command to index the kit in their own brain. Each collaborator keeps their own gbrain; the kit holds only what is shared. Ready means `doctor` shows no `[MISS]`.
- **Working with others on a GitHub repo:** `agent-route protect --repo .` shows a `.github/CODEOWNERS` seed and the base branch's protection (PRs only, one code-owner approval, stale approvals dismissed, no force pushes or deletions, the gate's `essential` job required when the repo has it; admins not enforced, so a sole maintainer can still merge with `--admin`). `--apply` writes CODEOWNERS and sets it. Private repos on GitHub Free have no branch protection.

## New project with agents

1. Run `agent-route adopt --repo <path> --egress <class>` (or `init` for a new folder). It shows what it would write; add `--write` to apply. It adds:
   - `.agents/rules/agent-kit.md`: kit-owned rules, the same in every repo. Never edit them there; change `scripts/kit/agent-kit-rules.tmpl` in the kit and run `adopt --write` again.
   - `.agents/project.yaml`: repo-owned. Egress class and the check commands it found (Makefile, package.json, pyproject, Cargo, Go, `scripts/check.sh`). Review and edit it.
   - one import line, `@.agents/rules/agent-kit.md`, in `AGENTS.md`, next to the repo's other rule imports. No `CLAUDE.md`: Claude Code reads `AGENTS.md` and its imports.
   - `.agents/kit.lock`: the hash of the kit rules. `doctor` reports a local edit or a newer kit, and `adopt` never overwrites an edited file without `--force`.
   Rerunning `adopt` on an up-to-date repo changes nothing.
   With `--gate` (for a repo without its own local gate), it also adds:
   - `.agents/gate.py`: kit-owned and locked like the rules. `run` does the essential checks, then each **area** this branch touches (`checks.heavy` is the area `heavy`, touched by every change; `areas:` in `project.yaml` splits work by path, and a review command is an area too). A clean, passing run writes a receipt for that commit; a rerun skips what already passed.
   - the pre-push hook, once per clone: `python .agents/gate.py install-hook` (it never replaces an existing hook; it says what to add).
   - `.github/workflows/agent-kit.yml`, seeded once and then the repo's own: every ready PR runs `essential`, then each touched area the receipt (commit status `agent-kit/gate`) does not cover; `release/*` PRs run every touched area; `deep` runs by manual dispatch. Tools CI needs go in `ci.setup`.
   The receipt is as trustworthy as a push: it catches a forgotten or failed gate, not a deliberate bypass.
2. Each agent file in the repo's `.claude/agents/` names its `model:` (`haiku`, `sonnet`, `opus` or a full id); reviewers `opus`.
3. Add every such agent to `agents` below, with the project's prefix (`myapp-code-reviewer`). `agent-route doctor` in that repo shows what is missing.
4. GitHub labels for the tags: `agent-route labels --repo owner/name` prints the `gh` commands; add `--apply` to create them.
5. Point each tool's global instructions at this page once (`~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md`, `~/.codex/AGENTS.md`, Cursor rules); nothing to copy into each repo.

## Plug in a model, provider or tool

- **Different model for a tier:** change `providers.<name>.tiers`. `{effort}` in a model id is filled in with the routed effort.
- **New provider:** add it under `providers` with `key_env`, `data_policy`, `efforts` and `tiers`, then list it in the harnesses that can use it. Pick the data policy from the provider's terms; when unsure, `retains`.
- **New tool:** add it under `harnesses` with `detect` (an env var it sets, or a binary), `rules`, `providers`, `signs_in`, `launch` (`{provider}`, `{model}`, `{effort}`) and `tested: null`. Check its flags with `--help`, then set `tested` to that version. `doctor` warns on an untested or newer version.
- **New task type:** add it to `task_tags.type` and, if it needs its own route, a rule in `routing`.

After any edit to this block run the tests: `uv run scripts/tools/test_agent_route.py`. They fail when the registry is inconsistent or an agent of this checkout is missing from `agents`.

## Registry

```yaml
version: 2
efforts: [low, medium, high, xhigh, max]   # lowest first
ladder: [fast/low, fast/medium, default/medium, default/high, heavy/medium, heavy/high, heavy/xhigh]

providers:               # who serves the model; key_env names a variable, the kit never reads its value
  anthropic:
    key_env: ANTHROPIC_API_KEY
    data_policy: contract
    efforts: [low, medium, high, xhigh, max]
    tiers: {fast: claude-haiku-5-5, default: claude-sonnet-5-5, heavy: claude-opus-5-5}
  openrouter:
    key_env: OPENROUTER_API_KEY
    data_policy: zdr
    requires: "OpenRouter privacy settings: Zero Data Retention endpoints only, no prompt training"
    efforts: [low, medium, high]
    tiers: {fast: anthropic/claude-haiku-5.5, default: anthropic/claude-sonnet-5.5, heavy: anthropic/claude-opus-5.5}
  antigravity:           # Google quota through the agy sign-in
    data_policy: retains           # consumer terms: treat as kept; open repos only
    efforts: [low, medium, high]
    tiers: {fast: gemini-4-neon-low, default: "claude-sonnet-5-5-{effort}", heavy: "claude-opus-5-5-{effort}"}
  local:                 # Ollama on this machine
    data_policy: local
    efforts: [low, medium]
    tiers: {fast: "qwen3.5:latest"}

egress:                  # a project's class -> data policies its code may reach
  open: [local, contract, zdr, retains]
  private: [local, contract, zdr]
  personal: [local, contract]
default_egress: private  # used when a repo's .agents/project.yaml sets no egress

harnesses:               # where the agent runs. Env markers win over binaries; the last one is the no-shell fallback
  claude-code:
    detect: {env: [CLAUDECODE], bin: [claude]}
    rules: AGENTS.md               # read natively with its @ imports since 2.1.277; a CLAUDE.md would replace it
    providers: [anthropic]
    signs_in: [anthropic]          # a Claude subscription counts as access, no API key needed
    launch: "claude --model {model} --effort {effort}"
    tested: "2.1.319"
  agy:                   # Antigravity CLI and IDE
    detect: {bin: [agy]}
    rules: GEMINI.md
    providers: [antigravity]
    launch: "agy --model {model}"
    tested: "1.5.32"
  opencode:
    detect: {bin: [opencode]}
    rules: AGENTS.md
    providers: [openrouter, anthropic, local]
    launch: "opencode run -m {provider}/{model} --variant {effort}"
    tested: "1.2.15"
  codex:
    detect: {bin: [codex]}
    rules: AGENTS.md
    providers: [openrouter]        # needs a model_providers.openrouter block in ~/.codex/config.toml
    launch: "codex -c model_provider={provider} -m {model} -c model_reasoning_effort={effort}"
    tested: null                   # untested: check `codex --help` before relying on it
  pi:
    detect: {bin: [pi]}
    rules: AGENTS.md
    providers: [openrouter, anthropic, local]
    launch: "pi --provider {provider} --model {model} --thinking {effort}"
    tested: null
  claude-ai:             # web, desktop chat, mobile: no shell, pick the model by hand
    detect: {}
    rules: null
    providers: [anthropic]
    signs_in: [anthropic]
    launch: null

delegation:              # read-only work that may leave the session for a cheaper harness
  harness: agy
  provider: antigravity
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
