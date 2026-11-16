from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

import yaml

from .errors import ZimeError

CHECK_KINDS = ("static", "tests")
_AC_LINE = re.compile(r"^- (AC-\d+):", re.MULTILINE)
_STEP_HEADING = re.compile(r"^#{1,6}\s*Step\s+(\d+)\b.*$", re.MULTILINE)


@dataclass
class PlanStep:
    id: int
    name: str
    scope: list[str]
    checks: list[str] = field(default_factory=lambda: list(CHECK_KINDS))
    covers: list[str] = field(default_factory=list)


def parse_ticket_acs(ticket_text: str) -> list[str]:
    return _AC_LINE.findall(ticket_text)


def _split(plan_text: str) -> tuple[dict, str]:
    lines = plan_text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ZimeError("plan.md must start with YAML front matter between two '---' lines")
    try:
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        raise ZimeError("plan.md front matter is not closed with a '---' line") from None
    try:
        meta = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise ZimeError(f"plan.md front matter is not valid YAML: {exc}") from exc
    if not isinstance(meta, dict):
        raise ZimeError("plan.md front matter must be a mapping with a 'steps' list")
    return meta, "\n".join(lines[end + 1 :])


def _str_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v) for v in value]


def parse_plan(plan_text: str) -> list[PlanStep]:
    """Read the steps from the front matter. Missing fields become empty; validate_plan reports them."""
    meta, _ = _split(plan_text)
    raw_steps = meta.get("steps")
    if not isinstance(raw_steps, list):
        raise ZimeError("plan.md front matter must have a 'steps' list")
    steps: list[PlanStep] = []
    for raw in raw_steps:
        if not isinstance(raw, dict):
            raise ZimeError("plan.md front matter: every step must be a mapping")
        step_id = raw.get("id")
        steps.append(
            PlanStep(
                id=step_id if isinstance(step_id, int) and not isinstance(step_id, bool) else 0,
                name=str(raw.get("name") or "").strip(),
                scope=_str_list(raw.get("scope")),
                checks=_str_list(raw["checks"]) if "checks" in raw else list(CHECK_KINDS),
                covers=_str_list(raw.get("covers")),
            )
        )
    return steps


def _sections(body: str) -> dict[int, str]:
    matches = list(_STEP_HEADING.finditer(body))
    sections: dict[int, str] = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        sections.setdefault(int(match.group(1)), body[match.end() : end])
    return sections


def validate_plan(plan_text: str, ticket_text: str) -> list[str]:
    """Human-readable problems. An empty list means the plan is valid."""
    steps = parse_plan(plan_text)
    _, body = _split(plan_text)
    problems: list[str] = []
    if not steps:
        return ["plan has no steps"]

    ids = [s.id for s in steps]
    if ids != list(range(1, len(steps) + 1)):
        problems.append(f"step ids must be 1..{len(steps)} in order, got {ids}")

    sections = _sections(body)
    acs = parse_ticket_acs(ticket_text)
    covered: set[str] = set()
    for position, step in enumerate(steps, 1):
        label = f"step {step.id or position}"
        if not step.name:
            problems.append(f"{label}: name is missing")
        if not step.scope:
            problems.append(f"{label}: scope is empty; list the files this step may change")
        unknown = [c for c in step.checks if c not in CHECK_KINDS]
        if unknown:
            problems.append(f"{label}: unknown checks {unknown}; allowed: {list(CHECK_KINDS)}")
        if "static" not in step.checks:
            problems.append(f"{label}: checks must include 'static'")
        for ac in step.covers:
            if ac in acs:
                covered.add(ac)
            else:
                problems.append(f"{label}: covers {ac}, which is not in the ticket")

        section = sections.get(step.id)
        if section is None:
            problems.append(f"{label}: no '## Step {step.id}' section in the plan body")
            continue
        if "Done when:" not in section:
            problems.append(f"{label}: section 'Step {step.id}' has no 'Done when:' line")
        if "tests" not in step.checks and "No tests because:" not in section:
            problems.append(
                f"{label}: checks omit 'tests', so section 'Step {step.id}' needs a 'No tests because:' line"
            )

    for ac in acs:
        if ac not in covered:
            problems.append(f"{ac} is not covered by any step")
    return problems


def scope_matches(path: str, scope: list[str]) -> bool:
    return any(path == entry or fnmatch.fnmatchcase(path, entry) for entry in scope)
