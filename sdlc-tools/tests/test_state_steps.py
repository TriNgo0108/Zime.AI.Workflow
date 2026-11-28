import pytest

from conftest import commit, write
from helpers import (
    T,
    all_passed,
    at_intake,
    awaiting,
    fake_review,
    implementing,
    in_final,
    in_review,
    pass_step,
    submit_step,
)
from zime.config import Config
from zime.errors import ZimeError
from zime.gitutil import head_commit
from zime.next_action import next_action
from zime.state import final_start, final_verdict, init_task, step_add, step_start, step_submit, step_verdict, unblock
from zime.state_store import load_state, review_name, unfinished_tasks

CFG = Config()


def step(state, n):
    return state["steps"][n - 1]


# --- start / submit ---------------------------------------------------------


def test_start_requires_earlier_steps_passed(repo):
    implementing(repo)
    with pytest.raises(ZimeError, match="step 1"):
        step_start(repo, "t1", 2)


def test_start_moves_to_in_progress(repo):
    implementing(repo)
    assert step(step_start(repo, "t1", 1), 1)["status"] == "in-progress"


def test_start_refuses_unknown_step(repo):
    implementing(repo)
    with pytest.raises(ZimeError, match="no step 9"):
        step_start(repo, "t1", 9)


def test_start_refused_before_approval(repo):
    awaiting(repo)
    with pytest.raises(ZimeError, match="implement"):
        step_start(repo, "t1", 1)


def test_submit_refuses_dirty_tree(repo):
    implementing(repo)
    step_start(repo, "t1", 1)
    write(repo, "src/csv.py", "x")
    with pytest.raises(ZimeError, match="commit first"):
        step_submit(repo, "t1", 1)


def test_submit_records_head(repo):
    implementing(repo)
    step_start(repo, "t1", 1)
    write(repo, "src/csv.py", "x")
    sha = commit(repo, "s1")
    s = step_submit(repo, "t1", 1)
    assert step(s, 1)["commit"] == sha and step(s, 1)["status"] == "review"
    assert review_name(s, "1") == "step-1-attempt-0"


def test_submit_refuses_pending_step(repo):
    implementing(repo)
    with pytest.raises(ZimeError, match="pending"):
        step_submit(repo, "t1", 1)


# --- verdicts ---------------------------------------------------------------


def test_approve_requires_review_run(repo):
    in_review(repo)
    write(repo, f"{T}/reviews/step-1-attempt-0.md", "v")
    with pytest.raises(ZimeError, match="summary"):
        step_verdict(repo, "t1", 1, "approve", CFG)


def test_approve_requires_verdict_file(repo):
    sha = in_review(repo)
    fake_review(repo, "step-1-attempt-0", sha, verdict=False)
    with pytest.raises(ZimeError, match=r"step-1-attempt-0\.md"):
        step_verdict(repo, "t1", 1, "approve", CFG)


def test_approve_refused_when_blocking(repo):
    sha = in_review(repo)
    fake_review(repo, "step-1-attempt-0", sha, blocking=2)
    with pytest.raises(ZimeError, match="2 blocking"):
        step_verdict(repo, "t1", 1, "approve", CFG)


def test_approve_refused_on_stale_commit(repo):
    in_review(repo)
    fake_review(repo, "step-1-attempt-0", "deadbeef")
    with pytest.raises(ZimeError, match="commit"):
        step_verdict(repo, "t1", 1, "approve", CFG)


def test_approve_passes(repo):
    sha = in_review(repo)
    fake_review(repo, "step-1-attempt-0", sha)
    assert step(step_verdict(repo, "t1", 1, "approve", CFG), 1)["status"] == "review-pass"


def test_unknown_verdict_refused(repo):
    in_review(repo)
    with pytest.raises(ZimeError, match="approve"):
        step_verdict(repo, "t1", 1, "maybe", CFG)


def test_needs_fix_requires_verdict_file(repo):
    in_review(repo)
    with pytest.raises(ZimeError, match=r"step-1-attempt-0\.md"):
        step_verdict(repo, "t1", 1, "needs-fix", CFG)


