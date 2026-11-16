# Zime SDLC Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Zime kit: a `zime` command that owns per-task pipeline state, an MCP server with one `review` tool that returns SARIF-backed summaries for Python and TypeScript, an experiences store, and the Claude Code agents and skills that use them.

**Architecture:** One Python package in `sdlc-tools/` (import name `zime`) holds all enforcement: state transitions, plan validation, review runs, SARIF handling and experience matching. The CLI and the MCP server are thin wrappers over the same functions. The markdown kit in `sdlc-kit/.claude/` contains only prose contracts and refers to the command and tool by role, so other harnesses can be added later.

**Tech Stack:** Python 3.11+, `uv`, `pyyaml`, `mcp>=2.0` (use `mcp.server.mcpserver.MCPServer`; `FastMCP` no longer exists; `list_tools()` is async), `argparse`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-11-16-zime-sdlc-pipeline-design.md`

## Global Constraints

- The command is `zime`. Folders, config file and server name use `sdlc`: `sdlc-kit/`, `sdlc-tools/`, `sdlc.yaml`, MCP server `sdlc`. Skills are `sdlc-orchestrator`, `review`, `experiences`.
- Must run on Windows, macOS and Linux. Never build shell strings; always pass argv lists. Resolve executables through `resolve_executable` (Task 6).
- Every path stored in state, SARIF, summaries or experiences is repo-relative with forward slashes.
- All files are read and written as UTF-8.
- Any refusal a user can cause raises `ZimeError(message)`; the CLI prints `zime: <message>` to stderr and exits 1. No tracebacks for user errors.
- A check whose status is not `ok` or `findings` is blocking. Nothing ever turns a check that could not run into a pass.
- Defaults (spec section 11): `max_fix_attempts=3`, `max_final_rounds=2`, `block_on="error"`, `summary_row_cap=30`, `check_timeout_seconds=600`, `experiences_per_dispatch=3`.
- Task folder: `docs/tasks/<id>/`. Experiences: `docs/experiences/<slug>.md`.
- Run tests from `sdlc-tools/` with `uv run pytest`.
- Commit messages: `feat: ...`, `test: ...`, `docs: ...`.

## Review Focus

1. **Windows and absolute paths from tools.** Tools print `C:\repo\src\a.py` or `src\a.py`. Expected: findings carry `src/a.py`, so baseline fingerprints and scope checks match. Pinned in Task 6 (`test_to_repo_rel_*`).
2. **Hand-edited or broken `pipeline.yaml`.** Unknown status, missing key, or not YAML. Expected: a `ZimeError` naming the file and the problem. Pinned in Task 3 (`test_load_rejects_*`).
3. **Duplicate identical findings.** Baseline has one instance of a finding, the review has two. Expected: exactly one is `new`. Pinned in Task 5 (`test_baseline_is_a_multiset`).
4. **A tool that crashes or prints garbage.** Empty stdout, truncated JSON, a Python traceback. Expected: status `tool-failure`, counted as blocking. Pinned in Tasks 6 and 7 (`test_*_garbage_is_tool_failure`).
5. **Unusual diffs.** Deleted files, renames, paths with spaces or non-ASCII characters. Expected: `changed_files` returns exact paths; a deleted out-of-scope file is out of scope; a deleted in-scope file does not break language detection. Pinned in Task 1 (`test_changed_files_handles_spaces_and_deletes`) and Task 8 (`test_deleted_file_outside_scope_is_out_of_scope`).

## File Structure

```
sdlc-tools/
├── pyproject.toml
├── src/zime/
│   ├── __init__.py
│   ├── errors.py         ZimeError
│   ├── config.py         Config, load_config
│   ├── gitutil.py        git plumbing
│   ├── plan.py           ticket and plan parsing, validation
│   ├── state.py          pipeline.yaml model and every transition
│   ├── sarif.py          Finding, SARIF build/read, fingerprints, baseline
│   ├── adapters/
│   │   ├── __init__.py   REGISTRY
│   │   ├── base.py       Check, Adapter, run_check, resolve_executable, to_repo_rel
│   │   ├── python.py
│   │   └── typescript.py
│   ├── review.py         run_review, capture_baseline
│   ├── experiences.py    parse, search, add
│   ├── cli.py            argparse wiring
│   └── server.py         MCP server, one tool
└── tests/
    ├── conftest.py       tmp git repo fixture
    └── test_<module>.py  one per module, plus test_e2e.py and test_kit.py
sdlc-kit/
├── .mcp.json.example
└── .claude/
    ├── agents/{researcher,planner,implementer,reviewer}.md
    └── skills/
        ├── sdlc-orchestrator/SKILL.md
        ├── experiences/SKILL.md
        └── review/{SKILL.md,python/REVIEW.md,typescript/REVIEW.md}
README.md
TUNING.md
```

## Shared file formats

These are produced by one task and read by another. Use them exactly.

**`docs/tasks/<id>/pipeline.yaml`** — spec section 6.1, plus these fields:

- each step also has `covers: [AC-n]` and `review_count: 0`
- `final_review: { status: pending, rounds: 0, review_count: 0, commit: null }`; status is one of `pending`, `review`, `needs-fix`, `approved`

**Review names.** A step's review files are `reviews/step-<id>-attempt-<review_count - 1>.<ext>`; the final review's are `reviews/final-round-<review_count - 1>.<ext>`. Extensions: `.sarif`, `.diff`, `.summary.yaml` (written by the review run), `.md` (the verdict text, written by the orchestrator).

**`<name>.summary.yaml`** — the dict returned by the review tool:

```yaml
target: "2"                 # step id as string, or "final"
name: step-2-attempt-1
commit: 77aa310...          # full HEAD sha
languages: [python]
checks: [{ name: ruff, status: ok }]
counts: { new_errors: 1, new_warnings: 0, unchanged: 14 }
out_of_scope: []
blocking: 1
rows: [{ check: pyright, rule: reportArgumentType, level: error, file: tests/a.py, line: 41, message: "..." }]
truncated: false
sarif: docs/tasks/<id>/reviews/step-2-attempt-1.sarif
diff: docs/tasks/<id>/reviews/step-2-attempt-1.diff
```

**History events** in `pipeline.yaml` are `{at: <UTC ISO8601>, event: <string>}`. Blocking events use exactly `step <id>: blocked (fix cap <n>)` and `final review: blocked (round cap <n>)`.

---

### Task 1: Scaffold, config and git helpers

**Files:**
- Create: `.gitignore`, `sdlc-tools/pyproject.toml`, `sdlc-tools/src/zime/__init__.py`, `errors.py`, `config.py`, `gitutil.py`
- Test: `sdlc-tools/tests/conftest.py`, `tests/test_config.py`, `tests/test_gitutil.py`

**Interfaces:**
- Produces:
  - `class ZimeError(Exception)`
  - `Config` (frozen dataclass): `max_fix_attempts: int = 3`, `max_final_rounds: int = 2`, `block_on: str = "error"`, `summary_row_cap: int = 30`, `check_timeout_seconds: int = 600`, `experiences_per_dispatch: int = 3`, `commands: dict[str, dict[str, list[str]]]` (language → check name → argv; default empty)
  - `load_config(repo_root: Path) -> Config` — reads `sdlc.yaml` if present
  - `repo_root(start: Path) -> Path` — `git rev-parse --show-toplevel`; `ZimeError` if not a repository
  - `head_commit(root: Path) -> str` — full sha
  - `is_dirty(root: Path, ignore_prefixes: tuple[str, ...] = ()) -> list[str]` — modified or untracked paths not under an ignored prefix
  - `changed_files(root: Path, base: str, head: str) -> list[str]` — includes deleted files; a rename yields both old and new path
  - `diff_text(root: Path, base: str, head: str) -> str`
  - test fixture `repo` → `Path` of a temp git repository with one initial commit; helpers `write(repo, rel, text)` and `commit(repo, msg) -> str` importable from `conftest`

- [ ] **Step 1: Initialise the repository and package**

Run `git init -b main` at the repository root. `.gitignore`: `__pycache__/`, `.venv/`, `.pytest_cache/`, `*.egg-info/`. `pyproject.toml`: name `zime`, version `0.1.0`, `requires-python = ">=3.11"`, dependencies `pyyaml` and `mcp>=2.0`, `[project.scripts] zime = "zime.cli:main"`, `[dependency-groups] dev = ["pytest"]`, src layout, hatchling build backend. Commit the two existing docs with it.

- [ ] **Step 2: Write the fixture and failing tests**

```python
# test_config.py
def test_defaults_when_no_file(repo):
    assert load_config(repo) == Config()

def test_file_overrides(repo):
    write(repo, "sdlc.yaml", "max_fix_attempts: 5\ncommands:\n  python:\n    pytest: [pytest, -x]\n")
    cfg = load_config(repo)
    assert cfg.max_fix_attempts == 5 and cfg.commands["python"]["pytest"] == ["pytest", "-x"]

def test_unknown_key_refused(repo):
    write(repo, "sdlc.yaml", "max_fix_atempts: 5\n")
    with pytest.raises(ZimeError, match="max_fix_atempts"): load_config(repo)

