import asyncio

import yaml
from conftest import commit, write
from fakes import make_runner, tools  # noqa: F401  (tools is a fixture)
from helpers import implementing

from zime import server
from zime.state import step_start, step_submit


def test_exactly_one_tool():
    listed = asyncio.run(server.mcp.list_tools())
    assert [tool.name for tool in listed] == ["review"]
    assert "blocking" in listed[0].description and "final" in listed[0].description


def test_review_returns_yaml_summary(repo, tools, monkeypatch):
    write(repo, "pyproject.toml", "")
    commit(repo, "project")
    implementing(repo)
    step_start(repo, "t1", 1)
    write(repo, "src/csv.py", "x = 1\n")
    commit(repo, "step 1")
    step_submit(repo, "t1", 1)
    monkeypatch.chdir(repo)
    monkeypatch.setattr("zime.server.default_runner", make_runner())
    out = yaml.safe_load(server.review("t1", "1"))
    assert out["name"] == "step-1-attempt-0" and out["blocking"] == 0 and out["languages"] == ["python"]


def test_review_error_is_yaml(repo, monkeypatch):
    monkeypatch.chdir(repo)
    assert "no task 'missing'" in yaml.safe_load(server.review("missing", "1"))["error"]


def test_review_outside_git_is_an_error_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert "not a git repository" in yaml.safe_load(server.review("t1", "1"))["error"]
