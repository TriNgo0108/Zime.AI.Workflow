"""What every language adapter shares: the Check shape, running one check,
finding executables and normalising the paths tools print."""
from __future__ import annotations

import posixpath
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import unquote

from ..config import Config
from ..sarif import Finding

Runner = Callable[[list[str], Path, int], "subprocess.CompletedProcess[str]"]
Parser = Callable[["subprocess.CompletedProcess[str]", Path, Path, Path], list[Finding]]

_DRIVE = re.compile(r"^[A-Za-z]:/")


def default_runner(argv: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
    )


@dataclass(frozen=True)
class Check:
    name: str
    kind: str  # static | tests
    tool: str  # executable name
    # Given the output file, returns the arguments after the executable. None = not configured.
    args: Callable[[Path], list[str]] | None
    # (process, output file, project root, repo root) -> findings. Raises ValueError on unparseable output.
    parse: Parser


class Adapter:
    language: str = ""
    extensions: tuple[str, ...] = ()
    root_markers: tuple[str, ...] = ()

    def checks(self, root: Path) -> list[Check]:
        raise NotImplementedError


def resolve_executable(name: str, root: Path) -> str | None:
    """Prefer the project's own tools over whatever is on PATH."""
    for candidate in (
        root / ".venv" / "Scripts" / f"{name}.exe",
        root / ".venv" / "bin" / name,
        root / "node_modules" / ".bin" / f"{name}.cmd",
        root / "node_modules" / ".bin" / name,
    ):
        if candidate.is_file():
            return str(candidate)
    return shutil.which(name)


def to_repo_rel(path: str, root: Path, repo_root: Path) -> str:
    """Turn a path a tool printed (absolute, file:// URI or relative to the
    project root, either separator) into a repo-relative posix path."""
    text = path.strip()
    if text.startswith("file://"):
        text = unquote(text[len("file://"):])
        if re.match(r"^/[A-Za-z]:", text):
            text = text[1:]
    text = text.replace("\\", "/")
    repo = repo_root.as_posix().rstrip("/")

    if text.startswith("/") or _DRIVE.match(text):
        windows = bool(_DRIVE.match(text)) or bool(_DRIVE.match(repo))
        left, right = (text.casefold(), repo.casefold()) if windows else (text, repo)
        if left.startswith(right + "/"):
            return posixpath.normpath(text[len(repo) + 1 :])
        return text  # outside the repository: leave it recognisable

    try:
        rel_root = root.relative_to(repo_root).as_posix()
    except ValueError:
        rel_root = ""
    if rel_root == ".":
        rel_root = ""
    return posixpath.normpath(posixpath.join(rel_root, text))


def find_root(path: str, repo_root: Path, markers: tuple[str, ...]) -> Path | None:
    """Nearest ancestor directory of the path that holds a marker file. The
    path itself need not exist (a file the plan will create)."""
    current = (repo_root / path).parent
    while True:
        if current.is_dir() and any((current / marker).exists() for marker in markers):
            return current
        if current == repo_root or repo_root not in current.parents:
            return None
        current = current.parent


def run_check(
    check: Check,
    language: str,
    root: Path,
    repo_root: Path,
    cfg: Config,
    outdir: Path,
    runner: Runner = default_runner,
) -> tuple[str, list[Finding]]:
    """Run one check. Returns (status, findings); a check that could not run
    never reports 'ok'."""
    outdir.mkdir(parents=True, exist_ok=True)
    outfile = outdir / (re.sub(r"[^A-Za-z0-9_.-]", "_", check.name) + ".out")
    if outfile.exists():
        outfile.unlink()

    override = cfg.commands.get(language, {}).get(check.name)
    if override:
        tool = override[0]
        rest = [arg.replace("{outfile}", str(outfile)) for arg in override[1:]]
    elif check.args is None:
        return "not-configured", []
    else:
        tool, rest = check.tool, check.args(outfile)

    executable = resolve_executable(tool, root)
    if executable is None:
        return "tool-missing", []
    try:
        proc = runner([executable, *rest], root, cfg.check_timeout_seconds)
    except subprocess.TimeoutExpired:
        return "timeout", []
    except OSError:
        return "tool-missing", []
    try:
        findings = check.parse(proc, outfile, root, repo_root)
    except ValueError:
        return "tool-failure", []
    return ("findings" if findings else "ok"), findings


def parse_junit(
    check: str,
    outfile: Path,
    root: Path,
    repo_root: Path,
    zero_based_lines: bool,
    classname_is_file: bool = False,
) -> list[Finding]:
    """Failed and errored test cases from a JUnit XML file.

    `classname_is_file` is for reporters (vitest) that put the test file in
    `classname` and the line only in the failure text as `<file>:<line>:<col>`.
    """
    try:
        tree = ET.parse(outfile)
    except (ET.ParseError, OSError) as exc:
        raise ValueError(f"unreadable JUnit XML: {exc}") from exc
    findings: list[Finding] = []
    for suite_or_case in tree.iter():
        if suite_or_case.tag != "testcase":
            continue
        case = suite_or_case
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is None:
            continue
        file = case.get("file") or ""
        line: int | None = None
        raw_line = case.get("line")
        if raw_line is not None and raw_line.isdigit():
            line = int(raw_line) + (1 if zero_based_lines else 0)
        if not file and classname_is_file:
            file = case.get("classname") or ""
            located = re.search(re.escape(file) + r":(\d+):\d+", problem.text or "") if file else None
            if located:
                line = int(located.group(1))
        detail = (problem.get("message") or problem.text or "").strip().splitlines()
        first = detail[0].strip() if detail else "failed"
        name = case.get("name") or "test"
        findings.append(
            Finding(
                check=check,
                rule="test-failure",
                level="error",
                file=to_repo_rel(file, root, repo_root) if file else "",
                line=line,
                message=f"{name}: {first}",
            )
        )
    return findings
