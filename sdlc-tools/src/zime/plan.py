"""Reading and validating `ticket.md` and `plan.md`."""

import fnmatch
import re
from dataclasses import dataclass, field
from enum import StrEnum

from zime.errors import ZimeError
from zime.front_matter import split_front_matter

PLAN_DOCUMENT = "plan.md"
DONE_WHEN_MARKER = "Done when:"
NO_TESTS_MARKER = "No tests because:"

_ACCEPTANCE_CRITERION_LINE = re.compile(r"^- (AC-\d+):", re.MULTILINE)
_STEP_HEADING = re.compile(r"^#{1,6}\s*Step\s+(\d+)\b.*$", re.MULTILINE)


class CheckKind(StrEnum):
    """The two groups of checks a step can ask its review to run."""

    STATIC = "static"
    TESTS = "tests"


@dataclass
class PlanStep:
    id: int
    name: str
    scope: list[str]
    checks: list[str] = field(default_factory=lambda: list(CheckKind))
    covers: list[str] = field(default_factory=list)


def parse_ticket_acs(ticket_text: str) -> list[str]:
    """Acceptance criterion ids, from lines such as '- AC-1: ...'."""
    return _ACCEPTANCE_CRITERION_LINE.findall(ticket_text)


def parse_plan(plan_text: str) -> list[PlanStep]:
    """Read the steps from the front matter.

    Missing fields become empty values; `validate_plan` reports them.
    """
    raw_steps = split_front_matter(plan_text, PLAN_DOCUMENT).metadata.get("steps")
    if not isinstance(raw_steps, list) or not all(isinstance(raw_step, dict) for raw_step in raw_steps):
        raise ZimeError(f"{PLAN_DOCUMENT} front matter must have a 'steps' list of mappings")
    return [_to_plan_step(raw_step) for raw_step in raw_steps]


def validate_plan(plan_text: str, ticket_text: str) -> list[str]:
    """Human-readable problems. An empty list means the plan is valid."""
    steps = parse_plan(plan_text)
    if not steps:
        return ["plan has no steps"]

    problems: list[str] = []
    step_ids = [step.id for step in steps]
    expected_ids = list(range(1, len(steps) + 1))
    if step_ids != expected_ids:
        problems.append(f"step ids must be 1..{len(steps)} in order, got {step_ids}")

    ticket_criteria = parse_ticket_acs(ticket_text)
    step_sections = _step_sections(split_front_matter(plan_text, PLAN_DOCUMENT).body)
    for position, step in enumerate(steps, 1):
        label = f"step {step.id or position}"
        problems += _field_problems(step, label)
        problems += _coverage_problems(step, label, ticket_criteria)
        problems += _section_problems(step, label, step_sections.get(step.id))

    covered_criteria = {criterion for step in steps for criterion in step.covers}
    problems += [
        f"{criterion} is not covered by any step" for criterion in ticket_criteria if criterion not in covered_criteria
    ]
    return problems


def scope_matches(path: str, scope: list[str]) -> bool:
    """True when the path is one of the scope entries or matches one as a glob."""
    return any(path == entry or fnmatch.fnmatchcase(path, entry) for entry in scope)


def _to_plan_step(raw_step: dict) -> PlanStep:
    step_id = raw_step.get("id")
    is_whole_number = isinstance(step_id, int) and not isinstance(step_id, bool)
    return PlanStep(
        id=step_id if is_whole_number else 0,
        name=str(raw_step.get("name") or "").strip(),
        scope=_text_list(raw_step.get("scope")),
        checks=_text_list(raw_step["checks"]) if "checks" in raw_step else list(CheckKind),
        covers=_text_list(raw_step.get("covers")),
    )


def _text_list(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def _step_sections(plan_body: str) -> dict[int, str]:
    """The text under each '## Step <id>' heading, up to the next step heading."""
    headings = list(_STEP_HEADING.finditer(plan_body))
    sections: dict[int, str] = {}
    for index, heading in enumerate(headings):
        section_end = headings[index + 1].start() if index + 1 < len(headings) else len(plan_body)
        sections.setdefault(int(heading.group(1)), plan_body[heading.end() : section_end])
    return sections


def _field_problems(step: PlanStep, label: str) -> list[str]:
    problems = []
    if not step.name:
        problems.append(f"{label}: name is missing")
    if not step.scope:
        problems.append(f"{label}: scope is empty; list the files this step may change")
    unknown_checks = [check for check in step.checks if check not in tuple(CheckKind)]
    if unknown_checks:
        problems.append(f"{label}: unknown checks {unknown_checks}; allowed: {', '.join(CheckKind)}")
    if CheckKind.STATIC not in step.checks:
        problems.append(f"{label}: checks must include '{CheckKind.STATIC}'")
    return problems


def _coverage_problems(step: PlanStep, label: str, ticket_criteria: list[str]) -> list[str]:
    return [
        f"{label}: covers {criterion}, which is not in the ticket"
        for criterion in step.covers
        if criterion not in ticket_criteria
    ]


def _section_problems(step: PlanStep, label: str, section: str | None) -> list[str]:
    if section is None:
        return [f"{label}: no '## Step {step.id}' section in the plan body"]
    problems = []
    if DONE_WHEN_MARKER not in section:
        problems.append(f"{label}: section 'Step {step.id}' has no '{DONE_WHEN_MARKER}' line")
    if CheckKind.TESTS not in step.checks and NO_TESTS_MARKER not in section:
        problems.append(
            f"{label}: checks omit '{CheckKind.TESTS}', so section 'Step {step.id}' needs a '{NO_TESTS_MARKER}' line"
        )
    return problems