def test_needs_fix_allowed_when_tool_is_clean(repo):
    sha = in_review(repo)
    fake_review(repo, "step-1-attempt-0", sha, blocking=0)
    s = step_verdict(repo, "t1", 1, "needs-fix", CFG)
    assert step(s, 1)["status"] == "fixing" and step(s, 1)["fix_attempts"] == 1


def _needs_fix(repo):
    name = review_name(load_state(repo, "t1"), "1")
    write(repo, f"{T}/reviews/{name}.md", "## Verdict\nNEEDS-FIX\n")
    return step_verdict(repo, "t1", 1, "needs-fix", CFG)


def _to_blocked(repo):
    in_review(repo)
    for attempt in (1, 2, 3):
        s = _needs_fix(repo)
        assert step(s, 1)["status"] == "fixing" and step(s, 1)["fix_attempts"] == attempt
        submit_step(repo, 1, text=f"fix {attempt}")
        assert review_name(load_state(repo, "t1"), "1") == f"step-1-attempt-{attempt}"
    return _needs_fix(repo)


def test_fix_loop_blocks_at_cap(repo):
    s = _to_blocked(repo)
    assert step(s, 1)["status"] == "blocked" and s["status"] == "blocked"
    assert step(s, 1)["fix_attempts"] == 3
    assert s["history"][-1]["event"] == "step 1: blocked (fix cap 3)"
    assert "step 1" in s["blocked_reason"]


def test_blocked_task_refuses_moves(repo):
    _to_blocked(repo)
    with pytest.raises(ZimeError, match="blocked"):
        step_submit(repo, "t1", 1)


def test_unblock_returns_to_fixing(repo):
    _to_blocked(repo)
    s = unblock(repo, "t1", reset_attempts=True)
    assert step(s, 1)["status"] == "fixing" and step(s, 1)["fix_attempts"] == 0
    assert s["status"] == "in-progress" and s["blocked_reason"] is None


def test_unblock_without_reset_keeps_count_and_reblocks(repo):
    _to_blocked(repo)
    s = unblock(repo, "t1", reset_attempts=False)
    assert step(s, 1)["fix_attempts"] == 3
    submit_step(repo, 1, text="one more")
    assert review_name(load_state(repo, "t1"), "1") == "step-1-attempt-4"
    assert _needs_fix(repo)["status"] == "blocked"


def test_unblock_requires_blocked(repo):
    implementing(repo)
    with pytest.raises(ZimeError, match="not blocked"):
        unblock(repo, "t1", reset_attempts=False)


# --- final review -----------------------------------------------------------


def test_final_start_requires_all_passed(repo):
    implementing(repo)
    with pytest.raises(ZimeError, match="review-pass"):
        final_start(repo, "t1")


def test_final_start_records_commit(repo):
    sha = in_final(repo)
    s = load_state(repo, "t1")
    assert s["stage"] == "final-review" and s["final_review"]["commit"] == sha
    assert s["final_review"]["status"] == "review" and review_name(s, "final") == "final-round-0"


def test_final_approve_requires_clean_review(repo):
    sha = in_final(repo)
    fake_review(repo, "final-round-0", sha, blocking=1)
    with pytest.raises(ZimeError, match="1 blocking"):
        final_verdict(repo, "t1", "approve", CFG)


def test_final_approve_finishes(repo):
    sha = in_final(repo)
    fake_review(repo, "final-round-0", sha)
    s = final_verdict(repo, "t1", "approve", CFG)
    assert s["stage"] == "done" and s["status"] == "done" and s["final_review"]["status"] == "approved"


def _final_needs_fix(repo):
    name = review_name(load_state(repo, "t1"), "final")
    write(repo, f"{T}/reviews/{name}.md", "NEEDS-FIX")
    return final_verdict(repo, "t1", "needs-fix", CFG)


