---
type: doc
description: Agent kit project kit. What adopt and init put in a repo, which files the kit owns and which the repo owns, the full .agents/project.yaml reference, drift and the lock, and how a new machine or collaborator gets set up.
---
# Project kit

> The same agent setup in any repo, new or old: one rules file the kit owns, one settings file the repo owns, a lock that shows drift, and commands that only write when asked.

## Adopt a repo

`agent-route adopt --repo <path> [--egress <class>] [--gate]` shows what it would write; `--write` applies it. `init` does the same for a new folder. Rerunning on an up-to-date repo changes nothing.

| File | Owner | What |
|---|---|---|
| `.agents/rules/agent-kit.md` | kit | Rules shared by every repo: route each task, keep code in its egress class, run the checks, review before the push, delegate only reads. Change them in the kit, never in the repo. |
| `AGENTS.md` | repo | Gets one import line, `@.agents/rules/agent-kit.md`, next to the repo's other rule imports (or a short section when it has none). |
| `.agents/project.yaml` | repo | Egress class and checks; seeded once from what the repo already has, then edited freely. Never overwritten. |
| `.agents/kit.lock` | kit | Kit version and a hash of each kit-owned file. |
| `.agents/gate.py` | kit | With `--gate`: the local gate (see [Quality gates](quality-gates.md)). |
| `.github/workflows/agent-kit.yml` | repo | With `--gate`: the CI workflow, seeded once. |

`adopt` never overwrites a kit-owned file that was edited in the repo; it stops and says so (`--force` replaces it). `agent-route doctor` in the repo reports a missing file, a local edit, a newer kit or a missing import.

## `.agents/project.yaml`

```yaml
egress: private        # open | private | personal (see Providers); default: private
base: main             # branch PRs target; the gate counts changed files against it (default: origin's HEAD)
checks:
  essential: []        # fast: before each commit, first in every gate run, on every ready PR in CI
  heavy: []            # before each push on the developer's machine; one gate area touched by every change
  deep: []             # slow suites: on request (`agent-route check --level deep`) or manual CI dispatch
areas:                 # optional, gate only: heavy work split by path, so CI skips what passed locally
  api: {paths: ["api/**"], run: ["make test-api"], ci: ["make test-api"]}   # ci defaults to run
ci:
  setup: []            # shell commands CI runs before any check (install tools)
```

`adopt` seeds `checks` from what it finds: Makefile targets (`lint`, `typecheck`, `test`, `check`), `package.json` scripts with the repo's package manager, ruff, mypy and pytest in `pyproject.toml`, Cargo, Go, and `scripts/check.sh` as the heavy level. Review the seed: it is a guess. `agent-route check --level <level>` runs a level by hand.

## Agents and labels

- Each agent file in `.claude/agents/` names its `model:` (`haiku`, `sonnet`, `opus` or a full id). `doctor` compares them with `agents` in the [Agent models](../AGENT_MODELS.md) registry and reports drift.
- Keep one read-only repo reviewer agent (`model: opus`) in `.claude/agents/` that resolves `BASE` and `REF` SHAs first and audits changes strictly against that repo's architecture, data isolation, and traceability invariants (registered in `.agents/project.yaml` as a local-only review area).
- `agent-route labels --repo owner/name [--apply]` creates the `type:`, `size:`, `complexity:` and `risk:` labels, so `route --issue <n>` can read a task's tags from its issue.
- `agent-route lint-agents [--repo .]` validates `AGENTS.md`, `@`-imports, `.agents/rules/`, `SKILL.md` frontmatter, dead paths, and stray `CLAUDE.md` shadowing; `agent-route hygiene [--repo .]` checks tracked files for `file:///` URIs, local home paths, secret tokens, and repo-configured forbidden tokens.

## A new machine or collaborator

In a clone of the kit, `uv run scripts/tools/agent_route.py onboard` checks git and uv, shows what it would set up and runs `doctor`. `--write`:

- creates `~/.config/agent-kit/local.yaml` with the detected tool and the providers that machine can reach;
- adds a short pointer to the global rules of each agent tool set up there (`~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md`, `~/.codex/AGENTS.md`).

It also names the PATH installer and, when gbrain is installed, the command that indexes the kit in that person's own brain. Each collaborator keeps their own notes and settings; the kit holds only what everyone shares. A machine is ready when `doctor` shows no `[MISS]`.

## What stays out of the kit

Anything about one person, company or repo: their names, private agents, repo-specific rules. A repo keeps its own rules in its own `AGENTS.md` and `.agents/rules/`; a person keeps theirs in their own notes and `local.yaml`.