def test_bad_block_on_refused(repo):
    write(repo, "sdlc.yaml", "block_on: info\n")
    with pytest.raises(ZimeError, match="block_on"): load_config(repo)

# test_gitutil.py
def test_repo_root_from_subdir(repo):
    (repo / "a" / "b").mkdir(parents=True)
    assert repo_root(repo / "a" / "b") == repo

def test_repo_root_outside_git(tmp_path):
    with pytest.raises(ZimeError, match="not a git repository"): repo_root(tmp_path)

def test_is_dirty_ignores_prefix(repo):
    write(repo, "docs/tasks/t1/ticket.md", "x"); write(repo, "src/a.py", "x")
    assert is_dirty(repo, ("docs/tasks/",)) == ["src/a.py"]

def test_changed_files_handles_spaces_and_deletes(repo):
    write(repo, "src/old.py", "1"); write(repo, "src/keep.py", "1"); base = commit(repo, "a")
    (repo / "src/old.py").unlink(); write(repo, "src/my file é.py", "2"); head = commit(repo, "b")
    assert sorted(changed_files(repo, base, head)) == ["src/my file é.py", "src/old.py"]
```

- [ ] **Step 3: Run to verify failure**

Run: `uv run pytest tests/test_config.py tests/test_gitutil.py -v` — Expected: import errors.

- [ ] **Step 4: Implement `errors.py`, `config.py`, `gitutil.py`**

Git calls use `subprocess.run([...], cwd=root, capture_output=True, text=True, encoding="utf-8")`. `changed_files` uses `git diff --name-only -z --no-renames base head` and splits on `\0`. `is_dirty` uses `git status --porcelain -z --untracked-files=all`. `block_on` accepts only `error` or `warning`.

- [ ] **Step 5: Run to verify pass, then commit**

Run the same command — Expected: all pass. Commit: `feat: scaffold zime package with config and git helpers`.

---

### Task 2: Ticket and plan parsing

**Files:**
- Create: `sdlc-tools/src/zime/plan.py`
- Test: `sdlc-tools/tests/test_plan.py`

**Interfaces:**
- Consumes: `ZimeError`
- Produces:
  - `parse_ticket_acs(ticket_text: str) -> list[str]` — ids from lines matching `^- (AC-\d+):`
  - `PlanStep` (dataclass): `id: int`, `name: str`, `scope: list[str]`, `checks: list[str]`, `covers: list[str]`
  - `parse_plan(plan_text: str) -> list[PlanStep]` — reads YAML front matter between the first two `---` lines; `checks` defaults to `["static", "tests"]`; `ZimeError` when front matter is missing or not YAML
  - `validate_plan(plan_text: str, ticket_text: str) -> list[str]` — human-readable problems; empty means valid
  - `scope_matches(path: str, scope: list[str]) -> bool` — true if `path` equals an entry or matches it with `fnmatch.fnmatchcase`

Validation rules: ids are `1..n` in order; `name` non-empty; `scope` non-empty; `checks` is a subset of `{"static", "tests"}` and contains `static`; the body has a heading starting `## Step <id>` for each step; that section contains `Done when:`; a step without `tests` has `No tests because:` in its section; every ticket AC appears in some step's `covers`; every `covers` entry exists in the ticket.

- [ ] **Step 1: Write the failing tests**

```python
TICKET = "## Acceptance Criteria\n- AC-1: exports quoted\n- AC-2: test added\n"
GOOD = """---
steps:
  - {id: 1, name: Quote, scope: [src/csv.py], covers: [AC-1]}
  - {id: 2, name: Tests, scope: ["tests/**"], checks: [static, tests], covers: [AC-2]}
---
## Step 1 — Quote
Do it. Done when: quoted.
## Step 2 — Tests
Done when: green.
"""
def test_parse_ticket_acs(): assert parse_ticket_acs(TICKET) == ["AC-1", "AC-2"]
def test_parse_plan_defaults_checks(): assert parse_plan(GOOD)[0].checks == ["static", "tests"]
def test_good_plan_is_valid(): assert validate_plan(GOOD, TICKET) == []
def test_uncovered_ac(): assert any("AC-2" in p for p in validate_plan(GOOD.replace("covers: [AC-2]", "covers: []"), TICKET))
def test_empty_scope(): assert any("scope" in p for p in validate_plan(GOOD.replace("[src/csv.py]", "[]"), TICKET))
def test_missing_section(): assert any("Step 2" in p for p in validate_plan(GOOD.split("## Step 2")[0], TICKET))
def test_missing_done_when(): assert any("Done when" in p for p in validate_plan(GOOD.replace("Done when: green.", ""), TICKET))
def test_no_tests_needs_reason():
    p = GOOD.replace("checks: [static, tests]", "checks: [static]")
    assert any("No tests because" in x for x in validate_plan(p, TICKET))
def test_ids_must_be_sequential(): assert validate_plan(GOOD.replace("id: 2", "id: 3").replace("Step 2", "Step 3"), TICKET)
def test_no_front_matter():
    with pytest.raises(ZimeError, match="front matter"): parse_plan("# plan")
def test_scope_matches():
    assert scope_matches("tests/a/test_x.py", ["tests/**"]) and scope_matches("src/csv.py", ["src/csv.py"])
    assert not scope_matches("src/other.py", ["src/csv.py"])
```

- [ ] **Step 2: Run to verify failure** — `uv run pytest tests/test_plan.py -v`, import error.
- [ ] **Step 3: Implement `plan.py`** per the interfaces and rules above.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: ticket and plan parsing with validation`.

---

### Task 3: State file, intake through plan approval

**Files:**
- Create: `sdlc-tools/src/zime/state.py`
- Test: `sdlc-tools/tests/test_state_stages.py`

**Interfaces:**
- Consumes: `ZimeError`, `is_dirty`, `parse_ticket_acs`, `validate_plan`, `PlanStep`
- Produces:
  - constants `STAGES = ("intake", "research", "plan", "implement", "final-review", "done")`, `TASK_STATUSES = ("in-progress", "awaiting-approval", "blocked", "done")`, `STEP_STATUSES = ("pending", "in-progress", "review", "review-pass", "fixing", "blocked")`
  - `task_dir(root: Path, task_id: str) -> Path`
  - `load_state(root: Path, task_id: str) -> dict` — validates shape and enum values
  - `save_state(root: Path, state: dict) -> None` — atomic: write `pipeline.yaml.tmp`, then `os.replace`; keys in the order shown in the spec
  - `log(state: dict, event: str) -> None` — appends a history entry
  - `init_task(root: Path, task_id: str, title: str) -> dict` — id must match `^[a-z0-9][a-z0-9-]*$`; refuses an existing task
  - `stage_done(root: Path, task_id: str, stage: str) -> dict` — for `intake`, `research`, `plan`
  - `approve_plan(root: Path, task_id: str, base_commit: str, steps: list[PlanStep]) -> dict`

Rules (spec 6.3): `stage_done` refuses a stage that is not the current one. Intake needs `ticket.md` with at least one AC and moves to `research`. Research needs `research.md` and `is_dirty(root, ("docs/tasks/<id>/",)) == []` and moves to `plan`. Plan needs `validate_plan` to return no problems (list them in the error otherwise) and sets task status `awaiting-approval` while staying in stage `plan`. `approve_plan` requires `awaiting-approval`; it sets `stages.plan.approved` to today, `base_commit`, imports steps with `status: pending`, `fix_attempts: 0`, `review_count: 0`, `commit: null`, sets stage `implement` and status `in-progress`.

- [ ] **Step 1: Write the failing tests**

```python
def test_init_creates_state(repo):
    s = init_task(repo, "t1", "Title")
    assert s["stage"] == "intake" and s["status"] == "in-progress"
    assert load_state(repo, "t1")["title"] == "Title"
def test_init_refuses_bad_id(repo):
    with pytest.raises(ZimeError, match="id"): init_task(repo, "Bad Id", "x")
def test_init_refuses_existing(repo):
    init_task(repo, "t1", "x")
    with pytest.raises(ZimeError, match="exists"): init_task(repo, "t1", "x")
def test_intake_needs_acs(repo):
    init_task(repo, "t1", "x"); write(repo, "docs/tasks/t1/ticket.md", "no criteria")
    with pytest.raises(ZimeError, match="AC-"): stage_done(repo, "t1", "intake")
def test_research_refuses_source_changes(repo):  # after intake done, with research.md present
    ...; write(repo, "src/a.py", "x")
    with pytest.raises(ZimeError, match="src/a.py"): stage_done(repo, "t1", "research")
def test_plan_lists_problems(repo):
    with pytest.raises(ZimeError, match="scope"): stage_done(repo, "t1", "plan")   # plan with empty scope
def test_plan_ok_awaits_approval(repo):
    assert stage_done(repo, "t1", "plan")["status"] == "awaiting-approval"
def test_wrong_stage_refused(repo):
    init_task(repo, "t1", "x")
    with pytest.raises(ZimeError, match="current stage is intake"): stage_done(repo, "t1", "plan")
