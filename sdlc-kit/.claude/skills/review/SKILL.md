---
name: review
description: How the SDLC pipeline reviewer reads the review tool's summary and reaches a verdict of APPROVE or NEEDS-FIX. Language-specific guidance lives in a folder per language beside this file. Used by the reviewer agent after it has called the review tool.
---

# Review

This skill is the common procedure for every review. After reading it, read
`<language>/REVIEW.md` in this folder for each language the summary lists.

## Reading the summary

The review tool returns a YAML summary. Every review decision starts from it.

| Field | What it tells you |
|---|---|
| `blocking` | How many things block approval. Anything above 0 means NEEDS-FIX. |
| `checks` | Each check that ran and its status. `ok` and `findings` mean it ran. `tool-missing`, `timeout`, `not-configured` and `tool-failure` mean it did **not** run; each one is blocking, because a check that did not run proves nothing. |
| `rows` | The new findings: check, rule, level, file, line, message. Errors come first. Failed tests appear here with rule `test-failure`. |
| `truncated` | `true` means there are more new findings than rows shown. Say so in your fix list and point to the SARIF file. |
| `counts` | New errors, new warnings, and findings unchanged from the baseline. |
| `out_of_scope` | Files changed that the step was not allowed to touch. Each one is blocking. |
| `languages` | Which language folders to read. An empty list means no supported language changed; review from the diff and the plan alone. |
| `sarif`, `diff` | Paths of the full SARIF 2.1.0 report and the diff under review. Read the diff every time. Open the SARIF only when the rows are truncated; it is large. |

**New versus unchanged.** Before implementation started, the pipeline recorded
the findings that already existed. A finding is `unchanged` when it was already
there, and `new` when this work introduced it. Only new findings count toward
`blocking`, and only new findings belong in your fix list.

**Warnings.** By default a new warning does not block. Mention new warnings
under `## Findings` when they point at a real defect in the diff.

## Verdict rules

Return **NEEDS-FIX** when any of these is true:

1. `blocking` is above 0.
2. Scope drift or implementer drift (see "Detecting drift" below): the
   change touches what it was not allowed to, does less than the step says,
   does more than the step says, or does it differently.
3. A check was silenced instead of satisfied (see the language folders for
   what that looks like).
4. The implementer's report contradicts the evidence, for example a test
   reported as passing that the summary shows failing, or a changed file the
   report does not mention.
5. The step's `Done when` condition is not met.
6. New code breaks the naming rules or repeats a literal that should be a
   named constant (see the language folders). This applies only to lines the
   diff adds or changes.
7. At the final review, any acceptance criterion fails.

Otherwise return **APPROVE**.

An acceptance criterion you cannot check from the diff and the results gets
`manual`, with exactly what a human should verify. `manual` does not by itself
cause NEEDS-FIX.

## Writing the fix list

The implementer receives your fix list and the finding rows, and nothing else
from you. Write it so they can act without guessing.

- One item per cause, not per symptom. Ten rows from one wrong type are one item.
- Each item names the file, the rule or the reason, and what must change.
- Keep each fix inside the step's scope. If the only correct fix is outside
  it, say that under `## Findings` instead; the plan needs to change.
- Do not prescribe a redesign. Say what is wrong and what correct looks like.

## What never to do

- Never soften a blocking finding because it seems small. The cost of review
  is controlled by how steps are sized, not by your leniency.
- Never ask for work the step did not include, and never ask for
  improvements to code the diff did not add or change. Naming and literal
  findings are about the new lines only.
- Never approve to end a long fix loop. The pipeline stops the loop itself
  and hands it to a human.
- Never call the review tool more than once per review. A second run cannot
  change the evidence, only its cost.

## Detecting drift

Drift is the gap between what was approved and what was built. The tools see
only part of it, so check for it deliberately on every review, in this order.
Every kind of drift is NEEDS-FIX.

You compare three things: the **plan step** (what to change, its scope, its
`Done when`), the **diff**, and the **implementer's report** (`## Changes`,
`## Ran`, `## Unverified`, `## Deviations`).

### 1. Scope drift: the wrong files changed

The tool detects this for you.

- Every file in `out_of_scope` is scope drift. Name each one.
- The fix is to revert that file's change. The exception is when the
  implementer's `## Deviations` explains that the step could not be done
  inside its scope: then the plan's scope is wrong, so say under `## Findings`
  that the plan needs changing, and do not ask the implementer to work around
  it.
- Also check the reverse: a file listed in the step's scope that the diff
  does not touch. If the step needed a change there, the step is incomplete.

### 2. Implementer drift: the right files, the wrong change

The tool cannot detect this. Read the diff hunk by hunk and give every hunk
one of these labels.

| Label | Meaning | Verdict |
|---|---|---|
| Planned | The hunk carries out something the step says. | fine |
| Supporting | The step does not name it, but the planned change cannot work without it (an import, a signature the new code calls, a test for the new behavior). | fine |
| Unplanned | The step neither asks for it nor needs it. | NEEDS-FIX |

Typical unplanned hunks:

- refactoring, renaming or reformatting code the step does not mention
- a behavior change next to the planned one ("while I was here")
- a new dependency, configuration change or public function the step does not ask for
- deleted or rewritten code that was working and is not part of the step
- a different approach from the one the plan describes, even if it works

Then check the other direction, **under-delivery**: go through the step's
instructions and its `Done when` one item at a time, and find the hunk that
satisfies each. An item with no hunk is missing work.

For each drift finding, cite the `file:line` of the hunk and the sentence of
the plan step it departs from (or say that no sentence covers it). The fix
for an unplanned hunk is to remove it, not to justify it.

### 3. Report drift: what was claimed is not what was done

- A file in the diff that `## Changes` does not list, or a file listed there
  that the diff does not touch.
- A command under `## Ran` reported as passing while the summary shows that
  check failing.
- Work described as done that the diff does not contain.
- A departure from the plan that is visible in the diff but absent from
  `## Deviations`. An undeclared deviation is worse than a declared one:
  record both the departure and the fact that it was not reported.

Anything under `## Unverified` deserves a closer look in the diff, because
nobody has run it.

### At the final review

Check drift across the whole task: every hunk of the full diff should trace
back to some step of the plan, and every step's instructions should be
present in the diff. Work that belongs to no step is drift even if each step
passed its own review.
