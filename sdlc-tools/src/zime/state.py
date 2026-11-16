"""Every legal move on a task's state.

Each function loads the state file, checks that the move is allowed, applies
it and saves. A move that is not allowed is refused with a `ZimeError` that
says what is missing; nothing else in the package changes task state.
"""

from collections.abc import Callable
from datetime import date
from enum import StrEnum
from pathlib import Path

import yaml

from zime.config import Config
from zime.errors import ZimeError
from zime.gitutil import current_branch, head_commit, is_dirty
from zime.plan import CheckKind, PlanStep, parse_ticket_acs, validate_plan
from zime.state_store import (
    FINAL_TARGET,
    TASKS_DIR,
    FinalReviewStatus,
    Stage,
    StageProgress,
    StepStatus,
    TaskStatus,
    find_step,
    is_valid_task_id,
    load_state,
    record_event,
    review_name,
    save_state,
    state_path,
    task_dir,
)


class Verdict(StrEnum):
    """What a reviewer can decide."""

    APPROVE = "approve"
    NEEDS_FIX = "needs-fix"


TICKET_FILE = "ticket.md"
RESEARCH_FILE = "research.md"
PLAN_FILE = "plan.md"

__all__ = [
    "Verdict",
    "approve_plan",
    "final_start",
    "final_verdict",
    "init_task",
    "stage_done",
    "step_add",
    "step_start",
    "step_submit",
    "step_verdict",
    "unblock",
]


# --- intake through approval --------------------------------------------------


def init_task(root: Path, task_id: str, title: str) -> dict:
    if not is_valid_task_id(task_id):
        raise ZimeError(f"task id '{task_id}' is invalid: use lowercase letters, digits and hyphens")
    if state_path(root, task_id).exists():
        raise ZimeError(f"task '{task_id}' already exists")
    task_state = {
        "id": task_id,
        "title": title,
        "created": date.today().isoformat(),
        "branch": None,
        "base_commit": None,
        "stage": Stage.INTAKE,
        "status": TaskStatus.IN_PROGRESS,
        "blocked_reason": None,
        "stages": {
            Stage.INTAKE: {"status": StageProgress.IN_PROGRESS, "output": TICKET_FILE},
            Stage.RESEARCH: {"status": StageProgress.PENDING, "output": RESEARCH_FILE},
            Stage.PLAN: {"status": StageProgress.PENDING, "output": PLAN_FILE, "approved": None},
        },
        "steps": [],
        "final_review": {"status": FinalReviewStatus.PENDING, "rounds": 0, "review_count": 0, "commit": None},
        "history": [],
    }
    record_event(task_state, "task created")
    save_state(root, task_state)
    return task_state


def stage_done(root: Path, task_id: str, stage: str) -> dict:
    """Finish intake, research or plan, once that stage's output is in place."""
    task_state = load_state(root, task_id)
    _require_active(task_state)
    close_stage = _STAGE_CLOSERS.get(stage)
    if close_stage is None:
        raise ZimeError(
            f"'{stage}' is not closed with 'stage done'; use it for intake, research or plan "
            f"(implement and final-review move through step and final commands)"
        )
    if task_state["stage"] != stage:
        raise ZimeError(f"cannot finish {stage}: current stage is {task_state['stage']}")
    close_stage(root, task_state)
    save_state(root, task_state)
    return task_state


def _close_intake(root: Path, task_state: dict) -> None:
    if not parse_ticket_acs(_read_task_file(root, task_state["id"], TICKET_FILE)):
        raise ZimeError(f"{TICKET_FILE} has no acceptance criteria; add lines like '- AC-1: ...'")
    _advance_stage(task_state, finished=Stage.INTAKE, following=Stage.RESEARCH)


def _close_research(root: Path, task_state: dict) -> None:
    task_id = task_state["id"]
    _read_task_file(root, task_id, RESEARCH_FILE)
    changed_outside_task = is_dirty(root, (f"{TASKS_DIR}/{task_id}/",))
    if changed_outside_task:
        raise ZimeError(
            "research must not change the repository outside the task folder; changed: "
            + ", ".join(changed_outside_task)
        )
    task_state["branch"] = current_branch(root)
    _advance_stage(task_state, finished=Stage.RESEARCH, following=Stage.PLAN)


