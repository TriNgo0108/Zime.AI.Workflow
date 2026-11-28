"""Which language projects a set of files, or a plan's scope, belongs to."""

import re
from pathlib import Path
from typing import NamedTuple

from zime.adapters import REGISTRY, adapter_for
from zime.adapters.base import LanguageAdapter, find_project_root
from zime.plan import PlanStep

_GLOB_CHARACTERS = re.compile(r"[*?\[]")
# A name that stands for "some file in this directory" when only the directory is known.
_ANY_FILE = "_"


class ProjectRoot(NamedTuple):
    language: str
    directory: Path


def roots_for_files(repo_root: Path, files: list[str]) -> list[ProjectRoot]:
    """The projects that own the given files. Files of no known language are ignored."""
    roots: list[ProjectRoot] = []
    for file in files:
        adapter = adapter_for(file)
        if adapter is not None:
            _add_root(roots, adapter, file, repo_root)
    return roots


def roots_for_scopes(repo_root: Path, steps: list[PlanStep]) -> list[ProjectRoot]:
    """The projects a plan will touch, worked out before any file changes."""
    roots: list[ProjectRoot] = []
    for scope_entry in (entry for step in steps for entry in step.scope):
        adapter = adapter_for(scope_entry)
        if adapter is not None:
            _add_root(roots, adapter, _representative_path(scope_entry), repo_root)
        else:
            _add_roots_for_directory_glob(roots, scope_entry, repo_root)
    return roots


def _add_root(roots: list[ProjectRoot], adapter: LanguageAdapter, path: str, repo_root: Path) -> None:
    directory = find_project_root(path, repo_root, adapter.root_markers)
    if directory is None:
        return
    project_root = ProjectRoot(adapter.language, directory)
    if project_root not in roots:
        roots.append(project_root)


def _add_roots_for_directory_glob(roots: list[ProjectRoot], scope_entry: str, repo_root: Path) -> None:
    """A scope entry with no extension, such as 'tests/**'.

    Only languages that already have files under that directory are included,
    so a mixed repository does not need every language's tools for a plan
    that touches one of them.
    """
    directory_path = _literal_prefix(scope_entry)
    directory = repo_root / directory_path if directory_path else repo_root
    if not directory.is_dir():
        return
    extensions_present = {path.suffix.lower() for path in directory.rglob("*") if path.is_file()}
    probe_path = f"{directory_path}/{_ANY_FILE}" if directory_path else _ANY_FILE
    for adapter in REGISTRY.values():
        if extensions_present.intersection(adapter.extensions):
            _add_root(roots, adapter, probe_path, repo_root)


def _representative_path(scope_entry: str) -> str:
    """A concrete path inside the scope entry, for finding its project root."""
    if not _GLOB_CHARACTERS.search(scope_entry):
        return scope_entry
    return f"{_literal_prefix(scope_entry)}/{_ANY_FILE}"


def _literal_prefix(scope_entry: str) -> str:
    """The leading directories of a glob that contain no wildcard."""
    literal_parts = []
    for part in scope_entry.split("/"):
        if _GLOB_CHARACTERS.search(part):
            break
        literal_parts.append(part)
    return "/".join(literal_parts)
