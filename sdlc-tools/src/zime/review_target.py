"""What a review looks at: one step, or the whole task.

`select_review_target` picks the strategy from the target text; each strategy
reads the commit range, scope and checks for its kind of review from the
task state.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from zime.errors import ZimeError
from zime.plan import CheckKind
from zime.state_store import FINAL_TARGET, FinalReviewStatus, StepStatus, find_step, review_name


@dataclass(frozen=True)
class ReviewSubject:
    """The commit range, scope and checks of one review."""

    target: str
    name: str
    commit: str
    base_commit: str
    scope: tuple[str, ...]
    check_kinds: frozenset[str]


class ReviewTarget(ABC):
    @abstractmethod
    def describe(self, task_state: dict) -> ReviewSubject:
        """The subject of this review, or a refusal when it is not ready for review."""


class StepTarget(ReviewTarget):
    """G1: one step, from the previous step's commit to the submitted commit."""

    def __init__(self, step_id: int) -> None:
        self.step_id = step_id

    def describe(self, task_state: dict) -> ReviewSubject:
        step = find_step(task_state, self.step_id)
        if step["status"] != StepStatus.REVIEW:
            raise ZimeError(f"step {step['id']} is {step['status']}, not in review; submit it first")
        return ReviewSubject(
            target=str(self.step_id),
            name=review_name(task_state, str(self.step_id)),
            commit=step["commit"],
            base_commit=self._previous_commit(task_state),
            scope=tuple(step["scope"]),
            check_kinds=frozenset(step["checks"]),
        )

    def _previous_commit(self, task_state: dict) -> str:
        """The commit of the nearest earlier step, or where the task started."""
        previous_commit = task_state["base_commit"]
        for step in task_state["steps"]:
            if step["id"] == self.step_id:
                break
            if step["commit"]:
                previous_commit = step["commit"]
        return previous_commit


class FinalTarget(ReviewTarget):
    """G2: the whole task, from where it started, with every check."""

    def describe(self, task_state: dict) -> ReviewSubject:
        final_review = task_state["final_review"]
        if final_review["status"] != FinalReviewStatus.REVIEW:
            raise ZimeError(
                f"the final review is {final_review['status']}, not in review; run: zime final start {task_state['id']}"
            )
        return ReviewSubject(
            target=FINAL_TARGET,
            name=review_name(task_state, FINAL_TARGET),
            commit=final_review["commit"],
            base_commit=task_state["base_commit"],
            scope=tuple(entry for step in task_state["steps"] for entry in step["scope"]),
            check_kinds=frozenset(CheckKind),
        )


def select_review_target(target: str) -> ReviewTarget:
    if target == FINAL_TARGET:
        return FinalTarget()
    if target.isdigit():
        return StepTarget(int(target))
    raise ZimeError(f"review target must be a step number or '{FINAL_TARGET}', got '{target}'")
