---
type: doc
description: Agent kit UI quality. The definition of done for any change a person will see or use, on any stack. A brief before code, a measured floor check (ui_floor.py), screenshots, a scored review by a fresh agent and a report with before and after.
---
# UI quality

> A change to an interface is done when a person can do the main task faster or with less doubt than before, nothing that worked is broken, and the evidence is in the report. Automated checks hold the floor; they do not make a page good. A page can pass every one of them and still be hard to use, so the flow below has a step for each half.

## The flow

| # | Step | What it produces |
|---|---|---|
| 1 | **Brief**, before code | who uses it; the main task; three things it must make easy; what must not change; the design source (`DESIGN.md`, a token file or a brand folder) |
| 2 | **Build to the floor** | one shell and one set of tokens per tool; one `h1` and one `main`; both themes; 24 px targets; fits from 375 px; loading, empty, error and done states; plain labels |
| 3 | **Behaviour first** | the interface's existing tests pass before and after, unchanged; pages that write run on a fixture |
| 4 | **Floor check** | `ui_floor.py`: no new finding (below) |
| 5 | **Look at it** | screenshots at 375 and 1280 px in light and dark; the main task walked with the keyboard only and with the interaction walk below; one fix per round, three rounds at most |
| 6 | **Scored review** | a reviewer that did not write the change, on the heaviest model, scores the rubric with evidence (see [Review policy](review-policy.md)) |
| 7 | **Report** | in the pull request: the brief, before and after per rubric row and floor number, the screenshots, what was not checked |

### Main visual reference: Wikipedia
The owner named Wikipedia as the main visual reference for these tools (2026-12-23): a proven look for pages that are read and looked things up in. When a brief names no other design source, take from it: one calm page of text, a path at the top, links in the text as the way to move, a side box for what relates to the page, tables for data, little colour, and colour only where it carries meaning. It is the reference for the look, not the limit for the use: where a tool can do better than a wiki (state on a diagram, a panel that keeps the place, the keyboard, an answer in one click), it should, and the brief says where.

A touch-up (copy, one colour, one spacing fix) runs steps 3, 4 and 7. A new interface or a redesign shows step 1 to the owner before any code.

### Interaction walk (step 5, for any page that writes)
A keyboard walk on a fast server passes pages that fail in real use. Run these too, on a fixture, and keep them as tests:

- **A real mouse press and release** on each action of a long or tall item, not the test driver's own click: if anything moves between press and release (text that expands on focus, a row that reflows), the click is lost.
- **A slow server**: answers 1 to 3 s late. While waiting, press the same key again, type in another field and scroll. Nothing may be written twice, typed text and focus stay where the person is, and the page does not scroll back.
- **Two actions that overlap**, with the answers arriving in both orders: the second item still shows as saving, and an older answer never puts a finished item back.
- **A refusal and a failed load**: the reason shows where the action was, stays until the next action, and the retry says what it is doing.
- **A resting pointer**: act on one item, rest the pointer on another item's button and let the late answer arrive. The control under the pointer is the same before and after, and a press there writes to that item. A page that redraws when answers come back fails this; change the page at the click and refresh in the background.
- **What appears takes no room**: a notice or a button that shows after an action (an update notice, an error bar) lies over the page or sits in room that was already there. Measure the header and the toolbars at 375, 640 and 1280 px with it hidden and shown: the heights are equal. One that wraps a sticky header onto another line moves everything under the pointer.
- **A double click and a fast second click** on every action that removes or moves its item: one write, and what slid under the pointer (the next item, a link, a group heading) is not acted on.
- **Each check is proved once**: remove the fix and see the test fail.
- **The tests hold on a busy machine**: wait on a condition, never on a fixed time; change a file before the click whose answer must hold the change, not after.

### Reading walk (step 5, for any page that loads views by address)
Learned on the Brain page of the first brain. Keep these as tests too, on fixed answers:

- **Answers in the wrong order**: open one item, then another, and let the first answer come last. The page shows the last one asked for.
- **Typing while something loads**: put the cursor in the search field, type, and let the late answer arrive. Every letter stays in the field, and the page does not scroll.
- **Back to the same place**: from the middle of a long item, by a link and by a new search; also with content that grows after it is drawn (diagrams, images), a list that was made longer, filters, and an opened section. Compare the position of a line on the screen, not the scroll number.
- **A sticky bar**: `scroll-padding` on the page makes a field inside the bar scroll the page at each key. Give the room to the things in the page (`scroll-margin-top`), the main region included, and size it for the bar when it wraps.
- **A link by name**: with two items of one name, a near name, and the same name in another source. Where the page knows the item's address, link by the address and not by the name.
- **A server that refuses, and one that never answers**: each says so in words and offers a next step.

