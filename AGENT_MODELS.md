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

**Sharing work between harnesses (optional `share:` block).** A registry may carry a `share:` block: `implementer` maps an egress class to the harness that gets implementer routes (`{open: agy}`), `types` lists the task types that count as implementer work, and `target` is the wanted share per harness (`{agy: 50, claude-code: 50}`). `route` then sends a matching task in that egress class to that harness, unless `--harness` is given; pinned routes (reviews) and types outside the list (tests, design, orchestration) never move, and other egress classes are unchanged. `doctor` prints the preference, the target and the routes logged per harness in one line; `stats` counts routes per harness. The kit ships without it: with no `share:` block, routing is as before. It is a personal setting of whoever keeps the registry, never a repo's: nothing goes into `.agents/project.yaml`.

Rules that never change with the route: review agents run on `heavy` set explicitly; the project's checks and reviews run whatever model wrote the code; a delegate is read-only and only for code its egress class allows.

## Per user and per repo

- `~/.config/agent-kit/local.yaml` (or `$AGENT_KIT_LOCAL`), optional: `providers:` (the ones you can use, in order of preference) and `harness:` (default tool when none is detected). `agent-route onboard --write` creates it.
- `.agents/project.yaml` in a repo: `egress`, `base`, `checks` (`essential`, `heavy`, `deep`), `areas` and `ci.setup`. Reference: [Project kit](docs/project-kit.md).
- Keys stay in your environment or your tools' own config. The kit only checks that the variable exists.

## Kit pages

- [Harnesses](docs/harnesses.md): detection, rules files, sign-ins, launch, versions, adding a tool, delegation.
- [Providers](docs/providers.md): data policies, egress classes, which provider a task gets, adding a provider or model.
- [Project kit](docs/project-kit.md): `adopt` and `init`, kit-owned and repo-owned files, `project.yaml`, agents and labels, `onboard` for a new machine or collaborator.
- [Quality gates](docs/quality-gates.md): essential, heavy and deep checks; areas, receipt, pre-push hook, CI workflow, branch protection (`protect`).
- [Review policy](docs/review-policy.md): who reviews on which model, when, what a review checks, findings, what is never relaxed.
- [UI quality](docs/ui-quality.md): the definition of done for anything a person will see or use: brief, floor check (`ui_floor.py`), screenshots, scored review, report.
- Multi-session delivery: one orchestrator, one session per issue: scope map, hotspot plan, briefs, pre-PR review, merge and close-out.

## New project with agents

1. `agent-route adopt --repo <path> --egress <class>` (`init` for a new folder; `--gate` for the two-place gate), then `--write`. What it writes: [Project kit](docs/project-kit.md); the gate: [Quality gates](docs/quality-gates.md).
2. Each agent file in the repo's `.claude/agents/` names its `model:` (`haiku`, `sonnet`, `opus` or a full id); reviewers `opus`.
3. Add every such agent to `agents` below, with the project's prefix (`myapp-code-reviewer`). `agent-route doctor` in that repo shows what is missing.
4. GitHub labels for the tags: `agent-route labels --repo owner/name` prints the `gh` commands; add `--apply` to create them.
5. Point each tool's global instructions at this page once (`agent-route onboard --write` does it for Claude Code, Gemini and Codex; Cursor rules by hand); nothing to copy into each repo.
6. Working with others: `agent-route protect --repo .` for CODEOWNERS and branch protection ([Quality gates](docs/quality-gates.md)).

## When to use Fable 5.2

Decided 2026-12-17. Fable 5.2 (`claude-fable-5-2`) stays **out of the registry**: `heavy` remains Opus 5.6 and the router never picks Fable. Choose it by hand, per session, for the cases below.

**Use Fable 5.2 for:**
- **Framing work that is still open:** the goal is known but not the approach, the problem statement or the trade-offs. Planning and design of M/L work with several readings (the `grilling` step), ADRs, architecture choices, scope maps for Multi-session delivery.
- **Writing the plan others execute:** a Fable session produces the plan, the briefs and the success criteria; Opus or Sonnet sessions implement them.
- **Cross-domain synthesis:** strategy or product questions that pull from several fields, where Opus tends to stay narrow and miss edge cases at the concept level.
- **Taste-led creative and visual direction** in the Workshop (site or deck design, art direction) when no brand system fixes the choices yet. With a brand kit in place, Opus follows it as well.

