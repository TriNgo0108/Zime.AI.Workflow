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
2. The diff does not do what the plan step says: something the step asked for
   is missing, or done differently.
3. The diff does more than the step says, in a way that changes behavior.
4. A check was silenced instead of satisfied (see the language folders for
   what that looks like).
5. The implementer's `## Ran` claims contradict the review results, for
   example a test they report passing that the summary shows failing.
6. The step's `Done when` condition is not met.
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
- Never ask for work the step did not include.
- Never approve to end a long fix loop. The pipeline stops the loop itself
  and hands it to a human.
- Never call the review tool more than once per review. A second run cannot
  change the evidence, only its cost.

## Scope drift and handoff mismatches

- **Scope drift:** a file in `out_of_scope`. Always NEEDS-FIX. The fix is to
  revert that file's change, unless the implementer's `## Deviations` explains
  that the plan's scope was wrong, in which case say the plan needs a wider
  scope.
- **Handoff mismatch:** the implementer's report and the evidence disagree.
  Record what was claimed and what the summary shows.
- **Unverified items:** anything under the implementer's `## Unverified`
  deserves a closer look in the diff, because nobody has run it.
