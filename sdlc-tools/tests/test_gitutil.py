import pytest
from conftest import commit, write

from zime.errors import ZimeError
from zime.gitutil import changed_files, diff_text, head_commit, is_dirty, repo_root


def test_repo_root_from_subdir(repo):
    (repo / "a" / "b").mkdir(parents=True)
    assert repo_root(repo / "a" / "b") == repo


def test_repo_root_outside_git(tmp_path):
    with pytest.raises(ZimeError, match="not a git repository"):
        repo_root(tmp_path)


def test_head_commit_is_full_sha(repo):
    sha = commit(repo, "x")
    assert head_commit(repo) == sha
    assert len(sha) == 40


def test_is_dirty_ignores_prefix(repo):
    write(repo, "docs/tasks/t1/ticket.md", "x")
    write(repo, "src/a.py", "x")
    assert is_dirty(repo, ("docs/tasks/",)) == ["src/a.py"]


def test_is_dirty_clean(repo):
    assert is_dirty(repo) == []


def test_changed_files_handles_spaces_and_deletes(repo):
    write(repo, "src/old.py", "1")
    write(repo, "src/keep.py", "1")
    base = commit(repo, "a")
    (repo / "src/old.py").unlink()
    write(repo, "src/my file é.py", "2")
    head = commit(repo, "b")
    assert sorted(changed_files(repo, base, head)) == ["src/my file é.py", "src/old.py"]


def test_diff_text_contains_change(repo):
    base = head_commit(repo)
    write(repo, "src/a.py", "print('hi')\n")
    head = commit(repo, "a")
    assert "+print('hi')" in diff_text(repo, base, head)
