"""Experiences: short lessons from past tasks.

Reading is by metadata only, capped, so a task receives just the lessons that
match its work. Writing is refused unless a real trigger fired.
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from .errors import ZimeError
from .sarif import RAN
from .state import TASKS_DIR, load_state, task_dir

EXPERIENCES_DIR = "docs/experiences"
TRIGGERS = ("surprise", "repeated-failure", "tool")
EXP_STAGES = ("research", "plan", "implement", "review")
SECTIONS = ("Situation", "What happened", "Lesson", "Apply when")
_LIST_KEYS = ("languages", "tools", "paths", "rules", "keywords")
_REQUIRED = ("slug", "created", "task", "trigger", "stage", *_LIST_KEYS, "evidence")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_HEADING = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
_WEIGHTS = {"rules": 4, "tools": 3, "paths": 2, "languages": 1, "keywords": 1}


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


def parse_experience(text: str) -> Experience:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ZimeError("an experience must start with YAML metadata between two '---' lines")
    try:
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        raise ZimeError("the experience metadata is not closed with a '---' line") from None
    try:
        meta = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise ZimeError(f"the experience metadata is not valid YAML: {exc}") from exc
    if not isinstance(meta, dict):
        raise ZimeError("the experience metadata must be a mapping")

    for key in _REQUIRED:
        if key not in meta:
            raise ZimeError(f"experience metadata is missing '{key}'")
    slug = str(meta["slug"])
    if not _SLUG.match(slug):
        raise ZimeError(f"slug '{slug}' is invalid: use lowercase letters, digits and hyphens")
    if meta["trigger"] not in TRIGGERS:
        raise ZimeError(f"trigger '{meta['trigger']}' is not one of {', '.join(TRIGGERS)}")
    if meta["stage"] not in EXP_STAGES:
        raise ZimeError(f"stage '{meta['stage']}' is not one of {', '.join(EXP_STAGES)}")
    for key in _LIST_KEYS:
        if not isinstance(meta[key], list):
            raise ZimeError(f"experience metadata '{key}' must be a list (use [] for none)")
    if not str(meta["evidence"] or "").strip():
        raise ZimeError("experience metadata 'evidence' must name a file in the task folder")

    body = "\n".join(lines[end + 1 :])
    headings = list(_HEADING.finditer(body))
    found = [m.group(1) for m in headings]
    if found != list(SECTIONS):
        raise ZimeError(
            "the experience body must have exactly these sections in order: "
            + ", ".join(f"'## {s}'" for s in SECTIONS)
            + f"; found: {found}"
        )
    sections: dict[str, str] = {}
    for i, match in enumerate(headings):
        stop = headings[i + 1].start() if i + 1 < len(headings) else len(body)
        content = body[match.end() : stop].strip()
        if not content:
            raise ZimeError(f"section '## {match.group(1)}' is empty")
        sections[match.group(1)] = content

    return Experience(
        slug=slug,
        created=str(meta["created"]),
        task=str(meta["task"]),
        trigger=meta["trigger"],
        stage=meta["stage"],
        languages=[str(v) for v in meta["languages"]],
        tools=[str(v) for v in meta["tools"]],
        paths=[str(v) for v in meta["paths"]],
        rules=[str(v) for v in meta["rules"]],
        keywords=[str(v) for v in meta["keywords"]],
        evidence=str(meta["evidence"]).strip(),
        sections=sections,
    )


def _overlap(mine: list[str], query: list[str]) -> bool:
    return bool({v.casefold() for v in mine} & {v.casefold() for v in query})


def _score(e: Experience, languages, tools, paths, rules, keywords) -> int:
    hits = {
        "rules": bool(set(e.rules) & set(rules)),
        "tools": _overlap(e.tools, tools),
        "paths": any(fnmatch.fnmatchcase(path, glob) for path in paths for glob in e.paths),
        "languages": _overlap(e.languages, languages),
        "keywords": _overlap(e.keywords, keywords),
    }
    return sum(_WEIGHTS[name] for name, hit in hits.items() if hit)


def search(
    root: Path,
    stages: list[str],
    languages: list[str],
    tools: list[str],
    paths: list[str],
    rules: list[str],
    keywords: list[str],
    limit: int,
) -> tuple[list[Experience], list[str]]:
    """Entries whose stage matches and that overlap the query on at least one
    dimension, best first, at most `limit`. Also returns malformed file names."""
    folder = root / "docs" / "experiences"
    if not folder.is_dir():
        return [], []
    scored: list[tuple[int, Experience]] = []
    skipped: list[str] = []
    for path in sorted(folder.glob("*.md")):
        try:
            entry = parse_experience(path.read_text(encoding="utf-8"))
        except (ZimeError, OSError, UnicodeDecodeError):
            skipped.append(path.name)
            continue
        if entry.stage not in stages:
            continue
        score = _score(entry, languages, tools, paths, rules, keywords)
        if score > 0:
            scored.append((score, entry))
    # newest first among equals, then slug for a stable order
    scored.sort(key=lambda pair: pair[1].slug)
    scored.sort(key=lambda pair: pair[1].created, reverse=True)
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [entry for _, entry in scored[: max(limit, 0)]], skipped


def render_match(e: Experience) -> str:
    """What a dispatch carries: the lesson and when it applies, nothing else."""
    return f"### {e.slug}\n\n## Lesson\n{e.sections['Lesson']}\n\n## Apply when\n{e.sections['Apply when']}\n"


def _trigger_fired(root: Path, task_id: str, trigger: str) -> None:
    if trigger == "repeated-failure":
        history = load_state(root, task_id)["history"]
        if not any("blocked (" in str(item.get("event", "")) for item in history):
            raise ZimeError(
                "trigger 'repeated-failure' needs a blocked event in the task history; "
                "this task never reached a fix cap"
            )
    elif trigger == "tool":
        for path in sorted((task_dir(root, task_id) / "reviews").glob("*.summary.yaml")):
            try:
                summary = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                continue
            if any(check.get("status") not in RAN for check in summary.get("checks", []) if isinstance(check, dict)):
                return
        raise ZimeError(
            "trigger 'tool' needs a review run where a check could not run "
            "(tool-missing, timeout, not-configured or tool-failure); none found for this task. "
            "If a tool's output was misleading, record it as a 'surprise' instead."
        )


def add(root: Path, task_id: str, source: Path, update: bool = False) -> Path:
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise ZimeError(f"cannot read {source}: {exc}") from exc
    entry = parse_experience(text)
    load_state(root, task_id)  # the task must exist
    if entry.task != task_id:
        raise ZimeError(f"the entry says task '{entry.task}' but it is being added for '{task_id}'")

    folder = task_dir(root, task_id).resolve()
    evidence = (root / entry.evidence).resolve()
    if folder not in evidence.parents or not evidence.is_file():
        raise ZimeError(
            f"evidence '{entry.evidence}' must be an existing file inside {TASKS_DIR}/{task_id}/"
        )
    _trigger_fired(root, task_id, entry.trigger)

    target = root / "docs" / "experiences" / f"{entry.slug}.md"
    if target.exists() and not update:
        raise ZimeError(
            f"{EXPERIENCES_DIR}/{entry.slug}.md already exists; refine it with --update or choose another slug"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    return target
