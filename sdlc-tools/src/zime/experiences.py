"""Experiences: short lessons from past tasks.

Reading is by metadata only, capped, so a task receives just the lessons that
match its work. Writing is refused unless a real trigger fired.
"""

import fnmatch
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

import yaml

from zime.check_status import check_completed
from zime.errors import ZimeError
from zime.front_matter import split_front_matter
from zime.state_store import TASKS_DIR, load_state, task_dir

EXPERIENCES_DIR = "docs/experiences"
EXPERIENCE_DOCUMENT = "an experience"
SECTIONS = ("Situation", "What happened", "Lesson", "Apply when")
BLOCKED_EVENT_MARKER = "blocked ("

_LIST_FIELDS = ("languages", "tools", "paths", "rules", "keywords")
_REQUIRED_FIELDS = ("slug", "created", "task", "trigger", "stage", *_LIST_FIELDS, "evidence")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_SECTION_HEADING = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
# How much each kind of overlap counts when ranking matches: the more specific, the more.
_MATCH_WEIGHTS = {"rules": 4, "tools": 3, "paths": 2, "languages": 1, "keywords": 1}


class Trigger(StrEnum):
    """Why an experience was worth writing."""

    SURPRISE = "surprise"
    REPEATED_FAILURE = "repeated-failure"
    TOOL = "tool"


class ExperienceStage(StrEnum):
    """The stage of later tasks in which a lesson should be applied."""

    RESEARCH = "research"
    PLAN = "plan"
    IMPLEMENT = "implement"
    REVIEW = "review"


@dataclass
class Experience:
    slug: str
    created: str
    task: str
    trigger: str
    stage: str
    languages: list[str]
    tools: list[str]
    paths: list[str]
    rules: list[str]
    keywords: list[str]
    evidence: str
    sections: dict[str, str]


@dataclass(frozen=True)
class ExperienceQuery:
    """What a task is working on, used to find the experiences that match it."""

    stages: tuple[str, ...]
    languages: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    keywords: tuple[str, ...] = field(default=())


class SearchResult(NamedTuple):
    matches: list[Experience]
    malformed_files: list[str]


# --- format -------------------------------------------------------------------


def parse_experience(text: str) -> Experience:
    """Read an entry, refusing one that does not follow the fixed format."""
    document = split_front_matter(text, EXPERIENCE_DOCUMENT)
    metadata = document.metadata
    problem = _find_metadata_problem(metadata)
    if problem:
        raise ZimeError(problem)
    sections = _read_sections(document.body)
    return Experience(
        slug=str(metadata["slug"]),
        created=str(metadata["created"]),
        task=str(metadata["task"]),
        trigger=metadata["trigger"],
        stage=metadata["stage"],
        languages=_text_list(metadata["languages"]),
        tools=_text_list(metadata["tools"]),
        paths=_text_list(metadata["paths"]),
        rules=_text_list(metadata["rules"]),
        keywords=_text_list(metadata["keywords"]),
        evidence=str(metadata["evidence"]).strip(),
        sections=sections,
    )


def _find_metadata_problem(metadata: dict) -> str | None:
    """The first thing wrong with an entry's metadata, or None."""
    missing_field = next((name for name in _REQUIRED_FIELDS if name not in metadata), None)
    if missing_field:
        return f"experience metadata is missing '{missing_field}'"

    not_a_list = next((name for name in _LIST_FIELDS if not isinstance(metadata[name], list)), None)
    # Each pair is (the rule holds, what to say when it does not).
    rules = (
        (
            bool(_SLUG.match(str(metadata["slug"]))),
            f"slug '{metadata['slug']}' is invalid: use lowercase letters, digits and hyphens",
        ),
        (metadata["trigger"] in tuple(Trigger), _not_one_of("trigger", metadata["trigger"], Trigger)),
        (metadata["stage"] in tuple(ExperienceStage), _not_one_of("stage", metadata["stage"], ExperienceStage)),
        (not_a_list is None, f"experience metadata '{not_a_list}' must be a list (use [] for none)"),
        (
            bool(str(metadata["evidence"] or "").strip()),
            "experience metadata 'evidence' must name a file in the task folder",
        ),
    )
    return next((problem for rule_holds, problem in rules if not rule_holds), None)


def _not_one_of(field_name: str, value: object, allowed: type[StrEnum]) -> str:
    return f"{field_name} '{value}' is not one of {', '.join(allowed)}"


def _read_sections(body: str) -> dict[str, str]:
    headings = list(_SECTION_HEADING.finditer(body))
    found_sections = [heading.group(1) for heading in headings]
    if found_sections != list(SECTIONS):
        expected = ", ".join(f"'## {section}'" for section in SECTIONS)
        raise ZimeError(
            f"the experience body must have exactly these sections in order: {expected}; found: {found_sections}"
        )
    sections: dict[str, str] = {}
    for index, heading in enumerate(headings):
        section_end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        content = body[heading.end() : section_end].strip()
        if not content:
            raise ZimeError(f"section '## {heading.group(1)}' is empty")
        sections[heading.group(1)] = content
    return sections


def _text_list(values: list) -> list[str]:
    return [str(value) for value in values]


def render_match(experience: Experience) -> str:
    """What a dispatch carries: the lesson and when it applies, nothing else."""
    return (
        f"### {experience.slug}\n\n"
        f"## Lesson\n{experience.sections['Lesson']}\n\n"
        f"## Apply when\n{experience.sections['Apply when']}\n"
    )


