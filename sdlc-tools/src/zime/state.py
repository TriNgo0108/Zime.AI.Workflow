"""The pipeline state file and every legal move on it.

`docs/tasks/<id>/pipeline.yaml` is the only place task state lives. Nothing
else writes it: each function here loads the file, checks the move is legal,
and saves it atomically.
"""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from .config import Config
from .errors import ZimeError
from .gitutil import git, head_commit, is_dirty
from .plan import CHECK_KINDS, PlanStep, parse_ticket_acs, validate_plan

STAGES = ("intake", "research", "plan", "implement", "final-review", "done")
TASK_STATUSES = ("in-progress", "awaiting-approval", "blocked", "done")
STEP_STATUSES = ("pending", "in-progress", "review", "review-pass", "fixing", "blocked")
FINAL_STATUSES = ("pending", "review", "needs-fix", "approved")
VERDICTS = ("approve", "needs-fix")

TASKS_DIR = "docs/tasks"
STATE_FILE = "pipeline.yaml"
_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_KEY_ORDER = (
    "id", "title", "created", "branch", "base_commit", "stage", "status",
    "blocked_reason", "stages", "steps", "final_review", "history",
)


# --- file -------------------------------------------------------------------

def task_dir(root: Path, task_id: str) -> Path:
    return root / "docs" / "tasks" / task_id


def _state_path(root: Path, task_id: str) -> Path:
    return task_dir(root, task_id) / STATE_FILE


def load_state(root: Path, task_id: str) -> dict:
    if not _ID.match(task_id):
        # Also keeps a crafted id such as "../x" from reaching outside docs/tasks/.
        raise ZimeError(f"task id '{task_id}' is invalid: use lowercase letters, digits and hyphens")
    path = _state_path(root, task_id)
    if not path.exists():
        raise ZimeError(f"no task '{task_id}' (expected {TASKS_DIR}/{task_id}/{STATE_FILE})")
    where = f"{TASKS_DIR}/{task_id}/{STATE_FILE}"
    try:
        state = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ZimeError(f"{where} is not valid YAML: {exc}") from exc
    problem = _shape_problem(state)
    if problem:
        raise ZimeError(f"{where} is malformed: {problem}")
    return state


def _shape_problem(state: object) -> str | None:
    if not isinstance(state, dict):
        return "the file must be a mapping"
    for key in _KEY_ORDER:
        if key not in state:
            return f"missing key '{key}'"
    if state["stage"] not in STAGES:
        return f"stage '{state['stage']}' is not one of {', '.join(STAGES)}"
    if state["status"] not in TASK_STATUSES:
        return f"status '{state['status']}' is not one of {', '.join(TASK_STATUSES)}"
    if not isinstance(state["stages"], dict):
        return "'stages' must be a mapping"
    if not isinstance(state["steps"], list):
        return "'steps' must be a list"
    for i, step in enumerate(state["steps"], 1):
        if not isinstance(step, dict):
            return f"step {i} must be a mapping"
        for key in ("id", "name", "scope", "checks", "status", "fix_attempts", "review_count", "commit"):
            if key not in step:
                return f"step {i} is missing key '{key}'"
        if step["status"] not in STEP_STATUSES:
            return f"step {step['id']} status '{step['status']}' is not one of {', '.join(STEP_STATUSES)}"
        if not isinstance(step["scope"], list):
            return f"step {step['id']} scope must be a list"
        for key in ("id", "fix_attempts", "review_count"):
            if not isinstance(step[key], int) or isinstance(step[key], bool):
                return f"step {i} '{key}' must be a whole number"
    final = state["final_review"]
    if not isinstance(final, dict):
        return "'final_review' must be a mapping"
    for key in ("status", "rounds", "review_count", "commit"):
        if key not in final:
            return f"final_review is missing key '{key}'"
    if final["status"] not in FINAL_STATUSES:
        return f"final_review status '{final['status']}' is not one of {', '.join(FINAL_STATUSES)}"
    if not isinstance(state["history"], list):
        return "'history' must be a list"
    return None


