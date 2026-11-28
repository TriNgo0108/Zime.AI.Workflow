# Zime AI Workflow

An SDLC pipeline for Claude Code. It takes a software task through intake,
research, planning, implementation and review, with one orchestrator and four
agents, and keeps the state of every task in a human-readable YAML file that
only a command can change.

Three things define it:

- **Guarded state.** Each task has a `pipeline.yaml` recording every stage and
  step with its status. The `zime` command owns that file and refuses any move
  that is not legal, so an interrupted task can be resumed by a new session
  that trusts what it reads.
- **Tool-driven review.** The reviewer gets its evidence from a single MCP
  tool. The tool runs the language's static checks and tests, converts
  everything to SARIF 2.1.0, and reports what is new since the work began. A
  step cannot be approved unless that tool ran on the exact commit and found
  nothing blocking.
- **It learns.** When a task hits a surprise, a repeated failure or a tool
  problem, the pipeline records a short lesson. Later tasks receive only the
  lessons whose metadata matches their work.

Python and TypeScript are supported. Other languages can be added without
touching any agent.

## What is in this repository

| Path | What it is |
|---|---|
| `sdlc-kit/.claude/skills/sdlc-orchestrator/` | The orchestrator: the workflow, the dispatch contract, the fix loop |
| `sdlc-kit/.claude/agents/` | The four agents: `researcher`, `planner`, `implementer`, `reviewer` |
| `sdlc-kit/.claude/skills/review/` | How the reviewer reaches a verdict, with one folder per language |
| `sdlc-kit/.claude/skills/experiences/` | When to search for and write experiences, and their format |
| `sdlc-kit/.mcp.json.example` | Registration of the `sdlc` MCP server |
| `sdlc-tools/` | The Python package behind the `zime` command and the MCP server |
| `TUNING.md` | Every tunable constant and the evidence that should change it |
| `docs/superpowers/` | The design and the implementation plan |

Naming: the command is `zime`. Folders, the settings file and the server use
`sdlc` (`sdlc-kit/`, `sdlc-tools/`, `sdlc.yaml`, MCP server `sdlc`). Among the
skills only `sdlc-orchestrator` carries the prefix.

## Install

You need Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and git. The
target repository must be a git repository.

1. Install the command:

   ```bash
   uv tool install ./sdlc-tools
   ```

2. Copy the kit into the target repository:

   ```bash
   cp -r sdlc-kit/.claude <target-repo>/
   ```

   If the target already has a `.claude/` folder, merge the `agents/` and
   `skills/` folders into it.

3. Register the MCP server by copying `sdlc-kit/.mcp.json.example` to
   `<target-repo>/.mcp.json`, or adding its `sdlc` entry to an existing file.

4. Make sure the target repository has the tools for its languages:

   | Language | Needs | Project marker |
   |---|---|---|
   | Python | `ruff`, `pyright`, `pytest` | `pyproject.toml`, `setup.py` or `setup.cfg` |
   | TypeScript | `typescript`, `eslint`, and `vitest` or `jest` | `package.json` (and `tsconfig.json`) |

   Tools installed in the project (`.venv/` or `node_modules/.bin/`) are used
   before anything on `PATH`. A missing tool does not pass silently: plan
   approval is refused until every check can run.

## Using it

Open Claude Code in the target repository and describe the task, or invoke the
`sdlc-orchestrator` skill. To pick up unfinished work, say "resume".

A task moves through these stages:

| Stage | What happens | Stops for you? |
|---|---|---|
| Intake | The orchestrator settles the problem and the acceptance criteria with you and writes `ticket.md`. | Yes, it asks questions |
| Research | The researcher maps the code the task touches into `research.md`. | No |
| Plan | The planner writes `plan.md`: steps, each with the exact files it may change. | Yes, you approve the plan |
| Implement | One step at a time: implement, commit, review (G1). A failed review goes back to the implementer automatically. | Only if a step still fails after 3 fix attempts |
| Final review | One review (G2) of the whole task against the acceptance criteria. | Only if it still fails after 2 rounds of fixes |
| Close | The orchestrator writes `report.md`, and an experience if one was earned. | Pushing and pull requests are left to you |

Step statuses in the state file: `pending`, `in-progress`, `review`,
`review-pass`, `fixing`, `blocked`.

Everything about a task is in one folder:

```
docs/tasks/<id>/
├── pipeline.yaml       the state file
├── ticket.md
├── research.md
├── plan.md
├── baseline.sarif      findings that existed before implementation
├── reviews/            per review: SARIF report, diff, summary, verdict
└── report.md
```

## The `zime` command

Run it from anywhere inside the target repository. Every command that changes
state prints the next action.

| Command | Purpose |
|---|---|
| `zime resume` | List unfinished tasks with their next action |
| `zime next <id>` | Print the next action for one task |
| `zime show [<id>]` | Print a task's state, or list all tasks |
| `zime init <id> --title "..."` | Create a task |
| `zime stage done <id> intake\|research\|plan` | Finish a stage |
| `zime plan check <id>` | Validate `plan.md` |
| `zime plan approve <id>` | Record your approval, capture the baseline, import the steps |
| `zime step start <id> <n>` | Begin a step |
| `zime step submit <id> <n>` | Submit the current commit for review |
| `zime step verdict <id> <n> approve\|needs-fix` | Record the reviewer's verdict |
| `zime step add <id> --name "..." --scope <files...>` | Add a fix step after a failed final review |
| `zime final start <id>` | Start the final review |
| `zime final verdict <id> approve\|needs-fix` | Record the final verdict |
| `zime unblock <id> [--reset-attempts]` | Continue a blocked task after you decide how |
| `zime review <id> <n\|final>` | Run the review from the command line (the reviewer uses the MCP tool) |
| `zime exp search --stage <stage...> [--language --tool --path --rule --keyword]` | Find matching experiences |
| `zime exp add <id> --file <draft> [--update]` | Add an experience |
| `zime mcp` | Run the `sdlc` MCP server |