**Keep Opus 5.6 (or the routed tier) for:**
- **Implementation**, including the orchestrator that dispatches and merges implementer sessions. Opus executes a specified plan about as well, faster, and at half the price per token; Fable can loop on well-trodden code.
- **Reviews.** They stay `heavy` (Opus) and pinned, as [Review policy](docs/review-policy.md) says. A Fable second read of a branch is optional, only on a decision-heavy change, never instead of the pinned review.
- **Anything already well specified** (detailed brief, skill or template that makes the decisions): Fable adds cost without a quality gain there.

**How to run it:**
- **Give it the goal, not the steps.** Prompts written for older models are too prescriptive and flatten Fable's advantage; state outcome, constraints and success criteria, and leave the approach to it.
- **Effort:** start Fable at `high`; go to `xhigh` only where a gain is measured. Fable at `medium`/`high` is the replacement for Opus at `xhigh` on hard work, not for Opus at `medium`.
- **Cost:** Fable costs 2× Opus 5.6 per token ($8/$40 vs $4/$20 per MTok). Per task it is only cheaper when it replaces Opus running at a high effort; where Opus at `medium` already does the job, Fable costs more.
- **Switch at session boundaries, not mid-session.** A switch makes the new model re-read the whole conversation at full input price (the cache is per model). Hand off through a written artifact (plan, design doc, issue) and start a fresh session on the other model.
- **Egress:** Fable 5.2 needs 30-day retention on the API (no zero data retention), so it is reachable only through the `anthropic` provider or a Claude subscription, never through the `zdr` OpenRouter route. Check the repo's egress class before sending private material.

**Review trigger:** revisit after a month of use, or when Fable's price changes or a new Opus ships. If Fable planning sessions are clearly paying off, add a `frontier` tier to the registry for `design` and `orchestration` planning (router and its tests change with it).

## Data behind model decisions

Rule, set by the owner on 2026-12-23: **every decision about models or AI usage is based on the data published by [Artificial Analysis](https://artificialanalysis.ai/) and [OpenRouter](https://openrouter.ai/data).** It covers which model fills a tier, adding or dropping a provider, routing and effort rules, using a model outside the registry, and the models named in a plan, a benchmark or a cost estimate.

- **Read both before proposing the change.** Artificial Analysis for quality, speed and price per model and provider; OpenRouter for what is used in practice and at what price.
- **Record the evidence with the decision:** the figure, the page and the date read, in the ADR, the note or the registry comment that carries it.
- **Not a basis on their own:** a vendor's claims about its own model, or what an agent remembers about a model. A measurement made here (route log, a benchmark on the owner's data) is cited beside the two sources, not in their place.
- **When the two sources lack the model or the measure,** say so and mark the decision provisional, with the date to look again.

## Plug in a model, provider or tool

A different model for a tier or a new provider: [Providers](docs/providers.md). A new tool: [Harnesses](docs/harnesses.md). Run the router's tests after any registry change.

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
    tiers: {fast: claude-haiku-5-5, default: claude-sonnet-5-6, heavy: claude-opus-5-6}
  openrouter:
    key_env: OPENROUTER_API_KEY
    data_policy: zdr
    requires: "OpenRouter privacy settings: Zero Data Retention endpoints only, no prompt training"
    efforts: [low, medium, high]
    tiers: {fast: anthropic/claude-haiku-5.5, default: anthropic/claude-sonnet-5.6, heavy: anthropic/claude-opus-5.6}
  antigravity:           # Google quota through the agy sign-in
    data_policy: retains           # consumer terms: treat as kept; open repos only
    efforts: [low, medium, high]
    tiers: {fast: gemini-4-neon-low, default: "claude-sonnet-5-5-{effort}", heavy: "claude-opus-5-5-{effort}"}   # 5.5 on purpose: agy has no 5.6 as of 2026-12-21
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
    launch: 'agy -p "<brief>" --model {model} --mode accept-edits --output-format json --print-timeout 0'  # headless: edits only; the orchestrator runs commands and searches and resumes with --conversation <id>
    brief_prefix: "Headless run with no shell: any shell command is denied and ends your turn with no output. Use only read_file, write_file and edit_file; read large files in ranges. You cannot list or search; the files you may need are: <files>. If you need a search, stop and write the exact search; the caller replies with the result. Do not run tests or checks: end with the commands to run; the caller replies with their results. Task: "
    fallback: "response empty with denied_actions: resume once with --conversation <id> saying the command was denied and to use file tools or ask for the search; empty again, or no new diff after 3 resumes: implement on Claude"
    tested: "1.6.1"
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
