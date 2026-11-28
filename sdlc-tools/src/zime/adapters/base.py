"""What every language adapter shares.

Two strategies meet here. A `LanguageAdapter` says which checks a language
has. Each `Check` carries an `OutputParser` that knows how to read that one
tool's output. `run_check` runs a check and reports a status; it never raises
for a tool that is missing, slow or broken.
"""

import json
import posixpath
import re
import shutil
import subprocess
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote

from zime.check_status import CheckStatus
from zime.config import Config
from zime.sarif import Finding

CommandRunner = Callable[[list[str], Path, int], "subprocess.CompletedProcess[str]"]
ArgumentBuilder = Callable[[Path], list[str]]

REPORT_FILE_PLACEHOLDER = "{outfile}"
FILE_URI_PREFIX = "file://"
_WINDOWS_DRIVE_PATH = re.compile(r"^[A-Za-z]:/")
_URI_DRIVE_PATH = re.compile(r"^/[A-Za-z]:")
_UNSAFE_FILE_NAME_CHARACTERS = re.compile(r"[^A-Za-z0-9_.-]")


# --- reading a tool's output ----------------------------------------------------


@dataclass(frozen=True)
class ToolRun:
    """Everything a parser may need from one finished tool run."""

    return_code: int
    stdout: str
    report_file: Path
    project_root: Path
    repo_root: Path

    def repo_relative(self, tool_path: str) -> str:
        return to_repo_relative_path(tool_path, self.project_root, self.repo_root)


@dataclass(frozen=True)
class ParseOutcome:
    """Either the findings a tool reported, or the reason its output could not be read."""

    findings: tuple[Finding, ...] = ()
    failure_reason: str | None = None

    @classmethod
    def parsed(cls, findings: list[Finding]) -> "ParseOutcome":
        return cls(findings=tuple(findings))

    @classmethod
    def unreadable(cls, reason: str) -> "ParseOutcome":
        return cls(failure_reason=reason)

    @property
    def is_readable(self) -> bool:
        return self.failure_reason is None


class OutputParser(ABC):
    """Reads one tool's output. Unreadable output is an outcome, not an exception."""

    @abstractmethod
    def parse(self, tool_run: ToolRun) -> ParseOutcome: ...


# --- checks and adapters ----------------------------------------------------------


@dataclass(frozen=True)
class Check:
    name: str
    kind: str  # static | tests
    executable: str
    # Given the report file, returns the arguments after the executable. None = not configured.
    build_arguments: ArgumentBuilder | None
    parser: OutputParser


class LanguageAdapter(ABC):
    """The checks one language has, and how to recognise its files and projects."""

    language: str = ""
    extensions: tuple[str, ...] = ()
    root_markers: tuple[str, ...] = ()

    @abstractmethod
    def checks(self, project_root: Path) -> list[Check]: ...


@dataclass(frozen=True)
class CheckContext:
    """Where and how a check runs."""

    language: str
    project_root: Path
    repo_root: Path
    config: Config
    report_directory: Path


class CheckResult(NamedTuple):
    status: str
    findings: list[Finding]


def run_subprocess(
    command_line: list[str], working_directory: Path, timeout_seconds: int
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command_line,
        cwd=working_directory,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
    )


def run_check(check: Check, context: CheckContext, runner: CommandRunner = run_subprocess) -> CheckResult:
    """Run one check. A check that could not run never reports 'ok'."""
    context.report_directory.mkdir(parents=True, exist_ok=True)
    report_file = context.report_directory / (_UNSAFE_FILE_NAME_CHARACTERS.sub("_", check.name) + ".out")
    report_file.unlink(missing_ok=True)

    command = _build_command(check, context, report_file)
    if command is None:
        return CheckResult(CheckStatus.NOT_CONFIGURED, [])
    executable_path = resolve_executable(command[0], context.project_root)
    if executable_path is None:
        return CheckResult(CheckStatus.TOOL_MISSING, [])

    try:
        completed = runner([executable_path, *command[1:]], context.project_root, context.config.check_timeout_seconds)
    except subprocess.TimeoutExpired:
        return CheckResult(CheckStatus.TIMEOUT, [])
    except OSError:
        return CheckResult(CheckStatus.TOOL_MISSING, [])

    tool_run = ToolRun(
        completed.returncode, completed.stdout or "", report_file, context.project_root, context.repo_root
    )
    outcome = check.parser.parse(tool_run)
    if not outcome.is_readable:
        return CheckResult(CheckStatus.TOOL_FAILURE, [])
    findings = [replace(finding, check=check.name) for finding in outcome.findings]
    return CheckResult(CheckStatus.FINDINGS if findings else CheckStatus.OK, findings)


