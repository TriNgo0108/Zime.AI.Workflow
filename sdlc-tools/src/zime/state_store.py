"""Reading and writing `docs/tasks/<id>/pipeline.yaml`, the only place task state lives.

This module knows the file's shape. The legal moves on it are in `zime.state`.
"""

import re
from datetime import UTC, datetime
from pathlib import Path

import yaml

from zime.errors import ZimeError

STAGES = ("intake", "research", "plan", "implement", "final-review", "done")
TASK_STATUSES = ("in-progress", "awaiting-approval", "blocked", "done")
STEP_STATUSES = ("pending", "in-progress", "review", "review-pass", "fixing", "blocked")
FINAL_STATUSES = ("pending", "review", "needs-fix", "approved")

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
    temporary_path.write_text(
        yaml.safe_dump(ordered_state, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )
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
        if task_state["status"] != "done":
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


def _not_allowed(label: str, value: object, allowed: tuple[str, ...]) -> str | None:
    if value in allowed:
        return None
    return f"{label} '{value}' is not one of {', '.join(allowed)}"


def _is_whole_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _task_problem(task_state: dict) -> str | None:
    missing = _missing_key(task_state, _TASK_KEYS)
    if missing:
        return f"missing key '{missing}'"
    if not isinstance(task_state["stages"], dict):
        return "'stages' must be a mapping"
    return _not_allowed("stage", task_state["stage"], STAGES) or _not_allowed(
        "status", task_state["status"], TASK_STATUSES
    )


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
    return _not_allowed(f"step {step['id']} status", step["status"], STEP_STATUSES)


def _final_review_problem(task_state: dict) -> str | None:
    final_review = task_state["final_review"]
    if not isinstance(final_review, dict):
        return "'final_review' must be a mapping"
    missing = _missing_key(final_review, _FINAL_REVIEW_KEYS)
    if missing:
        return f"final_review is missing key '{missing}'"
    return _not_allowed("final_review status", final_review["status"], FINAL_STATUSES)


def _history_problem(task_state: dict) -> str | None:
    return None if isinstance(task_state["history"], list) else "'history' must be a list"