## How review decides

The review tool takes a task and a target (a step number or `final`) and works
out the rest from the state file and git. It reports a number, `blocking`,
that must be 0 for approval. It counts:

- new error-level findings from the static checks
- failed tests
- files changed outside the step's declared scope
- checks that could not run (tool missing, timed out, not configured, crashed)

A finding that already existed before the work began is marked unchanged and
does not count. The reviewer can still return NEEDS-FIX when the tool is
clean, for example when the change does not do what the plan step says.

The full report for every review is saved as SARIF 2.1.0 next to the diff it
reviewed.

## Adding a language

1. Add an adapter in `sdlc-tools/src/zime/adapters/<language>.py`: a
   `LanguageAdapter` with the file extensions it owns, the marker file that
   identifies a project root, and its checks. Each check names its command
   and an `OutputParser` that turns that tool's output into findings.
2. Register it in `sdlc-tools/src/zime/adapters/__init__.py`.
3. Add `sdlc-kit/.claude/skills/review/<language>/REVIEW.md` describing what
   each check means and what to look for in the diff.

No agent file changes. A test fails if a registered language has no review
folder, or if the folder does not mention one of its checks.

## Tuning

See [TUNING.md](TUNING.md). Settings go in an optional `sdlc.yaml` at the
root of the target repository.

## Other harnesses

The kit targets Claude Code. Nothing in it depends on Claude-only features for
correctness: every rule is enforced by the `zime` command or the MCP server,
and the agent files name Claude-specific tools only in their front matter.
Codex or Devin wrappers can be added beside `sdlc-kit/.claude/`.

## Development

```bash
cd sdlc-tools
uv run pytest                  # tests
uv run ruff check src tests    # lint
uv run ruff format src tests   # format
```

### How the code is organised

| Module | Responsibility |
|---|---|
| `state_store.py` | The shape of `pipeline.yaml`: load, validate, save |
| `state.py` | Every legal move on a task's state |
| `next_action.py` | What to do next, read from the state |
| `plan.py`, `front_matter.py` | Reading and validating `ticket.md` and `plan.md` |
| `review.py` | The review run and the baseline |
| `review_target.py` | What a review looks at: one step, or the whole task |
| `project_roots.py` | Which language projects a set of files belongs to |
| `adapters/` | One adapter per language, one output parser per tool |
| `sarif.py`, `check_status.py` | Findings, SARIF 2.1.0 and check statuses |
| `experiences.py` | The experiences store |
| `cli.py`, `server.py` | The `zime` command and the MCP server; thin wrappers |

Where the code would otherwise branch on a kind, it selects a strategy:

| Varies by | Strategy | Chosen in |
|---|---|---|
| Language | `LanguageAdapter` (`PythonAdapter`, `TypeScriptAdapter`) | `adapters.REGISTRY` |
| Tool output format | `OutputParser` (one class per tool) | each `Check` |
| Review target | `ReviewTarget` (`StepTarget`, `FinalTarget`) | `select_review_target` |
| Pipeline stage | one closer and one next-action describer per stage | `state._STAGE_CLOSERS`, `next_action._ACTION_BY_STAGE` |
| Experience trigger | one evidence check per trigger | `experiences._TRIGGER_CHECKS` |

### Conventions

Ruff enforces most of these; the rule set is in `sdlc-tools/pyproject.toml`.

- **Absolute imports only.** `from zime.plan import ...`, never `from .plan`.
- **Names say what the thing is.** No single-letter or abbreviated names
  outside a one-line comprehension. A function that checks something and
  returns the problem is named `_find_..._problem`; one that refuses is
  named `_require_...`.
- **Exceptions are for refusals only.**
  - The package raises one exception type, `ZimeError`, and only when an
    operation cannot proceed and the user can act on the message.
  - An expected outcome is a return value: a check's status, a
    `ParseOutcome` for output that could not be read, a list of plan
    problems, the malformed files a search skipped.
  - Built-in exceptions are never raised for control flow, and `Exception`
    is never caught. An error from a library is caught at the call that
    produces it and turned into a value or a `ZimeError` there.
  - Parsers and adapters raise nothing.
- **Related strings are a `StrEnum`.** A set of text values that belong
  together is one enum, defined next to the code that owns it, and code
  refers to the member, never the literal:

  | Enum | Module | Values |
  |---|---|---|
  | `Stage` | `state_store` | intake, research, plan, implement, final-review, done |
  | `StageProgress` | `state_store` | pending, in-progress, done |
  | `TaskStatus` | `state_store` | in-progress, awaiting-approval, blocked, done |
  | `StepStatus` | `state_store` | pending, in-progress, review, review-pass, fixing, blocked |
  | `FinalReviewStatus` | `state_store` | pending, review, needs-fix, approved |
  | `Verdict` | `state` | approve, needs-fix |
  | `CheckKind` | `plan` | static, tests |
  | `CheckStatus` | `check_status` | ok, findings, tool-missing, timeout, not-configured, tool-failure |
  | `Level` | `sarif` | error, warning, note |
  | `BaselineState` | `sarif` | new, unchanged |
  | `Trigger` | `experiences` | surprise, repeated-failure, tool |
  | `ExperienceStage` | `experiences` | research, plan, implement, review |
  | `BlockOn` | `config` | error, warning |

  Files on disk hold the plain text value: `yaml_io.dump_yaml` writes a
  member as its value, and a value read back compares equal to its member.
- **Small functions.** Complexity is capped at 10 per function.
