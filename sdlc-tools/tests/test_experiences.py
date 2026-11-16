import pytest

from conftest import write
from helpers import T, at_intake, fake_review
from zime.errors import ZimeError
from zime.experiences import ExperienceQuery, add, parse_experience, render_match, search
from zime.state_store import load_state, record_event, save_state

ENTRY = """---
slug: pyright-needs-venv
created: 2026-11-16
task: t1
trigger: tool
stage: review
languages: [python]
tools: [pyright]
paths: ["src/export/**"]
rules: [reportMissingImports]
keywords: [venv, import]
evidence: docs/tasks/t1/reviews/step-1-attempt-0.md
---
## Situation
Pyright ran outside the virtual environment.

## What happened
Every third-party import was reported missing.

## Lesson
Point pyright at the project's virtual environment.

## Apply when
Pyright reports many missing imports at once.
"""


def entry(**changes) -> str:
    text = ENTRY
    for key, value in changes.items():
        line = next(entry_line for entry_line in ENTRY.splitlines() if entry_line.startswith(f"{key}:"))
        text = text.replace(line, f"{key}: {value}")
    return text


def store(repo, text):
    slug = parse_experience(text).slug
    write(repo, f"docs/experiences/{slug}.md", text)


def find(repo, stages=("review",), languages=(), tools=(), paths=(), rules=(), keywords=(), limit=3):
    query = ExperienceQuery(tuple(stages), tuple(languages), tuple(tools), tuple(paths), tuple(rules), tuple(keywords))
    result = search(repo, query, limit)
    return [experience.slug for experience in result.matches], result.malformed_files


# --- format -----------------------------------------------------------------


def test_parse_valid():
    e = parse_experience(ENTRY)
    assert e.slug == "pyright-needs-venv" and e.created == "2026-11-16" and e.tools == ["pyright"]
    assert e.sections["Lesson"] == "Point pyright at the project's virtual environment."


@pytest.mark.parametrize(
    "text,match",
    [
        (entry(trigger="mood"), "trigger"),
        (entry(stage="deploy"), "stage"),
        (entry(slug="Bad Slug"), "slug"),
        (entry(tools="pyright"), "tools"),
        (ENTRY.replace("stage: review\n", ""), "stage"),
        (ENTRY.replace("## Lesson", "## Moral"), "Lesson"),
        (ENTRY.replace("## Situation\nPyright ran outside the virtual environment.\n\n", ""), "Situation"),
        (ENTRY.replace("Point pyright at the project's virtual environment.\n", ""), "Lesson"),
        (ENTRY + "\n## Extra\nmore\n", "Extra"),
        ("no metadata", "---"),
    ],
)
def test_parse_rejects(text, match):
    with pytest.raises(ZimeError, match=match):
        parse_experience(text)


def test_render_match_has_lesson_only():
    out = render_match(parse_experience(ENTRY))
    assert "pyright-needs-venv" in out and "## Lesson" in out and "## Apply when" in out
    assert "## Situation" not in out and "Every third-party import" not in out


# --- search -----------------------------------------------------------------


def test_search_with_no_folder(repo):
    assert find(repo, languages=["python"]) == ([], [])


def test_search_requires_stage_match(repo):
    store(repo, ENTRY)
    assert find(repo, stages=["plan"], languages=["python"])[0] == []


def test_search_requires_overlap(repo):
    store(repo, ENTRY)
    assert find(repo, languages=["typescript"], tools=["eslint"])[0] == []


def test_search_matches_each_dimension(repo):
    store(repo, ENTRY)
    for query in (
        {"languages": ["Python"]},
        {"tools": ["pyright"]},
        {"paths": ["src/export/csv.py"]},
        {"rules": ["reportMissingImports"]},
        {"keywords": ["venv"]},
    ):
        assert find(repo, **query)[0] == ["pyright-needs-venv"], query


def test_search_path_outside_glob_does_not_match(repo):
    store(repo, ENTRY)
    assert find(repo, paths=["src/import/csv.py"])[0] == []


