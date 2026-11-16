"""Shared builders that bring a task to a named point in the pipeline."""
from pathlib import Path

import yaml
from conftest import commit, write

from zime.config import Config
from zime.gitutil import head_commit
from zime.plan import parse_plan
from zime.state import (
    approve_plan,
    final_start,
    init_task,
    load_state,
    review_name,
    stage_done,
    step_start,
    step_submit,
    step_verdict,
)

TICKET = "## Problem\nx\n## Acceptance Criteria\n- AC-1: exports quoted\n- AC-2: test added\n"
PLAN = """---
steps:
  - {id: 1, name: Quote, scope: [src/csv.py], covers: [AC-1]}
  - {id: 2, name: Tests, scope: ["tests/**"], covers: [AC-2]}
---
## Step 1 — Quote
Done when: quoted.

## Step 2 — Tests
Done when: green.
"""
T = "docs/tasks/t1"


def at_intake(repo: Path) -> dict:
    return init_task(repo, "t1", "Title")


def at_research(repo: Path) -> dict:
    at_intake(repo)
    write(repo, f"{T}/ticket.md", TICKET)
    return stage_done(repo, "t1", "intake")


def at_plan(repo: Path) -> dict:
    at_research(repo)
    write(repo, f"{T}/research.md", "## Locations\n")
    return stage_done(repo, "t1", "research")


def awaiting(repo: Path, plan: str = PLAN) -> dict:
    at_plan(repo)
    write(repo, f"{T}/plan.md", plan)
    return stage_done(repo, "t1", "plan")


def implementing(repo: Path, plan: str = PLAN) -> dict:
    awaiting(repo, plan)
    commit(repo, "task docs")
    return approve_plan(repo, "t1", head_commit(repo), parse_plan(plan))


def fake_review(repo: Path, name: str, commit_sha: str, blocking: int = 0, verdict: bool = True, checks=None) -> None:
    summary = {
        "name": name,
        "commit": commit_sha,
        "blocking": blocking,
        "checks": checks if checks is not None else [{"name": "ruff", "status": "ok"}],
    }
    write(repo, f"{T}/reviews/{name}.summary.yaml", yaml.safe_dump(summary))
    if verdict:
        write(repo, f"{T}/reviews/{name}.md", "## Verdict\n")


def submit_step(repo: Path, step: int, rel: str = "src/csv.py", text: str = "x") -> str:
    """Change an in-scope file, commit and submit. Returns the commit."""
    write(repo, rel, text)
    sha = commit(repo, f"step {step}")
    step_submit(repo, "t1", step)
    return sha


def in_review(repo: Path) -> str:
    """Step 1 submitted and waiting for review. Returns its commit."""
    implementing(repo)
    step_start(repo, "t1", 1)
    return submit_step(repo, 1)


def pass_step(repo: Path, step: int, rel: str) -> None:
    step_start(repo, "t1", step)
    sha = submit_step(repo, step, rel, f"step {step}")
    fake_review(repo, review_name(load_state(repo, "t1"), str(step)), sha)
    step_verdict(repo, "t1", step, "approve", Config())


def all_passed(repo: Path) -> dict:
    implementing(repo)
    pass_step(repo, 1, "src/csv.py")
    pass_step(repo, 2, "tests/test_csv.py")
    return load_state(repo, "t1")


def in_final(repo: Path) -> str:
    """Final review started. Returns the commit under review."""
    all_passed(repo)
    commit(repo, "review files")
    final_start(repo, "t1")
    return head_commit(repo)