def test_approve_imports_steps(repo):
    s = approve_plan(repo, "t1", "abc", parse_plan(GOOD))
    assert s["stage"] == "implement" and [x["status"] for x in s["steps"]] == ["pending", "pending"]
    assert s["base_commit"] == "abc" and s["steps"][0]["review_count"] == 0
def test_approve_requires_awaiting(repo):
    with pytest.raises(ZimeError, match="awaiting-approval"): approve_plan(repo, "t1", "abc", [])
def test_load_rejects_unknown_status(repo):
    init_task(repo, "t1", "x"); p = repo / "docs/tasks/t1/pipeline.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace("in-progress", "half-done"), encoding="utf-8")
    with pytest.raises(ZimeError, match="half-done"): load_state(repo, "t1")
def test_load_rejects_non_yaml(repo):
    init_task(repo, "t1", "x"); (repo / "docs/tasks/t1/pipeline.yaml").write_text("a: [", encoding="utf-8")
    with pytest.raises(ZimeError, match="pipeline.yaml"): load_state(repo, "t1")
def test_load_rejects_missing_key(repo):   # remove the `stage:` line
    with pytest.raises(ZimeError, match="stage"): load_state(repo, "t1")
def test_history_records_moves(repo):
    assert "intake -> research" in load_state(repo, "t1")["history"][-1]["event"]
```

Add a module-level helper in the test file that brings a task to a named point (`at_research`, `at_plan`, `awaiting`) so later tests stay short.

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement the functions above in `state.py`.**
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: pipeline state file with intake, research and plan stages`.

---

### Task 4: Step, final-review and resume transitions

**Files:**
- Modify: `sdlc-tools/src/zime/state.py`
- Test: `sdlc-tools/tests/test_state_steps.py`

**Interfaces:**
- Consumes: Task 3, `Config`, `head_commit`, `is_dirty`
- Produces:
  - `review_name(state: dict, target: str) -> str` — current review name for a step id or `"final"` (see Shared file formats)
  - `step_start(root, task_id, step_id: int) -> dict`
  - `step_submit(root, task_id, step_id: int) -> dict`
  - `step_verdict(root, task_id, step_id: int, verdict: str, cfg: Config) -> dict` — `verdict` is `approve` or `needs-fix`
  - `step_add(root, task_id, name: str, scope: list[str], checks: list[str]) -> dict`
  - `final_start(root, task_id) -> dict`
  - `final_verdict(root, task_id, verdict: str, cfg: Config) -> dict`
  - `unblock(root, task_id, reset_attempts: bool) -> dict`
  - `next_action(state: dict) -> str`
  - `unfinished(root: Path) -> list[dict]` — states of every task whose status is not `done`; a malformed file is returned as `{"id": <folder>, "error": <message>}`

Rules:

- `step_start`: stage `implement`; step is `pending`; every earlier step is `review-pass`. → `in-progress`.
- `step_submit`: step is `in-progress` or `fixing`; `is_dirty(root, ("docs/tasks/",))` is empty (otherwise "commit first", listing files). Sets `commit = head_commit(root)`, `review_count += 1`, → `review`.
- `step_verdict`: step is `review`; `reviews/<name>.md` exists. For `approve`: `reviews/<name>.summary.yaml` exists, its `commit` equals the step's `commit`, and its `blocking` is 0 → `review-pass`. For `needs-fix`: if `fix_attempts >= cfg.max_fix_attempts` → step `blocked`, task status `blocked`, `blocked_reason` set, blocking event logged; otherwise `fix_attempts += 1` → `fixing`.
- `final_start`: stage `implement`, all steps `review-pass`, tree clean outside `docs/tasks/`. Stage → `final-review`; `final_review` gets `status: review`, `commit`, `review_count += 1`.
- `final_verdict`: same file checks against `final_review.commit`. `approve` → `final_review.status: approved`, stage `done`, status `done`. `needs-fix`: if `rounds >= cfg.max_final_rounds` → task `blocked` with the final blocking event; otherwise `rounds += 1`, `final_review.status: needs-fix`.
- `step_add`: only when `final_review.status == "needs-fix"`. Appends a step with the next id and `covers: []`; stage → `implement`; `final_review.status: pending`.
- `unblock`: task is `blocked`. A blocked step → `fixing` (`fix_attempts = 0` when `reset_attempts`); a blocked final review → `final_review.status: needs-fix` (`rounds = 0` when resetting). Status → `in-progress`, `blocked_reason: null`.

`next_action` output, one line each (`<id>` is the task id, `N` the step id, `<name>` from `review_name`):

| State | Text |
|---|---|
| intake | `write ticket.md, then: zime stage done <id> intake` |
| research | `dispatch researcher; save research.md; then: zime stage done <id> research` |
| plan, in-progress | `dispatch planner; then: zime stage done <id> plan` |
| plan, awaiting-approval | `show plan.md to the human; on approval: zime plan approve <id>` |
| blocked | `blocked: <blocked_reason>; report to the human; after instruction: zime unblock <id>` |
| step pending | `zime step start <id> N; then dispatch implementer: step N` |
| step in-progress | `dispatch implementer: step N; commit; then: zime step submit <id> N` |
| step review | `dispatch reviewer: step N; save verdict to reviews/<name>.md; then: zime step verdict <id> N approve\|needs-fix` |
| step fixing | `dispatch implementer: step N, fix attempt <fix_attempts>, verdict reviews/<name>.md; commit; then: zime step submit <id> N` |
| all steps passed | `zime final start <id>` |
| final review | `dispatch reviewer: final; save verdict to reviews/<name>.md; then: zime final verdict <id> approve\|needs-fix` |
| final needs-fix | `add fix steps: zime step add <id> --name ... --scope ...` |
| done | `nothing to do` |

- [ ] **Step 1: Write the failing tests**

Use a helper `implementing(repo)` (approved two-step plan) and `fake_review(repo, name, commit, blocking)` that writes `<name>.summary.yaml` and `<name>.md`.

```python
def test_start_requires_earlier_steps_passed(repo):
    with pytest.raises(ZimeError, match="step 1"): step_start(repo, "t1", 2)
def test_submit_refuses_dirty_tree(repo):
    step_start(repo, "t1", 1); write(repo, "src/csv.py", "x")
    with pytest.raises(ZimeError, match="commit first"): step_submit(repo, "t1", 1)
def test_submit_records_head(repo):
    ...; sha = commit(repo, "s1"); s = step_submit(repo, "t1", 1)
    assert s["steps"][0]["commit"] == sha and s["steps"][0]["status"] == "review"
    assert review_name(s, "1") == "step-1-attempt-0"
def test_approve_requires_review_run(repo):
    with pytest.raises(ZimeError, match="summary"): step_verdict(repo, "t1", 1, "approve", Config())
def test_approve_refused_when_blocking(repo):
    fake_review(repo, "step-1-attempt-0", sha, blocking=2)
    with pytest.raises(ZimeError, match="2 blocking"): step_verdict(repo, "t1", 1, "approve", Config())
def test_approve_refused_on_stale_commit(repo):
    fake_review(repo, "step-1-attempt-0", "deadbeef", blocking=0)
    with pytest.raises(ZimeError, match="commit"): step_verdict(repo, "t1", 1, "approve", Config())
def test_approve_passes(repo):
    assert step_verdict(repo, "t1", 1, "approve", Config())["steps"][0]["status"] == "review-pass"
def test_needs_fix_requires_verdict_file(repo):
    with pytest.raises(ZimeError, match=r"step-1-attempt-0\.md"): step_verdict(repo, "t1", 1, "needs-fix", Config())
def test_fix_loop_blocks_at_cap(repo):
    cfg = Config(max_fix_attempts=3)
    for attempt in (1, 2, 3):                      # three fixes are allowed
        s = needs_fix_then_resubmit(repo, attempt) # helper: verdict needs-fix, commit, submit
        assert s["steps"][0]["fix_attempts"] == attempt
    s = verdict_needs_fix(repo)                    # the fourth failure blocks
    assert s["steps"][0]["status"] == "blocked" and s["status"] == "blocked"
    assert s["history"][-1]["event"] == "step 1: blocked (fix cap 3)"
def test_unblock_returns_to_fixing(repo):
    s = unblock(repo, "t1", reset_attempts=True)
    assert s["steps"][0]["status"] == "fixing" and s["steps"][0]["fix_attempts"] == 0 and s["status"] == "in-progress"
def test_final_start_requires_all_passed(repo):
    with pytest.raises(ZimeError, match="review-pass"): final_start(repo, "t1")
def test_final_approve_finishes(repo):
    s = final_verdict(repo, "t1", "approve", Config()); assert s["stage"] == "done" and s["status"] == "done"
def test_final_needs_fix_then_add_step(repo):
    s = final_verdict(repo, "t1", "needs-fix", Config()); assert s["final_review"]["rounds"] == 1
    s = step_add(repo, "t1", "Fix AC-2", ["src/csv.py"], ["static", "tests"])
    assert s["stage"] == "implement" and s["steps"][-1]["id"] == 3 and s["steps"][-1]["status"] == "pending"
def test_final_blocks_at_round_cap(repo):
    assert final_needs_fix_n_times(repo, 3)["history"][-1]["event"] == "final review: blocked (round cap 2)"
def test_step_add_refused_outside_final_needs_fix(repo):
    with pytest.raises(ZimeError, match="needs-fix"): step_add(repo, "t1", "x", ["a"], ["static"])
@pytest.mark.parametrize("point,fragment", [
    ("intake", "zime stage done t1 intake"), ("awaiting", "zime plan approve t1"),
    ("step_pending", "zime step start t1 1"), ("step_review", "reviews/step-1-attempt-0.md"),
    ("step_fixing", "fix attempt 1"), ("all_passed", "zime final start t1"),
    ("blocked", "zime unblock t1"), ("done", "nothing to do")])
def test_next_action(repo, point, fragment): assert fragment in next_action(state_at(repo, point))
def test_unfinished_reports_broken_file(repo):
    init_task(repo, "t1", "x"); init_task(repo, "t2", "x")
    (repo / "docs/tasks/t2/pipeline.yaml").write_text("a: [", encoding="utf-8")
    out = unfinished(repo); assert out[0]["id"] == "t1" and "error" in out[1]
```

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement the transitions and `next_action`.**
- [ ] **Step 4: Run to verify pass**, including `tests/test_state_stages.py`.
- [ ] **Step 5: Commit** — `feat: step, final-review and resume transitions`.

