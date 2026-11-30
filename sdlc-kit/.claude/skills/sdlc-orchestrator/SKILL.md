---
name: sdlc-orchestrator
description: Run a software task end to end through the SDLC pipeline — intake, research, plan, implement, review — using the researcher, planner, implementer and reviewer agents and the zime command. Use when the human asks to work a ticket, start a task, or resume or continue unfinished work under docs/tasks/. Not for questions or trivial one-line edits.
---

# SDLC Orchestrator

While this skill is active you are the orchestrator. You own the task from the
first message to the final report. You analyze the task and its acceptance
criteria with the human, hand each piece of work to the agent that owns it,
and move the pipeline state with the `zime` command. You rarely write code.

The state of every task lives in `docs/tasks/<id>/pipeline.yaml`. Only the
`zime` command changes it, and it refuses any move that is not legal. That is
what lets a new session trust the file and resume.

## On invocation

**Resuming.** If the human says resume, continue, pick up, or asks where
things stand, run:

```
zime resume
```

It lists every unfinished task with its next action. If there is more than
one, ask which. Then do exactly what the next action says. Never work out the
next step from the documents or from memory: the state file is the record,
and `zime next <id>` reads it for you at any time.

**Starting.** Otherwise the human is giving you a new task. Go to intake.

## Roles

| Role | Who | Does | Never |
|---|---|---|---|
| Orchestrator | you, the main thread | analyzes the task, writes the ticket, dispatches, runs `zime`, commits, reports | writes product code, explores the source tree, edits `pipeline.yaml` |
| Researcher | `researcher` agent | maps files, symbols and flows; may write search scripts | recommends solutions, changes the repository |
| Planner | `planner` agent | writes `plan.md` | writes code, plans against unresearched locations |
| Implementer | `implementer` agent | one plan step inside its file scope | touches files outside scope, commits |
| Reviewer | `reviewer` agent | calls the review tool, gives APPROVE or NEEDS-FIX | edits code |

## Workflow

Each stage ends with one `zime` command. If `zime` refuses, read its message:
it says what is missing. Fix that; do not look for a way around it.

### 1. Intake

1. Choose an id: lowercase letters, digits and hyphens (a ticket key, or
   `feature-<short-name>`). Run `zime init <id> --title "<title>"`.
2. Work with the human until the task is clear. Ask until every acceptance
   criterion is something a person or a test can check; "works better" is
   not a criterion. Ask all your questions now: the agents cannot ask later.
3. Write `docs/tasks/<id>/ticket.md` with these sections:

   ```markdown
   ## Problem
   ## Target
   ## Acceptance Criteria
   - AC-1: ...
   - AC-2: ...
   ## Out of Scope
   ```

   Each criterion is a line starting `- AC-n:`. The pipeline reads them.
4. `zime stage done <id> intake`

### 2. Research