def _close_plan(root: Path, task_state: dict) -> None:
    task_id = task_state["id"]
    if task_state["status"] == TaskStatus.AWAITING_APPROVAL:
        raise ZimeError(f"the plan is already awaiting approval; run: zime plan approve {task_id}")
    problems = validate_plan(_read_task_file(root, task_id, PLAN_FILE), _read_task_file(root, task_id, TICKET_FILE))
    if problems:
        raise ZimeError(f"{PLAN_FILE} is not ready:\n  - " + "\n  - ".join(problems))
    task_state["stages"][Stage.PLAN]["status"] = StageProgress.DONE
    task_state["status"] = TaskStatus.AWAITING_APPROVAL
    record_event(task_state, "stage: plan -> awaiting approval")


# One closer per stage that ends with `zime stage done`.
_STAGE_CLOSERS: dict[str, Callable[[Path, dict], None]] = {
    Stage.INTAKE: _close_intake,
    Stage.RESEARCH: _close_research,
    Stage.PLAN: _close_plan,
}


def approve_plan(root: Path, task_id: str, base_commit: str, steps: list[PlanStep]) -> dict:
    task_state = load_state(root, task_id)
    if task_state["stage"] != Stage.PLAN or task_state["status"] != TaskStatus.AWAITING_APPROVAL:
        raise ZimeError(
            f"only a plan in status awaiting-approval can be approved; "
            f"task is at {task_state['stage']}/{task_state['status']}"
        )
    task_state["stages"][Stage.PLAN]["approved"] = date.today().isoformat()
    task_state["base_commit"] = base_commit
    task_state["steps"] = [_new_step(step.id, step.name, step.scope, step.checks, step.covers) for step in steps]
    task_state["stage"] = Stage.IMPLEMENT
    task_state["status"] = TaskStatus.IN_PROGRESS
    record_event(task_state, "plan approved; stage: plan -> implement")
    save_state(root, task_state)
    return task_state


# --- steps --------------------------------------------------------------------


def step_start(root: Path, task_id: str, step_id: int) -> dict:
    task_state = load_state(root, task_id)
    _require_stage(task_state, Stage.IMPLEMENT, f"start step {step_id}")
    step = find_step(task_state, step_id)
    if step["status"] != StepStatus.PENDING:
        raise ZimeError(f"step {step_id} is {step['status']}, not pending")
    for earlier_step in _steps_before(task_state, step_id):
        if earlier_step["status"] != StepStatus.REVIEW_PASS:
            raise ZimeError(
                f"step {earlier_step['id']} is {earlier_step['status']}; "
                f"it must be review-pass before step {step_id} starts"
            )
    step["status"] = StepStatus.IN_PROGRESS
    record_event(task_state, f"step {step_id}: pending -> in-progress")
    save_state(root, task_state)
    return task_state


def step_submit(root: Path, task_id: str, step_id: int) -> dict:
    """Hand the current commit to review."""
    task_state = load_state(root, task_id)
    _require_stage(task_state, Stage.IMPLEMENT, f"submit step {step_id}")
    step = find_step(task_state, step_id)
    if step["status"] not in (StepStatus.IN_PROGRESS, StepStatus.FIXING):
        raise ZimeError(f"step {step_id} is {step['status']}; only an in-progress or fixing step can be submitted")
    _require_committed(root)
    previous_status = step["status"]
    step["commit"] = head_commit(root)
    step["review_count"] += 1
    step["status"] = StepStatus.REVIEW
    record_event(task_state, f"step {step_id}: {previous_status} -> review ({step['commit'][:7]})")
    save_state(root, task_state)
    return task_state


def step_verdict(root: Path, task_id: str, step_id: int, verdict: str, config: Config) -> dict:
    """Record the reviewer's verdict. Approval needs a clean review of the submitted commit."""
    _require_known_verdict(verdict)
    task_state = load_state(root, task_id)
    _require_stage(task_state, Stage.IMPLEMENT, f"record a verdict for step {step_id}")
    step = find_step(task_state, step_id)
    if step["status"] != StepStatus.REVIEW:
        raise ZimeError(f"step {step_id} is {step['status']}, not in review")
    current_review = review_name(task_state, str(step_id))
    _require_verdict_file(root, task_id, current_review)

    if verdict == Verdict.APPROVE:
        _require_clean_review(root, task_id, current_review, step["commit"])
        step["status"] = StepStatus.REVIEW_PASS
        record_event(task_state, f"step {step_id}: review -> review-pass")
    elif step["fix_attempts"] >= config.max_fix_attempts:
        step["status"] = StepStatus.BLOCKED
        _block_task(
            task_state,
            reason=f"step {step_id} still fails review after {step['fix_attempts']} fix attempts "
            f"(see reviews/{current_review}.md)",
            event=f"step {step_id}: blocked (fix cap {config.max_fix_attempts})",
        )
    else:
        step["fix_attempts"] += 1
        step["status"] = StepStatus.FIXING
        record_event(task_state, f"step {step_id}: review -> fixing (attempt {step['fix_attempts']})")
    save_state(root, task_state)
    return task_state


