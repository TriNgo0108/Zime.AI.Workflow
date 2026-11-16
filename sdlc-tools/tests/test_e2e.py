"""One task driven through the pipeline with the CLI only."""
import pytest
from conftest import commit, write
from fakes import make_runner, pyright_out, tools  # noqa: F401  (tools is a fixture)

from zime.cli import main
from zime.state import load_state

T = "docs/tasks/t1"
TICKET = "## Problem\nx\n## Acceptance Criteria\n- AC-1: names are quoted\n"
PLAN = """---
steps:
  - {id: 1, name: Quote, scope: [src/csv.py], covers: [AC-1]}
---
## Step 1 — Quote
Quote the name. Done when: quoted.
"""
BAD = make_runner(pyright=pyright_out(("reportArgumentType", "error", "src/csv.py", 1, "bad")))


@pytest.fixture
def zime(repo, monkeypatch, capsys, tools):
    monkeypatch.chdir(repo)
    write(repo, "pyproject.toml", "[project]\nname='x'\n")
    commit(repo, "project")
    monkeypatch.setattr("zime.cli.default_runner", make_runner())

    def run(*args, ok=True):
        code = main([str(a) for a in args])
        out = capsys.readouterr()
        assert (code == 0) is ok, out.err
        return out.out + out.err

    return run


def to_review(repo, zime):
    zime("init", "t1", "--title", "Quote names")
    write(repo, f"{T}/ticket.md", TICKET)
    zime("stage", "done", "t1", "intake")
    write(repo, f"{T}/research.md", "## Locations\nsrc/csv.py\n")
    zime("stage", "done", "t1", "research")
    write(repo, f"{T}/plan.md", PLAN)
    assert "awaiting" not in zime("plan", "check", "t1")
    zime("stage", "done", "t1", "plan")
    commit(repo, "t1: task documents")
    zime("plan", "approve", "t1")
    zime("step", "start", "t1", 1)
    write(repo, "src/csv.py", "def quote(name):\n    return f'\"{name}\"'\n")
    commit(repo, "t1: step 1 — Quote")
    zime("step", "submit", "t1", 1)


def test_full_pipeline(repo, zime):
    to_review(repo, zime)
    assert (repo / T / "baseline.sarif").exists()

    summary = zime("review", "t1", 1)
    assert "blocking: 0" in summary and "step-1-attempt-0" in summary
    write(repo, f"{T}/reviews/step-1-attempt-0.md", "## Verdict\nAPPROVE\n")
    assert "zime final start t1" in zime("step", "verdict", "t1", 1, "approve")

    commit(repo, "t1: review files")
    zime("final", "start", "t1")
    assert "blocking: 0" in zime("review", "t1", "final")
    write(repo, f"{T}/reviews/final-round-0.md", "## Verdict\nAPPROVE\n")
    zime("final", "verdict", "t1", "approve")

    state = load_state(repo, "t1")
    assert state["stage"] == "done" and state["status"] == "done"
    assert "nothing to do" in zime("next", "t1")
    assert "no unfinished tasks" in zime("resume")


def test_approval_is_refused_while_the_review_blocks(repo, zime, monkeypatch):
    to_review(repo, zime)
    monkeypatch.setattr("zime.cli.default_runner", BAD)
    assert "blocking: 1" in zime("review", "t1", 1)
    write(repo, f"{T}/reviews/step-1-attempt-0.md", "APPROVE anyway")
    assert "1 blocking" in zime("step", "verdict", "t1", 1, "approve", ok=False)
    assert load_state(repo, "t1")["steps"][0]["status"] == "review"


def test_fix_loop_then_block(repo, zime, monkeypatch):
    to_review(repo, zime)
    monkeypatch.setattr("zime.cli.default_runner", BAD)
    for attempt in range(4):
        zime("review", "t1", 1)
        write(repo, f"{T}/reviews/step-1-attempt-{attempt}.md", "## Verdict\nNEEDS-FIX\n")
        out = zime("step", "verdict", "t1", 1, "needs-fix")
        if attempt < 3:
            assert f"fix attempt {attempt + 1}" in out
            write(repo, "src/csv.py", f"# attempt {attempt + 1}\n")
            commit(repo, f"t1: step 1 fix {attempt + 1}")
            zime("step", "submit", "t1", 1)
    assert "blocked" in out and "zime unblock t1" in out
    assert "t1  implement/blocked" in zime("resume")
    assert "blocked" in zime("step", "submit", "t1", 1, ok=False)

    assert "fix attempt 0" in zime("unblock", "t1", "--reset-attempts")
    write(repo, "src/csv.py", "# fixed by hand\n")
    commit(repo, "t1: step 1 fix after unblock")
    zime("step", "submit", "t1", 1)
    monkeypatch.setattr("zime.cli.default_runner", make_runner())
    assert "blocking: 0" in zime("review", "t1", 1)
