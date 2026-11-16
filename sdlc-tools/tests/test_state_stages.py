import pytest

from conftest import write
from helpers import PLAN, T, at_intake, at_plan, at_research, awaiting
from zime.errors import ZimeError
from zime.plan import parse_plan
from zime.state import approve_plan, init_task, stage_done
from zime.state_store import load_state, task_dir


def test_init_creates_state(repo):
    s = init_task(repo, "t1", "Title")
    assert s["stage"] == "intake" and s["status"] == "in-progress"
    assert load_state(repo, "t1")["title"] == "Title"
    assert task_dir(repo, "t1") == repo / "docs" / "tasks" / "t1"


def test_init_refuses_bad_id(repo):
    with pytest.raises(ZimeError, match="id"):
        init_task(repo, "Bad Id", "x")


def test_init_refuses_existing(repo):
    init_task(repo, "t1", "x")
    with pytest.raises(ZimeError, match="exists"):
        init_task(repo, "t1", "x")


def test_load_unknown_task(repo):
    with pytest.raises(ZimeError, match="no task 'nope'"):
        load_state(repo, "nope")


def test_intake_needs_ticket(repo):
    at_intake(repo)
    with pytest.raises(ZimeError, match="ticket.md"):
        stage_done(repo, "t1", "intake")


def test_intake_needs_acs(repo):
    at_intake(repo)
    write(repo, f"{T}/ticket.md", "no criteria")
    with pytest.raises(ZimeError, match="AC-"):
        stage_done(repo, "t1", "intake")


def test_intake_done_moves_to_research(repo):
    assert at_research(repo)["stage"] == "research"


def test_research_needs_file(repo):
    at_research(repo)
    with pytest.raises(ZimeError, match="research.md"):
        stage_done(repo, "t1", "research")


def test_research_refuses_source_changes(repo):
    at_research(repo)
    write(repo, f"{T}/research.md", "x")
    write(repo, "src/a.py", "x")
    with pytest.raises(ZimeError, match="src/a.py"):
        stage_done(repo, "t1", "research")


def test_research_allows_scripts_in_task_folder(repo):
    at_research(repo)
    write(repo, f"{T}/research.md", "x")
    write(repo, f"{T}/research/scripts/find.py", "x")
    assert stage_done(repo, "t1", "research")["stage"] == "plan"


def test_plan_lists_problems(repo):
    at_plan(repo)
    write(repo, f"{T}/plan.md", PLAN.replace("[src/csv.py]", "[]"))
    with pytest.raises(ZimeError, match="scope"):
        stage_done(repo, "t1", "plan")


def test_plan_ok_awaits_approval(repo):
    s = awaiting(repo)
    assert s["status"] == "awaiting-approval" and s["stage"] == "plan"


def test_wrong_stage_refused(repo):
    init_task(repo, "t1", "x")
    with pytest.raises(ZimeError, match="current stage is intake"):
        stage_done(repo, "t1", "plan")


def test_unknown_stage_refused(repo):
    init_task(repo, "t1", "x")
    with pytest.raises(ZimeError, match="implement"):
        stage_done(repo, "t1", "implement")


def test_approve_imports_steps(repo):
    awaiting(repo)
    s = approve_plan(repo, "t1", "abc", parse_plan(PLAN))
    assert s["stage"] == "implement" and s["status"] == "in-progress"
    assert [x["status"] for x in s["steps"]] == ["pending", "pending"]
    assert s["base_commit"] == "abc" and s["steps"][0]["review_count"] == 0
    assert s["steps"][1]["scope"] == ["tests/**"] and s["steps"][1]["covers"] == ["AC-2"]
    assert s["stages"]["plan"]["approved"]


def test_approve_requires_awaiting(repo):
    at_plan(repo)
    with pytest.raises(ZimeError, match="awaiting-approval"):
        approve_plan(repo, "t1", "abc", [])


def test_state_survives_reload(repo):
    awaiting(repo)
    approve_plan(repo, "t1", "abc", parse_plan(PLAN))
    assert load_state(repo, "t1")["steps"][0]["name"] == "Quote"


def _state_file(repo):
    return repo / T / "pipeline.yaml"


def test_load_rejects_unknown_status(repo):
    init_task(repo, "t1", "x")
    p = _state_file(repo)
    p.write_text(p.read_text(encoding="utf-8").replace("in-progress", "half-done"), encoding="utf-8")
    with pytest.raises(ZimeError, match="half-done"):
        load_state(repo, "t1")


def test_load_rejects_non_yaml(repo):
    init_task(repo, "t1", "x")
    _state_file(repo).write_text("a: [", encoding="utf-8")
    with pytest.raises(ZimeError, match="pipeline.yaml"):
        load_state(repo, "t1")


def test_load_rejects_missing_key(repo):
    init_task(repo, "t1", "x")
    p = _state_file(repo)
    text = "\n".join(line for line in p.read_text(encoding="utf-8").splitlines() if not line.startswith("stage:"))
    p.write_text(text, encoding="utf-8")
    with pytest.raises(ZimeError, match="stage"):
        load_state(repo, "t1")


def test_load_rejects_bad_step(repo):
    awaiting(repo)
    approve_plan(repo, "t1", "abc", parse_plan(PLAN))
    p = _state_file(repo)
    p.write_text(p.read_text(encoding="utf-8").replace("status: pending", "status: nearly", 1), encoding="utf-8")
    with pytest.raises(ZimeError, match="nearly"):
        load_state(repo, "t1")


def test_history_records_moves(repo):
    at_research(repo)
    assert "intake -> research" in load_state(repo, "t1")["history"][-1]["event"]


def test_no_temp_file_left_behind(repo):
    init_task(repo, "t1", "x")
    assert [p.name for p in (repo / T).iterdir()] == ["pipeline.yaml"]


def test_state_file_uses_unix_line_endings(repo):
    init_task(repo, "t1", "x")
    assert b"\r" not in _state_file(repo).read_bytes()


@pytest.mark.parametrize("bad", ["../t1", "..", "a/b", "T1"])
def test_load_refuses_ids_that_are_not_task_ids(repo, bad):
    init_task(repo, "t1", "x")
    with pytest.raises(ZimeError, match="invalid"):
        load_state(repo, bad)


def test_state_file_stores_plain_text_not_enum_tags(repo):
    """Enum members are written as their value, so the file stays readable and hand-editable."""
    init_task(repo, "t1", "x")
    text = _state_file(repo).read_text(encoding="utf-8")
    assert "stage: intake\n" in text and "status: in-progress\n" in text
    assert "!!python" not in text and "Stage." not in text


def test_loaded_values_compare_equal_to_enum_members(repo):
    from zime.state_store import Stage, TaskStatus

    init_task(repo, "t1", "x")
    loaded = load_state(repo, "t1")
    assert loaded["stage"] == Stage.INTAKE and loaded["status"] == TaskStatus.IN_PROGRESS
