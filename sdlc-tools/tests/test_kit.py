"""Structural checks on the markdown kit: the contracts other parts rely on."""

import dataclasses
from pathlib import Path

import pytest
import yaml

from zime.adapters import REGISTRY
from zime.config import Config
from zime.experiences import SECTIONS, Trigger

REPO = Path(__file__).parents[2]
KIT = REPO / "sdlc-kit" / ".claude"
AGENTS = ["researcher", "planner", "implementer", "reviewer"]


def fm(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])


def body(path: Path) -> str:
    return path.read_text(encoding="utf-8").split("---", 2)[2]


@pytest.mark.parametrize("name", AGENTS)
def test_agent_front_matter(name):
    meta = fm(KIT / "agents" / f"{name}.md")
    assert meta["name"] == name and meta["description"] and meta["model"] and meta["tools"]


def test_reviewer_has_one_tool_beyond_reading():
    tools = [t.strip() for t in fm(KIT / "agents/reviewer.md")["tools"].split(",")]
    assert tools == ["Read", "Grep", "Glob", "mcp__sdlc__review"]


def test_only_the_implementer_can_edit():
    for name in AGENTS:
        tools = [t.strip() for t in fm(KIT / "agents" / f"{name}.md")["tools"].split(",")]
        assert ("Edit" in tools) == (name == "implementer")


@pytest.mark.parametrize(
    "name,headings",
    [
        ("researcher", ["## Locations", "## Flow", "## Tests", "## Gaps", "## Confidence"]),
        ("implementer", ["## Changes", "## Ran", "## Unverified", "## Deviations", "## Handoff"]),
        ("reviewer", ["## Verdict", "## Evidence", "## Acceptance", "## Findings", "## Fix list"]),
    ],
)
def test_output_contract_headings(name, headings):
    text = body(KIT / "agents" / f"{name}.md").split("# Output Contract", 1)[1]
    positions = [text.index(h) for h in headings]
    assert positions == sorted(positions)


@pytest.mark.parametrize("name", AGENTS)
def test_agent_sections(name):
    text = body(KIT / "agents" / f"{name}.md")
    for heading in ("# Dispatch Precedence", "# Input Contract", "# Rules", "# Output Contract"):
        assert heading in text


@pytest.mark.parametrize("name", AGENTS)
def test_bodies_are_harness_neutral(name):
    assert "mcp__" not in body(KIT / "agents" / f"{name}.md")


def test_planner_example_passes_the_validator():
    from zime.plan import validate_plan

    text = body(KIT / "agents/planner.md")
    example = text.split("```markdown\n", 1)[1].split("\n```", 1)[0]
    assert validate_plan(example, "- AC-1: a\n- AC-2: b\n") == []


def test_review_skill_files_exist():
    assert fm(KIT / "skills/review/SKILL.md")["name"] == "review"
    for rel in ["review/python/REVIEW.md", "review/typescript/REVIEW.md"]:
        assert (KIT / "skills" / rel).exists()


def test_every_registered_language_has_a_review_folder_naming_its_checks():
    for language, adapter in REGISTRY.items():
        text = (KIT / "skills/review" / language / "REVIEW.md").read_text(encoding="utf-8")
        for check in adapter.checks(Path()):
            assert f"`{check.name}`" in text, f"{language}: {check.name}"


def test_review_skill_explains_every_status():
    text = body(KIT / "skills/review/SKILL.md")
    for word in ("blocking", "tool-missing", "timeout", "not-configured", "tool-failure", "out_of_scope", "truncated"):
        assert word in text


# --- orchestrator, experiences, TUNING ---------------------------------------


def test_skill_names():
    assert fm(KIT / "skills/sdlc-orchestrator/SKILL.md")["name"] == "sdlc-orchestrator"
    assert fm(KIT / "skills/experiences/SKILL.md")["name"] == "experiences"


