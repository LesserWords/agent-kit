---
type: doc
description: Agent kit review policy. Who reviews agent work and on which model, when reviews run on the machine and in CI, what a review checks, how findings are verified, and the rules no route or deadline relaxes.
---
# Review policy

> Whatever model or tool wrote a change, it is reviewed the same way before it lands. Reviews run on the heaviest tier, read the code rather than the author's summary, and report findings that are checked before anyone acts on them.

## Who reviews

- **Review agents run on `heavy`, set explicitly.** A subagent otherwise inherits the session's model, which may be a cheap one. In the [Agent models](../AGENT_MODELS.md) registry, `type: review` routes to `heavy/high` and is pinned: no route lowers it.
- **The writer does not review its own work** in the same context. A review starts fresh, with the change and the repo's rules, not the author's conclusions.
- **A person approves** what lands on a protected branch: a code owner, through branch protection (see [Quality gates](quality-gates.md)).

## When

| Where | What |
|---|---|
| Before a push | A review command can be a gate area (`paths: ["**"]`, `ci: []`), so the push waits for it and the receipt records it. |
| On the pull request | CI runs the essential checks and the areas the receipt does not cover; code-owner approval is required where protection is set. |
| Before a release | Every touched area runs in CI, whatever the receipts say. |

## What a review checks

- Correctness against the task and its acceptance criteria, including the edge cases the change creates.
- The repo's own rules (`AGENTS.md` and its imports) and the egress class: no code or data sent where its class does not allow (see [Providers](providers.md)).
- Tests that would fail if the change were wrong, at the repo's public seams, with expected values from an independent source.
- Secrets, credentials and personal data: none added anywhere.
- Scope: nothing beyond what was asked; unrelated problems are reported, not fixed in passing.
- Interfaces: a change a person will see or use is also scored on the rubric of [UI quality](ui-quality.md), from screenshots and the real page, with evidence for every score under 3.

## Findings

- Each finding names a file, a line, a concrete failure and a fix.
- Findings are verified before they are acted on: reproduce the failure, or read the code the finding cites. A plausible but unverified finding is reported as such.
- Output from a delegate (see [Harnesses](harnesses.md)) is a lead, never a review result.

## Never relaxed

- Checks, hooks and assertions are not disabled, skipped or weakened to get a change through. A real exception is named in the PR, with why.
- A failing check is fixed at its cause, not hidden.
- Reviews run whichever model wrote the code, and whatever the route said about cost.
