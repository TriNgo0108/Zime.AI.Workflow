# Reviewing TypeScript

Read this after `../SKILL.md`, when the review summary lists `typescript`.

Everything below applies to the lines the diff **adds or changes**. Code that
was already there is not this step's responsibility; do not ask for it to be
fixed.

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

## Drift signs in TypeScript

The procedure is in `../SKILL.md` under "Detecting drift". These are the
TypeScript forms an unplanned change usually takes. Each is implementer drift
unless the plan step asks for it.

- imports reordered, or a default import switched to a named one, in code the
  step does not touch
- a symbol renamed across the file when the step only asked to change its
  behavior
- a type widened or narrowed, or an interface gaining or losing a field, that
  the step does not mention
- a whole file reformatted (quotes, semicolons, wrapping), which hides the
  real change inside a large diff
- a new entry in `package.json`, or a changed lockfile, without a new
  dependency in the plan
- `export` added to something that was private to the module, or a new entry
  in an `index.ts` barrel file
- a default parameter value changed
- a component's props or a function's signature changed for callers outside
  the step
- a change to `tsconfig.json`, the ESLint config or the build config

## Naming

Names are part of the change. A reader who has only the name should be able
to guess what the thing holds or does. Report each violation in new or
changed code as a finding with its `file:line`, the name, and a better one.

**Form.** If the project's ESLint configuration enables
`@typescript-eslint/naming-convention`, the tool already reports these;
otherwise check them yourself. Where the project's existing code follows a
different convention, the project wins.

| Kind | Form | Example |
|---|---|---|
| variable, function, method, parameter, property | `camelCase` | `customerName`, `loadInvoice` |
| class, interface, type alias, enum, React component | `PascalCase` | `InvoiceExporter`, `InvoiceStatus` |
| constant that is a fixed value known before the program runs | `UPPER_SNAKE_CASE` | `MAX_RETRIES` |
| enum member | `PascalCase` or `UPPER_SNAKE_CASE`, whichever the project uses | `InvoiceStatus.Paid` |
| type parameter | a descriptive `PascalCase` name, or `T` when there is only one obvious one | `TItem`, `T` |
| file | whatever the folder already uses | `invoice-exporter.ts` |

Do not ask for an `I` prefix on interfaces or a `Type` suffix on types.

**Meaning.** The tools cannot check these.

| Problem | Example | Ask for |
|---|---|---|
| Single letter or throwaway name | `d`, `x`, `tmp`, `obj`, `val` | what it holds: `invoice`, `rowCount` |
| Abbreviation the reader must decode | `cfg`, `usr`, `calcTot`, `btn` | the full words: `config`, `user`, `calculateTotal` |
| Generic container word | `data`, `info`, `result`, `items`, `mgr` | the specific thing: `overdueInvoices` |
| Name that lies | `userList` holding a `Map`; `getTotal` that also saves | a name that matches the type and the effect |
| Numbered or near-duplicate names | `row2`, `newData`, `dataFinal` | what makes each one different |
| Boolean that does not read as yes or no | `flag`, `status`, `check` | `isPaid`, `hasDiscount`, `shouldRetry` |
| Function named as a noun, or value named as a verb | `function invoice()`, `const calculate = 3` | verb for functions, noun for values |
| Event handler with no event in its name | `handle`, `onClick2`, `doIt` | `handleSubmit`, `onInvoiceSelected` |
| Unit or scale missing where it matters | `timeout = 30`, `price = 1999` | `timeoutSeconds`, `priceInCents` |
| Same thing, different names in one change | `customer` here, `client` there | one word throughout |

Acceptable short names: the parameter of a one-line arrow function
(`values.map((value) => value * 2)` is better, but `(x) => x * 2` is
acceptable), a loop index, `_` for an ignored value, `e` or `err` in a
`catch` if the project's existing code does so, and `T` for a single type
parameter.

Judge names against the code around them: if the file already says
`customer`, new code should not say `client`.

## Literals that should be constants

A literal typed in more than one place has to be changed in more than one
place, and a typo in one of them is a silent bug. TypeScript can make a wrong
value a compile error, so prefer the forms that let the compiler check it.
Report these in new or changed code.

| Situation | What to ask for |
|---|---|
| The same string literal with a meaning appears 2 or more times in the change | a named constant: `const STATUS_PAID = "paid"`, used everywhere |
| A literal is typed again when a constant, enum or union type for it already exists in the codebase | use the existing one. Search for the value before deciding. |
| Several related literals that form a closed set (statuses, kinds, modes, roles) | one definition the compiler checks: a union type (`type InvoiceStatus = "paid" \| "overdue"`), an `as const` object, or an `enum`, following what the project already uses |
| A parameter, field or return typed as `string` that only ever holds values from a closed set | the union type or enum, so a misspelling does not compile |
| A string compared against in an `if` or `switch`, or used as an object key that code looks up | a constant, enum member or union type |
| A number with a meaning that is not obvious | a named constant: `const MAX_LOGIN_ATTEMPTS = 5`. `0`, `1` and `-1` used as plain arithmetic are fine. |
| A route, URL, header name, storage key, environment variable name or event name used in more than one place | a constant |

Do **not** ask for a constant when:

- the literal is text for a person (a log line, an error message, UI copy)
  and appears once; UI copy belongs wherever the project keeps its
  translations, if it has them
- it is test data inside a test, where repeating the literal makes the test
  easier to read
- it is a template literal used once
- it is a CSS class name or a key of an object literal that is built in one
  place and not looked up by that key elsewhere in the change

For each finding give the literal, every `file:line` where it appears, and
the constant or type to introduce. If it should live in a file outside the
step's scope, say so under `## Findings`; the plan needs to allow it.

## A check silenced instead of fixed

Each of these is NEEDS-FIX with its `file:line`, unless the plan step
explicitly calls for it.

- `any` introduced, as a type or through `as any`
- an `as` cast that forces a type the value may not have, including
  `as unknown as T`
- a non-null assertion `!` added to quiet the compiler
- `// @ts-ignore`, `// @ts-expect-error` or `// @ts-nocheck` added
- `// eslint-disable`, `eslint-disable-next-line` or `eslint-disable-line` added
- a rule turned off or `strict` options loosened in `tsconfig.json` or the
  ESLint config
- a file added to an `exclude` or ignore list

## Tests that do not test

- `.skip`, `.todo` or `xit` / `xdescribe` added
- `.only` left in, which silently stops every other test from running
- a test with no `expect`, or an `expect` weakened to make it pass
- a mock that replaces the very function the test claims to check
- a snapshot updated without the plan calling for an output change
- a test deleted without the plan saying so

## Errors hidden

- an empty `catch {}` or one that swallows the error and returns a default
- a promise that is neither awaited nor handled
- optional chaining `?.` added where a missing value is actually a bug

## Things that work on one machine

- a hard-coded absolute path, URL to a local machine, or secret
- a new import of a package that is not in `package.json`
- debugging leftovers: `console.log`, `debugger`, commented-out code

## Acceptance criteria at the final review

For a criterion about behavior, the evidence is a passing test that exercises
it: name the test and its file. If no test covers the criterion, it is `fail`
when the plan promised a test, and `manual` otherwise, with what a human
should run.