def step_add(root: Path, task_id: str, name: str, scope: list[str], checks: list[str]) -> dict:
    """Add a fix step after the final review said needs-fix."""
    task_state = load_state(root, task_id)
    _require_active(task_state)
    if task_state["final_review"]["status"] != FinalReviewStatus.NEEDS_FIX:
        raise ZimeError("steps can only be added when the final review said needs-fix")
    if not name.strip():
        raise ZimeError("the step needs a name")
    if not scope:
        raise ZimeError("the step needs a scope: list the files it may change")
    if CheckKind.STATIC not in checks or any(check not in tuple(CheckKind) for check in checks):
        raise ZimeError(f"checks must include '{CheckKind.STATIC}' and use only {', '.join(CheckKind)}, got {checks}")

    new_step_id = max((step["id"] for step in task_state["steps"]), default=0) + 1
    task_state["steps"].append(_new_step(new_step_id, name.strip(), scope, checks, covers=[]))
    task_state["stage"] = Stage.IMPLEMENT
    task_state["final_review"]["status"] = FinalReviewStatus.PENDING
    record_event(
        task_state, f"step {new_step_id} added after final review round {task_state['final_review']['rounds']}"
    )
    save_state(root, task_state)
    return task_state


# --- final review -------------------------------------------------------------


def final_start(root: Path, task_id: str) -> dict:
    task_state = load_state(root, task_id)
    _require_stage(task_state, Stage.IMPLEMENT, "start the final review")
    unpassed_steps = [step for step in task_state["steps"] if step["status"] != StepStatus.REVIEW_PASS]
    if unpassed_steps or not task_state["steps"]:
        detail = ", ".join(f"step {step['id']} is {step['status']}" for step in unpassed_steps) or "there are no steps"
        raise ZimeError(f"every step must be review-pass before the final review; {detail}")
    _require_committed(root)

    final_review = task_state["final_review"]
    final_review["commit"] = head_commit(root)
    final_review["review_count"] += 1
    final_review["status"] = FinalReviewStatus.REVIEW
    task_state["stage"] = Stage.FINAL_REVIEW
    record_event(task_state, f"stage: implement -> final-review ({final_review['commit'][:7]})")
    save_state(root, task_state)
    return task_state


def final_verdict(root: Path, task_id: str, verdict: str, config: Config) -> dict:
    _require_known_verdict(verdict)
    task_state = load_state(root, task_id)
    _require_stage(task_state, Stage.FINAL_REVIEW, "record the final verdict")
    final_review = task_state["final_review"]
    if final_review["status"] != FinalReviewStatus.REVIEW:
        raise ZimeError(f"the final review is {final_review['status']}, not in review")
    current_review = review_name(task_state, FINAL_TARGET)
    _require_verdict_file(root, task_id, current_review)

    if verdict == Verdict.APPROVE:
        _require_clean_review(root, task_id, current_review, final_review["commit"])
        final_review["status"] = FinalReviewStatus.APPROVED
        task_state["stage"] = Stage.DONE
        task_state["status"] = TaskStatus.DONE
        record_event(task_state, "final review approved; task done")
    elif final_review["rounds"] >= config.max_final_rounds:
        _block_task(
            task_state,
            reason=f"the final review still fails after {final_review['rounds']} fix rounds "
            f"(see reviews/{current_review}.md)",
            event=f"final review: blocked (round cap {config.max_final_rounds})",
        )
    else:
        final_review["rounds"] += 1
        final_review["status"] = FinalReviewStatus.NEEDS_FIX
        record_event(task_state, f"final review: needs-fix (round {final_review['rounds']})")
    save_state(root, task_state)
    return task_state


def unblock(root: Path, task_id: str, reset_attempts: bool) -> dict:
    """Continue a blocked task after the human decided how to proceed."""
    task_state = load_state(root, task_id)
    if task_state["status"] != TaskStatus.BLOCKED:
        raise ZimeError(f"task '{task_id}' is not blocked")

    blocked_steps = [step for step in task_state["steps"] if step["status"] == StepStatus.BLOCKED]
    for step in blocked_steps:
        step["status"] = StepStatus.FIXING
        if reset_attempts:
            step["fix_attempts"] = 0
    if blocked_steps:
        resumed = ", ".join(f"step {step['id']} -> fixing" for step in blocked_steps)
    else:
        task_state["final_review"]["status"] = FinalReviewStatus.NEEDS_FIX
        if reset_attempts:
            task_state["final_review"]["rounds"] = 0
        resumed = "final review -> needs-fix"

    task_state["status"] = TaskStatus.IN_PROGRESS
    task_state["blocked_reason"] = None
    record_event(task_state, f"unblocked: {resumed}" + (" (counter reset)" if reset_attempts else ""))
    save_state(root, task_state)
    return task_state


