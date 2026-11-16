"""What to do next for a task, read from its state.

A resumed session follows this text instead of inferring the next step. There
is one describer per stage, and inside implementation one per step status.
"""

from collections.abc import Callable

from zime.state_store import FINAL_TARGET, FinalReviewStatus, Stage, StepStatus, TaskStatus, review_name

NOTHING_TO_DO = "nothing to do"


def next_action(task_state: dict) -> str:
    task_id = task_state["id"]
    if task_state["status"] == TaskStatus.BLOCKED:
        return (
            f"blocked: {task_state['blocked_reason']}; report to the human; after instruction: zime unblock {task_id}"
        )
    describe_stage = _ACTION_BY_STAGE.get(task_state["stage"], _done_action)
    return describe_stage(task_state)


# --- stages -------------------------------------------------------------------


def _intake_action(task_state: dict) -> str:
    return f"write ticket.md, then: zime stage done {task_state['id']} intake"


def _research_action(task_state: dict) -> str:
    return f"dispatch researcher; save research.md; then: zime stage done {task_state['id']} research"


def _plan_action(task_state: dict) -> str:
    task_id = task_state["id"]
    if task_state["status"] == TaskStatus.AWAITING_APPROVAL:
        return f"show plan.md to the human; on approval: zime plan approve {task_id}"
    return f"dispatch planner; then: zime stage done {task_id} plan"


def _implement_action(task_state: dict) -> str:
    current_step = next((step for step in task_state["steps"] if step["status"] != StepStatus.REVIEW_PASS), None)
    if current_step is None:
        return f"zime final start {task_state['id']}"
    describe_step = _ACTION_BY_STEP_STATUS.get(current_step["status"], _fixing_step_action)
    return describe_step(task_state, current_step)


def _final_review_action(task_state: dict) -> str:
    task_id = task_state["id"]
    if task_state["final_review"]["status"] == FinalReviewStatus.NEEDS_FIX:
        return f"add fix steps: zime step add {task_id} --name ... --scope ..."
    review = review_name(task_state, FINAL_TARGET)
    return (
        f"dispatch reviewer: final; save verdict to reviews/{review}.md; "
        f"then: zime final verdict {task_id} approve|needs-fix"
    )


def _done_action(task_state: dict) -> str:  # noqa: ARG001 - every describer takes the state
    return NOTHING_TO_DO


_ACTION_BY_STAGE: dict[str, Callable[[dict], str]] = {
    Stage.INTAKE: _intake_action,
    Stage.RESEARCH: _research_action,
    Stage.PLAN: _plan_action,
    Stage.IMPLEMENT: _implement_action,
    Stage.FINAL_REVIEW: _final_review_action,
    Stage.DONE: _done_action,
}


# --- step statuses ------------------------------------------------------------


def _pending_step_action(task_state: dict, step: dict) -> str:
    return f"zime step start {task_state['id']} {step['id']}; then dispatch implementer: step {step['id']}"


def _in_progress_step_action(task_state: dict, step: dict) -> str:
    return f"dispatch implementer: step {step['id']}; commit; then: zime step submit {task_state['id']} {step['id']}"


def _review_step_action(task_state: dict, step: dict) -> str:
    review = review_name(task_state, str(step["id"]))
    return (
        f"dispatch reviewer: step {step['id']}; save verdict to reviews/{review}.md; "
        f"then: zime step verdict {task_state['id']} {step['id']} approve|needs-fix"
    )


def _fixing_step_action(task_state: dict, step: dict) -> str:
    review = review_name(task_state, str(step["id"]))
    return (
        f"dispatch implementer: step {step['id']}, fix attempt {step['fix_attempts']}, "
        f"verdict reviews/{review}.md; commit; then: zime step submit {task_state['id']} {step['id']}"
    )


_ACTION_BY_STEP_STATUS: dict[str, Callable[[dict, dict], str]] = {
    StepStatus.PENDING: _pending_step_action,
    StepStatus.IN_PROGRESS: _in_progress_step_action,
    StepStatus.REVIEW: _review_step_action,
    StepStatus.FIXING: _fixing_step_action,
}
