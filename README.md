# agent-kit

An open kit for agent work in any repo, with any agent tool and any model provider. It picks a model and effort for a task from its tags (type, size, complexity, risk), keeps code inside its egress class (`open`, `private`, `personal`), escalates when a task gets stuck, and checks what a machine can run.

- **[AGENT_MODELS.md](AGENT_MODELS.md)**: terms, how agents use it, per-user and per-repo settings, and the registry: providers, harnesses (Claude Code, agy, opencode, Codex, Pi, chat apps), egress classes, task tags, routing rules, escalation ladder and agent roles. Agents and knowledge bases read this page.
- `docs/`: one page per part of the kit, for people and for knowledge bases that index this repo: [harnesses](docs/harnesses.md), [providers and egress](docs/providers.md), [project kit](docs/project-kit.md), [quality gates](docs/quality-gates.md) and [review policy](docs/review-policy.md).
- `scripts/tools/agent_route.py`: the router (`doctor`, `route`, `escalate`, `labels`, `lint-agents`, `hygiene`). Needs [uv](https://docs.astral.sh/uv/); dependencies are declared in the script.
- `scripts/kit/agent-kit-rules.tmpl`: the rules `agent-route adopt` copies into a repo as `.agents/rules/agent-kit.md`.
- `scripts/kit/gate.py`: the two-place gate `agent-route adopt --gate` copies into a repo as `.agents/gate.py` (with clone lock, free-disk floor, `PARTIAL` prechecks, `--plan`/`--fast`, ancestor receipt carry-over, and lockfile-aware `affected_cmd`). Heavy checks (and a review, if the repo sets one) run on the developer's machine before each push; the pre-push hook posts a receipt as the commit status `agent-kit/gate`. CI (`scripts/kit/agent-kit-ci.yml.tmpl`, seeded once as `.github/workflows/agent-kit.yml`) runs the essential checks on every ready PR and only the touched areas the receipt does not cover; `release/*` PRs run every touched area and deep checks run by manual dispatch. Settings and areas: `.agents/project.yaml`, documented at the top of `gate.py`.
- `scripts/kit/`: optional single-file checks (`red_evidence.py`, `pr_links.py`, `stale.py`, `flaky.py`, `hotspots.py`) covered by `scripts/kit/test_kit_tools.py`, and `ui_floor.py`, the measured part of [UI quality](docs/ui-quality.md), covered by `scripts/kit/test_ui_floor.py`.
- `scripts/install/`: puts `agent-route` on PATH (Windows: `install-agent-route.ps1`, Linux and macOS: `install-agent-route.sh`).

## Get started

You need [git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/). Then, in a clone of this repo:

```
uv run scripts/tools/agent_route.py onboard           # shows what it would set up, then runs doctor
uv run scripts/tools/agent_route.py onboard --write   # creates ~/.config/agent-kit/local.yaml and adds a short pointer to each agent tool's global rules
```

Put `agent-route` on PATH: `powershell -ExecutionPolicy Bypass -File scripts\install\install-agent-route.ps1` on Windows, `sh scripts/install/install-agent-route.sh` on Linux and macOS. If you keep a [gbrain](https://github.com/garrytan/gbrain), index the kit in it: `gbrain sources add agent-kit <path of this clone>`. Your own notes stay in your own brain; the kit holds only what is shared.

`agent-route doctor` with no `[MISS]` line means the machine is ready; `[warn]` lines say what to look at.

```
agent-route route --type feature --size M --complexity medium --risk low
uv run scripts/tools/test_agent_route.py
uv run --with pyyaml python scripts/kit/test_gate.py
uv run scripts/kit/test_kit_tools.py
uv run --with playwright --with axe-playwright-python --with pyyaml scripts/kit/test_ui_floor.py
```

Set up a repo, new or existing: `agent-route adopt --repo . [--egress open] [--gate]` shows what it would write; add `--write` to apply. Then `agent-route check --level essential|heavy|deep` runs the repo's checks, and with the gate, `python .agents/gate.py install-hook` once per clone.

Working with others on a GitHub repo: `agent-route protect --repo .` shows a `.github/CODEOWNERS` seed (your gh login, or `--owners @user @org/team`) and the branch protection for the base branch: pull requests only, one code-owner approval, stale approvals dismissed, no force pushes or deletions, and the gate's `essential` job required when the repo has it. Admins are not enforced, so a sole maintainer can still merge with `gh pr merge --admin`. `--apply` writes CODEOWNERS and sets the protection. Private repos on GitHub Free have no branch protection; there the local gate and CODEOWNERS are what applies.

MIT licensed.
