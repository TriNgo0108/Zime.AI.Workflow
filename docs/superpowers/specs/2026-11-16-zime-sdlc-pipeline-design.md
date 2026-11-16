# Zime SDLC Pipeline — Design

Date: 2026-11-16
Status: approved 2026-11-16

Items marked **(call)** were decided by the designer, not the owner, and are open to correction.

## 1. Intent

Zime is a kit that takes a software task through intake, research, planning, implementation and review inside Claude Code, using one main-thread orchestrator and four subagents.

It replaces the Amatsucozy kit's approach in three places the owner cares about:

1. **State is explicit and guarded.** Each task has a human-readable YAML file that records every stage and step with its status. A small command owns that file and only allows legal moves, so a new session can resume unfinished work and trust what it reads.
2. **Review is per-language and tool-driven.** Each language has its own folder of review instructions. The reviewer gets all machine evidence from a single MCP tool, in SARIF, and gives a verdict of approve or needs-fix.
3. **Every role is its own agent** with a fixed input contract, constraints and output format. Planning is a separate agent, not the orchestrator.

## 2. Goals, non-goals, anti-goals

**Goals**

- A task interrupted at any point can be resumed by a fresh session from the state file alone.
- Python and TypeScript are supported at launch. Adding a language means adding one review folder and one adapter, with no change to any agent file.
- All review evidence is SARIF 2.1.0.
- Failed step reviews loop back to the implementer automatically, up to a cap, then stop for the human.
- Every tunable constant is listed in `TUNING.md` with its default and the evidence that would change it.
- Nothing in the design blocks adding Codex or Devin later.
- The pipeline improves itself: it records an experience when a session hit a surprise, a repeated failure or a tool problem, and later tasks receive only the experiences whose metadata matches their work.

**Non-goals (this version)**

- Codex and Devin agent files.
- Any use of the Agent SDK or a standalone runner.
- Jira, GitHub, SonarQube, database-schema or Roslyn integrations.
- Session scoring, or a `trivial` fast path.
- An `npx` installer. Install is a copy plus `uv tool install`.
- Opening pull requests automatically. The orchestrator writes the final report; pushing and PRs happen only when the human asks.

**Anti-goals**

- A state file that can claim a step passed review when no review ran.
- A check that silently passes because its tool is missing, timed out or is not configured.
- An implementer change outside its declared files going unnoticed.
- Raw tool logs or full SARIF files entering any agent's context.
- Experiences loaded wholesale, or written after every task as a routine summary. An unrelated or low-value entry costs context on every later task.

## 3. Constraints

- Target harness is Claude Code. The owner's machine is Windows; all code must run on Windows, macOS and Linux (resolve executables with `shutil.which`, so `npx.cmd` and similar are found).
- The target repository must be a git repository. Review ranges and scope checks depend on commits.
- Python 3.11+, managed with `uv` **(call)**, matching the owner's existing MCP servers.
- The MCP Python SDK has renamed parts of its server API before. The builder must check the installed SDK's current API rather than rely on memory; see `Amatsucozy.AI.Workflow/docs/experiences/mcp-python-sdk-fastmcp-renamed-mcpserver.md`.

## 4. Approaches considered

| Approach | What it is | Trade-off |
|---|---|---|
| 1. Prompt-only kit | Markdown agents and skills; the orchestrator edits the state YAML by hand | Least code. Nothing prevents an illegal status, so resume can trust a wrong file |
| **2. Kit plus a state command (chosen)** | Same markdown kit; one Python package provides the review MCP server and a `zime` command that owns the state file | A few hundred lines of Python and tests. State moves are validated; resume is one command |
| 3. Standalone runner | A program drives the pipeline in code through the Agent SDK | Most deterministic. Largest build, loses the interactive session, and the owner does not want the Agent SDK |

The owner chose approach 2, with the condition that Codex and Devin can be added later. Section 12 states how the design keeps that open.

## 5. Repository layout

