import pytest
from conftest import commit, write
from fakes import make_runner, tools  # noqa: F401  (tools is a fixture)
from helpers import PLAN, T, TICKET, at_intake, awaiting

from zime.cli import main
from zime.state import load_state


@pytest.fixture
def zime(monkeypatch, capsys):
    """Run the CLI from a directory; returns (exit code, stdout, stderr)."""

    def run(cwd, *args):
        monkeypatch.chdir(cwd)
        code = main([str(a) for a in args])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def test_init_prints_next_action(repo, zime):
    code, out, _ = zime(repo, "init", "t1", "--title", "X")
    assert code == 0 and "zime stage done t1 intake" in out


def test_user_error_is_exit_1_no_traceback(repo, zime):
    code, out, err = zime(repo, "next", "missing")
    assert code == 1 and out == "" and err.startswith("zime: ") and "Traceback" not in err


def test_runs_from_subdirectory(repo, zime):
    at_intake(repo)
    (repo / "src").mkdir()
    code, out, _ = zime(repo / "src", "show", "t1")
    assert code == 0 and "stage: intake" in out


def test_show_lists_tasks(repo, zime):
    assert "no tasks" in zime(repo, "show")[1]
    at_intake(repo)
    assert "t1  intake/in-progress  Title" in zime(repo, "show")[1]


def test_resume_empty(repo, zime):
    assert "no unfinished tasks" in zime(repo, "resume")[1]


def test_resume_lists_task_with_next_action(repo, zime):
    at_intake(repo)
    out = zime(repo, "resume")[1]
    assert "t1  intake/in-progress  write ticket.md" in out


def test_resume_reports_broken_state(repo, zime):
    at_intake(repo)
    (repo / T / "pipeline.yaml").write_text("a: [", encoding="utf-8")
    code, out, _ = zime(repo, "resume")
    assert code == 0 and "t1  error:" in out


def test_stage_done_refusal_explains(repo, zime):
    at_intake(repo)
    code, _, err = zime(repo, "stage", "done", "t1", "intake")
    assert code == 1 and "ticket.md" in err


def test_plan_check_reports_problems(repo, zime):
    at_intake(repo)
    write(repo, f"{T}/ticket.md", TICKET)
    write(repo, f"{T}/plan.md", PLAN.replace("[src/csv.py]", "[]"))
    code, out, _ = zime(repo, "plan", "check", "t1")
    assert code == 1 and "scope" in out


def test_plan_check_ok(repo, zime):
    at_intake(repo)
    write(repo, f"{T}/ticket.md", TICKET)
    write(repo, f"{T}/plan.md", PLAN)
    assert zime(repo, "plan", "check", "t1")[:2] == (0, "plan ok\n")


def test_plan_approve_with_missing_tool_keeps_state(repo, zime, tools, monkeypatch):
    write(repo, "pyproject.toml", "")
    commit(repo, "project")
    awaiting(repo)
    tools.add("pyright")
    monkeypatch.setattr("zime.cli.default_runner", make_runner())
    code, _, err = zime(repo, "plan", "approve", "t1")
    assert code == 1 and "pyright: tool-missing" in err
    assert load_state(repo, "t1")["status"] == "awaiting-approval"


def test_plan_approve_refused_before_plan_is_ready(repo, zime):
    at_intake(repo)
    code, _, err = zime(repo, "plan", "approve", "t1")
    assert code == 1 and "awaiting-approval" in err


def test_exp_search_no_match(repo, zime):
    code, out, _ = zime(repo, "exp", "search", "--stage", "plan", "--language", "python")
    assert code == 0 and "no experience match" in out


def test_outside_git_repo(tmp_path, zime):
    code, _, err = zime(tmp_path, "resume")
    assert code == 1 and "not a git repository" in err


def test_bad_verdict_is_a_usage_error(repo, zime):
    with pytest.raises(SystemExit) as exc:
        zime(repo, "step", "verdict", "t1", "1", "maybe")
    assert exc.value.code == 2


def test_plan_approve_refuses_uncommitted_source_changes(repo, zime, tools, monkeypatch):
    write(repo, "pyproject.toml", "")
    commit(repo, "project")
    awaiting(repo)
    write(repo, "src/stray.py", "x = 1\n")
    monkeypatch.setattr("zime.cli.default_runner", make_runner())
    code, _, err = zime(repo, "plan", "approve", "t1")
    assert code == 1 and "src/stray.py" in err
    assert load_state(repo, "t1")["status"] == "awaiting-approval"
