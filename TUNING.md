# Tuning

Every constant in the pipeline, its default, where to change it, and the
evidence that should make you change it. Change one at a time, and only on
evidence from real tasks.

## Settings in `sdlc.yaml`

`sdlc.yaml` is optional and lives at the root of the target repository. A
missing file means every default applies. An unknown key is refused, so a typo
cannot silently fall back to a default.

```yaml
max_fix_attempts: 3
max_final_rounds: 2
block_on: error
summary_row_cap: 30
check_timeout_seconds: 600
experiences_per_dispatch: 3
commands:
  python:
    pytest: [pytest, tests/unit, --junitxml, "{outfile}", -o, junit_family=xunit1, -q]
```

| Setting | Default | What it controls | Revisit when |
|---|---|---|---|
| `max_fix_attempts` | 3 | Fix attempts a step gets after failed reviews before the task is blocked and handed to the human. | Raise it if steps regularly pass on the next attempt after a human unblocks them with no other change. Lower it if the second and third attempts rarely succeed, because they are then only cost. |
| `max_final_rounds` | 2 | Rounds of fix steps after a failed final review before the task is blocked. | Final reviews keep failing for the same kind of reason. That points at planning (criteria not covered by steps) more than at this number. |
| `block_on` | `error` | Which new findings block a step: `error`, or `warning` for errors and warnings. | Warnings that were allowed through keep turning into real defects. Leave it at `error` while the project has a large backlog of warnings. |
| `summary_row_cap` | 30 | How many new findings the review tool returns to the reviewer. The rest stay in the SARIF file. | Reviewers report fix lists that miss findings beyond the cap, or `truncated: true` appears often. Lower it if reviewer context is the bottleneck. |
| `check_timeout_seconds` | 600 | Time limit for each check. A timeout is blocking. | Checks time out on healthy code. First try narrowing the command (see `commands`); raise the limit only if the check is legitimately slow. |
| `experiences_per_dispatch` | 3 | The most experiences a search returns. | Dispatches carry lessons that did not apply (lower it, or tighten the entries' metadata), or agents repeat a mistake a lower-ranked entry covered (raise it). |
| `commands` | adapter defaults | Replaces a check's whole command, per language and check name. The first item is the executable. `{outfile}` is replaced with the path the report must be written to. | A repository uses different tools or needs arguments, for example a test subset, a config path or a different test runner. |

Check names for `commands`:

| Language | Check | Default command |
|---|---|---|
| python | `ruff` | `ruff check --output-format sarif .` |
| python | `pyright` | `pyright --outputjson` |
| python | `pytest` | `pytest --junitxml {outfile} -o junit_family=xunit1 -q` |
| typescript | `tsc` | `tsc --noEmit --pretty false` (needs `tsconfig.json`) |
| typescript | `eslint` | `eslint -f json .` |
| typescript | `tests` | `vitest run --reporter=junit --outputFile={outfile}`, or `jest --json --outputFile={outfile}`, chosen from `package.json` |

An overridden command must still produce output the check's parser reads:
SARIF on stdout for `ruff`, JSON on stdout for `pyright` and `eslint`, compiler
lines on stdout for `tsc`, and a JUnit XML or jest JSON report at `{outfile}`
for `pytest` and `tests`.

## Settings in the agent files

These live in `sdlc-kit/.claude/agents/*.md`, in the front matter or the Rules
section.

| Setting | Default | Where | Revisit when |
|---|---|---|---|
| Researcher search budget | 25 tool calls | `researcher.md`, Rules | Research reports list gaps that the budget caused, and the planner then cannot plan. Lower it if reports are padded with locations no step uses. |
| Researcher output cap | 150 lines | `researcher.md`, Rules | Planners report missing locations that the researcher had found but cut. |
| Researcher model | `haiku` | `researcher.md`, front matter | Locations are wrong or flows are misread on larger codebases. |
| Planner model | `sonnet` | `planner.md`, front matter | Plans are repeatedly sent back at approval, or steps have wrong scopes. |
| Implementer model | `sonnet` | `implementer.md`, front matter | Steps often need two or more fix attempts for reasons the plan had stated clearly. |
| Reviewer model | `sonnet` | `reviewer.md`, front matter | Reviews approve changes that the final review or the human then rejects. |

## Fixed by design

These are not settings, and changing them changes what the pipeline guarantees.

| Rule | Why it is fixed |
|---|---|
| A check that could not run is blocking. | Otherwise a missing tool reads as a pass. |
| A file changed outside the step's scope is blocking. | Scope is the only fence around the implementer. |
| A step can only be approved when the review tool ran on that exact commit and found nothing blocking. | Otherwise the state file could claim a review that never happened. |
| Findings already present in the baseline do not block. | A step should answer for what it changed, not for the project's backlog. |
| Steps run one at a time, in order. | Each review's diff starts at the previous step's commit. |