# --- shared guards and helpers ------------------------------------------------


def _read_task_file(root: Path, task_id: str, file_name: str) -> str:
    path = task_dir(root, task_id) / file_name
    if not path.exists():
        raise ZimeError(f"{TASKS_DIR}/{task_id}/{file_name} does not exist yet")
    return path.read_text(encoding="utf-8")


def _require_active(task_state: dict) -> None:
    task_id = task_state["id"]
    if task_state["status"] == TaskStatus.BLOCKED:
        raise ZimeError(
            f"task '{task_id}' is blocked: {task_state['blocked_reason']}; "
            f"after the human decides, run: zime unblock {task_id}"
        )
    if task_state["status"] == TaskStatus.DONE:
        raise ZimeError(f"task '{task_id}' is done")


def _require_stage(task_state: dict, stage: Stage, action: str) -> None:
    _require_active(task_state)
    if task_state["stage"] != stage:
        raise ZimeError(f"cannot {action}: task is in stage {task_state['stage']}, not {stage}")


def _require_committed(root: Path) -> None:
    uncommitted = is_dirty(root, (f"{TASKS_DIR}/",))
    if uncommitted:
        raise ZimeError("commit first; uncommitted changes: " + ", ".join(uncommitted))


def _require_known_verdict(verdict: str) -> None:
    if verdict not in tuple(Verdict):
        raise ZimeError(f"verdict must be '{Verdict.APPROVE}' or '{Verdict.NEEDS_FIX}', got '{verdict}'")


def _require_verdict_file(root: Path, task_id: str, review: str) -> None:
    if not (task_dir(root, task_id) / "reviews" / f"{review}.md").exists():
        raise ZimeError(f"save the reviewer's verdict to {TASKS_DIR}/{task_id}/reviews/{review}.md before recording it")


def _require_clean_review(root: Path, task_id: str, review: str, submitted_commit: str) -> None:
    """Approval is only possible when the review tool ran on this commit and found nothing blocking."""
    problem = _find_approval_obstacle(root, task_id, review, submitted_commit)
    if problem:
        raise ZimeError(f"cannot approve: {problem}")


def _find_approval_obstacle(root: Path, task_id: str, review: str, submitted_commit: str) -> str | None:
    summary_file = f"{review}.summary.yaml"
    summary_path = task_dir(root, task_id) / "reviews" / summary_file
    if not summary_path.exists():
        return (
            f"no review run found ({TASKS_DIR}/{task_id}/reviews/{summary_file}); "
            f"the reviewer must call the review tool first"
        )
    try:
        summary = yaml.safe_load(summary_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        return f"review summary {summary_file} is not valid YAML: {error}"
    if not isinstance(summary, dict) or "commit" not in summary or "blocking" not in summary:
        return f"review summary {summary_file} is incomplete"
    if summary["commit"] != submitted_commit:
        return (
            f"the review ran on commit {str(summary['commit'])[:7]} "
            f"but the submitted commit is {submitted_commit[:7]}; run the review again"
        )
    if summary["blocking"] != 0:
        return f"the review found {summary['blocking']} blocking item(s)"
    return None


def _advance_stage(task_state: dict, finished: Stage, following: Stage) -> None:
    task_state["stages"][finished]["status"] = StageProgress.DONE
    if following in task_state["stages"]:
        task_state["stages"][following]["status"] = StageProgress.IN_PROGRESS
    task_state["stage"] = following
    record_event(task_state, f"stage: {finished} -> {following}")


def _block_task(task_state: dict, reason: str, event: str) -> None:
    task_state["status"] = TaskStatus.BLOCKED
    task_state["blocked_reason"] = reason
    record_event(task_state, event)


def _steps_before(task_state: dict, step_id: int) -> list[dict]:
    earlier_steps = []
    for step in task_state["steps"]:
        if step["id"] == step_id:
            break
        earlier_steps.append(step)
    return earlier_steps


def _new_step(step_id: int, name: str, scope: list[str], checks: list[str], covers: list[str]) -> dict:
    return {
        "id": step_id,
        "name": name,
        "scope": list(scope),
        "checks": list(checks),
        "covers": list(covers),
        "status": StepStatus.PENDING,
        "fix_attempts": 0,
        "review_count": 0,
        "commit": None,
    }
