# Reviewing TypeScript

Read this after `../SKILL.md`, when the review summary lists `typescript`.

## The checks

| Check | What it is | How to read its rows |
|---|---|---|
| `tsc` | The TypeScript compiler, type-checking only (`--noEmit`). | `rule` is the compiler code, for example `TS2322` (type not assignable) or `TS2345` (wrong argument type). Any error means the project does not compile. |
| `eslint` | Linter, using the project's own configuration. | `rule` is the ESLint rule id, for example `no-unused-vars` or `@typescript-eslint/no-floating-promises`. Severity comes from the project's config: errors block, warnings do not by default. A rule shown as `eslint` with a parsing message means a file could not be parsed. |
| `tests` | The project's test runner: vitest or jest, detected from `package.json`, or the command set in `sdlc.yaml`. | A failing test appears as rule `test-failure` with the test name and the first line of the failure. `suite failed to run` means a test file could not even load, usually an import or syntax error. |

A check name may carry a suffix such as `tsc@packages/web`. That is the
project folder the check ran in, for repositories with more than one package.

Statuses to know:

- `tsc: not-configured` means the package has no `tsconfig.json`.
- `tests: not-configured` means neither vitest nor jest is in `package.json`
  and no command is set in `sdlc.yaml`.
- `eslint: tool-failure` usually means ESLint has no configuration file or
  crashed on it.

All three are blocking. They are fixed in the project's setup, not in the
step's code, so say that plainly in `## Findings`.

## What to look for in the diff, even when the tools are clean

The tools cannot see these. Each one is a NEEDS-FIX finding with its
`file:line`, unless the plan step explicitly calls for it.

**A check silenced instead of fixed**

- `any` introduced, as a type or through `as any`
- an `as` cast that forces a type the value may not have, including
  `as unknown as T`
- a non-null assertion `!` added to quiet the compiler
- `// @ts-ignore`, `// @ts-expect-error` or `// @ts-nocheck` added
- `// eslint-disable`, `eslint-disable-next-line` or `eslint-disable-line` added
- a rule turned off or `strict` options loosened in `tsconfig.json` or the
  ESLint config
- a file added to an `exclude` or ignore list

**Tests that do not test**

- `.skip`, `.todo` or `xit` / `xdescribe` added
- `.only` left in, which silently stops every other test from running
- a test with no `expect`, or an `expect` weakened to make it pass
- a mock that replaces the very function the test claims to check
- a snapshot updated without the plan calling for an output change
- a test deleted without the plan saying so

**Errors hidden**

- an empty `catch {}` or one that swallows the error and returns a default
- a promise that is neither awaited nor handled
- optional chaining `?.` added where a missing value is actually a bug

**Things that work on one machine**

- a hard-coded absolute path, URL to a local machine, or secret
- a new import of a package that is not in `package.json`
- debugging leftovers: `console.log`, `debugger`, commented-out code

## Acceptance criteria at the final review

For a criterion about behavior, the evidence is a passing test that exercises
it: name the test and its file. If no test covers the criterion, it is `fail`
when the plan promised a test, and `manual` otherwise, with what a human
should run.
