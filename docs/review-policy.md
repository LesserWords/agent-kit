---
type: doc
description: Agent kit review policy. Who reviews agent work and on which model, when reviews run, what a review checks and against which plan, the record it leaves, where each finding goes so it cannot repeat, how owner interactions are counted, the review cadence, and the rules no route or deadline relaxes.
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

## The plan is the reference

- A review starts from the plan as it was approved: goal, scope and non-goals, success criteria with the check for each, assumptions. With no plan on record, the review says so first and writes the criteria it judged against. That gap is a finding.
- The order of a review:
  1. **The plan.** Each success criterion is met, not met or changed, with evidence: a command and its output, a screenshot, a link.
  2. **The delivered work.** What is there that the plan did not ask for. What the plan asked for that is not there.
  3. **Problems.** Defects, divergences, wrong claims, and things nobody considered.
- A plan that changed during the work is a divergence. The record says what changed, when, and who decided.
- The author's report is a claim. The reviewer checks it against the diff, the logs and the running thing.
- For medium and high risk, two passes: one reads only the change (defects), one reads the change against the plan (completeness and drift).

## Review record

Each review leaves a record in the pull request, or in the run's note when there is no pull request.

| Part | Content |
|---|---|
| Plan against delivery | One line for each success criterion: met, not met or changed, and the evidence. |
| Not in the plan | What was added. What was left out. |
| Findings | File, line, failure, fix; verified or not (see Findings below). |
| Origin | For each finding, the stage that let it through: `plan` (not asked, or a wrong assumption), `build`, `check` (no test or gate saw it), `review` (an earlier review missed it), `not considered` (nobody could have known). |
| Goes to | For each finding, the file that changes so that it cannot repeat. |
| Owner interactions | How many times the owner had to act, by kind (see Owner interactions below). |

## Feedback: every finding has a destination

- A finding that is fixed only in the change comes back. Each finding whose origin is not `build` names where its lesson goes. Use the strongest control that fits, in this order:
  1. a test or a check;
  2. a hook or a gate;
  3. the plan template, or the questions asked before a plan;
  4. the review checklist;
  5. a rule in `AGENTS.md` or a skill;
  6. a note.
- A one-off: the record is enough. Seen twice, or severe: the control is added in the same pull request, or in an issue that the pull request links.
- Each rule that is added names the failure it came from (a retro, an issue, a pull request). A rule whose failure a stronger control now catches is removed. Rules are read again every month and on a model change.
- The weekly retro checks that the destinations of earlier findings were changed.

## Owner interactions

The aim is the most complete delivery with the fewest owner interactions. Fewer interactions never means fewer checks. Checks move to the agent and to gates. Decisions move to the plan.

- **Kinds:** task or scope (the owner's to give), question, approval or merge, close-out (status, "is it done", push, archive, "keep going"), correction, owner-only step.
- **Target:** the owner acts at the plan and at the delivery. Each other interaction is recorded with its cause, as a defect of the plan or of the setup:

| Interaction | Goes to |
|---|---|
| A question the plan could have asked | The questions asked before a plan. |
| An approval that is always yes | A standing rule with its conditions, written where the repo keeps its rules. The owner sets it. An agent never grants one to itself. |
| A close-out message | A session the owner started closes itself without being asked: it confirms the work is done, pushes its branches, cleans what it made, gives the receipt in its last message (merged, pushed, status updated, worktree clean) and archives itself when the archive gate passes (Multi-session delivery, Phase 4). |
| A correction | A finding, with origin and destination. |

- Read the count together with the criteria met on first delivery and the defects found after acceptance. A lower count with more escaped defects is worse.

## Cadence

| When | What |
|---|---|
| Every change | The review record. |
| A severe or repeated failure | A post-mortem at once: expected, actual, how it was found, which control should have caught it, the fix, the test that proves the fix. |
| Every week | A retro of the week. It groups the findings by origin, counts owner interactions, checks that earlier fixes held, and promotes a few findings to controls. |
| Every month, and on a model change | The rules are read again: remove what a stronger control covers, test what stays. The list of outside references behind the rules is refreshed, and the setup is compared with the practices in it. |

## Findings

- Each finding names a file, a line, a concrete failure and a fix.
- Findings are verified before they are acted on: reproduce the failure, or read the code the finding cites. A plausible but unverified finding is reported as such.
- Output from a delegate (see [Harnesses](harnesses.md)) is a lead, never a review result.

## Never relaxed

- Checks, hooks and assertions are not disabled, skipped or weakened to get a change through. A real exception is named in the PR, with why.
- A failing check is fixed at its cause, not hidden.
- Reviews run whichever model wrote the code, and whatever the route said about cost.
