import pytest

from zime.errors import ZimeError
from zime.plan import parse_plan, parse_ticket_acs, scope_matches, validate_plan

TICKET = "## Acceptance Criteria\n- AC-1: exports quoted\n- AC-2: test added\n"
GOOD = """---
steps:
  - {id: 1, name: Quote, scope: [src/csv.py], covers: [AC-1]}
  - {id: 2, name: Tests, scope: ["tests/**"], checks: [static, tests], covers: [AC-2]}
---
# Strategy
Quote names.

## Step 1 — Quote
Do it. Done when: quoted.

## Step 2 — Tests
Done when: green.
"""


def test_parse_ticket_acs():
    assert parse_ticket_acs(TICKET) == ["AC-1", "AC-2"]


def test_parse_ticket_acs_ignores_prose_mentions():
    assert parse_ticket_acs("See AC-9 above.\n- AC-1: real\n") == ["AC-1"]


def test_parse_plan_defaults_checks():
    assert parse_plan(GOOD)[0].checks == ["static", "tests"]


def test_parse_plan_reads_fields():
    step = parse_plan(GOOD)[1]
    assert (step.id, step.name, step.scope, step.covers) == (2, "Tests", ["tests/**"], ["AC-2"])


def test_good_plan_is_valid():
    assert validate_plan(GOOD, TICKET) == []


def test_uncovered_ac():
    assert any("AC-2" in p for p in validate_plan(GOOD.replace("covers: [AC-2]", "covers: []"), TICKET))


def test_unknown_ac_in_covers():
    assert any("AC-7" in p for p in validate_plan(GOOD.replace("covers: [AC-1]", "covers: [AC-1, AC-7]"), TICKET))


def test_empty_scope():
    assert any("scope" in p for p in validate_plan(GOOD.replace("[src/csv.py]", "[]"), TICKET))


def test_missing_section():
    assert any("Step 2" in p for p in validate_plan(GOOD.split("## Step 2", maxsplit=1)[0], TICKET))


def test_missing_done_when():
    assert any("Done when" in p for p in validate_plan(GOOD.replace("Done when: green.", ""), TICKET))


def test_done_when_in_another_section_does_not_count():
    plan = GOOD.replace("Do it. Done when: quoted.", "Do it.")
    assert any("Step 1" in p and "Done when" in p for p in validate_plan(plan, TICKET))


def test_no_tests_needs_reason():
    plan = GOOD.replace("checks: [static, tests]", "checks: [static]")
    assert any("No tests because" in p for p in validate_plan(plan, TICKET))


def test_no_tests_with_reason_is_valid():
    plan = GOOD.replace("checks: [static, tests]", "checks: [static]").replace(
        "Done when: green.", "Done when: green. No tests because: docs only."
    )
    assert validate_plan(plan, TICKET) == []


def test_unknown_check_kind():
    assert any("lint" in p for p in validate_plan(GOOD.replace("[static, tests]", "[static, lint]"), TICKET))


def test_ids_must_be_sequential():
    assert validate_plan(GOOD.replace("id: 2", "id: 3").replace("Step 2", "Step 3"), TICKET)


def test_no_steps():
    assert any("no steps" in p for p in validate_plan("---\nsteps: []\n---\n", TICKET))


def test_no_front_matter():
    with pytest.raises(ZimeError, match="front matter"):
        parse_plan("# plan")


def test_front_matter_not_yaml():
    with pytest.raises(ZimeError, match="front matter"):
        parse_plan("---\nsteps: [\n---\nbody")


def test_step_missing_field_is_reported_not_raised():
    plan = "---\nsteps:\n  - {id: 1}\n---\n## Step 1\nDone when: x\n"
    problems = validate_plan(plan, TICKET)
    assert any("name" in p for p in problems) and any("scope" in p for p in problems)


def test_scope_matches():
    assert scope_matches("tests/a/test_x.py", ["tests/**"])
    assert scope_matches("src/csv.py", ["src/csv.py"])
    assert not scope_matches("src/other.py", ["src/csv.py"])