def save_state(root: Path, state: dict) -> None:
    path = _state_path(root, state["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = {key: state[key] for key in _KEY_ORDER}
    ordered.update({k: v for k, v in state.items() if k not in ordered})
    tmp = path.with_name(STATE_FILE + ".tmp")
    tmp.write_text(yaml.safe_dump(ordered, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def log(state: dict, event: str) -> None:
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state["history"].append({"at": at, "event": event})


# --- intake through approval ------------------------------------------------

def init_task(root: Path, task_id: str, title: str) -> dict:
    if not _ID.match(task_id):
        raise ZimeError(f"task id '{task_id}' is invalid: use lowercase letters, digits and hyphens")
    if _state_path(root, task_id).exists():
        raise ZimeError(f"task '{task_id}' already exists")
    state = {
        "id": task_id,
        "title": title,
        "created": date.today().isoformat(),
        "branch": None,
        "base_commit": None,
        "stage": "intake",
        "status": "in-progress",
        "blocked_reason": None,
        "stages": {
            "intake": {"status": "in-progress", "output": "ticket.md"},
            "research": {"status": "pending", "output": "research.md"},
            "plan": {"status": "pending", "output": "plan.md", "approved": None},
        },
        "steps": [],
        "final_review": {"status": "pending", "rounds": 0, "review_count": 0, "commit": None},
        "history": [],
    }
    log(state, "task created")
    save_state(root, state)
    return state


def _read_task_file(root: Path, task_id: str, name: str) -> str:
    path = task_dir(root, task_id) / name
    if not path.exists():
        raise ZimeError(f"{TASKS_DIR}/{task_id}/{name} does not exist yet")
    return path.read_text(encoding="utf-8")


def _require_active(state: dict) -> None:
    if state["status"] == "blocked":
        raise ZimeError(
            f"task '{state['id']}' is blocked: {state['blocked_reason']}; "
            f"after the human decides, run: zime unblock {state['id']}"
        )
    if state["status"] == "done":
        raise ZimeError(f"task '{state['id']}' is done")


def stage_done(root: Path, task_id: str, stage: str) -> dict:
    state = load_state(root, task_id)
    _require_active(state)
    if stage not in ("intake", "research", "plan"):
        raise ZimeError(
            f"'{stage}' is not closed with 'stage done'; use it for intake, research or plan "
            f"(implement and final-review move through step and final commands)"
        )
    if state["stage"] != stage:
        raise ZimeError(f"cannot finish {stage}: current stage is {state['stage']}")

    if stage == "intake":
        if not parse_ticket_acs(_read_task_file(root, task_id, "ticket.md")):
            raise ZimeError("ticket.md has no acceptance criteria; add lines like '- AC-1: ...'")
        _advance(state, "intake", "research")
    elif stage == "research":
        _read_task_file(root, task_id, "research.md")
        touched = is_dirty(root, (f"{TASKS_DIR}/{task_id}/",))
        if touched:
            raise ZimeError(
                "research must not change the repository outside the task folder; changed: "
                + ", ".join(touched)
            )
        state["branch"] = git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
        _advance(state, "research", "plan")
    else:
        if state["status"] == "awaiting-approval":
            raise ZimeError(f"the plan is already awaiting approval; run: zime plan approve {task_id}")
        problems = validate_plan(
            _read_task_file(root, task_id, "plan.md"), _read_task_file(root, task_id, "ticket.md")
        )
        if problems:
            raise ZimeError("plan.md is not ready:\n  - " + "\n  - ".join(problems))
        state["stages"]["plan"]["status"] = "done"
        state["status"] = "awaiting-approval"
        log(state, "stage: plan -> awaiting approval")
    save_state(root, state)
    return state


def _advance(state: dict, done: str, new: str) -> None:
    state["stages"][done]["status"] = "done"
    if new in state["stages"]:
        state["stages"][new]["status"] = "in-progress"
    state["stage"] = new
    log(state, f"stage: {done} -> {new}")


def _new_step(step_id: int, name: str, scope: list[str], checks: list[str], covers: list[str]) -> dict:
    return {
        "id": step_id,
        "name": name,
        "scope": list(scope),
        "checks": list(checks),
        "covers": list(covers),
        "status": "pending",
        "fix_attempts": 0,
        "review_count": 0,
        "commit": None,
    }


def approve_plan(root: Path, task_id: str, base_commit: str, steps: list[PlanStep]) -> dict:
    state = load_state(root, task_id)
    if state["stage"] != "plan" or state["status"] != "awaiting-approval":
        raise ZimeError(
            f"only a plan in status awaiting-approval can be approved; "
            f"task is at {state['stage']}/{state['status']}"
        )
    state["stages"]["plan"]["approved"] = date.today().isoformat()
    state["base_commit"] = base_commit
    state["steps"] = [_new_step(s.id, s.name, s.scope, s.checks, s.covers) for s in steps]
    state["stage"] = "implement"
    state["status"] = "in-progress"
    log(state, "plan approved; stage: plan -> implement")
    save_state(root, state)
    return state


# --- steps ------------------------------------------------------------------

def find_step(state: dict, step_id: int) -> dict:
    for step in state["steps"]:
        if step["id"] == step_id:
            return step
    raise ZimeError(f"task '{state['id']}' has no step {step_id}")


def review_name(state: dict, target: str) -> str:
    """Name of the current (most recent) review for a step id or 'final'."""
    if target == "final":
        return f"final-round-{max(state['final_review']['review_count'] - 1, 0)}"
    try:
        step = find_step(state, int(target))
    except ValueError:
        raise ZimeError(f"review target must be a step number or 'final', got '{target}'") from None
    return f"step-{step['id']}-attempt-{max(step['review_count'] - 1, 0)}"


def _require_stage(state: dict, stage: str, action: str) -> None:
    _require_active(state)
    if state["stage"] != stage:
        raise ZimeError(f"cannot {action}: task is in stage {state['stage']}, not {stage}")


def _require_committed(root: Path) -> None:
    dirty = is_dirty(root, (f"{TASKS_DIR}/",))
    if dirty:
        raise ZimeError("commit first; uncommitted changes: " + ", ".join(dirty))


def step_start(root: Path, task_id: str, step_id: int) -> dict:
    state = load_state(root, task_id)
    _require_stage(state, "implement", f"start step {step_id}")
    step = find_step(state, step_id)
    if step["status"] != "pending":
        raise ZimeError(f"step {step_id} is {step['status']}, not pending")
    for earlier in state["steps"]:
        if earlier["id"] == step_id:
            break
        if earlier["status"] != "review-pass":
            raise ZimeError(
                f"step {earlier['id']} is {earlier['status']}; it must be review-pass before step {step_id} starts"
            )
    step["status"] = "in-progress"
    log(state, f"step {step_id}: pending -> in-progress")
    save_state(root, state)
    return state


def step_submit(root: Path, task_id: str, step_id: int) -> dict:
    state = load_state(root, task_id)
    _require_stage(state, "implement", f"submit step {step_id}")
    step = find_step(state, step_id)
    if step["status"] not in ("in-progress", "fixing"):
        raise ZimeError(f"step {step_id} is {step['status']}; only an in-progress or fixing step can be submitted")
    _require_committed(root)
    previous = step["status"]
    step["commit"] = head_commit(root)
    step["review_count"] += 1
    step["status"] = "review"
    log(state, f"step {step_id}: {previous} -> review ({step['commit'][:7]})")
    save_state(root, state)
    return state


def _require_verdict_file(root: Path, task_id: str, name: str) -> None:
    if not (task_dir(root, task_id) / "reviews" / f"{name}.md").exists():
        raise ZimeError(
            f"save the reviewer's verdict to {TASKS_DIR}/{task_id}/reviews/{name}.md before recording it"
        )


def _require_clean_review(root: Path, task_id: str, name: str, commit: str) -> None:
    path = task_dir(root, task_id) / "reviews" / f"{name}.summary.yaml"
    if not path.exists():
        raise ZimeError(
            f"cannot approve: no review run found ({TASKS_DIR}/{task_id}/reviews/{name}.summary.yaml); "
            f"the reviewer must call the review tool first"
        )
    try:
        summary = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ZimeError(f"cannot approve: review summary {name}.summary.yaml is not valid YAML: {exc}") from exc
    if not isinstance(summary, dict) or "commit" not in summary or "blocking" not in summary:
        raise ZimeError(f"cannot approve: review summary {name}.summary.yaml is incomplete")
    if summary["commit"] != commit:
        raise ZimeError(
            f"cannot approve: the review ran on commit {str(summary['commit'])[:7]} "
            f"but the submitted commit is {commit[:7]}; run the review again"
        )
    if summary["blocking"] != 0:
        raise ZimeError(f"cannot approve: the review found {summary['blocking']} blocking item(s)")


def _require_verdict(verdict: str) -> None:
    if verdict not in VERDICTS:
        raise ZimeError(f"verdict must be 'approve' or 'needs-fix', got '{verdict}'")


def step_verdict(root: Path, task_id: str, step_id: int, verdict: str, cfg: Config) -> dict:
    _require_verdict(verdict)
    state = load_state(root, task_id)
    _require_stage(state, "implement", f"record a verdict for step {step_id}")
    step = find_step(state, step_id)
    if step["status"] != "review":
        raise ZimeError(f"step {step_id} is {step['status']}, not in review")
    name = review_name(state, str(step_id))
    _require_verdict_file(root, task_id, name)

    if verdict == "approve":
        _require_clean_review(root, task_id, name, step["commit"])
        step["status"] = "review-pass"
        log(state, f"step {step_id}: review -> review-pass")
    elif step["fix_attempts"] >= cfg.max_fix_attempts:
        step["status"] = "blocked"
        state["status"] = "blocked"
        state["blocked_reason"] = (
            f"step {step_id} still fails review after {step['fix_attempts']} fix attempts (see reviews/{name}.md)"
        )
        log(state, f"step {step_id}: blocked (fix cap {cfg.max_fix_attempts})")
    else:
        step["fix_attempts"] += 1
        step["status"] = "fixing"
        log(state, f"step {step_id}: review -> fixing (attempt {step['fix_attempts']})")
    save_state(root, state)
    return state


def step_add(root: Path, task_id: str, name: str, scope: list[str], checks: list[str]) -> dict:
    state = load_state(root, task_id)
    _require_active(state)
    if state["final_review"]["status"] != "needs-fix":
        raise ZimeError("steps can only be added when the final review said needs-fix")
    if not name.strip():
        raise ZimeError("the step needs a name")
    if not scope:
        raise ZimeError("the step needs a scope: list the files it may change")
    if "static" not in checks or any(c not in CHECK_KINDS for c in checks):
        raise ZimeError(f"checks must include 'static' and use only {list(CHECK_KINDS)}, got {checks}")
    step_id = max((s["id"] for s in state["steps"]), default=0) + 1
    state["steps"].append(_new_step(step_id, name.strip(), scope, checks, []))
    state["stage"] = "implement"
    state["final_review"]["status"] = "pending"
    log(state, f"step {step_id} added after final review round {state['final_review']['rounds']}")
    save_state(root, state)
    return state


# --- final review -----------------------------------------------------------

def final_start(root: Path, task_id: str) -> dict:
    state = load_state(root, task_id)
    _require_stage(state, "implement", "start the final review")
    waiting = [s for s in state["steps"] if s["status"] != "review-pass"]
    if waiting or not state["steps"]:
        detail = ", ".join(f"step {s['id']} is {s['status']}" for s in waiting) or "there are no steps"
        raise ZimeError(f"every step must be review-pass before the final review; {detail}")
    _require_committed(root)
    final = state["final_review"]
    final["commit"] = head_commit(root)
    final["review_count"] += 1
    final["status"] = "review"
    state["stage"] = "final-review"
    log(state, f"stage: implement -> final-review ({final['commit'][:7]})")
    save_state(root, state)
    return state


def final_verdict(root: Path, task_id: str, verdict: str, cfg: Config) -> dict:
    _require_verdict(verdict)
    state = load_state(root, task_id)
    _require_stage(state, "final-review", "record the final verdict")
    final = state["final_review"]
    if final["status"] != "review":
        raise ZimeError(f"the final review is {final['status']}, not in review")
    name = review_name(state, "final")
    _require_verdict_file(root, task_id, name)

    if verdict == "approve":
        _require_clean_review(root, task_id, name, final["commit"])
        final["status"] = "approved"
        state["stage"] = "done"
        state["status"] = "done"
        log(state, "final review approved; task done")
    elif final["rounds"] >= cfg.max_final_rounds:
        state["status"] = "blocked"
        state["blocked_reason"] = (
            f"the final review still fails after {final['rounds']} fix rounds (see reviews/{name}.md)"
        )
        log(state, f"final review: blocked (round cap {cfg.max_final_rounds})")
    else:
        final["rounds"] += 1
        final["status"] = "needs-fix"
        log(state, f"final review: needs-fix (round {final['rounds']})")
    save_state(root, state)
    return state


def unblock(root: Path, task_id: str, reset_attempts: bool) -> dict:
    state = load_state(root, task_id)
    if state["status"] != "blocked":
        raise ZimeError(f"task '{task_id}' is not blocked")
    blocked_steps = [s for s in state["steps"] if s["status"] == "blocked"]
    if blocked_steps:
        for step in blocked_steps:
            step["status"] = "fixing"
            if reset_attempts:
                step["fix_attempts"] = 0
        what = ", ".join(f"step {s['id']} -> fixing" for s in blocked_steps)
    else:
        state["final_review"]["status"] = "needs-fix"
        if reset_attempts:
            state["final_review"]["rounds"] = 0
        what = "final review -> needs-fix"
    state["status"] = "in-progress"
    state["blocked_reason"] = None
    log(state, f"unblocked: {what}" + (" (counter reset)" if reset_attempts else ""))
    save_state(root, state)
    return state


# --- resume -----------------------------------------------------------------

def next_action(state: dict) -> str:
    tid = state["id"]
    stage, status = state["stage"], state["status"]
    if status == "blocked":
        return f"blocked: {state['blocked_reason']}; report to the human; after instruction: zime unblock {tid}"
    if stage == "intake":
        return f"write ticket.md, then: zime stage done {tid} intake"
    if stage == "research":
        return f"dispatch researcher; save research.md; then: zime stage done {tid} research"
    if stage == "plan":
        if status == "awaiting-approval":
            return f"show plan.md to the human; on approval: zime plan approve {tid}"
        return f"dispatch planner; then: zime stage done {tid} plan"
    if stage == "implement":
        for step in state["steps"]:
            n, st = step["id"], step["status"]
            if st == "review-pass":
                continue
            if st == "pending":
                return f"zime step start {tid} {n}; then dispatch implementer: step {n}"
            if st == "in-progress":
                return f"dispatch implementer: step {n}; commit; then: zime step submit {tid} {n}"
            name = review_name(state, str(n))
            if st == "review":
                return (
                    f"dispatch reviewer: step {n}; save verdict to reviews/{name}.md; "
                    f"then: zime step verdict {tid} {n} approve|needs-fix"
                )
            return (
                f"dispatch implementer: step {n}, fix attempt {step['fix_attempts']}, "
                f"verdict reviews/{name}.md; commit; then: zime step submit {tid} {n}"
            )
        return f"zime final start {tid}"
    if stage == "final-review":
        if state["final_review"]["status"] == "needs-fix":
            return f"add fix steps: zime step add {tid} --name ... --scope ..."
        name = review_name(state, "final")
        return (
            f"dispatch reviewer: final; save verdict to reviews/{name}.md; "
            f"then: zime final verdict {tid} approve|needs-fix"
        )
    return "nothing to do"


def unfinished(root: Path) -> list[dict]:
    """States of tasks that are not done. A broken file is reported, not hidden."""
    base = root / "docs" / "tasks"
    if not base.is_dir():
        return []
    out: list[dict] = []
    for folder in sorted(p for p in base.iterdir() if (p / STATE_FILE).exists()):
        try:
            state = load_state(root, folder.name)
        except ZimeError as exc:
            out.append({"id": folder.name, "error": str(exc)})
            continue
        if state["status"] != "done":
            out.append(state)
    return out
