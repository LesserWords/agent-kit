---
type: doc
description: Agent kit quality gates. Checks in two places, heavy on the developer's machine and essential in CI, with a per-commit receipt so CI skips what passed locally; areas, the pre-push hook, the CI workflow, release and deep runs, branch protection and the trust model.
---
# Quality gates

> Checks run in two places. Heavy work runs on the developer's machine before a push, where it costs nothing; CI runs the essential checks on every ready PR and repeats only the heavy work the machine did not prove. The gate is `.agents/gate.py`, added by `agent-route adopt --gate` (see [Project kit](project-kit.md)). A repo that already has its own local gate keeps it.

## Levels

| Level | Where | When |
|---|---|---|
| `essential` | machine and CI | first in every gate run; on every ready PR |
| `heavy` and `areas` | machine; CI only when not covered | before each push |
| `deep` | on request | `agent-route check --level deep`, or manual dispatch of the CI workflow |

## Areas

An area is a set of paths and the commands that prove them. `checks.heavy` is the area `heavy`, which every change touches; `areas:` in `.agents/project.yaml` splits the work by path (`*` and `**` both span folders). An area may give CI other commands (`ci:`) or none (`ci: []`), for work only a developer's machine can do, such as a review (see [Review policy](review-policy.md)).

## Before a push

`python .agents/gate.py install-hook` adds a pre-push hook once per clone. It never replaces an existing hook; it says what to add to it. On each push the hook runs `gate.py run`:

1. the essential checks;
2. each area the branch touches, counted against `base` (every area when the base is unknown, and on `release/*` branches);
3. it skips an area that already passed on this exact commit, so a retry after one failure runs only what failed;
4. it prints `PASS`, `FAIL` or `SKIP (reason)` per area and blocks the push on any failure.

A run on a clean tree whose commit did not change during the run writes a **receipt**: the commit and the areas that passed. After the push, the hook posts it in the background as the commit status `agent-kit/gate` (`passed: api heavy`). `git push --no-verify` skips the gate: no receipt, so CI runs everything the branch touches.

## In CI

`.github/workflows/agent-kit.yml`, seeded once and then the repo's own:

- skips draft PRs;
- `plan` lists the touched areas and removes the ones the head commit's receipt covers (it waits briefly for the status, since the hook posts it just after the push);
- `essential` always runs; each remaining area runs as its own job;
- `release/*` PRs ignore the receipt and run every touched area;
- `deep` runs only by manual dispatch;
- `ci.setup` installs what the checks need.

## Branch protection

`agent-route protect --repo .` shows a CODEOWNERS seed and the base branch's protection: pull requests only, one code-owner approval, stale approvals dismissed, conversations resolved, no force pushes or deletions, and the `essential` job required when the repo has the gate workflow. Admins are not enforced, so a sole maintainer can still merge. A branch that is already protected keeps everything it requires; `protect` only adds. `--apply` writes CODEOWNERS and sets the protection. Private repos on GitHub's free plan have no branch protection; there the local gate and CODEOWNERS are what applies.

## Trust

A commit status is as trustworthy as a push: whoever can push can post one. The receipt catches a forgotten or failed gate, not a deliberate bypass. Release PRs always run everything, and branch protection plus code-owner review are the hard stops.

## Recommended repo gates

Add these repo-owned checks under `checks.essential`, `checks.deep`, or `areas:` as a codebase grows:

- **Roadmap honesty gate**: fails CI if the roadmap marks a feature as delivered without a passing evidence commit in branch history, leaves dangling feature or decision IDs without ADRs, or drops below scenario counts. Requires full git history in CI (`fetch-depth: 0`).
- **Executable spec & flow coverage gates**: tie specification scenarios and critical user flows directly to test files, failing when a scenario has no runnable test and requiring an explicit allowlist for manual-only steps.
- **Targeted invariant mutation gate**: run fast, hand-crafted mutants against core domain invariants in `checks.deep` to verify tests fail when behavior breaks, at a fraction of whole-repo mutation cost.
- **Commit-pinned delivery evidence**: have a single delivery gate command record passing suites against the exact commit SHA (`evidence.json`) so releases and roadmaps cite verified runs.
- **Architectural boundary & complexity baselines**: enforce inward dependency boundaries (`dependency-cruiser`, `import-linter`) with an explicit known-violations baseline that can only shrink, alongside complexity, duplication, and dead-code checks (`fallow`, `vulture`, `jscpd`).
