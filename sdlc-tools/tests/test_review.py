import json

import pytest
import yaml

from conftest import commit, write
from fakes import make_runner, pyright_out, ruff_out
from helpers import PLAN, T, fake_review, implementing
from zime.config import Config
from zime.errors import ZimeError
from zime.gitutil import head_commit
from zime.plan import parse_plan
from zime.review import capture_baseline, run_review
from zime.sarif import Finding, build_sarif
from zime.state import final_start, step_start, step_submit, step_verdict
from zime.state_store import load_state

CFG = Config()
CLEAN = make_runner()
ERR = ("reportArgumentType", "error", "src/csv.py", 3, "bad argument")
ONE_ERROR = make_runner(pyright=pyright_out(ERR))
ONE_WARNING = make_runner(pyright=pyright_out(("reportUnused", "warning", "src/csv.py", 3, "unused")))
STATIC_ONLY = PLAN.replace("covers: [AC-1]}", "checks: [static], covers: [AC-1]}").replace(
    "Done when: quoted.", "Done when: quoted. No tests because: trivial."
)


def start(repo, plan=PLAN, pyproject="pyproject.toml"):
    write(repo, pyproject, "[project]\nname='x'\n")
    commit(repo, "project")
    implementing(repo, plan)
    step_start(repo, "t1", 1)


def submit(repo, files, step=1):
    for rel, text in files.items():
        if text is None:
            (repo / rel).unlink()
        else:
            write(repo, rel, text)
    sha = commit(repo, f"step {step}")
    step_submit(repo, "t1", step)
    return sha


@pytest.fixture
def ready(repo, tools):
    """Step 1 submitted with one in-scope Python change."""
    start(repo)
    submit(repo, {"src/csv.py": "x = 1\n"})
    return repo


def test_clean_step_has_zero_blocking(ready):
    s = run_review(ready, "t1", "1", CFG, runner=CLEAN)
    assert s["blocking"] == 0 and s["languages"] == ["python"] and s["name"] == "step-1-attempt-0"
    assert s["commit"] == head_commit(ready) and s["target"] == "1"
    assert {c["name"]: c["status"] for c in s["checks"]} == {"ruff": "ok", "pyright": "ok", "pytest": "ok"}
    for ext in ("sarif", "diff", "summary.yaml"):
        assert (ready / T / "reviews" / f"step-1-attempt-0.{ext}").exists()
    assert s["sarif"] == f"{T}/reviews/step-1-attempt-0.sarif"


def test_saved_summary_matches_returned(ready):
    s = run_review(ready, "t1", "1", CFG, runner=ONE_ERROR)
    saved = yaml.safe_load((ready / T / "reviews/step-1-attempt-0.summary.yaml").read_text(encoding="utf-8"))
    assert saved == s