---

### Task 5: SARIF model and baseline

**Files:**
- Create: `sdlc-tools/src/zime/sarif.py`
- Test: `sdlc-tools/tests/test_sarif.py`

**Interfaces:**
- Produces:
  - `Finding` (frozen dataclass): `check: str`, `rule: str`, `level: str` (`error` | `warning` | `note`), `file: str` (repo-relative, `""` if none), `line: int | None`, `message: str`
  - `fingerprint(f: Finding) -> str` — sha1 hex of `rule`, `file` and the message with runs of whitespace collapsed; excludes `line` and `check`
  - `build_sarif(findings: dict[str, list[Finding]], statuses: dict[str, str]) -> dict` — SARIF 2.1.0 with `$schema` and `version: "2.1.0"`; one run per check name; `tool.driver.name` is the check name; `properties.status` is the status; `invocations[0].executionSuccessful` is true only for `ok`/`findings`; each result has `ruleId`, `level`, `message.text`, one physical location (`artifactLocation.uri`, `region.startLine` when known) and `partialFingerprints["zime/v1"]`
  - `read_findings(sarif: dict) -> list[tuple[Finding, str]]` — each finding with its `baselineState` (`"new"` when absent)
  - `read_statuses(sarif: dict) -> dict[str, str]`
  - `apply_baseline(sarif: dict, baseline: dict | None) -> dict` — sets every result's `baselineState` to `new` or `unchanged`; `None` baseline marks all `new`

- [ ] **Step 1: Write the failing tests**

```python
F = Finding("ruff", "E501", "error", "src/a.py", 10, "line too  long")
def test_fingerprint_ignores_line_and_whitespace():
    assert fingerprint(F) == fingerprint(replace(F, line=99, message="line too long"))
    assert fingerprint(F) != fingerprint(replace(F, file="src/b.py"))
def test_build_has_schema_and_one_run_per_check():
    s = build_sarif({"ruff": [F], "pytest": []}, {"ruff": "findings", "pytest": "timeout"})
    assert s["version"] == "2.1.0" and [r["tool"]["driver"]["name"] for r in s["runs"]] == ["ruff", "pytest"]
    assert s["runs"][1]["invocations"][0]["executionSuccessful"] is False
    assert read_statuses(s) == {"ruff": "findings", "pytest": "timeout"}
def test_roundtrip():
    assert read_findings(build_sarif({"ruff": [F]}, {"ruff": "findings"})) == [(F, "new")]
def test_finding_without_file_or_line_roundtrips():
    g = Finding("pytest", "test-failure", "error", "", None, "boom")
    assert read_findings(build_sarif({"pytest": [g]}, {"pytest": "findings"}))[0][0] == g
def test_baseline_marks_unchanged_when_line_moved():
    base = build_sarif({"ruff": [F]}, {"ruff": "findings"})
    now = apply_baseline(build_sarif({"ruff": [replace(F, line=42)]}, {"ruff": "findings"}), base)
    assert read_findings(now)[0][1] == "unchanged"
def test_baseline_is_a_multiset():
    base = build_sarif({"ruff": [F]}, {"ruff": "findings"})
    now = apply_baseline(build_sarif({"ruff": [F, replace(F, line=11)]}, {"ruff": "findings"}), base)
    assert sorted(st for _, st in read_findings(now)) == ["new", "unchanged"]
def test_no_baseline_means_all_new():
    assert read_findings(apply_baseline(build_sarif({"ruff": [F]}, {"ruff": "findings"}), None))[0][1] == "new"
```

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement `sarif.py`.** `apply_baseline` counts baseline fingerprints with a `Counter` and decrements as it matches.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: SARIF model, fingerprints and baseline comparison`.

---

### Task 6: Adapter base and the Python adapter

**Files:**
- Create: `sdlc-tools/src/zime/adapters/__init__.py`, `base.py`, `python.py`
- Test: `sdlc-tools/tests/test_adapters_base.py`, `tests/test_adapter_python.py`, fixtures under `tests/fixtures/python/`

**Interfaces:**
- Consumes: `Finding`, `Config`
- Produces (`base.py`):
  - `Runner = Callable[[list[str], Path, int], subprocess.CompletedProcess[str]]` and `default_runner` (captures output as UTF-8 with `errors="replace"`, applies the timeout)
  - `Check` (frozen dataclass): `name: str`, `kind: str` (`static` | `tests`), `tool: str` (executable name), `args: Callable[[Path], list[str]] | None` (takes the output file path, returns arguments after the executable; `None` means not configured), `parse: Callable[[subprocess.CompletedProcess[str], Path, Path, Path], list[Finding]]` (process, output file, project root, repo root; raises `ValueError` on unparseable output)
  - `Adapter` (base class): `language: str`, `extensions: tuple[str, ...]`, `root_markers: tuple[str, ...]`, `checks(self, root: Path) -> list[Check]`
  - `resolve_executable(name: str, root: Path) -> str | None` — first hit of `<root>/.venv/Scripts/<name>.exe`, `<root>/.venv/bin/<name>`, `<root>/node_modules/.bin/<name>.cmd`, `<root>/node_modules/.bin/<name>`, then `shutil.which(name)`
  - `to_repo_rel(path: str, root: Path, repo_root: Path) -> str` — accepts absolute or root-relative paths with either separator; returns repo-relative posix; a path outside the repo is returned unchanged with forward slashes
  - `find_root(path: str, repo_root: Path, markers: tuple[str, ...]) -> Path | None` — nearest existing ancestor directory of `repo_root / path` that contains a marker, not above `repo_root`; works when the file itself does not exist
  - `run_check(check: Check, language: str, root: Path, repo_root: Path, cfg: Config, outdir: Path, runner: Runner = default_runner) -> tuple[str, list[Finding]]`
- Produces (`__init__.py`): `REGISTRY: dict[str, Adapter]`, `adapter_for(path: str) -> Adapter | None` (by extension)
- Produces (`python.py`): `PythonAdapter` with `language="python"`, `extensions=(".py", ".pyi")`, `root_markers=("pyproject.toml", "setup.py", "setup.cfg")`

`run_check` statuses, in this order: a `cfg.commands[language][check.name]` override replaces the whole argv (its first element is resolved like `tool`; the literal `{outfile}` is substituted); no override and `args is None` → `not-configured`; executable not resolved → `tool-missing`; `subprocess.TimeoutExpired` → `timeout`; `FileNotFoundError`/`OSError` from the runner → `tool-missing`; `parse` raises `ValueError` → `tool-failure`; findings → `findings`; none → `ok`.

Python checks:

| name | kind | arguments | parse |
|---|---|---|---|
| `ruff` | static | `check --output-format sarif .` | SARIF from stdout → findings; level from result `level` (default `error`); return code 2 or non-JSON stdout → `ValueError` |
| `pyright` | static | `--outputjson` | `generalDiagnostics[]`: `file`, `severity` (`information` → `note`), `message`, `range.start.line + 1`, `rule` (default `pyright`); non-JSON → `ValueError` |
| `pytest` | tests | `--junitxml <outfile> -o junit_family=xunit1 -q` | each `testcase` with a `failure` or `error` child → rule `test-failure`, level `error`, file and line from the testcase attributes when present, message `<name>: <first line of the failure message>`; return code 5 (no tests) → no findings; output file missing with return code other than 0/1/5 → `ValueError` |

- [ ] **Step 1: Add fixtures.** Save real sample outputs as `tests/fixtures/python/ruff.sarif`, `pyright.json` and `pytest-junit.xml`, each with exactly two findings in a file `src/a.py` or `tests/test_a.py`, generated by running the three tools once against a throwaway project with deliberate errors.

- [ ] **Step 2: Write the failing tests**

```python
# test_adapters_base.py
def test_to_repo_rel_windows_absolute(tmp_path):
    root = tmp_path / "pkg"
    assert to_repo_rel(str(root / "src" / "a.py"), root, tmp_path) == "pkg/src/a.py"