def test_search_ranks_rule_over_language_and_caps(repo):
    store(repo, ENTRY)
    store(repo, entry(slug="aaa-general-python", rules="[]", tools="[]", paths="[]", keywords="[]"))
    store(
        repo, entry(slug="bbb-general-python", rules="[]", tools="[]", paths="[]", keywords="[]", created="2026-12-01")
    )
    got = find(repo, languages=["python"], rules=["reportMissingImports"], limit=2)[0]
    assert got == ["pyright-needs-venv", "bbb-general-python"]  # best score, then newest


def test_search_limit_zero(repo):
    store(repo, ENTRY)
    assert find(repo, languages=["python"], limit=0)[0] == []


def test_search_skips_malformed(repo):
    store(repo, ENTRY)
    write(repo, "docs/experiences/broken.md", "nope")
    assert find(repo, languages=["python"]) == (["pyright-needs-venv"], ["broken.md"])


# --- add --------------------------------------------------------------------


@pytest.fixture
def task(repo):
    at_intake(repo)
    fake_review(repo, "step-1-attempt-0", "abc", checks=[{"name": "pyright", "status": "tool-missing"}])
    return repo


def draft(repo, text=ENTRY):
    return write(repo, f"{T}/experience-draft.md", text)


def test_add_writes_file(task):
    path = add(task, "t1", draft(task))
    assert path.relative_to(task).as_posix() == "docs/experiences/pyright-needs-venv.md"
    assert path.read_text(encoding="utf-8") == ENTRY
    assert find(task, tools=["pyright"])[0] == ["pyright-needs-venv"]


def test_add_refuses_bad_format(task):
    with pytest.raises(ZimeError, match="Lesson"):
        add(task, "t1", draft(task, ENTRY.replace("## Lesson", "## Moral")))


def test_add_refuses_other_tasks_entry(task):
    with pytest.raises(ZimeError, match="task 't2'"):
        add(task, "t1", draft(task, entry(task="t2")))


def test_add_refuses_unknown_task(task):
    with pytest.raises(ZimeError, match="no task"):
        add(task, "nope", draft(task, entry(task="nope")))


def test_add_refuses_missing_evidence(task):
    with pytest.raises(ZimeError, match="evidence"):
        add(task, "t1", draft(task, entry(evidence="docs/tasks/t1/nope.md")))


def test_add_refuses_evidence_outside_task(task):
    with pytest.raises(ZimeError, match="evidence"):
        add(task, "t1", draft(task, entry(evidence="README.md")))


def test_add_refuses_evidence_escaping_with_dots(task):
    with pytest.raises(ZimeError, match="evidence"):
        add(task, "t1", draft(task, entry(evidence="docs/tasks/t1/../../../README.md")))


def test_add_tool_trigger_needs_failed_check(repo):
    at_intake(repo)
    fake_review(repo, "step-1-attempt-0", "abc")  # every check ok
    with pytest.raises(ZimeError, match="tool"):
        add(repo, "t1", draft(repo))


def test_add_repeated_failure_needs_blocked_event(task):
    with pytest.raises(ZimeError, match="blocked"):
        add(task, "t1", draft(task, entry(trigger="repeated-failure")))


def test_add_repeated_failure_with_blocked_event(task):
    state = load_state(task, "t1")
    record_event(state, "step 1: blocked (fix cap 3)")
    save_state(task, state)
    assert add(task, "t1", draft(task, entry(trigger="repeated-failure"))).exists()


def test_add_surprise_needs_only_evidence(repo):
    at_intake(repo)
    write(repo, f"{T}/reviews/step-1-attempt-0.md", "verdict")
    assert add(repo, "t1", draft(repo, entry(trigger="surprise"))).exists()


def test_add_refuses_duplicate_slug(task):
    add(task, "t1", draft(task))
    with pytest.raises(ZimeError, match="--update"):
        add(task, "t1", draft(task))
    refined = ENTRY.replace("Point pyright", "Always point pyright")
    assert "Always" in add(task, "t1", draft(task, refined), update=True).read_text(encoding="utf-8")


def test_added_entry_uses_unix_line_endings(task):
    assert b"\r" not in add(task, "t1", draft(task)).read_bytes()