def _build_command(check: Check, context: CheckContext, report_file: Path) -> list[str] | None:
    """The command line for a check: the override from sdlc.yaml if there is one, else the default."""
    override = context.config.commands.get(context.language, {}).get(check.name)
    if override:
        return [part.replace(REPORT_FILE_PLACEHOLDER, str(report_file)) for part in override]
    if check.build_arguments is None:
        return None
    return [check.executable, *check.build_arguments(report_file)]


# --- helpers shared by parsers ------------------------------------------------------


def decode_json(text: str) -> object | None:
    """The decoded document, or None when the text is not JSON."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def read_text_file(path: Path) -> str | None:
    """The file's text, or None when it is missing or unreadable."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def first_line(text: str, fallback: str = "failed") -> str:
    lines = text.strip().splitlines()
    return lines[0].strip() if lines else fallback


# --- paths and executables ----------------------------------------------------------


def resolve_executable(name: str, project_root: Path) -> str | None:
    """Prefer the project's own tools over whatever is on PATH."""
    project_tool_locations = (
        project_root / ".venv" / "Scripts" / f"{name}.exe",
        project_root / ".venv" / "bin" / name,
        project_root / "node_modules" / ".bin" / f"{name}.cmd",
        project_root / "node_modules" / ".bin" / name,
    )
    for location in project_tool_locations:
        if location.is_file():
            return str(location)
    return shutil.which(name)


def to_repo_relative_path(tool_path: str, project_root: Path, repo_root: Path) -> str:
    """Turn a path a tool printed into a repo-relative path with forward slashes.

    Tools print absolute paths, file:// URIs, or paths relative to the project
    root, with either separator. A path outside the repository is returned
    as it is, with forward slashes, so it stays recognisable.
    """
    path = tool_path.strip()
    if path.startswith(FILE_URI_PREFIX):
        path = unquote(path[len(FILE_URI_PREFIX) :])
        if _URI_DRIVE_PATH.match(path):
            path = path[1:]
    path = path.replace("\\", "/")
    repo = repo_root.as_posix().rstrip("/")

    is_absolute = path.startswith("/") or bool(_WINDOWS_DRIVE_PATH.match(path))
    if not is_absolute:
        return posixpath.normpath(posixpath.join(_project_prefix(project_root, repo_root), path))

    # Windows paths differ in drive-letter case between tools.
    is_windows_path = bool(_WINDOWS_DRIVE_PATH.match(path)) or bool(_WINDOWS_DRIVE_PATH.match(repo))
    comparable_path, comparable_repo = (path.casefold(), repo.casefold()) if is_windows_path else (path, repo)
    if comparable_path.startswith(comparable_repo + "/"):
        return posixpath.normpath(path[len(repo) + 1 :])
    return path


def _project_prefix(project_root: Path, repo_root: Path) -> str:
    if not project_root.is_relative_to(repo_root):
        return ""
    prefix = project_root.relative_to(repo_root).as_posix()
    return "" if prefix == "." else prefix


def find_project_root(path: str, repo_root: Path, root_markers: tuple[str, ...]) -> Path | None:
    """Nearest ancestor directory of the path that holds a marker file.

    The path itself need not exist: it may be a file the plan will create.
    """
    directory = (repo_root / path).parent
    while True:
        if directory.is_dir() and any((directory / marker).exists() for marker in root_markers):
            return directory
        if directory == repo_root or repo_root not in directory.parents:
            return None
        directory = directory.parent
