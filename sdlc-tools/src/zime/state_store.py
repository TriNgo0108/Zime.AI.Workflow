"""Reading and writing `docs/tasks/<id>/pipeline.yaml`, the only place task state lives.

This module knows the file's shape. The legal moves on it are in `zime.state`.
"""

import re
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import yaml

from zime.errors import ZimeError
from zime.yaml_io import dump_yaml


class Stage(StrEnum):
    """Where a task is in the pipeline."""

    INTAKE = "intake"
    RESEARCH = "research"
    PLAN = "plan"
    IMPLEMENT = "implement"
    FINAL_REVIEW = "final-review"
    DONE = "done"


class StageProgress(StrEnum):
    """How far one of the document stages (intake, research, plan) has got."""

    PENDING = "pending"
    IN_PROGRESS = "in-progress"
    DONE = "done"


class TaskStatus(StrEnum):
    """Whether a task can move, waits for the human, or is finished."""

    IN_PROGRESS = "in-progress"
    AWAITING_APPROVAL = "awaiting-approval"
    BLOCKED = "blocked"
    DONE = "done"


class StepStatus(StrEnum):
    """Where one plan step is between implementation and its G1 review."""

    PENDING = "pending"
    IN_PROGRESS = "in-progress"
    REVIEW = "review"
    REVIEW_PASS = "review-pass"
    FIXING = "fixing"
    BLOCKED = "blocked"


class FinalReviewStatus(StrEnum):
    """Where the G2 review of the whole task stands."""

    PENDING = "pending"
    REVIEW = "review"
    NEEDS_FIX = "needs-fix"
    APPROVED = "approved"


TASKS_DIR = "docs/tasks"
STATE_FILE = "pipeline.yaml"
FINAL_TARGET = "final"

_TASK_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_TASK_KEYS = (
    "id", "title", "created", "branch", "base_commit", "stage", "status",
    "blocked_reason", "stages", "steps", "final_review", "history",
)  # fmt: skip
_STEP_KEYS = ("id", "name", "scope", "checks", "status", "fix_attempts", "review_count", "commit")
_STEP_COUNTERS = ("id", "fix_attempts", "review_count")
_FINAL_REVIEW_KEYS = ("status", "rounds", "review_count", "commit")


def is_valid_task_id(task_id: str) -> bool:
    return bool(_TASK_ID.match(task_id))


def task_dir(root: Path, task_id: str) -> Path:
    return root / "docs" / "tasks" / task_id


def state_path(root: Path, task_id: str) -> Path:
    return task_dir(root, task_id) / STATE_FILE


def load_state(root: Path, task_id: str) -> dict:
    if not is_valid_task_id(task_id):
        # Also keeps a crafted id such as "../x" from reaching outside docs/tasks/.
        raise ZimeError(f"task id '{task_id}' is invalid: use lowercase letters, digits and hyphens")
    path = state_path(root, task_id)
    location = f"{TASKS_DIR}/{task_id}/{STATE_FILE}"
    if not path.exists():
        raise ZimeError(f"no task '{task_id}' (expected {location})")
    try:
        task_state = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ZimeError(f"{location} is not valid YAML: {error}") from error

    problem = find_shape_problem(task_state)
    if problem:
        raise ZimeError(f"{location} is malformed: {problem}")
    return task_state