def test_to_repo_rel_backslash_relative(tmp_path):
    assert to_repo_rel("src\\a.py", tmp_path / "pkg", tmp_path) == "pkg/src/a.py"
def test_find_root_for_missing_file(repo):
    write(repo, "pkg/pyproject.toml", "")
    assert find_root("pkg/src/new/a.py", repo, ("pyproject.toml",)) == repo / "pkg"
def test_find_root_none(repo): assert find_root("x/a.py", repo, ("pyproject.toml",)) is None
def fake(rc=0, out="", err=""): return lambda argv, cwd, t: subprocess.CompletedProcess(argv, rc, out, err)
CHECK = Check("x", "static", sys.executable, lambda o: [], lambda p, o, r, rr: [])
def test_status_ok(tmp_path): assert run_check(CHECK, "python", tmp_path, tmp_path, Config(), tmp_path, fake())[0] == "ok"
def test_status_tool_missing(tmp_path):
    assert run_check(replace(CHECK, tool="no-such-tool-zz"), "python", tmp_path, tmp_path, Config(), tmp_path, fake())[0] == "tool-missing"
def test_status_timeout(tmp_path):
    def boom(argv, cwd, t): raise subprocess.TimeoutExpired(argv, t)
    assert run_check(CHECK, "python", tmp_path, tmp_path, Config(), tmp_path, boom)[0] == "timeout"
def test_status_not_configured(tmp_path):
    assert run_check(replace(CHECK, args=None), "python", tmp_path, tmp_path, Config(), tmp_path, fake())[0] == "not-configured"
def test_parse_error_is_tool_failure(tmp_path):
    def bad(p, o, r, rr): raise ValueError("garbage")
    assert run_check(replace(CHECK, parse=bad), "python", tmp_path, tmp_path, Config(), tmp_path, fake())[0] == "tool-failure"