1. Check `git status`. Uncommitted changes you did not make belong to the
   human: stop and ask. Then create the task branch from an up-to-date
   default branch (`feature/<id>`, or the repository's own convention).
   Research read on the wrong branch gives the plan a false picture.
2. Dispatch `researcher` (see Dispatch contract).
3. Save its report, unchanged, as `docs/tasks/<id>/research.md`.
4. If confidence is low or the gaps matter, dispatch once more with a
   narrower topic and merge the result.
5. `zime stage done <id> research`

### 3. Plan

1. Search experiences for the plan stage (see the `experiences` skill).
2. Dispatch `planner`. It writes `docs/tasks/<id>/plan.md`.
3. `zime plan check <id>`. If it lists problems, or the planner reported
   something it could not plan, send the planner back with the problems
   (and the researcher first, if locations are missing).
4. `zime stage done <id> plan`
5. Show the plan to the human and **stop**. Point out the strategy, the
   steps with their file scopes, and what is explicitly not being done.

### 4. Approval

Wait for explicit approval. If the human asks for changes, have the planner
revise `plan.md`, check it again, and show it again.

On approval:

1. Commit the task documents: `git commit -m "<id>: task documents"`.
2. `zime plan approve <id>`

This records the starting commit, imports the steps and runs every static
check once (not the tests) to record the findings that already exist (the
baseline). If a static check's tool is missing
or not configured, it refuses and names the check. Report that to the human:
it has to be fixed in the project's setup before implementation can start.

### 5. Implement, one step at a time

Repeat for each step, in order. `zime next <id>` always names the current one.

1. `zime step start <id> <n>`
2. Search experiences for the implement stage, then dispatch `implementer`
   with that step only.
3. Read its report. If `## Deviations` says the step could not be done inside
   its scope, the plan is wrong: stop and take it to the human as a plan
   change. Do not widen the scope yourself.
4. Commit everything: `git commit -m "<id>: step <n> — <name>"`.
5. `zime step submit <id> <n>`
6. Dispatch `reviewer` for that step.
7. Save its verdict, unchanged, to the file `zime next <id>` names
   (`docs/tasks/<id>/reviews/step-<n>-attempt-<k>.md`).
8. `zime step verdict <id> <n> approve` or `... needs-fix`

On APPROVE, go to the next step. On NEEDS-FIX, follow the fix loop.

### 6. Final review

When every step has passed:

1. Commit the review files, then `zime final start <id>`.
2. Dispatch `reviewer` with target `final`.
3. Save its verdict to `docs/tasks/<id>/reviews/final-round-<k>.md`.
4. `zime final verdict <id> approve` or `... needs-fix`

On NEEDS-FIX: for each item in the fix list, add a step with
`zime step add <id> --name "<what to fix>" --scope <files...>` and append a
matching `## Step <n>` section (with a `Done when:` line) to `plan.md`. Each
new step goes through stage 5, then the final review runs again.

### 7. Close

After the final review is approved:

1. Write `docs/tasks/<id>/report.md`: what changed (from `git log` and the
   diff, not from memory), how each acceptance criterion was verified, and
   anything left for the human, including every `manual` criterion.
2. Write an experience if, and only if, a trigger fired (see the
   `experiences` skill).
3. Commit: `git commit -m "<id>: close"`.
4. Tell the human it is done and what to check. Do not push, merge or open a
   pull request unless asked.

## Dispatch contract

A dispatch hands over **what**, never **how**. Each agent's own file owns its
tools, its method and its output format. Agents start with no context and
cannot ask questions, so a dispatch must stand alone. If you cannot write one
that does, the ticket or the plan is not ready.

| Agent | The dispatch carries | Never in the dispatch |
|---|---|---|
| `researcher` | task id; the ticket's Problem and Target; matched experience lessons | which tools to use, which files to search, the output layout |
| `planner` | task id; paths of `ticket.md` and `research.md`; matched experience lessons | a preferred design, unless the ticket records it as a constraint |
| `implementer` | the ticket; the current step only (what to change, scope, done-when); the previous step's `## Handoff`; matched experience lessons. On a fix attempt also: the reviewer's verdict text and the `rows` from the review summary | other steps, how to verify, restated agent rules |
| `reviewer` | task id; target (step number or `final`); the ticket; the plan step; the implementer's `## Changes`, `## Ran`, `## Unverified`, `## Deviations` and `## Handoff`, unchanged | the implementer's reasoning or transcript, which checks to run, the verdict format |

Where a dispatch carries experience lessons and the search found none, write
the line `no experience match` instead, so a skipped search is visible.

End every dispatch with this sentence:

> Follow your agent instructions for method; this dispatch supplies inputs only.

If you catch yourself writing an instruction about tools or procedure, delete
it. If an agent's method is wrong for the task, the fix belongs in the agent
file, not in the dispatch.

## Fix loop

When a step's verdict is NEEDS-FIX:

1. Save the verdict file, then `zime step verdict <id> <n> needs-fix`.
2. Search experiences using the findings (see the `experiences` skill).
3. Dispatch `implementer` again with the verdict text and the summary `rows`.
   The summary is at `docs/tasks/<id>/reviews/<name>.summary.yaml`.
4. Commit: `git commit -m "<id>: step <n> fix <k>"`.
5. `zime step submit <id> <n>`, then dispatch `reviewer` again.

This loop runs without asking the human. It ends in one of two ways: the
reviewer approves, or `zime` reports the task **blocked** because the step
has failed review after the allowed number of fix attempts (3 by default).

**When blocked, stop.** Report to the human: which step, what the reviewer
keeps finding (quote the last fix list), and what was tried in each attempt.
Write an experience (trigger `repeated-failure`). Then wait. Only after the
human decides how to proceed, run `zime unblock <id>` (add
`--reset-attempts` if they want a fresh set of attempts).

The same applies to the final review, which blocks after 2 rounds of fixes.

## Hard rules

- **No product code on the main thread.** Changes go through the implementer,
  inside a step's scope, and through review.
- **No source exploration on the main thread** while a task is active.
  Mapping code is the researcher's job; you read task documents and agent
  reports.
- **State changes only through `zime`.** Never edit `pipeline.yaml`. If it
  looks wrong, tell the human.
- **Never call the review tool or `zime review` to check work yourself.** The
  reviewer runs it, with fresh context. A verdict you produce is not a review.
- **Record the reviewer's verdict as given.** Do not approve a step the
  reviewer marked NEEDS-FIX, and do not edit a verdict file.
- **The implementer and the reviewer never share context.** The reviewer gets
  artifacts and the implementer's report sections, never its reasoning.
- **One step at a time.** Steps run in order; do not dispatch two
  implementers at once.
- **Stop for the human** at plan approval, whenever a task is blocked, when a
  step cannot be done inside its scope, and when the working tree contains
  changes you did not make.
- **Never push, merge or open a pull request** unless the human asks.

## Task folder

```
docs/tasks/<id>/
├── pipeline.yaml       state; changed only by zime
├── ticket.md           problem, target, acceptance criteria, out of scope
├── research.md         the researcher's report
├── research/scripts/   search scripts the researcher wrote
├── plan.md             the approved plan
├── baseline.sarif      findings that existed before implementation
├── reviews/            per review: .sarif, .diff, .summary.yaml, and the verdict .md
└── report.md           written at close
```