# --- search -------------------------------------------------------------------


def search(root: Path, query: ExperienceQuery, limit: int) -> SearchResult:
    """Entries whose stage matches and that overlap the query, best first, at most `limit`."""
    experiences_folder = root / "docs" / "experiences"
    if not experiences_folder.is_dir():
        return SearchResult([], [])

    scored_matches: list[tuple[int, Experience]] = []
    malformed_files: list[str] = []
    for entry_path in sorted(experiences_folder.glob("*.md")):
        experience = _load_entry(entry_path)
        if experience is None:
            malformed_files.append(entry_path.name)
            continue
        score = _match_score(experience, query)
        if experience.stage in query.stages and score > 0:
            scored_matches.append((score, experience))

    # Best score first; among equals the newest; the slug keeps the order stable.
    scored_matches.sort(key=lambda scored: scored[1].slug)
    scored_matches.sort(key=lambda scored: scored[1].created, reverse=True)
    scored_matches.sort(key=lambda scored: scored[0], reverse=True)
    best_matches = [experience for _, experience in scored_matches[: max(limit, 0)]]
    return SearchResult(best_matches, malformed_files)


def _load_entry(entry_path: Path) -> Experience | None:
    """The entry, or None when the file is unreadable or malformed."""
    try:
        return parse_experience(entry_path.read_text(encoding="utf-8"))
    except (ZimeError, OSError, UnicodeDecodeError):
        return None


def _match_score(experience: Experience, query: ExperienceQuery) -> int:
    overlaps = {
        "rules": bool(set(experience.rules) & set(query.rules)),
        "tools": _share_a_value(experience.tools, query.tools),
        "paths": any(fnmatch.fnmatchcase(path, glob) for path in query.paths for glob in experience.paths),
        "languages": _share_a_value(experience.languages, query.languages),
        "keywords": _share_a_value(experience.keywords, query.keywords),
    }
    return sum(_MATCH_WEIGHTS[dimension] for dimension, overlapped in overlaps.items() if overlapped)


def _share_a_value(entry_values: list[str], query_values: tuple[str, ...]) -> bool:
    return bool({value.casefold() for value in entry_values} & {value.casefold() for value in query_values})


# --- add ----------------------------------------------------------------------


def add(root: Path, task_id: str, source: Path, update: bool = False) -> Path:
    """Store a drafted entry, if its format is right and its trigger really fired."""
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as error:
        raise ZimeError(f"cannot read {source}: {error}") from error
    experience = parse_experience(text)
    load_state(root, task_id)  # the task must exist
    if experience.task != task_id:
        raise ZimeError(f"the entry says task '{experience.task}' but it is being added for '{task_id}'")

    task_folder = task_dir(root, task_id).resolve()
    evidence_path = (root / experience.evidence).resolve()
    if task_folder not in evidence_path.parents or not evidence_path.is_file():
        raise ZimeError(f"evidence '{experience.evidence}' must be an existing file inside {TASKS_DIR}/{task_id}/")

    missing_trigger_evidence = _TRIGGER_CHECKS[experience.trigger](root, task_id)
    if missing_trigger_evidence:
        raise ZimeError(missing_trigger_evidence)

    entry_path = root / "docs" / "experiences" / f"{experience.slug}.md"
    if entry_path.exists() and not update:
        raise ZimeError(
            f"{EXPERIENCES_DIR}/{experience.slug}.md already exists; refine it with --update or choose another slug"
        )
    entry_path.parent.mkdir(parents=True, exist_ok=True)
    entry_path.write_text(text, encoding="utf-8", newline="\n")
    return entry_path


# One check per trigger. Each returns why the trigger did not fire, or None when it did.


def _surprise_fired(root: Path, task_id: str) -> str | None:  # noqa: ARG001 - the evidence file is the proof
    return None


def _repeated_failure_fired(root: Path, task_id: str) -> str | None:
    history = load_state(root, task_id)["history"]
    if any(BLOCKED_EVENT_MARKER in str(entry.get("event", "")) for entry in history):
        return None
    return (
        f"trigger '{Trigger.REPEATED_FAILURE}' needs a blocked event in the task history; "
        "this task never reached a fix cap"
    )


def _tool_problem_fired(root: Path, task_id: str) -> str | None:
    for summary_path in sorted((task_dir(root, task_id) / "reviews").glob("*.summary.yaml")):
        if _has_check_that_did_not_run(summary_path):
            return None
    return (
        f"trigger '{Trigger.TOOL}' needs a review run where a check could not run "
        "(tool-missing, timeout, not-configured or tool-failure); none found for this task. "
        f"If a tool's output was misleading, record it as a '{Trigger.SURPRISE}' instead."
    )


def _has_check_that_did_not_run(summary_path: Path) -> bool:
    try:
        summary = yaml.safe_load(summary_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return False
    checks = summary.get("checks", []) if isinstance(summary, dict) else []
    return any(isinstance(check, dict) and not check_completed(check.get("status", "")) for check in checks)


_TRIGGER_CHECKS: dict[str, Callable[[Path, str], str | None]] = {
    Trigger.SURPRISE: _surprise_fired,
    Trigger.REPEATED_FAILURE: _repeated_failure_fired,
    Trigger.TOOL: _tool_problem_fired,
}