def test_orchestrator_names_every_agent_and_command():
    text = body(KIT / "skills/sdlc-orchestrator/SKILL.md")
    for word in [
        "researcher",
        "planner",
        "implementer",
        "reviewer",
        "zime resume",
        "zime next",
        "zime init",
        "zime stage done",
        "zime plan check",
        "zime plan approve",
        "zime step start",
        "zime step submit",
        "zime step verdict",
        "zime step add",
        "zime final start",
        "zime final verdict",
        "zime unblock",
        "no experience match",
        "Follow your agent instructions for method; this dispatch supplies inputs only.",
    ]:
        assert word in text, word


def test_orchestrator_commands_exist_in_the_cli():
    import re

    from zime.cli import build_parser

    text = body(KIT / "skills/sdlc-orchestrator/SKILL.md") + body(KIT / "skills/experiences/SKILL.md")
    parser = build_parser()
    seen = set(re.findall(r"zime ((?:stage done|plan \w+|step \w+|final \w+|exp \w+|\w+))", text))
    assert seen
    for command in seen:
        words = command.split()
        choices = parser._subparsers._group_actions[0].choices
        assert words[0] in choices, command
        if len(words) > 1:
            nested = choices[words[0]]._subparsers._group_actions[0].choices
            assert words[1] in nested, command


def test_tuning_lists_every_config_key():
    text = (REPO / "TUNING.md").read_text(encoding="utf-8")
    for field in dataclasses.fields(Config):
        assert f"`{field.name}`" in text, field.name


def test_tuning_defaults_match_the_code():
    text = (REPO / "TUNING.md").read_text(encoding="utf-8")
    example = yaml.safe_load(text.split("```yaml\n", 1)[1].split("```", 1)[0])
    defaults = Config()
    for key, value in example.items():
        if key != "commands":
            assert getattr(defaults, key) == value, key


def test_experiences_skill_names_triggers_and_sections():
    text = body(KIT / "skills/experiences/SKILL.md")
    assert all(f"`{trigger}`" in text for trigger in Trigger)
    assert all(f"## {section}" in text for section in SECTIONS)


def test_experiences_skill_example_is_a_valid_entry():
    from zime.experiences import parse_experience

    text = body(KIT / "skills/experiences/SKILL.md")
    example = text.split("```markdown\n", 1)[1].split("\n```", 1)[0]
    assert parse_experience(example).slug == "pyright-needs-venv-activated"


# --- drift, naming and literals in the review skill ------------------------------


def test_review_skill_covers_every_kind_of_drift():
    text = body(KIT / "skills/review/SKILL.md")
    for phrase in (
        "## Detecting drift",
        "Scope drift",
        "Implementer drift",
        "Report drift",
        "under-delivery",
        "Unplanned",
    ):
        assert phrase in text, phrase


@pytest.mark.parametrize("language", sorted(REGISTRY))
def test_language_review_covers_drift_naming_and_literals(language):
    text = (KIT / "skills/review" / language / "REVIEW.md").read_text(encoding="utf-8")
    for heading in ("## Drift signs in", "## Naming", "## Literals that should be constants"):
        assert heading in text, f"{language}: {heading}"
    assert "adds or changes" in text  # the rules apply to new lines only


def test_reviewer_receives_the_implementers_change_list():
    reviewer = body(KIT / "agents/reviewer.md")
    orchestrator = body(KIT / "skills/sdlc-orchestrator/SKILL.md")
    assert "`## Changes`" in reviewer.split("# Method")[0]
    reviewer_dispatch_row = next(line for line in orchestrator.splitlines() if line.startswith("| `reviewer` |"))
    assert "`## Changes`" in reviewer_dispatch_row


def test_reviewer_findings_are_labelled():
    findings = body(KIT / "agents/reviewer.md").split("## Findings", 1)[1]
    for label in ("scope-drift", "implementer-drift", "report-drift", "naming", "literal"):
        assert label in findings, label