```
Zime.AI.Workflow/
├── README.md
├── TUNING.md
├── sdlc-kit/
│   └── .claude/
│       ├── agents/
│       │   ├── researcher.md
│       │   ├── planner.md
│       │   ├── implementer.md
│       │   └── reviewer.md
│       └── skills/
│           ├── sdlc-orchestrator/SKILL.md
│           ├── experiences/SKILL.md # when to search, when to write, the entry format
│           └── review/
│               ├── SKILL.md              # common procedure and verdict rules
│               ├── python/REVIEW.md
│               └── typescript/REVIEW.md
└── sdlc-tools/                           # one Python package; ships the `zime` command
    ├── pyproject.toml
    ├── src/zime/
    │   ├── cli.py                        # the `zime` command
    │   ├── state.py                      # state model and transition rules
    │   ├── plan.py                       # plan and ticket parsing/validation
    │   ├── config.py                     # sdlc.yaml and defaults
    │   ├── review.py                     # review run: range, scope, adapters, baseline
    │   ├── sarif.py                      # SARIF building, merging, fingerprints, summary
    │   ├── experiences.py                # experience entries: validate, search, add
    │   ├── server.py                     # MCP server exposing one tool
    │   └── adapters/
    │       ├── base.py
    │       ├── python.py
    │       └── typescript.py
    └── tests/
```

