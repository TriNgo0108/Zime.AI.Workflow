"""The few git questions the pipeline asks."""

import subprocess
from pathlib import Path

from zime.errors import ZimeError

_RENAMED_OR_COPIED = ("R", "C")


def _execute_git(working_directory: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=false", *arguments],
            cwd=working_directory,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as error:
        raise ZimeError("git is not installed or not on PATH") from error


def run_git(root: Path, *arguments: str) -> str:
    """Run a git command that is expected to succeed and return its output."""
    completed = _execute_git(root, *arguments)
    if completed.returncode != 0:
        raise ZimeError(f"git {' '.join(arguments)} failed: {completed.stderr.strip()}")
    return completed.stdout


def repo_root(start: Path) -> Path:
    completed = _execute_git(start, "rev-parse", "--show-toplevel")
    if completed.returncode != 0:
        raise ZimeError(f"not a git repository: {start}")
    return Path(completed.stdout.strip()).resolve()


def head_commit(root: Path) -> str:
    return run_git(root, "rev-parse", "HEAD").strip()


def current_branch(root: Path) -> str:
    return run_git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()


def is_dirty(root: Path, ignore_prefixes: tuple[str, ...] = ()) -> list[str]:
    """Modified or untracked paths, excluding those under an ignored prefix."""
    status_entries = run_git(root, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")
    dirty_paths: list[str] = []
    skip_next_entry = False
    for entry in status_entries:
        if skip_next_entry or not entry:
            skip_next_entry = False
            continue
        status_code, path = entry[:2], entry[3:]
        # A rename or copy is followed by one extra entry holding the original path.
        skip_next_entry = any(letter in status_code for letter in _RENAMED_OR_COPIED)
        if not path.startswith(ignore_prefixes):
            dirty_paths.append(path)
    return sorted(dirty_paths)


def changed_files(root: Path, base_commit: str, head: str) -> list[str]:
    """Paths that differ between two commits, including deleted files."""
    output = run_git(root, "diff", "--name-only", "-z", "--no-renames", base_commit, head)
    return [path for path in output.split("\0") if path]


def diff_text(root: Path, base_commit: str, head: str) -> str:
    return run_git(root, "diff", "--no-renames", base_commit, head)