## Rubric

Ten rows, each 0 to 4 (0 broken, 1 poor, 2 passable, 3 good, 4 nothing to fix). Every score under 3 cites evidence: a screenshot region, a number or a line.

| Floor (measured) | Experience (judged) |
|---|---|
| F1 Semantics and names | E1 Orientation: where am I, how do I reach the sibling pages |
| F2 Contrast and themes | E2 Hierarchy and density: the main task first, what needs attention stands out |
| F3 Fit at 375 and 1280 px | E3 States and feedback: loading, empty, error, done |
| F4 Keyboard and targets | E4 Consistency: one shell, one set of tokens and controls |
| F5 Weight: nodes, height, time to first content | E5 Craft and copy: type scale, spacing, plain labels |

Scores advise. What blocks: a problem of severity 4 (do not ship), a severity 3 on the main task, or a row that is lower than before the change. A model rates severity less reliably than it finds problems, so the owner anchors the experience rows once per tool and has the last word.

## Floor check (`scripts/kit/ui_floor.py`)

One file, run with `uv`; its dependencies are declared in the script, so the repo gains no requirement. It opens each page in the browser already installed (Edge, then Chrome, else Playwright's own), at 375 and 1280 px, in light and dark, and reports per page:

- sideways scroll of the page (`overflow`);
- accessibility violations from axe-core, WCAG 2 A and AA plus 2.2 AA (`axe:<rule>`);
- console errors (`console`) and requests to other hosts (`external`);
- a missing or repeated `h1` or `main`;
- more body nodes than the budget, 1,400 by default (`nodes`);
- a page that does not load, or whose network never goes quiet within 30 s, such as one that polls without pause (`load`).

axe-core is injected through the browser's evaluation, so a strict content security policy stays on during the run. The browser's own request for `/favicon.ico` is not counted.

```yaml
# .agents/ui.yaml
base: http://127.0.0.1:3000        # the server must already be up
pages: {home: /, board: /board}
budget: {nodes: 1400}              # optional
settle_ms: 1000                    # optional: wait after the network is idle
baseline: ui-baseline.txt          # optional, beside this file
deadline_s: 480                    # optional: the whole run stops with exit 2 after this long
```

```
uv run scripts/kit/ui_floor.py                      # exit 0 clean, 1 new or stale findings, 2 cannot run
uv run scripts/kit/ui_floor.py --update-baseline --reason "why the new lines are accepted for now"
```

**Baseline.** One line per known failure, `page|width|scheme|rule  # reason`; a line without a reason stops the run. The check fails on a finding that is not listed and on a listed line that no longer fails, so the file can only shrink without a stated reason. Counts are printed and not compared, so a number that moves with the data does not fail the run. A finding that exists only for some data (a badge shown only when something is off) will come and go: fix it instead of listing it. `load` is never accepted: `--update-baseline` writes nothing while a page fails to load, and that page's other lines are not called stale.

**Exit 2** means the check could not run (config or baseline it cannot use, server down, no browser, deadline reached) and says why on one line. It never means the pages are fine or broken.

**What it does not do.** No score, no pixel comparison, no Lighthouse. The screenshots it saves (outside the repo) are evidence for step 5 and for the reviewer. A page that passes is not thereby good: on the pages this kit was first run against, the worst one for use had no accessibility violation at all.

## Wiring

- **Developer's machine:** an area in `.agents/project.yaml` (see [Quality gates](quality-gates.md)), with `ci: []` where CI has no browser:
  ```yaml
  areas:
    ui:
      paths: ["<paths that render something>"]
      heavy: ["uv run scripts/kit/ui_floor.py"]
      ci: []
  ```
- **CI without a browser:** plain tests on the page text (one `h1`, one `main`, `lang`, viewport, colour literals only in the token block, no banned phrases). They cost nothing and belong to the repo, with a set of known failures that may only shrink.
- **A repo with stronger gates** (accessibility, visual snapshots and fit checks already in CI) keeps them and adopts only the brief, the review and the report.
- **Entities stay apart:** a brand, a token file or a design source is never borrowed from another owner's project.

## Tests

`uv run --with playwright --with axe-playwright-python --with pyyaml scripts/kit/test_ui_floor.py` serves one clean page and one page with planted faults from a throwaway local server and checks the command line: findings, exit codes, baseline and stale lines. Without Playwright the browser test is skipped and the comparison is still tested.
