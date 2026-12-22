---
type: doc
description: Agent kit quality gates. Checks in two places, heavy on the developer's machine and essential in CI, with a per-commit receipt that the seeded CI workflow reads to skip what passed locally; areas, the pre-push hook, the CI workflow, release and deep runs, branch protection and the trust model.
---
# Quality gates

> Checks run in two places. Heavy work runs on the developer's machine before a push, where it costs nothing; CI runs the essential checks on every ready PR and repeats only the heavy work the machine did not prove. The gate is `.agents/gate.py`, added by `agent-route adopt --gate` (see [Project kit](project-kit.md)). A repo that already has its own local gate keeps it. A repo whose own CI runs the whole suite on every PR can keep that too: such CI does not read the receipt, and the gate then only catches failures before the push.

## Levels

| Level | Where | When |
|---|---|---|
| `essential` | machine and CI | first in every gate run; on every ready PR |
| `heavy` and `areas` | machine; CI only when not covered | before each push |
| `deep` | on request | `agent-route check --level deep`, or manual dispatch of the CI workflow |

## Areas

An area is a set of paths and the commands that prove them. `checks.heavy` is the area `heavy`, which every change touches; `areas:` in `.agents/project.yaml` splits the work by path (`*` and `**` both span folders). An area may give CI other commands (`ci:`) or none (`ci: []`), for work only a developer's machine can do, such as a review (see [Review policy](review-policy.md)).

## Before a push

`python .agents/gate.py install-hook` adds a pre-push hook once per clone. It never replaces an existing hook; it says what to add to it. On each push the hook runs `gate.py run` (`--plan` previews which areas run vs skip, `--fast` iterates locally without earning a receipt):

1. checks the free-disk floor (`GATE_MIN_FREE_GB`, default `5`) and acquires a per-clone lock (`GATE_LOCK_WAIT`, taking over dead PID locks);
2. runs the essential checks;
3. checks each area the branch touches against `base` (every area when the base is unknown, when git cannot list the changed files or lists none, and on `release/*` branches; no area when `HEAD` is already in the base, as in an up-to-date push or a branch delete; a moved file touches the area it left and the area it entered; lockfile-only changes filter via optional `dep_files` + `package` + `affected_cmd`);
4. skips areas already passed on `HEAD` or carried over from an ancestor receipt when the delta since that commit didn't touch them (nothing is carried when git cannot list that delta or lists no file);
5. marks any area whose `requires:` precheck fails locally as `PARTIAL` (never enters the receipt, so CI still runs it);
6. prints `PASS`, `PARTIAL`, `FAIL` or `SKIP (reason)` per area and blocks the push on any failure.

A full run on a clean tree whose commit did not change during the run writes a **receipt**: the commit and the areas that passed. After the push, the hook posts it in the background as the commit status `agent-kit/gate` (`passed: api heavy`). `git push --no-verify` skips the gate: no receipt, so the seeded CI workflow runs everything the branch touches.

## Optional kit helpers

Single-file `uv`/Python checks shipped alongside the gate:

- **`red_evidence.py`**: verifies `test(red):` commits in a detached worktree (`pytest` + `vitest`), rejecting non-evidence failures (`NotImplementedError`, import/collection/syntax/missing-table errors) so only real assertion failures prove red-first TDD.
- **`pr_links.py`**: enforces Conventional Commit PR titles, linked issues, and blocks any `Follow-ups` / `Not fixed here` heading missing an issue reference.
- **`stale.py`**: read-only session-start/gate/weekly sweep flagging conflicting or aged PRs, due-soon issues, stale handoff blocks, unfiled merged follow-ups, and open owner checklist rows.
- **`flaky.py`**: records Playwright and Vitest retry-passes into a shared `<git-common-dir>/flaky.log` ledger across worktrees and warns once a test reaches 3 flakes.
- **`ui_floor.py`**: opens the pages of `.agents/ui.yaml` in a real browser at 375 and 1280 px, in light and dark, and fails on a new sideways scroll, accessibility violation (axe-core), console error, outside request, missing `h1` or `main`, or node budget overrun; known failures live in a baseline that can only shrink (see [UI quality](ui-quality.md)). Tested by `test_ui_floor.py`.
- **`hotspots.py`**: joins complexity JSON with coverage JSON into a top-10 CRAP ranking (`complexity^2 * (1 - cov)^3 + complexity`).

## In CI

`.github/workflows/agent-kit.yml`, seeded once and then the repo's own:

- skips draft PRs;
- `plan` lists the touched areas and removes the ones the head commit's receipt covers (it waits briefly for the status, since the hook posts it just after the push); when git cannot list the changed files (a base commit gone after a force-push) or lists none, every area counts as touched;
- `essential` always runs; each remaining area runs as its own job;
- `release/*` PRs ignore the receipt and run every touched area;
- `deep` runs only by manual dispatch;
- `ci.setup` installs what the checks need.

## Branch protection

`agent-route protect --repo .` shows a CODEOWNERS seed and the base branch's protection: pull requests only, one code-owner approval, stale approvals dismissed, conversations resolved, no force pushes or deletions, and the gate workflow's `essential` job required only while it is certain to report: the workflow starts on every pull request (no `paths` or `branches` filter at all, and `types` that include `opened` and `synchronize`) and the job reports under its own name (no matrix, no reusable workflow). A repo that moved its PR checks to a workflow of its own gets no required check from the kit, so no PR waits on a check that never reports. Admins are not enforced, so a sole maintainer can still merge. A branch that is already protected keeps everything it requires; `protect` only adds, so a required check that no workflow reports any more is removed by hand in the branch settings (`protect` warns when the branch requires `essential` and the gate workflow is not certain to report it; another workflow of the repo may report a check of that name). `--apply` writes CODEOWNERS and sets the protection. Private repos on GitHub's free plan have no branch protection; there the local gate and CODEOWNERS are what applies.

## Trust

A commit status is as trustworthy as a push: whoever can push can post one. The receipt catches a forgotten or failed gate, not a deliberate bypass. Release PRs always run everything, and branch protection plus code-owner review are the hard stops.

## Recommended repo gates

Add these repo-owned checks under `checks.essential`, `checks.deep`, or `areas:` as a codebase grows:

- **Roadmap honesty gate**: fails CI if the roadmap marks a feature as delivered without a passing evidence commit in branch history, leaves dangling feature or decision IDs without ADRs, or drops below scenario counts. Requires full git history in CI (`fetch-depth: 0`).
- **Executable spec & flow coverage gates**: tie specification scenarios and critical user flows directly to test files, failing when a scenario has no runnable test and requiring an explicit allowlist for manual-only steps.
- **Targeted invariant mutation gate**: run fast, hand-crafted mutants against core domain invariants in `checks.deep` to verify tests fail when behavior breaks, at a fraction of whole-repo mutation cost.
- **Commit-pinned delivery evidence**: have a single delivery gate command record passing suites against the exact commit SHA (`evidence.json`) so releases and roadmaps cite verified runs.
- **Architectural boundary & complexity baselines**: enforce inward dependency boundaries (`dependency-cruiser`, `import-linter`) with an explicit known-violations baseline that can only shrink, alongside complexity, duplication, and dead-code checks (`fallow`, `vulture`, `jscpd`).
- **100% diff coverage & slice-gated traceability**: pair `diff-cover --fail-under=100` on changed lines with specification checks that validate scenario-to-test links as each plan slice is checked off.
- **Local-vs-CI gate parity test**: include an automated unit test asserting every CI job has a matching local gate step (or explicit release-only exemption) so local and CI gates never drift silently.
