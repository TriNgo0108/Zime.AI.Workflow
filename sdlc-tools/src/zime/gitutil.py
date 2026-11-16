from __future__ import annotations

import subprocess
from pathlib import Path

from .errors import ZimeError


def _run(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=false", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise ZimeError("git is not installed or not on PATH") from exc


def git(root: Path, *args: str) -> str:
    proc = _run(root, *args)
    if proc.returncode != 0:
        raise ZimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def repo_root(start: Path) -> Path:
    proc = _run(start, "rev-parse", "--show-toplevel")
    if proc.returncode != 0:
        raise ZimeError(f"not a git repository: {start}")
    return Path(proc.stdout.strip()).resolve()


def head_commit(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").strip()


def is_dirty(root: Path, ignore_prefixes: tuple[str, ...] = ()) -> list[str]:
    """Modified or untracked paths, excluding those under an ignored prefix."""
    out = git(root, "status", "--porcelain", "-z", "--untracked-files=all")
    entries = out.split("\0")
    paths: list[str] = []
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if not entry:
            continue
        status, path = entry[:2], entry[3:]
        if "R" in status or "C" in status:
            i += 1  # the next entry is the original path of the rename/copy
        if not any(path.startswith(prefix) for prefix in ignore_prefixes):
            paths.append(path)
    return sorted(paths)


def changed_files(root: Path, base: str, head: str) -> list[str]:
    out = git(root, "diff", "--name-only", "-z", "--no-renames", base, head)
    return [p for p in out.split("\0") if p]


def diff_text(root: Path, base: str, head: str) -> str:
    return git(root, "diff", "--no-renames", base, head)