def test_saved_sarif_is_valid_shape(ready):
    run_review(ready, "t1", "1", CFG, runner=ONE_ERROR)
    sarif = json.loads((ready / T / "reviews/step-1-attempt-0.sarif").read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"
    result = next(result for run in sarif["runs"] for result in run["results"])
    assert result["baselineState"] == "new" and result["ruleId"] == "reportArgumentType"


def test_clean_review_allows_approval(ready):
    run_review(ready, "t1", "1", CFG, runner=CLEAN)
    write(ready, f"{T}/reviews/step-1-attempt-0.md", "APPROVE")
    assert step_verdict(ready, "t1", 1, "approve", CFG)["steps"][0]["status"] == "review-pass"


def test_new_error_blocks_and_refuses_approval(ready):
    s = run_review(ready, "t1", "1", CFG, runner=ONE_ERROR)
    assert s["blocking"] == 1 and s["counts"] == {"new_errors": 1, "new_warnings": 0, "unchanged": 0}
    assert s["rows"] == [
        {
            "check": "pyright",
            "rule": "reportArgumentType",
            "level": "error",
            "file": "src/csv.py",
            "line": 3,
            "message": "bad argument",
        }
    ]
    write(ready, f"{T}/reviews/step-1-attempt-0.md", "APPROVE")
    with pytest.raises(ZimeError, match="1 blocking"):
        step_verdict(ready, "t1", 1, "approve", CFG)


def test_baseline_finding_does_not_block(ready):
    baseline = build_sarif({"pyright": [Finding("pyright", *ERR[:2], ERR[2], 99, ERR[4])]}, {"pyright": "findings"})
    write(ready, f"{T}/baseline.sarif", json.dumps(baseline))
    s = run_review(ready, "t1", "1", CFG, runner=ONE_ERROR)
    assert s["blocking"] == 0 and s["counts"]["unchanged"] == 1 and s["rows"] == []


def test_warning_blocks_only_when_configured(ready):
    s = run_review(ready, "t1", "1", CFG, runner=ONE_WARNING)
    assert s["blocking"] == 0 and s["counts"]["new_warnings"] == 1 and len(s["rows"]) == 1
    assert run_review(ready, "t1", "1", Config(block_on="warning"), runner=ONE_WARNING)["blocking"] == 1


def test_failed_test_blocks(ready):
    junit = '<testsuites><testsuite><testcase classname="t" name="test_x" file="tests/test_x.py" line="4"><failure message="assert 1 == 2"/></testcase></testsuite></testsuites>'
    s = run_review(ready, "t1", "1", CFG, runner=make_runner(junit=junit))
    assert s["blocking"] == 1 and s["rows"][0]["rule"] == "test-failure" and s["rows"][0]["line"] == 5


def test_out_of_scope_file_blocks(repo, tools):
    start(repo)
    submit(repo, {"src/csv.py": "x = 1\n", "src/other.py": "y = 2\n"})
    s = run_review(repo, "t1", "1", CFG, runner=CLEAN)
    assert s["out_of_scope"] == ["src/other.py"] and s["blocking"] == 1


def test_deleted_file_outside_scope_is_out_of_scope(repo, tools):
    write(repo, "src/gone.py", "z = 1\n")
    start(repo)
    submit(repo, {"src/csv.py": "x = 1\n", "src/gone.py": None})
    s = run_review(repo, "t1", "1", CFG, runner=CLEAN)
    assert s["out_of_scope"] == ["src/gone.py"] and s["languages"] == ["python"]


def test_deleting_the_only_in_scope_file_still_reviews(repo, tools):
    write(repo, "src/csv.py", "old = 1\n")
    start(repo)
    submit(repo, {"src/csv.py": None})
    s = run_review(repo, "t1", "1", CFG, runner=CLEAN)
    assert s["out_of_scope"] == [] and s["blocking"] == 0


def test_task_folder_and_experience_changes_are_in_scope(repo, tools):
    start(repo)
    submit(repo, {"src/csv.py": "x = 1\n", f"{T}/plan.md": PLAN + "\nnote\n", "docs/experiences/e.md": "x"})
    assert run_review(repo, "t1", "1", CFG, runner=CLEAN)["out_of_scope"] == []


def test_another_tasks_folder_is_out_of_scope(repo, tools):
    start(repo)
    submit(repo, {"src/csv.py": "x = 1\n", "docs/tasks/other/ticket.md": "x"})
    assert run_review(repo, "t1", "1", CFG, runner=CLEAN)["out_of_scope"] == ["docs/tasks/other/ticket.md"]


def test_tool_missing_blocks(ready, tools):
    tools.add("pyright")
    s = run_review(ready, "t1", "1", CFG, runner=CLEAN)
    assert s["blocking"] == 1 and {"name": "pyright", "status": "tool-missing"} in s["checks"]


def test_garbage_output_blocks(ready):
    s = run_review(ready, "t1", "1", CFG, runner=make_runner(pyright="Traceback (most recent call last):"))
    assert s["blocking"] == 1 and {"name": "pyright", "status": "tool-failure"} in s["checks"]


def test_static_only_step_skips_tests(repo, tools):
    start(repo, STATIC_ONLY)
    submit(repo, {"src/csv.py": "x = 1\n"})
    calls = []
    s = run_review(repo, "t1", "1", CFG, runner=make_runner(calls=calls))
    assert [c["name"] for c in s["checks"]] == ["ruff", "pyright"] and "pytest" not in calls


def test_no_language_step(repo, tools):
    start(repo, PLAN.replace("[src/csv.py]", "[NOTES.md]"))
    submit(repo, {"NOTES.md": "hello\n"})
    s = run_review(repo, "t1", "1", CFG, runner=CLEAN)
    assert s["languages"] == [] and s["checks"] == [] and s["blocking"] == 0
    assert (repo / T / "reviews/step-1-attempt-0.diff").read_text(encoding="utf-8").count("+hello") == 1


def test_rows_capped_errors_first(ready):
    many = [(f"R{i}", "warning" if i == 0 else "error", "src/csv.py", i + 1, f"m{i}") for i in range(5)]
    s = run_review(ready, "t1", "1", Config(summary_row_cap=2), runner=make_runner(pyright=pyright_out(*many)))
    assert len(s["rows"]) == 2 and s["truncated"] is True and s["blocking"] == 4
    assert [r["level"] for r in s["rows"]] == ["error", "error"]


def test_refuses_dirty_tree(ready):
    write(ready, "src/csv.py", "dirty")
    with pytest.raises(ZimeError, match="uncommitted"):
        run_review(ready, "t1", "1", CFG, runner=CLEAN)


def test_refuses_when_head_moved(ready):
    write(ready, "src/csv.py", "moved\n")
    commit(ready, "later")
    with pytest.raises(ZimeError, match="HEAD"):
        run_review(ready, "t1", "1", CFG, runner=CLEAN)


def test_refuses_wrong_status(repo, tools):
    start(repo)
    with pytest.raises(ZimeError, match="in-progress"):
        run_review(repo, "t1", "1", CFG, runner=CLEAN)


def test_refuses_bad_target(ready):
    with pytest.raises(ZimeError, match="step number or 'final'"):
        run_review(ready, "t1", "soon", CFG, runner=CLEAN)


def _pass_step_one(repo):
    sha = submit(repo, {"src/csv.py": "x = 1\n"})
    fake_review(repo, "step-1-attempt-0", sha)
    step_verdict(repo, "t1", 1, "approve", CFG)


def test_step_two_range_starts_at_step_one_commit(repo, tools):
    start(repo)
    _pass_step_one(repo)
    step_start(repo, "t1", 2)
    submit(repo, {"tests/test_csv.py": "def test_x():\n    assert True\n"}, step=2)
    s = run_review(repo, "t1", "2", CFG, runner=CLEAN)
    diff = (repo / T / "reviews/step-2-attempt-0.diff").read_text(encoding="utf-8")
    assert "tests/test_csv.py" in diff and "src/csv.py" not in diff and s["out_of_scope"] == []


def test_fix_attempt_reviews_the_whole_step(ready):
    run_review(ready, "t1", "1", CFG, runner=ONE_ERROR)
    write(ready, f"{T}/reviews/step-1-attempt-0.md", "NEEDS-FIX")
    step_verdict(ready, "t1", 1, "needs-fix", CFG)
    submit(ready, {"src/csv.py": "x = 2\n"})
    s = run_review(ready, "t1", "1", CFG, runner=CLEAN)
    assert s["name"] == "step-1-attempt-1" and s["blocking"] == 0
    assert "+x = 2" in (ready / T / "reviews/step-1-attempt-1.diff").read_text(encoding="utf-8")


def test_final_covers_whole_task(repo, tools):
    start(repo)
    _pass_step_one(repo)
    step_start(repo, "t1", 2)
    sha = submit(repo, {"tests/test_csv.py": "def test_x():\n    assert True\n"}, step=2)
    fake_review(repo, "step-2-attempt-0", sha)
    step_verdict(repo, "t1", 2, "approve", CFG)
    commit(repo, "reviews")
    final_start(repo, "t1")
    calls = []
    s = run_review(repo, "t1", "final", CFG, runner=make_runner(calls=calls))
    assert s["target"] == "final" and s["name"] == "final-round-0" and s["blocking"] == 0
    assert sorted(calls) == ["pyright", "pytest", "ruff"]
    diff = (repo / T / "reviews/final-round-0.diff").read_text(encoding="utf-8")
    assert "src/csv.py" in diff and "tests/test_csv.py" in diff


def test_monorepo_check_names_carry_root(repo, tools):
    start(repo, PLAN.replace("[src/csv.py]", "[packages/a/src/csv.py]"), pyproject="packages/a/pyproject.toml")
    submit(repo, {"packages/a/src/csv.py": "x = 1\n"})
    s = run_review(repo, "t1", "1", CFG, runner=make_runner(pyright=pyright_out(("r", "error", "src/csv.py", 1, "m"))))
    assert [c["name"] for c in s["checks"]] == ["ruff@packages/a", "pyright@packages/a", "pytest@packages/a"]
    assert s["rows"][0]["file"] == "packages/a/src/csv.py" and s["rows"][0]["check"] == "pyright@packages/a"


def test_file_without_project_root_runs_no_checks(repo, tools):
    implementing(repo)  # no pyproject.toml anywhere
    step_start(repo, "t1", 1)
    submit(repo, {"src/csv.py": "x = 1\n"})
    s = run_review(repo, "t1", "1", CFG, runner=CLEAN)
    assert s["checks"] == [] and s["languages"] == []


# --- baseline ---------------------------------------------------------------

STEPS = parse_plan(PLAN)


def test_baseline_written(repo, tools):
    write(repo, "pyproject.toml", "")
    write(repo, f"{T}/x", "")
    path = capture_baseline(
        repo, "t1", STEPS, CFG, runner=make_runner(ruff=ruff_out(("F401", "error", "src/a.py", 1, "unused")))
    )
    assert path == repo / T / "baseline.sarif"
    sarif = json.loads(path.read_text(encoding="utf-8"))
    assert [r["tool"]["driver"]["name"] for r in sarif["runs"]] == ["ruff", "pyright"]
    assert sarif["runs"][0]["results"][0]["ruleId"] == "F401"


def test_baseline_skips_tests(repo, tools):
    write(repo, "pyproject.toml", "")
    tools.add("pytest")  # the test runner is missing, but the baseline never asks for it
    sarif = json.loads(capture_baseline(repo, "t1", STEPS, CFG, runner=CLEAN).read_text(encoding="utf-8"))
    assert "pytest" not in [r["tool"]["driver"]["name"] for r in sarif["runs"]]


def test_baseline_refuses_missing_tool(repo, tools):
    write(repo, "pyproject.toml", "")
    tools.add("pyright")
    with pytest.raises(ZimeError, match="pyright: tool-missing"):
        capture_baseline(repo, "t1", STEPS, CFG, runner=CLEAN)
    assert not (repo / T / "baseline.sarif").exists()


def test_baseline_with_no_supported_language(repo, tools):
    steps = parse_plan(PLAN.replace("[src/csv.py]", "[NOTES.md]").replace('["tests/**"]', "[docs/guide.md]"))
    sarif = json.loads(capture_baseline(repo, "t1", steps, CFG, runner=CLEAN).read_text(encoding="utf-8"))
    assert sarif["runs"] == []


def test_baseline_directory_glob_uses_languages_present(repo, tools):
    write(repo, "pyproject.toml", "")
    write(repo, "package.json", "{}")
    write(repo, "tests/test_a.py", "")
    steps = parse_plan(PLAN.replace("[src/csv.py]", '["tests/**"]'))
    calls = []
    capture_baseline(repo, "t1", steps, CFG, runner=make_runner(calls=calls))
    assert sorted(calls) == ["pyright", "ruff"]  # no TypeScript tools: no .ts files under tests/


def test_state_untouched_by_review(ready):
    before = load_state(ready, "t1")
    run_review(ready, "t1", "1", CFG, runner=CLEAN)
    assert load_state(ready, "t1") == before


def test_review_files_use_unix_line_endings(ready):
    run_review(ready, "t1", "1", CFG, runner=ONE_ERROR)
    for ext in ("sarif", "summary.yaml"):
        assert b"\r" not in (ready / T / "reviews" / f"step-1-attempt-0.{ext}").read_bytes()


def test_baseline_uses_unix_line_endings(repo, tools):
    write(repo, "pyproject.toml", "")
    assert b"\r" not in capture_baseline(repo, "t1", STEPS, CFG, runner=CLEAN).read_bytes()