def save_state(root: Path, task_state: dict) -> None:
    """Write the file atomically, with the keys in a stable, readable order."""
    path = state_path(root, task_state["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered_state = {key: task_state[key] for key in _TASK_KEYS}
    ordered_state.update({key: value for key, value in task_state.items() if key not in ordered_state})

    temporary_path = path.with_name(STATE_FILE + ".tmp")
    temporary_path.write_text(dump_yaml(ordered_state), encoding="utf-8", newline="\n")
    temporary_path.replace(path)


def record_event(task_state: dict, event: str) -> None:
    """Append one line to the task's history."""
    timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    task_state["history"].append({"at": timestamp, "event": event})


def find_step(task_state: dict, step_id: int) -> dict:
    for step in task_state["steps"]:
        if step["id"] == step_id:
            return step
    raise ZimeError(f"task '{task_state['id']}' has no step {step_id}")


def review_name(task_state: dict, target: str) -> str:
    """Name of the current (most recent) review for a step id or 'final'."""
    if target == FINAL_TARGET:
        return f"final-round-{max(task_state['final_review']['review_count'] - 1, 0)}"
    if not target.isdigit():
        raise ZimeError(f"review target must be a step number or '{FINAL_TARGET}', got '{target}'")
    step = find_step(task_state, int(target))
    return f"step-{step['id']}-attempt-{max(step['review_count'] - 1, 0)}"


def unfinished_tasks(root: Path) -> list[dict]:
    """States of tasks that are not done. A broken file is reported, not hidden."""
    tasks_folder = root / "docs" / "tasks"
    if not tasks_folder.is_dir():
        return []
    unfinished: list[dict] = []
    for folder in sorted(entry for entry in tasks_folder.iterdir() if (entry / STATE_FILE).exists()):
        try:
            task_state = load_state(root, folder.name)
        except ZimeError as error:
            unfinished.append({"id": folder.name, "error": str(error)})
            continue
        if task_state["status"] != TaskStatus.DONE:
            unfinished.append(task_state)
    return unfinished


# --- shape validation ---------------------------------------------------------
# Each check returns a description of the first problem it finds, or None.


def find_shape_problem(task_state: object) -> str | None:
    if not isinstance(task_state, dict):
        return "the file must be a mapping"
    for find_problem in (_task_problem, _steps_problem, _final_review_problem, _history_problem):
        problem = find_problem(task_state)
        if problem:
            return problem
    return None


def _missing_key(mapping: dict, required_keys: tuple[str, ...]) -> str | None:
    return next((key for key in required_keys if key not in mapping), None)


def _not_allowed(label: str, value: object, allowed: type[StrEnum]) -> str | None:
    allowed_values = tuple(allowed)
    if value in allowed_values:
        return None
    return f"{label} '{value}' is not one of {', '.join(allowed_values)}"


def _is_whole_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _task_problem(task_state: dict) -> str | None:
    missing = _missing_key(task_state, _TASK_KEYS)
    if missing:
        return f"missing key '{missing}'"
    if not isinstance(task_state["stages"], dict):
        return "'stages' must be a mapping"
    return _not_allowed("stage", task_state["stage"], Stage) or _not_allowed("status", task_state["status"], TaskStatus)


def _steps_problem(task_state: dict) -> str | None:
    if not isinstance(task_state["steps"], list):
        return "'steps' must be a list"
    for position, step in enumerate(task_state["steps"], 1):
        problem = _step_problem(position, step)
        if problem:
            return problem
    return None


def _step_problem(position: int, step: object) -> str | None:
    if not isinstance(step, dict):
        return f"step {position} must be a mapping"
    missing = _missing_key(step, _STEP_KEYS)
    if missing:
        return f"step {position} is missing key '{missing}'"
    if not isinstance(step["scope"], list):
        return f"step {step['id']} scope must be a list"
    for counter in _STEP_COUNTERS:
        if not _is_whole_number(step[counter]):
            return f"step {position} '{counter}' must be a whole number"
    return _not_allowed(f"step {step['id']} status", step["status"], StepStatus)


def _final_review_problem(task_state: dict) -> str | None:
    final_review = task_state["final_review"]
    if not isinstance(final_review, dict):
        return "'final_review' must be a mapping"
    missing = _missing_key(final_review, _FINAL_REVIEW_KEYS)
    if missing:
        return f"final_review is missing key '{missing}'"
    return _not_allowed("final_review status", final_review["status"], FinalReviewStatus)


def _history_problem(task_state: dict) -> str | None:
    return None if isinstance(task_state["history"], list) else "'history' must be a list"