def test_config_override_replaces_argv(tmp_path):
    seen = []; cfg = Config(commands={"python": {"x": [sys.executable, "-c", "pass", "{outfile}"]}})
    run_check(replace(CHECK, args=None), "python", tmp_path, tmp_path, cfg, tmp_path, lambda a, c, t: seen.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
    assert seen[0][1:3] == ["-c", "pass"] and "{outfile}" not in seen[0][3]
def test_adapter_for(): assert adapter_for("a/b.py").language == "python" and adapter_for("README.md") is None

# test_adapter_python.py  (c = {x.name: x for x in PythonAdapter().checks(root)})
def test_ruff_fixture(): fs = parse("ruff", stdout=fx("ruff.sarif"), rc=1); assert len(fs) == 2 and fs[0].file == "src/a.py" and fs[0].check == "ruff"
def test_ruff_garbage_is_tool_failure():
    with pytest.raises(ValueError): parse("ruff", stdout="Traceback (most recent call last)", rc=2)
def test_pyright_fixture(): fs = parse("pyright", stdout=fx("pyright.json"), rc=1); assert len(fs) == 2 and fs[0].line >= 1 and fs[0].level in ("error", "warning")
def test_pyright_garbage_is_tool_failure():
    with pytest.raises(ValueError): parse("pyright", stdout="", rc=3)
def test_pytest_fixture(): fs = parse("pytest", outfile=fx_path("pytest-junit.xml"), rc=1); assert [f.rule for f in fs] == ["test-failure"] * 2 and fs[0].level == "error"
def test_pytest_no_tests_collected_is_clean(): assert parse("pytest", outfile=None, rc=5) == []
def test_pytest_crash_is_tool_failure():
    with pytest.raises(ValueError): parse("pytest", outfile=None, rc=4)
def test_kinds(): assert {x.name: x.kind for x in checks} == {"ruff": "static", "pyright": "static", "pytest": "tests"}
```

- [ ] **Step 3: Run to verify failure.**
- [ ] **Step 4: Implement `base.py`, `__init__.py`, `python.py`.**
- [ ] **Step 5: Run to verify pass.**
- [ ] **Step 6: Commit** — `feat: check adapters base and Python adapter`.

---

### Task 7: TypeScript adapter

**Files:**
- Create: `sdlc-tools/src/zime/adapters/typescript.py`
- Modify: `sdlc-tools/src/zime/adapters/__init__.py` (register)
- Test: `sdlc-tools/tests/test_adapter_typescript.py`, fixtures under `tests/fixtures/typescript/`

**Interfaces:**
- Consumes: Task 6
- Produces: `TypeScriptAdapter` with `language="typescript"`, `extensions=(".ts", ".tsx", ".mts", ".cts")`, `root_markers=("package.json",)`

| name | kind | arguments | parse |
|---|---|---|---|
| `tsc` | static | `--noEmit --pretty false`; `args` is `None` when the root has no `tsconfig.json` | lines matching `^(.+?)\((\d+),\d+\): (error\|warning) (TS\d+): (.*)$`; return code other than 0 with no matching line → `ValueError` |
| `eslint` | static | `-f json .` | JSON array of `{filePath, messages[]}`; `severity` 2 → `error`, 1 → `warning`; `ruleId` null → `eslint`; non-JSON → `ValueError` |
| `tests` | tests | decided from `package.json` dependencies and devDependencies: `vitest` → tool `vitest`, `run --reporter=junit --outputFile=<outfile>`; else `jest` → tool `jest`, `--json --outputFile=<outfile>`; else `args=None` | vitest: JUnit XML, same mapping as pytest; jest: `testResults[].assertionResults[]` with `status == "failed"` → file from `testResults[].name`, line from `location.line` when present, message `<fullName>: <first line of failureMessages[0]>`; output file missing or unparseable → `ValueError` |

- [ ] **Step 1: Add fixtures** `tsc.txt`, `eslint.json`, `vitest-junit.xml`, `jest.json`, each with two findings, captured from real tool runs.

- [ ] **Step 2: Write the failing tests**

```python
def test_tsc_fixture(): fs = parse("tsc", stdout=fx("tsc.txt"), rc=2); assert len(fs) == 2 and fs[0].rule.startswith("TS") and fs[0].line > 0
def test_tsc_garbage_is_tool_failure():
    with pytest.raises(ValueError): parse("tsc", stdout="error: cannot find module typescript", rc=1)
def test_tsc_not_configured_without_tsconfig(root_without_tsconfig): assert checks["tsc"].args is None
def test_eslint_fixture(): fs = parse("eslint", stdout=fx("eslint.json"), rc=1); assert {f.level for f in fs} <= {"error", "warning"} and len(fs) == 2
def test_eslint_garbage_is_tool_failure():
    with pytest.raises(ValueError): parse("eslint", stdout="Oops! Something went wrong!", rc=2)
def test_tests_uses_vitest(root_with({"devDependencies": {"vitest": "1"}})): assert checks["tests"].tool == "vitest"
def test_tests_uses_jest(root_with({"devDependencies": {"jest": "29"}})): assert checks["tests"].tool == "jest"
def test_tests_not_configured(root_with({})): assert checks["tests"].args is None
def test_vitest_fixture(): assert [f.rule for f in parse("tests", outfile=fx_path("vitest-junit.xml"), rc=1)] == ["test-failure"] * 2
def test_jest_fixture(): fs = parse_jest(outfile=fx_path("jest.json"), rc=1); assert len(fs) == 2 and fs[0].file.endswith(".ts")
def test_registered(): assert adapter_for("src/a.tsx").language == "typescript"
```

- [ ] **Step 3: Run to verify failure.**
- [ ] **Step 4: Implement `typescript.py` and register it.**
- [ ] **Step 5: Run to verify pass.**
- [ ] **Step 6: Commit** — `feat: TypeScript adapter`.

---

### Task 8: Review run and baseline capture

**Files:**
- Create: `sdlc-tools/src/zime/review.py`
- Test: `sdlc-tools/tests/test_review.py`

**Interfaces:**
- Consumes: `load_state`, `review_name`, `task_dir`, `changed_files`, `diff_text`, `is_dirty`, `head_commit`, `scope_matches`, `PlanStep`, `REGISTRY`, `adapter_for`, `find_root`, `run_check`, `build_sarif`, `apply_baseline`, `read_findings`, `Config`
- Produces:
  - `run_review(root: Path, task_id: str, target: str, cfg: Config, runner: Runner = default_runner) -> dict` — returns and saves the summary (Shared file formats); also saves `<name>.sarif` and `<name>.diff`
  - `capture_baseline(root: Path, task_id: str, steps: list[PlanStep], cfg: Config, runner: Runner = default_runner) -> Path` — writes `baseline.sarif`

`run_review` rules (spec 8.1):

- `target` is a step id as a string or `final`. The step must be in status `review` (or `final_review.status == "review"`); otherwise `ZimeError` naming the current status.
- Refuse when `is_dirty(root, ("docs/tasks/",))` is non-empty, or when `HEAD` differs from the recorded commit.
- Range base for a step: the `commit` of the nearest earlier step in the list that has one, else `base_commit`. For final: `base_commit`.
- `out_of_scope`: changed files not under `docs/tasks/<id>/` that fail `scope_matches` against the step's scope (for final: the union of all scopes).
- Languages and roots come from changed files that still exist or whose extension is known; a file whose root cannot be found is ignored for check selection.
- Kinds: a step's `checks`; for final, both `static` and `tests`, and the roots are those of every file changed since `base_commit`.
- Check name is the adapter's check name, suffixed `@<root relative to repo>` when the root is not the repo root.
- `counts.new_errors` / `new_warnings` count `new` findings by level; `unchanged` counts the rest.
- `blocking` = new findings at a blocking level (`error`; plus `warning` when `block_on == "warning"`) + `len(out_of_scope)` + checks whose status is not `ok`/`findings`.
- `rows`: new findings only, errors first, then by file and line, cut to `cfg.summary_row_cap`; `truncated` says whether any were cut.
- No supported language in the diff: `languages: []`, `checks: []`, and the files are still saved.

`capture_baseline` derives roots from every scope entry (using `find_root` on the entry with any glob part removed) and runs both kinds. Any status other than `ok`/`findings` raises `ZimeError` listing `<check>: <status>` for each.

- [ ] **Step 1: Write the failing tests**

The tests build a temp repo with `pyproject.toml`, bring task `t1` to step 1 in `review`, and pass a fake runner that returns canned output per tool (`argv[0]` basename), plus a monkeypatched `resolve_executable` that returns the name unchanged.

```python
def test_clean_step_has_zero_blocking(repo):
    s = run_review(repo, "t1", "1", Config(), runner=clean)
    assert s["blocking"] == 0 and s["languages"] == ["python"] and s["name"] == "step-1-attempt-0"
    assert {c["name"]: c["status"] for c in s["checks"]} == {"ruff": "ok", "pyright": "ok", "pytest": "ok"}
    for ext in ("sarif", "diff", "summary.yaml"): assert (repo / f"docs/tasks/t1/reviews/step-1-attempt-0.{ext}").exists()
def test_new_error_blocks(repo):
    s = run_review(repo, "t1", "1", Config(), runner=one_pyright_error)
    assert s["blocking"] == 1 and s["counts"]["new_errors"] == 1 and s["rows"][0]["check"] == "pyright"
def test_baseline_finding_does_not_block(repo):          # same finding present in baseline.sarif
    s = run_review(repo, "t1", "1", Config(), runner=one_pyright_error)
    assert s["blocking"] == 0 and s["counts"]["unchanged"] == 1 and s["rows"] == []
def test_warning_blocks_only_when_configured(repo):
    assert run_review(repo, "t1", "1", Config(), runner=one_warning)["blocking"] == 0
    assert run_review(repo, "t1", "1", Config(block_on="warning"), runner=one_warning)["blocking"] == 1
def test_out_of_scope_file_blocks(repo):                 # step commit also touched src/other.py
    s = run_review(repo, "t1", "1", Config(), runner=clean)
    assert s["out_of_scope"] == ["src/other.py"] and s["blocking"] == 1
def test_deleted_file_outside_scope_is_out_of_scope(repo):
    assert run_review(repo, "t1", "1", Config(), runner=clean)["out_of_scope"] == ["src/gone.py"]
def test_task_folder_changes_are_in_scope(repo):         # commit touched docs/tasks/t1/plan.md
    assert run_review(repo, "t1", "1", Config(), runner=clean)["out_of_scope"] == []
def test_tool_missing_blocks(repo):
    s = run_review(repo, "t1", "1", Config(), runner=clean_but_pyright_missing)
    assert s["blocking"] == 1 and {"name": "pyright", "status": "tool-missing"} in s["checks"]
def test_static_only_step_skips_tests(repo):
    assert [c["name"] for c in run_review(repo, "t1", "1", Config(), runner=clean)["checks"]] == ["ruff", "pyright"]
def test_no_language_step(repo):                         # only README.md changed, in scope
    s = run_review(repo, "t1", "1", Config(), runner=clean); assert s["languages"] == [] and s["checks"] == [] and s["blocking"] == 0
def test_rows_capped(repo):
    s = run_review(repo, "t1", "1", Config(summary_row_cap=2), runner=five_errors)
    assert len(s["rows"]) == 2 and s["truncated"] is True and s["blocking"] == 5
def test_refuses_dirty_tree(repo):
    write(repo, "src/csv.py", "dirty")
    with pytest.raises(ZimeError, match="uncommitted"): run_review(repo, "t1", "1", Config(), runner=clean)
def test_refuses_wrong_status(repo):                     # step still in-progress
    with pytest.raises(ZimeError, match="in-progress"): run_review(repo, "t1", "1", Config(), runner=clean)
def test_step_two_range_starts_at_step_one_commit(repo):
    assert "src/csv.py" not in (repo / "docs/tasks/t1/reviews/step-2-attempt-0.diff").read_text(encoding="utf-8")
def test_final_covers_whole_task(repo):
    s = run_review(repo, "t1", "final", Config(), runner=clean); assert s["target"] == "final" and s["name"] == "final-round-0"
def test_monorepo_check_names_carry_root(repo):          # pyproject.toml under packages/a
    assert run_review(repo, "t1", "1", Config(), runner=clean)["checks"][0]["name"] == "ruff@packages/a"
def test_baseline_written(repo):
    assert capture_baseline(repo, "t1", STEPS, Config(), runner=clean).name == "baseline.sarif"
def test_baseline_refuses_missing_tool(repo):
    with pytest.raises(ZimeError, match="pyright: tool-missing"): capture_baseline(repo, "t1", STEPS, Config(), runner=clean_but_pyright_missing)
```

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement `review.py`.**
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: review run with scope check, baseline and SARIF summary`.

---

### Task 9: Experiences

**Files:**
- Create: `sdlc-tools/src/zime/experiences.py`
- Test: `sdlc-tools/tests/test_experiences.py`

**Interfaces:**
- Consumes: `ZimeError`, `Config`, `load_state`, `task_dir`
- Produces:
  - `TRIGGERS = ("surprise", "repeated-failure", "tool")`, `EXP_STAGES = ("research", "plan", "implement", "review")`
  - `Experience` (dataclass): `slug`, `created`, `task`, `trigger`, `stage`, `languages`, `tools`, `paths`, `rules`, `keywords` (lists of str), `evidence: str`, `sections: dict[str, str]`
  - `parse_experience(text: str) -> Experience` — `ZimeError` naming the first problem
  - `search(root: Path, stages: list[str], languages: list[str], tools: list[str], paths: list[str], rules: list[str], keywords: list[str], limit: int) -> tuple[list[Experience], list[str]]` — matches and a list of skipped malformed file names
  - `add(root: Path, task_id: str, source: Path, update: bool = False) -> Path`
  - `render_match(e: Experience) -> str` — slug, then the `Lesson` and `Apply when` sections

Format rules (spec 10.1): all metadata keys are required; `slug` matches `^[a-z0-9][a-z0-9-]*$`; `trigger` and `stage` are from the constants; the body has exactly the headings `## Situation`, `## What happened`, `## Lesson`, `## Apply when`, in that order, each non-empty.

Matching: the entry's stage is in `stages`, and at least one dimension overlaps. A query path overlaps when it matches one of the entry's `paths` globs with `fnmatch.fnmatchcase`. Score: rules 4, tools 3, paths 2, languages 1, keywords 1, summed over overlapping dimensions. Order by score, then newest `created`, then slug; return the first `limit`.

`add` rules: the source parses; `task` equals `task_id`; `evidence` exists and resolves inside `docs/tasks/<task_id>/`; for `repeated-failure` the task's history contains an event with `blocked (`; for `tool` some `reviews/*.summary.yaml` of the task has a check status outside `ok`/`findings`; an existing `docs/experiences/<slug>.md` is refused unless `update` is true.

- [ ] **Step 1: Write the failing tests**

```python
def test_parse_valid(): e = parse_experience(ENTRY); assert e.slug == "pyright-needs-venv" and e.sections["Lesson"]
@pytest.mark.parametrize("edit,match", [
    (lambda t: t.replace("trigger: tool", "trigger: mood"), "trigger"),
    (lambda t: t.replace("## Lesson", "## Moral"), "Lesson"),
    (lambda t: t.replace("stage: review\n", ""), "stage"),
    (lambda t: t.replace("slug: pyright-needs-venv", "slug: Bad Slug"), "slug")])
def test_parse_rejects(edit, match):
    with pytest.raises(ZimeError, match=match): parse_experience(edit(ENTRY))
def test_search_requires_stage_match(repo):      # entry has stage review
    assert search(repo, ["plan"], ["python"], [], [], [], [], 3)[0] == []
def test_search_requires_overlap(repo):
    assert search(repo, ["review"], ["typescript"], ["eslint"], [], [], [], 3)[0] == []
def test_search_matches_path_glob(repo):         # entry paths: ["src/export/**"]
    assert [e.slug for e in search(repo, ["review"], [], [], ["src/export/csv.py"], [], [], 3)[0]] == ["pyright-needs-venv"]
def test_search_ranks_rule_over_language_and_caps(repo):   # three entries; only one shares the rule
    got = search(repo, ["review"], ["python"], [], [], ["reportMissingImports"], [], 2)[0]
    assert len(got) == 2 and got[0].slug == "pyright-needs-venv"
def test_search_skips_malformed(repo):
    write(repo, "docs/experiences/broken.md", "nope"); assert search(repo, ["review"], ["python"], [], [], [], [], 3)[1] == ["broken.md"]
def test_search_with_no_folder(repo): assert search(repo, ["review"], ["python"], [], [], [], [], 3) == ([], [])
def test_add_writes_file(repo): assert add(repo, "t1", draft).relative_to(repo).as_posix() == "docs/experiences/pyright-needs-venv.md"
def test_add_refuses_missing_evidence(repo):
    with pytest.raises(ZimeError, match="evidence"): add(repo, "t1", draft_with_evidence("docs/tasks/t1/nope.md"))
def test_add_refuses_evidence_outside_task(repo):
    with pytest.raises(ZimeError, match="evidence"): add(repo, "t1", draft_with_evidence("README.md"))
def test_add_tool_trigger_needs_failed_check(repo):        # all summaries ok
    with pytest.raises(ZimeError, match="tool"): add(repo, "t1", draft)
def test_add_repeated_failure_needs_blocked_event(repo):
    with pytest.raises(ZimeError, match="blocked"): add(repo, "t1", draft_with_trigger("repeated-failure"))
def test_add_surprise_needs_only_evidence(repo): assert add(repo, "t1", draft_with_trigger("surprise")).exists()
def test_add_refuses_duplicate_slug(repo):
    add(repo, "t1", draft)
    with pytest.raises(ZimeError, match="--update"): add(repo, "t1", draft)
    assert add(repo, "t1", draft, update=True).exists()
def test_render_match_has_lesson_only(): out = render_match(parse_experience(ENTRY)); assert "## Lesson" in out and "## Situation" not in out
```

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement `experiences.py`.**
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: experiences store with metadata matching and guarded writes`.

---

### Task 10: The `zime` command

**Files:**
- Create: `sdlc-tools/src/zime/cli.py`
- Test: `sdlc-tools/tests/test_cli.py`, `tests/test_e2e.py`

**Interfaces:**
- Consumes: every earlier task
- Produces: `main(argv: list[str] | None = None) -> int`

Commands (the repository root is found from the current directory):

| Command | Calls | Prints |
|---|---|---|
| `zime init <id> --title T` | `init_task` | the next action |
| `zime show [<id>]` | `load_state` / `unfinished` | the YAML state, or one line per task |
| `zime resume` | `unfinished`, `next_action` | `<id>  <stage>/<status>  <next action>` per unfinished task; `no unfinished tasks` when empty |
| `zime next <id>` | `next_action` | the next action |
| `zime stage done <id> <stage>` | `stage_done` | the next action |
| `zime plan check <id>` | `validate_plan` | `plan ok`, or the problems and exit 1 |
| `zime plan approve <id>` | `parse_plan`, `capture_baseline`, then `approve_plan` with `head_commit` | the next action |
| `zime step start\|submit <id> <n>` | matching function | the next action |
| `zime step verdict <id> <n> approve\|needs-fix` | `step_verdict` | the next action |
| `zime step add <id> --name N --scope P... [--checks C...]` | `step_add` | the next action |
| `zime final start <id>` / `zime final verdict <id> approve\|needs-fix` | matching function | the next action |
| `zime unblock <id> [--reset-attempts]` | `unblock` | the next action |
| `zime review <id> <target>` | `run_review` | the summary as YAML |
| `zime exp search --stage S... [--language --tool --path --rule --keyword]...` | `search` with `cfg.experiences_per_dispatch` | each `render_match`, or `no experience match`; skipped files on stderr |
| `zime exp add <id> --file F [--update]` | `add` | the written path |
| `zime mcp` | `server.main` (Task 11; import inside the handler) | — |

`plan approve` captures the baseline before changing state, so a missing tool leaves the task in `awaiting-approval`.

- [ ] **Step 1: Write the failing tests**

```python
def run(repo, *args, monkeypatch, capsys):
    monkeypatch.chdir(repo); code = main(list(args)); out = capsys.readouterr(); return code, out.out, out.err
def test_init_prints_next_action(...): code, out, _ = run(repo, "init", "t1", "--title", "X"); assert code == 0 and "zime stage done t1 intake" in out
def test_user_error_is_exit_1_no_traceback(...):
    code, out, err = run(repo, "next", "missing"); assert code == 1 and err.startswith("zime: ") and "Traceback" not in err
def test_runs_from_subdirectory(...):  # chdir to repo/src
    assert run(repo_sub, "show", "t1")[0] == 0
def test_resume_empty(...): assert "no unfinished tasks" in run(repo, "resume")[1]
def test_resume_lists_task(...): assert "t1" in run(repo, "resume")[1] and "intake/in-progress" in run(repo, "resume")[1]
def test_plan_check_reports_problems(...): code, out, _ = run(repo, "plan", "check", "t1"); assert code == 1 and "scope" in out
def test_plan_approve_with_missing_tool_keeps_state(...):
    assert run(repo, "plan", "approve", "t1")[0] == 1 and load_state(repo, "t1")["status"] == "awaiting-approval"
def test_exp_search_no_match(...): assert "no experience match" in run(repo, "exp", "search", "--stage", "plan", "--language", "python")[1]
def test_outside_git_repo(...): code, _, err = run(tmp_path, "resume"); assert code == 1 and "not a git repository" in err
```

`test_e2e.py::test_full_pipeline` drives one task through the CLI only, with the runner and executable resolution monkeypatched to canned clean output: `init` → write `ticket.md` → `stage done intake` → write `research.md` → `stage done research` → write `plan.md` (one step) → `stage done plan` → `plan approve` → `step start` → edit an in-scope file and commit → `step submit` → `review t1 1` → write the verdict file → `step verdict approve` → `final start` → `review t1 final` → write the verdict → `final verdict approve`. Assert every exit code is 0, the final state is `done`, and `zime next t1` prints `nothing to do`. A second test, `test_fix_loop_then_block`, repeats `needs-fix` until the fourth one and asserts `zime resume` shows `blocked`.

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement `cli.py`.**
- [ ] **Step 4: Run the whole suite** — `uv run pytest -v` — Expected: all pass.
- [ ] **Step 5: Commit** — `feat: zime command`.

---

### Task 11: MCP server

**Files:**
- Create: `sdlc-tools/src/zime/server.py`, `sdlc-kit/.mcp.json.example`
- Test: `sdlc-tools/tests/test_server.py`

**Interfaces:**
- Consumes: `run_review`, `load_config`, `repo_root`, `ZimeError`
- Produces: module-level `mcp = MCPServer("sdlc")`; tool function `review(task_id: str, target: str) -> str`; `main() -> None` running stdio transport

The tool returns the summary as YAML text. A `ZimeError` is returned as YAML `error: <message>` so the reviewer sees the reason. The tool's docstring (the description the reviewer sees) states: what the target can be, that the server works out range, scope and languages itself, that `blocking` must be 0 to approve, and that the full SARIF and diff are at the returned paths.

`.mcp.json.example`:

```json
{ "mcpServers": { "sdlc": { "command": "zime", "args": ["mcp"] } } }
```

- [ ] **Step 1: Write the failing tests**

```python
def test_exactly_one_tool():
    tools = asyncio.run(server.mcp.list_tools()); assert [t.name for t in tools] == ["review"]
def test_review_returns_yaml_summary(repo_at_step_review, monkeypatch):
    monkeypatch.chdir(repo_at_step_review); out = yaml.safe_load(server.review("t1", "1")); assert out["name"] == "step-1-attempt-0" and "blocking" in out
def test_review_error_is_yaml(repo, monkeypatch):
    monkeypatch.chdir(repo); assert "error" in yaml.safe_load(server.review("missing", "1"))
```

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Implement `server.py`.** Confirm the installed SDK first: `uv run python -c "import importlib.metadata as m; print(m.version('mcp'))"` must print 2.x; import `MCPServer` from `mcp.server.mcpserver`.
- [ ] **Step 4: Run to verify pass**, then start it once by hand (`uv run zime mcp`, then Ctrl+C) to confirm it starts without error.
- [ ] **Step 5: Commit** — `feat: sdlc MCP server with the review tool`.

---

### Task 12: Agents and the review skill

**Files:**
- Create: `sdlc-kit/.claude/agents/researcher.md`, `planner.md`, `implementer.md`, `reviewer.md`
- Create: `sdlc-kit/.claude/skills/review/SKILL.md`, `review/python/REVIEW.md`, `review/typescript/REVIEW.md`
- Test: `sdlc-tools/tests/test_kit.py`

**Interfaces:**
- Consumes: the tool name `mcp__sdlc__review`; the summary format; spec section 7 (contracts) and 8.3
- Produces: agent names `researcher`, `planner`, `implementer`, `reviewer`, used by the orchestrator skill in Task 13

Each agent file has front matter `name`, `description`, `tools`, `model`, and a body with these sections in order: role statement, `# Dispatch Precedence` (the dispatch supplies inputs; this file owns method and output; on conflict follow this file and say so), `# Input Contract`, `# Rules` (each rule with its reason), `# Output Contract` (the exact headings from spec section 7).

| Agent | `tools` | `model` | Body must state |
|---|---|---|---|
| researcher | `Read, Grep, Glob, Bash, Write` | `haiku` | read-only on the repository; scripts only under `docs/tasks/<id>/research/scripts/`; budget of 25 tool calls and 150 output lines; reports locations, never solutions; states gaps and confidence |
| planner | `Read, Grep, Glob, Write` | `sonnet` | writes only `docs/tasks/<id>/plan.md` in the format of spec 6.4, with the front matter example; plans only against researched locations; every AC covered; a step without tests needs `No tests because:` |
| implementer | `Read, Grep, Glob, Edit, Write, Bash` | `sonnet` | edits only files in the step's scope; stops and reports a deviation instead of widening scope; must run its change and report the commands under `## Ran`; never commits, never runs `zime` |
| reviewer | `Read, Grep, Glob, mcp__sdlc__review` | `sonnet` | calls the review tool once, first; then reads `.claude/skills/review/SKILL.md` and `<language>/REVIEW.md` for each reported language; reads the saved diff; never edits; every line cites a row or `file:line`; `APPROVE` only when `blocking` is 0 and the diff does what the plan step says |

Bodies refer to "the review tool" and "the `zime` command"; the string `mcp__` appears only in front matter (spec section 12).

`review/SKILL.md`: how to read each summary field; verdict rules (`NEEDS-FIX` when `blocking > 0`, when the diff does not implement the step, when the implementer's `## Ran` claims contradict the results, or when an AC fails at final review; otherwise `APPROVE`); how to write the fix list (minimal, one item per cause, each with file and rule); what never to do (soften a blocking finding, add checks the step did not ask for, propose redesigns).

`python/REVIEW.md` and `typescript/REVIEW.md`: what each check of that language means and how to read its rows; what to look for in the diff even when the tool is clean. Python: broad `except`, `# type: ignore` or `# noqa` added to silence a finding, tests that assert nothing, skipped tests. TypeScript: new `any` or `as` casts, `@ts-ignore`/`@ts-expect-error`, `eslint-disable` comments, `.skip`/`.only` in tests. Each such item is a `NEEDS-FIX` finding with `file:line` unless the plan step calls for it.

- [ ] **Step 1: Write the failing structural tests**

```python
KIT = Path(__file__).parents[2] / "sdlc-kit" / ".claude"
def fm(p): return yaml.safe_load(p.read_text(encoding="utf-8").split("---")[1])
def body(p): return p.read_text(encoding="utf-8").split("---", 2)[2]
@pytest.mark.parametrize("name", ["researcher", "planner", "implementer", "reviewer"])
def test_agent_front_matter(name):
    m = fm(KIT / "agents" / f"{name}.md"); assert m["name"] == name and m["description"] and m["model"] and m["tools"]
def test_reviewer_has_one_tool_beyond_reading():
    assert [t.strip() for t in fm(KIT / "agents/reviewer.md")["tools"].split(",")] == ["Read", "Grep", "Glob", "mcp__sdlc__review"]
@pytest.mark.parametrize("name,headings", [
    ("researcher", ["## Locations", "## Flow", "## Tests", "## Gaps", "## Confidence"]),
    ("implementer", ["## Changes", "## Ran", "## Unverified", "## Deviations", "## Handoff"]),
    ("reviewer", ["## Verdict", "## Evidence", "## Acceptance", "## Findings", "## Fix list"])])
def test_output_contract_headings(name, headings):
    b = body(KIT / "agents" / f"{name}.md"); assert all(h in b for h in headings)
@pytest.mark.parametrize("name", ["researcher", "planner", "implementer", "reviewer"])
def test_bodies_are_harness_neutral(name): assert "mcp__" not in body(KIT / "agents" / f"{name}.md")
def test_review_skill_files_exist():
    for rel in ["review/SKILL.md", "review/python/REVIEW.md", "review/typescript/REVIEW.md"]: assert (KIT / "skills" / rel).exists()
def test_every_registered_language_has_a_review_folder():
    from zime.adapters import REGISTRY
    for lang in REGISTRY: assert (KIT / "skills/review" / lang / "REVIEW.md").exists()
```

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Write the seven files** from the table and descriptions above and spec section 7. Give each rule its reason in one clause.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: sdlc-kit agents and review skill`.

---

### Task 13: Orchestrator and experiences skills, TUNING and README

**Files:**
- Create: `sdlc-kit/.claude/skills/sdlc-orchestrator/SKILL.md`, `sdlc-kit/.claude/skills/experiences/SKILL.md`, `TUNING.md`, `README.md`
- Modify: `sdlc-tools/tests/test_kit.py`

**Interfaces:**
- Consumes: agent names (Task 12); every `zime` command (Task 10); `next_action` texts (Task 4)

`sdlc-orchestrator/SKILL.md` (front matter `name: sdlc-orchestrator` and a description that triggers on working a task, starting a task, or resuming one; not for questions or trivial edits). Sections:

1. **On invocation** — on a resume signal run `zime resume` and follow the printed next action; never infer the next step from prose. Otherwise start intake.
2. **Roles** — the table from spec section 7.
3. **Workflow** — the seven stages of spec section 9, each with the exact `zime` command that closes it. State changes only through `zime`; never edit `pipeline.yaml`.
4. **Dispatch contract** — per agent, exactly what a dispatch carries (spec 7.2–7.5 inputs, plus matched experience lessons or the line `no experience match`) and what it never carries (tools to use, procedure, restated agent rules). Every dispatch ends with: `Follow your agent instructions for method; this dispatch supplies inputs only.`
5. **Fix loop** — on `NEEDS-FIX`: save the verdict, run `zime step verdict`, search experiences, dispatch the implementer with the verdict and the summary rows, commit, submit, review again. No human approval inside the loop. When `zime` reports `blocked`: stop, report the findings, wait.
6. **Commits** — the orchestrator commits: `<id>: step N — <name>` and `<id>: step N fix K`.
7. **Hard rules** — no product code; no source exploration on the main thread; never call the review tool to self-verify; stop for the human at plan approval, at `blocked`, and on any working-tree change it did not make; implementer and reviewer never share context; never push or open a PR unless asked.

`experiences/SKILL.md` (front matter `name: experiences`): the three search points with the exact `zime exp search` flags for each (spec 10.2); the three triggers and what does not count (a normal first-attempt fix, a routine summary); the entry format with the full example from spec 10.1; the write procedure (search for an existing entry first, write the draft into the task folder, run `zime exp add <id> --file <draft>`, use `--update` to refine an existing entry); write only at close or when blocked.

`TUNING.md`: one row per constant in spec section 11 with columns constant, default, where it is set (`sdlc.yaml` key, or the agent file for budgets and models), revisit when.

`README.md`: what Zime is; the layout; install (copy `sdlc-kit/.claude/`, `uv tool install ./sdlc-tools`, copy `.mcp.json.example`); the tools each language needs in the target repository; a short walkthrough of one task; the command table; how to add a language (adapter file, registry line, `review/<language>/REVIEW.md`); the naming rule.

- [ ] **Step 1: Extend `test_kit.py`**

```python
def test_skill_names():
    assert fm(KIT / "skills/sdlc-orchestrator/SKILL.md")["name"] == "sdlc-orchestrator"
    assert fm(KIT / "skills/experiences/SKILL.md")["name"] == "experiences"
def test_orchestrator_names_every_agent_and_command():
    b = body(KIT / "skills/sdlc-orchestrator/SKILL.md")
    for word in ["researcher", "planner", "implementer", "reviewer", "zime resume", "zime plan approve",
                 "zime step submit", "zime step verdict", "zime final start", "zime unblock", "no experience match"]:
        assert word in b
def test_tuning_lists_every_config_key():
    text = (KIT.parents[1] / "TUNING.md").read_text(encoding="utf-8")
    for f in dataclasses.fields(Config):
        if f.name != "commands": assert f.name in text
def test_experiences_skill_names_triggers():
    b = body(KIT / "skills/experiences/SKILL.md"); assert all(t in b for t in TRIGGERS)
```

- [ ] **Step 2: Run to verify failure.**
- [ ] **Step 3: Write the four files.**
- [ ] **Step 4: Run the whole suite** — `uv run pytest -v` — Expected: all pass.
- [ ] **Step 5: Try it for real.** In a scratch git repository with a small Python package: copy the kit in, `uv tool install ./sdlc-tools`, register the server, and run `zime init`, `zime resume` and `zime review` by hand through one step. Record anything that did not behave as this plan says and fix it before the final commit.
- [ ] **Step 6: Commit** — `docs: orchestrator and experiences skills, TUNING and README`.