def test_final_needs_fix_then_add_step(repo):
    in_final(repo)
    s = _final_needs_fix(repo)
    assert s["final_review"]["rounds"] == 1 and s["final_review"]["status"] == "needs-fix"
    s = step_add(repo, "t1", "Fix AC-2", ["src/csv.py"], ["static", "tests"])
    assert s["stage"] == "implement" and s["steps"][-1]["id"] == 3
    assert s["steps"][-1]["status"] == "pending" and s["final_review"]["status"] == "pending"


def _another_round(repo, step_id):
    step_add(repo, "t1", f"Fix {step_id}", ["src/csv.py"], ["static"])
    pass_step(repo, step_id, "src/csv.py")
    commit(repo, "review files")
    final_start(repo, "t1")
    return _final_needs_fix(repo)


def test_final_blocks_at_round_cap(repo):
    in_final(repo)
    assert _final_needs_fix(repo)["final_review"]["rounds"] == 1
    assert _another_round(repo, 3)["final_review"]["rounds"] == 2
    s = _another_round(repo, 4)
    assert s["status"] == "blocked"
    assert s["history"][-1]["event"] == "final review: blocked (round cap 2)"
    s = unblock(repo, "t1", reset_attempts=True)
    assert s["final_review"] == {**s["final_review"], "status": "needs-fix", "rounds": 0}
    assert s["status"] == "in-progress"


def test_step_add_refused_outside_final_needs_fix(repo):
    implementing(repo)
    with pytest.raises(ZimeError, match="needs-fix"):
        step_add(repo, "t1", "x", ["a"], ["static"])


def test_step_add_validates_input(repo):
    in_final(repo)
    _final_needs_fix(repo)
    with pytest.raises(ZimeError, match="scope"):
        step_add(repo, "t1", "x", [], ["static"])
    with pytest.raises(ZimeError, match="checks"):
        step_add(repo, "t1", "x", ["a"], ["lint"])


# --- next action / resume ---------------------------------------------------


def _step_pending(repo):
    return implementing(repo)


def _step_in_progress(repo):
    implementing(repo)
    return step_start(repo, "t1", 1)


def _step_review(repo):
    in_review(repo)
    return load_state(repo, "t1")


def _step_fixing(repo):
    in_review(repo)
    return _needs_fix(repo)


def _final(repo):
    in_final(repo)
    return load_state(repo, "t1")


def _final_fix(repo):
    in_final(repo)
    return _final_needs_fix(repo)


def _done(repo):
    sha = in_final(repo)
    fake_review(repo, "final-round-0", sha)
    return final_verdict(repo, "t1", "approve", CFG)


@pytest.mark.parametrize(
    "build,fragment",
    [
        (at_intake, "zime stage done t1 intake"),
        (awaiting, "zime plan approve t1"),
        (_step_pending, "zime step start t1 1"),
        (_step_in_progress, "zime step submit t1 1"),
        (_step_review, "reviews/step-1-attempt-0.md"),
        (_step_fixing, "fix attempt 1, verdict reviews/step-1-attempt-0.md"),
        (all_passed, "zime final start t1"),
        (_final, "reviews/final-round-0.md"),
        (_final_fix, "zime step add t1"),
        (_to_blocked, "zime unblock t1"),
        (_done, "nothing to do"),
    ],
)
def test_next_action(repo, build, fragment):
    assert fragment in next_action(build(repo))


def test_unfinished_reports_broken_file(repo):
    init_task(repo, "t1", "x")
    init_task(repo, "t2", "x")
    (repo / "docs/tasks/t2/pipeline.yaml").write_text("a: [", encoding="utf-8")
    out = unfinished_tasks(repo)
    assert out[0]["id"] == "t1" and out[1]["id"] == "t2" and "error" in out[1]


def test_unfinished_skips_done_and_handles_no_folder(repo):
    assert unfinished_tasks(repo) == []
    _done(repo)
    assert unfinished_tasks(repo) == []


def test_head_helper_matches(repo):
    sha = in_review(repo)
    assert head_commit(repo) == sha
