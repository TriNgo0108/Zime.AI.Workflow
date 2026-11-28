# Reviewing Python

Read this after `../SKILL.md`, when the review summary lists `python`.

Everything below applies to the lines the diff **adds or changes**. Code that
was already there is not this step's responsibility; do not ask for it to be
fixed.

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

## Drift signs in Python

The procedure is in `../SKILL.md` under "Detecting drift". These are the
Python forms an unplanned change usually takes. Each is implementer drift
unless the plan step asks for it.

- an import reordered, added or removed in a part of the file the step does
  not touch
- a function or variable renamed across the file when the step only asked to
  change its behavior
- type hints added to, or removed from, functions the step does not mention
- a whole file reformatted (quotes, line wrapping), which hides the real
  change inside a large diff
- a new entry in `pyproject.toml`, `requirements*.txt` or `setup.cfg`
- a function made public (leading underscore dropped) or added to `__all__`
- a default argument value changed
- a new module-level side effect: code that runs on import

## Naming

Names are part of the change. A reader who has only the name should be able
to guess what the thing holds or does. Report each violation in new or
changed code as a finding with its `file:line`, the name, and a better one.

**Form.** If the project's ruff configuration enables the naming rules (`N`),
the tool already reports these; otherwise check them yourself.

| Kind | Form | Example |
|---|---|---|
| variable, function, method, module | `snake_case` | `customer_name`, `load_invoice` |
| class, exception, enum | `PascalCase` | `InvoiceExporter` |
| constant (module or class level, never reassigned) | `UPPER_SNAKE_CASE` | `MAX_RETRIES` |
| private to its module or class | leading underscore | `_parse_row` |

**Meaning.** The tools cannot check these.

| Problem | Example | Ask for |
|---|---|---|
| Single letter or throwaway name | `d`, `x`, `tmp`, `obj`, `val` | what it holds: `invoice`, `row_count` |
| Abbreviation the reader must decode | `cfg`, `usr`, `calc_tot`, `st` | the full words: `config`, `user`, `calculate_total` |
| Generic container word | `data`, `info`, `result`, `items`, `mgr` | the specific thing: `overdue_invoices` |
| Name that lies | `user_list` holding a dict; `get_total` that also saves | a name that matches the type and the effect |
| Numbered or near-duplicate names | `row2`, `new_data`, `data_final` | what makes each one different |
| Boolean that does not read as yes or no | `flag`, `status`, `check` | `is_paid`, `has_discount`, `should_retry` |
| Function named as a noun, or value named as a verb | `def invoice():`, `calculate = 3` | verb for functions, noun for values |
| Unit or scale missing where it matters | `timeout = 30`, `price = 1999` | `timeout_seconds`, `price_in_cents` |
| Same thing, different names in one change | `customer` here, `client` there | one word throughout |

Acceptable short names: the index or item of a loop or comprehension that
fits on one or two lines (`for i in range(n)`, `[x * 2 for x in values]`),
conventional names the codebase already uses (`self`, `cls`, `_` for an
ignored value, `e` only if the project's existing code does so), and
mathematical code that mirrors a formula.

Judge names against the code around them: if the file already says
`customer`, new code should not say `client`.

## Literals that should be constants

A literal typed in more than one place has to be changed in more than one
place, and a typo in one of them is a silent bug. Report these in new or
changed code.

| Situation | What to ask for |
|---|---|
| The same string literal with a meaning appears 2 or more times in the change | a module-level constant: `STATUS_PAID = "paid"`, used everywhere |
| A literal is typed again when a constant or enum for it already exists in the codebase | use the existing one. Search for the value before deciding. |
| Several related literals that form a closed set (statuses, kinds, modes, roles) | one `StrEnum` (or `Enum`), with code referring to the member: `InvoiceStatus.PAID` |
| A string compared against in an `if` or `match`, or used as a dictionary key that code looks up | a constant or enum member, so a misspelling fails loudly |
| A number with a meaning that is not obvious | a named constant: `MAX_LOGIN_ATTEMPTS = 5`. `0`, `1` and `-1` used as plain arithmetic are fine. |
| A path, URL, header name, environment variable name or file name used in more than one place | a constant |

Do **not** ask for a constant when:

- the literal is text for a person (a log line, an error message, help text)
  and appears once
- it is test data inside a test, where repeating the literal makes the test
  easier to read
- it is an f-string or format template used once
- it is a keyword argument name or a key of a literal dictionary that is
  built in one place and not looked up by that key elsewhere in the change

For each finding give the literal, every `file:line` where it appears, and
the constant or enum to introduce. If the constant should live in a file
outside the step's scope, say so under `## Findings`; the plan needs to
allow it.

## A check silenced instead of fixed

Each of these is NEEDS-FIX with its `file:line`, unless the plan step
explicitly calls for it.

- `# type: ignore` or `# pyright: ignore` added
- `# noqa` added
- a rule disabled in `pyproject.toml`, `ruff.toml` or `pyrightconfig.json`
- `Any` or `cast(...)` introduced where a real type was available
- a file or folder added to an exclude list

## Tests that do not test

- a test with no assertion, or asserting only that a value is not `None`
- `@pytest.mark.skip`, `skipif` or `xfail` added
- an assertion weakened or deleted to make a test pass
- a mock that replaces the very function the test claims to check
- a test deleted without the plan saying so

## Errors hidden

- bare `except:` or `except Exception:` that swallows the error with `pass`,
  or returns a default without logging
- a `try` wrapped around the new code with no handling the plan asked for

## Things that work on one machine

- a hard-coded absolute path, user name or secret
- a new import of a package that is not in the project's dependencies
- debugging leftovers: `print(...)`, `breakpoint()`, commented-out code

## Acceptance criteria at the final review

For a criterion about behavior, the evidence is a passing test that exercises
it: name the test and its file. If no test covers the criterion, it is `fail`
when the plan promised a test, and `manual` otherwise, with what a human
should run.
