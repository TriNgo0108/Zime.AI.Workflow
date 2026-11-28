---
name: experiences
description: How the SDLC pipeline learns from its own runs. Covers when the orchestrator searches past experiences and attaches them to a dispatch, and when and how it writes a new one. Use at the plan stage, before each implementer dispatch, on every failed review, when a task closes or becomes blocked, and whenever the human reports that work the pipeline delivered does not behave as reported (a feature that does nothing, a fix that does not fix), including after the task has closed.
---

# Experiences

An experience is one short lesson from a past task, stored in
`docs/experiences/<slug>.md`. Experiences are how the pipeline gets better at
this repository over time.

Two rules keep them useful:

- **A task only receives experiences that match its work.** Matching is done
  by the entry's metadata, never by reading the folder. An unrelated lesson
  costs attention in every dispatch it lands in.
- **An experience is only written when something went wrong in a way worth
  remembering.** Not after every task, and never as a summary of the work.

Only the orchestrator searches and writes. Agents receive the matched lessons
in their dispatch and never search for themselves.

## Searching

Never open `docs/experiences/` directly. Ask the `zime` command, which matches
on metadata and returns at most a few entries (3 by default), each as its
slug, its lesson and when it applies.

Search at these three points:

| When | Command |
|---|---|
| Before dispatching the planner | `zime exp search --stage plan --language <languages> --path <files from the research Locations>` |
| Before each implementer dispatch | `zime exp search --stage implement --language <languages of the step's files> --path <the step's scope>` |
| On every NEEDS-FIX, before the fix dispatch | `zime exp search --stage review implement --rule <rule ids in the summary rows> --tool <the checks that reported them> --path <files in the rows>` |

Add `--keyword <words>` when the task has an obvious topic word (a library
name, an error name).

Then:

- Attach the output to the dispatch as it is printed.
- If the command prints `no experience match`, write that line in the
  dispatch instead. A dispatch that says nothing about experiences looks the
  same as a skipped search.
- A lesson is advice from one past case. If it clearly does not fit this
  task, attach it anyway and let the agent weigh it; do not rewrite it.

## When to write one

Write an experience only when the session met one of these three triggers.

| Trigger | It fired when | Evidence the command checks |
|---|---|---|
| `surprise` | The code, a tool or the delivered work behaved differently from what the research, the plan or a report said: the implementer reported a Deviation; the reviewer found a plan mismatch, a handoff mismatch or report drift (`## Ran` claims something works that the results show does not); or the human found a defect in work the pipeline had approved (see *Escaped defects*). | The verdict, report or defect file that records it. |
| `repeated-failure` | A step failed review 3 times and the task was blocked at the fix cap, or the final review was blocked at its round cap. | The task history shows the block. |
| `tool` | A check could not run: `tool-missing`, `timeout`, `not-configured` or `tool-failure`. | A saved review summary shows that status. |

If a tool ran but its output was wrong or misleading, that is a `surprise`.

### Escaped defects

A defect has escaped when every check and review passed and the work still
does not do what the reports said: a new tab that does not render, a button
that does nothing, a page that only works with a warm cache. It counts as a
`surprise` however small the fix turned out to be, and it is the most useful
kind of entry, because it shows where the pipeline's verification is blind.

The lesson is almost always about verification, not about the code: what the
step's `Done when` or the implementer's `## Ran` should have exercised so the
defect would have shown up. Set `stage` to `plan` when the step's `Done when`
could not have caught it, and to `implement` when it could have but the check
was not run.

The evidence is the defect file the orchestrator writes when the human
reports it (`docs/tasks/<id>/defects/<n>.md`, see the `sdlc-orchestrator`
skill). Write the entry once the fix is in and the cause is known; a lesson
written before then is a guess.

**These do not count:**

- a step that needed one or two ordinary fix attempts and then passed, when
  no report had claimed that the broken part worked
- a task that went as planned
- a general observation about the codebase with no incident behind it
- anything already covered by an existing entry (update that one instead)

No trigger, no entry.

## Recording a trigger when it fires

Triggers fire in the middle of a task, but the entry is written later, often
in another session that does not remember what happened. So the moment a
trigger fires, append one line to `docs/tasks/<id>/experience-triggers.md`:

```
- surprise — step 2: reviewer found report drift — docs/tasks/<id>/reviews/step-2-attempt-0.md
```

Use the trigger name, where it fired, one clause on what happened, and the
evidence file. At close, this file decides whether an entry is owed, not
memory: every line in it needs an entry, or an existing entry refined, or a
note in `report.md` saying why it was not worth one.

## The entry format

Every entry has the same metadata and the same four sections. The command
refuses anything else.

```markdown
---
slug: pyright-needs-venv-activated
created: 2026-11-16
task: adhoc-export-fix
trigger: tool
stage: review
languages: [python]
tools: [pyright]
paths: ["src/export/**"]
rules: [reportMissingImports]
keywords: [venv, import]
evidence: docs/tasks/adhoc-export-fix/reviews/step-1-attempt-0.md
---
## Situation
What the task was doing when it happened. Two or three sentences.

## What happened
The concrete symptom: the message, the status, the mismatch.

## Lesson
The one thing to do differently next time. State it as an instruction.

## Apply when
The conditions under which this lesson is relevant, specific enough that it
is easy to tell when it does not apply.
```

The metadata decides when the entry will be found again, so fill it with care:

| Field | Write |
|---|---|
| `slug` | lowercase words joined by hyphens, naming the lesson |
| `trigger` | `surprise`, `repeated-failure` or `tool` |
| `stage` | where the lesson should be applied: `research`, `plan`, `implement` or `review` |
| `languages` | the languages it concerns; `[]` if it is not about a language |
| `tools` | the checks or tools involved, as they appear in review summaries |
| `paths` | globs for the part of the repository it concerns; `[]` if it applies everywhere |
| `rules` | finding rule ids, exactly as the review rows show them |
| `keywords` | a few topic words |
| `evidence` | a file inside the task folder that records the incident |

Set `stage` to where the lesson helps, which is often earlier than where the
problem showed up. A failure found at review that better planning would have
avoided is a `plan` lesson.

Keep `paths`, `tools` and `rules` narrow. A lesson tagged with only a
language matches every task in that language.

## Writing procedure

Write at close, when a task becomes blocked, or once an escaped defect is
fixed. Not in the middle of a fix loop.

1. Read `docs/tasks/<id>/experience-triggers.md`. Each line is a lesson owed.
2. Search first, with the tools, rules and paths of the new lesson. If an
   existing entry covers it, refine that entry instead of adding another.
3. Write the draft to `docs/tasks/<id>/experience-draft.md`.
4. Run `zime exp add <id> --file docs/tasks/<id>/experience-draft.md`.
   To refine an existing entry, keep its slug and add `--update`.
5. If the command refuses, read why. A missing trigger means the lesson has
   no incident behind it: do not write it.
6. Commit the new entry with the task.