**Naming rule (owner's decision):** the command is `zime`. Folders, the configuration file and the server name use `sdlc`: `sdlc-kit/`, `sdlc-tools/`, `sdlc.yaml`, and the MCP server registered as `sdlc`. Among the skills, only `sdlc-orchestrator` carries the prefix; the others are plainly named `review` and `experiences`. The Python import package stays `zime` because it is the command's own code **(call)**.

Installing into a target repository: copy `sdlc-kit/.claude/` into it, install the package (`uv tool install`), and register the MCP server as `sdlc` in the target's `.mcp.json`.

Experience entries live in the target repository at `docs/experiences/<slug>.md` (section 10).

In the target repository each task gets a folder:

```
docs/tasks/<id>/
├── pipeline.yaml          # the state file
├── ticket.md              # problem, target, acceptance criteria, out of scope
├── research.md
├── research/scripts/      # search scripts the researcher wrote, if any
├── plan.md
├── baseline.sarif         # pre-existing findings, captured at plan approval
├── reviews/
│   ├── step-2-attempt-0.sarif
│   ├── step-2-attempt-0.diff
│   ├── step-2-attempt-0.md      # the reviewer's verdict text
│   └── final-round-0.{sarif,diff,md}
└── report.md              # written at close
```

## 6. State

### 6.1 The file

`docs/tasks/<id>/pipeline.yaml` is the only place state lives. Other documents carry content only.

```yaml
id: adhoc-export-fix
title: Quote customer names in CSV export
created: 2026-11-16
branch: feature/adhoc-export-fix
base_commit: 4f1c2aa

stage: implement            # intake | research | plan | implement | final-review | done
status: in-progress         # in-progress | awaiting-approval | blocked | done
blocked_reason: null

stages:
  intake:   { status: done, output: ticket.md }
  research: { status: done, output: research.md }
  plan:     { status: done, output: plan.md, approved: 2026-11-16 }

steps:
  - id: 1
    name: Add CSV quoting
    scope: [src/export/csv.py]
    checks: [static, tests]
    status: review-pass
    fix_attempts: 0
    commit: 9be01d3
  - id: 2
    name: Add tests for quoting
    scope: [tests/export/test_csv.py]
    checks: [static, tests]
    status: fixing
    fix_attempts: 1
    commit: 77aa310

final_review: { status: pending, rounds: 0 }

history:                    # append-only, written by the command
  - { at: "2026-11-16T09:12:04Z", event: "step 2: review -> fixing (attempt 1)" }
```

The file is written atomically (temp file, then rename). A human may edit it by hand; the command validates the file on every read and reports a malformed file instead of guessing.

### 6.2 Step statuses

These are the owner's statuses.

| Status | Meaning |
|---|---|
| `pending` | not started |
| `in-progress` | implementer is working on it |
| `review` | committed, waiting for the G1 review |
| `review-pass` | G1 approved |
| `fixing` | G1 said needs-fix; implementer is fixing |
| `blocked` | fix cap reached; waiting for the human |

G1 is the review after each step. G2 is one final review of the whole task against the acceptance criteria. The task is `done` only after G2 approves.

### 6.3 Legal moves

| Move | Allowed when |
|---|---|
| intake → research | `ticket.md` exists and has at least one `AC-n` line |
| research → plan | `research.md` exists; nothing outside `docs/tasks/<id>/` is modified in the working tree |
| plan → awaiting approval | `plan.md` passes validation (6.4) |
| approve plan → implement | explicit human approval; the command records `base_commit`, imports the steps and captures the baseline |
| step `pending` → `in-progress` | every earlier step is `review-pass` |
| step `in-progress` or `fixing` → `review` | a commit is given and it is the current `HEAD` |
| step `review` → `review-pass` | a saved review run exists for that step at that commit, its blocking count is 0, and the verdict text file exists |
| step `review` → `fixing` | the verdict text file exists; `fix_attempts` is incremented. If it would exceed the cap, the step becomes `blocked` instead |
| last step `review-pass` → final-review | all steps are `review-pass` |
| final-review → done | a saved final review run exists at `HEAD` with blocking count 0, and the verdict file exists |
| final-review needs-fix | `rounds` is incremented; the orchestrator appends fix steps, which go through G1 and then G2 again. Past the round cap the task becomes `blocked` |
| `blocked` → previous status | explicit human instruction (`zime unblock`), which may also reset the attempt counter |

Any other move is refused with a message that says what is missing. The rule that matters most: `review-pass` and `done` cannot be recorded unless the review tool actually ran on that commit and found nothing blocking. A reviewer may still say needs-fix when the tool is clean, for example when the code does not do what the plan says.

### 6.4 Plan and ticket format

`ticket.md` is plain markdown with four headings: Problem, Target, Acceptance Criteria, Out of Scope. Each criterion is a line starting `- AC-n:`.

`plan.md` has YAML front matter listing the steps, and a markdown body with one section per step.

```markdown
---
steps:
  - id: 1
    name: Add CSV quoting
    scope: [src/export/csv.py]
    checks: [static, tests]
    covers: [AC-1]
---
# Strategy
...
## Step 1 — Add CSV quoting
What to change, in order. Done when: ...
```

Validation: every step has a non-empty `scope`, a matching body section and a "Done when" line; every `AC-n` in the ticket is covered by at least one step; step ids are unique and ordered. `checks` may omit `tests` for a step only with a stated reason in the body **(call)**.

### 6.5 The command

| Command | Purpose |
|---|---|
| `zime init <id> --title ...` | create the task folder and state file |
| `zime show [<id>]` | print the state |
| `zime resume` | list every unfinished task with its next action |
| `zime next <id>` | print the single next action, for example "dispatch implementer: step 2, fix attempt 1, verdict reviews/step-2-attempt-0.md" |
| `zime stage done <id> <stage>` | finish intake, research or plan |
| `zime plan check <id>` / `zime plan approve <id>` | validate; record approval, import steps, capture baseline |
| `zime step start|submit|verdict <id> <step>` | move a step |
| `zime final start|verdict <id>` | move the final review |
| `zime unblock <id>` | resume after a cap was reached |
| `zime exp search ...` / `zime exp add <id> ...` | find experiences by metadata; add one, validated (section 10) |

Exact flag names are left to the builder. `zime next` and `zime resume` are how a fresh session resumes: the orchestrator never infers the next action from prose.

## 7. Roles

All four subagents start with empty context and cannot ask the human anything. A dispatch supplies inputs only; each agent file owns its method and output format.

| Role | Runs as | Model (call) | Tools |
|---|---|---|---|
| Orchestrator | main thread, via the `sdlc-orchestrator` skill | session model | all; uses `zime`, git and dispatches |
| Researcher | `researcher` agent | Haiku | Read, Grep, Glob, Bash, Write |
| Planner | `planner` agent | Sonnet | Read, Grep, Glob, Write |
| Implementer | `implementer` agent | Sonnet | Read, Grep, Glob, Edit, Write, Bash |
| Reviewer | `reviewer` agent | Sonnet | Read, Grep, Glob, and the one review tool |

### 7.1 Orchestrator

- **Does:** analyzes the task with the human until every acceptance criterion can be checked; writes `ticket.md`; creates the branch; dispatches agents; runs `zime` to move state; commits each step (`<id>: step N — <name>`, fixes as `<id>: step N fix K`); saves each reviewer verdict to `reviews/`; searches experiences and attaches the matches to dispatches; writes `report.md` and any earned experience at close.
- **Never:** writes product code, explores the source tree itself, runs the review tool to self-verify, or changes state by editing the YAML.
- **Stops for the human at:** plan approval, any `blocked` state, and anything in the working tree it did not create.

### 7.2 Researcher

- **Input:** the ticket's Problem and Target; the task id.
- **Constraints:** read-only on the repository. May write and run search scripts, only under `docs/tasks/<id>/research/scripts/`. Bounded by a search budget and an output cap (TUNING). Reports locations and flows; never recommends a solution.
- **Output:**
  ```
  ## Locations        file — symbol — lines — why it matters
  ## Flow             how the relevant parts call each other today
  ## Tests            existing tests for these parts, framework, helpers
  ## Gaps             what could not be found; "none" if nothing
  ## Confidence       high | medium | low, with the reason
  ```
  The orchestrator saves this as `research.md`.

### 7.3 Planner

- **Input:** `ticket.md`, `research.md`.
- **Constraints:** writes only `docs/tasks/<id>/plan.md`. Plans only against locations in the research; a missing location is reported as a gap, not guessed. Every step must be executable by an engineer with no other context.
- **Output:** `plan.md` in the format of 6.4, plus a short return message listing anything it could not plan and why.

### 7.4 Implementer

- **Input:** the ticket, one step from the plan (steps, scope, done-when), the previous step's handoff, and on a fix attempt the reviewer's verdict text and the saved finding rows.
- **Constraints:** edits only files in the step's `scope`. If the step cannot be done inside scope, it stops and reports a deviation; it does not widen scope. It must run the code or tests for its own change before handing off and report exactly what it ran **(call — this is how "you believe the code runs" is made checkable)**. Anything it did not run is listed as unverified. It never commits and never changes state.
- **Output:**
  ```
  ## Changes          file — what changed
  ## Ran              command — result; "none" is not acceptable without a reason
  ## Unverified       what was not run and why; "none" if nothing
  ## Deviations       anything that differs from the plan; "none" if nothing
  ## Handoff          what the next step needs to know
  ```

### 7.5 Reviewer

- **Input:** the ticket, the step from the plan (or "final"), the task id, and the implementer's Ran / Unverified / Deviations / Handoff sections. Never the implementer's transcript.
- **Method:** call the review tool once; read `review/SKILL.md` and the `REVIEW.md` of each language the tool reports; read the saved diff; judge.
- **Constraints:** never edits. Every verdict line cites evidence: a finding row, or a file and line it read. Does not soften a blocking finding.
- **Output:**
  ```
  ## Verdict          APPROVE | NEEDS-FIX
  ## Evidence         one line per check: check — pass|fail — row or file:line
  ## Acceptance       (final only) AC-n — pass|fail|manual — evidence
  ## Findings         scope drift, plan mismatch, handoff mismatch; "none" if clean
  ## Fix list         (NEEDS-FIX only) what must change, minimal and specific
  ```

## 8. Review

### 8.1 The one tool

The MCP server exposes a single tool:

```
review(task_id, target)      # target = a step id, or "final"
```

The server reads the state file to learn the commit range and the step's scope, so the reviewer supplies nothing else and needs no shell access.

What a run does:

1. Refuse if the working tree has uncommitted changes outside `docs/tasks/`.
2. Compute the range: for a step, from the previous step's commit (or `base_commit`) to `HEAD`; for final, from `base_commit` to `HEAD`.
3. List changed files. Any changed file outside the step's `scope` (and outside `docs/tasks/<id>/`) is reported as out of scope. For final, the allowed set is the union of all step scopes.
4. Pick languages from the changed files' extensions. For each, find the project root (nearest `pyproject.toml`, or nearest `package.json`/`tsconfig.json`) and run that adapter's checks named in the step's `checks`. Final runs every check for every root the task touched.
5. Convert every tool's output to SARIF 2.1.0 and merge into one file with one `run` per tool.
6. Compare with `baseline.sarif`. Each result gets SARIF's `baselineState`: `unchanged` if its fingerprint (rule id, relative path, normalized message — not the line number) is in the baseline, otherwise `new`.
7. Save the `.sarif` and the `.diff` under `reviews/` and return a compact summary.

The returned summary:

```yaml
target: step 2 (attempt 1)
commit: 77aa310
languages: [python]
checks:
  - { name: ruff,    status: ok }
  - { name: pyright, status: findings }
  - { name: pytest,  status: ok }
counts: { new_errors: 1, new_warnings: 0, unchanged: 14 }
out_of_scope: []
blocking: 1
rows:                         # capped; `truncated: true` when cut
  - { check: pyright, rule: reportArgumentType, level: error,
      file: tests/export/test_csv.py, line: 41, message: "..." }
sarif: docs/tasks/adhoc-export-fix/reviews/step-2-attempt-1.sarif
diff:  docs/tasks/adhoc-export-fix/reviews/step-2-attempt-1.diff
```

`blocking` counts: new error-level results, failed tests, out-of-scope files, and every check whose status is not `ok` or `findings` (`tool-missing`, `timeout`, `not-configured`, `tool-failure`). A check that could not run is blocking, never a pass. Warnings do not block by default (TUNING).

A step whose changed files belong to no supported language runs no checks and returns `languages: []`; the reviewer then judges from the diff and the plan alone.

### 8.2 Adapters

| Language | Static checks | Tests |
|---|---|---|
| Python | `ruff check` (native SARIF output), `pyright --outputjson` (converted) | `pytest --junitxml` (converted) |
| TypeScript | `tsc --noEmit` (text output parsed), `eslint -f json` (converted) | autodetect `vitest` (JUnit reporter) or `jest --json`; anything else must be set in `sdlc.yaml`, otherwise `not-configured` |

Tool choices are **(call)**. A failed test becomes a SARIF result with rule `test-failure`, level `error`, and the test's file and line where the tool provides them.

An adapter is a small class: which extensions it owns, how to find a root, and for each check the command to run and a function from its output to SARIF results. Adding a language is one adapter file, one registry line and one `REVIEW.md`.

### 8.3 Per-language review folders

`review/SKILL.md` holds what is common: how to read the summary, the verdict rules, how to treat scope drift and handoff mismatches. Each `<language>/REVIEW.md` holds what is specific: what each check means for that language, which rule families deserve a closer look at the diff even when the tool is clean, and language-specific things to verify by reading (for example, a TypeScript `any` introduced to silence the compiler).

### 8.4 Baseline

At plan approval, on the clean tree, the command runs every check for every root the plan's scopes touch and saves `baseline.sarif`. If any check cannot run, approval is refused with the reason, so missing tools are found before implementation starts, not at the first review.

## 9. Flow

1. **Intake.** Orchestrator and human settle the ticket. `zime init`, write `ticket.md`, `zime stage done intake`.
2. **Research.** Create the task branch from a fresh default branch. Dispatch researcher; save `research.md`. One narrower second pass is allowed on low confidence.
3. **Plan.** Dispatch planner. `zime plan check`. Show the plan to the human and stop.
4. **Approval.** On explicit approval, `zime plan approve` (records base commit, imports steps, captures baseline).
5. **Implement, one step at a time.** `zime step start` → dispatch implementer → orchestrator commits → `zime step submit` → dispatch reviewer → save verdict → `zime step verdict`.
   - APPROVE: next step.
   - NEEDS-FIX: dispatch the implementer again with the verdict and finding rows, commit, submit, review. Repeats without human approval up to `max_fix_attempts`; then the step is `blocked` and the orchestrator reports the findings and waits.
6. **Final review (G2).** `zime final start` → dispatch reviewer with target "final" → verdict. NEEDS-FIX creates fix steps that pass through step 5, up to `max_final_rounds`.
7. **Close.** Write `report.md` from git history and the review files. Write an experience if, and only if, a trigger in section 10 fired. State becomes `done`.

Experience searches happen at three points: before the planner dispatch, before each implementer dispatch, and on every NEEDS-FIX (section 10.2).

Engineer and reviewer never share context. Steps run sequentially; there is no parallel implementation in this version.

## 10. Experiences

Experiences are how the pipeline improves itself. An experience is one short lesson from a past task, stored in the target repository at `docs/experiences/<slug>.md`.

### 10.1 Entry format

Every entry has the same metadata and the same four body sections. The command refuses an entry that does not match.

```markdown
---
slug: pyright-needs-venv-activated
created: 2026-11-16
task: adhoc-export-fix
trigger: tool                 # surprise | repeated-failure | tool
stage: review                 # research | plan | implement | review
languages: [python]
tools: [pyright]
paths: ["src/export/**"]      # globs; empty means not tied to a location
rules: [reportMissingImports] # finding rule ids, if any
keywords: [venv, import]
evidence: docs/tasks/adhoc-export-fix/reviews/step-1-attempt-0.md
---
## Situation
## What happened
## Lesson
## Apply when
```

### 10.2 Reading: only what matches the task

Nothing reads the experiences folder directly. The orchestrator asks the command, which matches on metadata only and returns at most a capped number of entries (TUNING), each as its slug plus its Lesson and Apply-when sections.

| When | Matched on |
|---|---|
| before the planner dispatch | stage `plan`, the languages and paths in the research Locations |
| before each implementer dispatch | stage `implement`, the step's scope paths and their languages |
| on every NEEDS-FIX | stage `review` or `implement`, the finding rule ids, the tools that reported them, the paths |

An entry matches when its stage matches and at least one of its languages, tools, paths or rules overlaps the query **(call)**. Matched lessons are attached to the dispatch; subagents never search. When nothing matches, the orchestrator states "no experience match" in the dispatch so a skipped search is visible.

### 10.3 Writing: only when a trigger fired

An experience is written only when the session met one of three triggers. No trigger, no entry.

| Trigger | Fired when | Evidence the command requires |
|---|---|---|
| `surprise` | behaviour differed from what the research or plan said: an implementer Deviation, a reviewer plan-mismatch or handoff-mismatch finding | the verdict or handoff file that records it |
| `repeated-failure` | a step reached the fix cap (default 3) and was blocked, or the final review reached its round cap (confirmed by the owner) | the state file shows the cap was reached |
| `tool` | a check returned `tool-missing`, `timeout`, `not-configured` or `tool-failure`, or a tool's output was wrong or misleading | the saved review run that shows the status |

The orchestrator writes entries at close, or when a task becomes blocked, following the `experiences` skill. Before adding, it searches for an existing entry with the same tools, rules and paths and updates that one instead of adding a duplicate. `zime exp add` validates the format, checks the evidence file exists inside the task folder, and for `repeated-failure` and `tool` checks the state or review run actually shows the trigger.

## 11. Tuning

Values live in an optional `sdlc.yaml` at the target repository root; defaults live in code. `TUNING.md` documents each one with a "revisit when" signal.

| Constant | Default (call) | Revisit when |
|---|---|---|
| `max_fix_attempts` | 3 | steps regularly pass on attempt 4 after unblocking, or attempts 2–3 rarely succeed |
| `max_final_rounds` | 2 | G2 failures are usually found late for the same kind of reason |
| `block_on` | `error` | warnings repeatedly turn into real defects |
| `summary_row_cap` | 30 | reviewers ask for rows that were truncated |
| `check_timeout_seconds` | 600 | checks time out on healthy code |
| researcher search budget | 25 tool calls | research reports list gaps the budget caused |
| researcher output cap | 150 lines | planners report missing locations |
| agent models | Haiku / Sonnet ×3 | quality or cost evidence per role |
| per-language commands | adapter defaults | a repository uses different tools |
| experiences per dispatch | 3 | dispatches carry lessons that did not apply, or miss ones that did |

## 12. Keeping Codex and Devin open

- Every rule that must hold is enforced by the `zime` command or the MCP server. Both work in any harness that can run a shell command and call an MCP tool.
- Agent bodies refer to "the review tool" and "the `zime` command", not to Claude-specific tool names. The only harness-specific part of an agent file is its front matter.
- The orchestrator skill does not depend on plan mode or any other Claude-only feature for correctness.
- `sdlc-kit/.claude/` leaves room for `sdlc-kit/.codex/` and `sdlc-kit/.devin/` beside it, each a thin wrapper around the same bodies.

## 13. Testing

- Experiences: format validation, metadata matching and the cap, refusal when the trigger is not backed by evidence.
- State: a test per legal move and per refused move in 6.3, including the cap and hand-edited malformed files.
- Plan validation: missing scope, uncovered criterion, missing section.
- SARIF: conversion fixtures for each tool's output; merge; fingerprint stability when lines shift; summary capping.
- Adapters: commands faked at the subprocess boundary, covering ok, findings, tool-missing, timeout.
- Review run: one end-to-end test on a temporary git repository covering range, scope drift and baseline.
- Server: the tool is registered and returns the summary shape.

The agent and skill markdown is validated by use, not by tests.

## 14. Left to the builder

- Exact flag names and help text of the `zime` command.
- Internal module boundaries beyond the layout in section 5.
- Wording of the agent and skill files, within the contracts in section 7.
- The precise SARIF fields beyond those named here, as long as files validate against the 2.1.0 schema.
- How `report.md` is laid out.
