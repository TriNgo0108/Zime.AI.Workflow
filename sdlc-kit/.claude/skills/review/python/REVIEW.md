# Reviewing Python

Read this after `../SKILL.md`, when the review summary lists `python`.

## The checks

| Check | What it is | How to read its rows |
|---|---|---|
| `ruff` | Linter. Unused imports and variables, undefined names, common bug patterns, style rules the project enabled. | `rule` is the ruff code, for example `F401` (unused import) or `F821` (undefined name). `F` rules are usually real defects. Style-only rules still block when the project configured them as errors. |
| `pyright` | Static type checker. | `rule` is the pyright rule, for example `reportArgumentType` or `reportAttributeAccessIssue`. An error means a call or assignment the types say cannot work. Read the line: these are often real bugs, not annotation noise. |
| `pytest` | The test suite. | A failing or erroring test appears as rule `test-failure` with the test name and the first line of the failure. The file and line point at the test, not at the code under test. |

A check name may carry a suffix such as `ruff@packages/api`. That is the
project folder the check ran in, for repositories with more than one Python
project.

If `pytest` shows `ok` but the step was supposed to add tests, open the diff
and confirm the tests exist and are collected (file named `test_*.py`,
functions named `test_*`).

## What to look for in the diff, even when the tools are clean

The tools cannot see these. Each one is a NEEDS-FIX finding with its
`file:line`, unless the plan step explicitly calls for it.

**A check silenced instead of fixed**

- `# type: ignore` or `# pyright: ignore` added
- `# noqa` added
- a rule disabled in `pyproject.toml`, `ruff.toml` or `pyrightconfig.json`
- `Any` or `cast(...)` introduced where a real type was available
- a file or folder added to an exclude list

**Tests that do not test**

- a test with no assertion, or asserting only that a value is not `None`
- `@pytest.mark.skip`, `skipif` or `xfail` added
- an assertion weakened or deleted to make a test pass
- a mock that replaces the very function the test claims to check
- a test deleted without the plan saying so

**Errors hidden**

- bare `except:` or `except Exception:` that swallows the error with `pass`,
  or returns a default without logging
- a `try` wrapped around the new code with no handling the plan asked for

**Things that work on one machine**

- a hard-coded absolute path, user name or secret
- a new import of a package that is not in the project's dependencies
- debugging leftovers: `print(...)`, `breakpoint()`, commented-out code

## Acceptance criteria at the final review

For a criterion about behavior, the evidence is a passing test that exercises
it: name the test and its file. If no test covers the criterion, it is `fail`
when the plan promised a test, and `manual` otherwise, with what a human
should run.
