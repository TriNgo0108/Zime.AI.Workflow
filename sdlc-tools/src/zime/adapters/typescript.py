from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from ..sarif import Finding
from .base import Adapter, Check, parse_junit, to_repo_rel

_TSC_LINE = re.compile(r"^(.+?)\((\d+),\d+\): (error|warning) (TS\d+): (.*)$")


def parse_tsc(proc: subprocess.CompletedProcess[str], outfile: Path, root: Path, repo_root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for raw in (proc.stdout or "").splitlines():
        match = _TSC_LINE.match(raw.strip())
        if match:
            file, line, level, rule, message = match.groups()
            findings.append(Finding("tsc", rule, level, to_repo_rel(file, root, repo_root), int(line), message))
    if proc.returncode != 0 and not findings:
        # e.g. "error TS5023: Unknown compiler option" or a missing compiler: nothing was checked
        raise ValueError(f"tsc exited with {proc.returncode} and reported no file diagnostics")
    return findings


def parse_eslint(proc: subprocess.CompletedProcess[str], outfile: Path, root: Path, repo_root: Path) -> list[Finding]:
    if proc.returncode not in (0, 1):
        raise ValueError(f"eslint exited with {proc.returncode}")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ValueError(f"eslint did not print JSON: {exc}") from exc
    if not isinstance(data, list):
        raise ValueError("eslint output is not a list of file results")
    findings: list[Finding] = []
    for entry in data:
        file = to_repo_rel(entry.get("filePath", ""), root, repo_root) if entry.get("filePath") else ""
        for message in entry.get("messages", []):
            findings.append(
                Finding(
                    check="eslint",
                    rule=message.get("ruleId") or "eslint",
                    level="error" if message.get("severity") == 2 else "warning",
                    file=file,
                    line=message.get("line"),
                    message=message.get("message", ""),
                )
            )
    return findings


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0].strip() if lines else "failed"


def parse_jest(outfile: Path, root: Path, repo_root: Path) -> list[Finding]:
    try:
        data = json.loads(outfile.read_text(encoding="utf-8"))
        suites = data["testResults"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"unreadable jest report: {exc}") from exc
    findings: list[Finding] = []
    for suite in suites:
        file = to_repo_rel(suite.get("name", ""), root, repo_root) if suite.get("name") else ""
        failed = [a for a in suite.get("assertionResults", []) if a.get("status") == "failed"]
        for assertion in failed:
            location = assertion.get("location") or {}
            messages = assertion.get("failureMessages") or [""]
            name = assertion.get("fullName") or assertion.get("title") or "test"
            findings.append(
                Finding("tests", "test-failure", "error", file, location.get("line"), f"{name}: {_first_line(messages[0])}")
            )
        if suite.get("status") == "failed" and not failed:
            # the file could not even run (syntax error, failed import)
            findings.append(
                Finding("tests", "test-failure", "error", file, None, f"suite failed to run: {_first_line(suite.get('message') or '')}")
            )
    return findings


def parse_tests(proc: subprocess.CompletedProcess[str], outfile: Path, root: Path, repo_root: Path) -> list[Finding]:
    """vitest writes JUnit XML, jest writes JSON; tell them apart by content so
    a command set in sdlc.yaml can use either format."""
    if not outfile.is_file():
        raise ValueError(f"the test runner exited with {proc.returncode} and wrote no report")
    try:
        head = outfile.read_text(encoding="utf-8").lstrip()[:1]
    except OSError as exc:
        raise ValueError(f"unreadable test report: {exc}") from exc
    if head == "<":
        return parse_junit("tests", outfile, root, repo_root, zero_based_lines=False, classname_is_file=True)
    return parse_jest(outfile, root, repo_root)


def _dependencies(root: Path) -> set[str]:
    try:
        data = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    if not isinstance(data, dict):
        return set()
    names: set[str] = set()
    for key in ("dependencies", "devDependencies"):
        if isinstance(data.get(key), dict):
            names.update(data[key])
    return names


class TypeScriptAdapter(Adapter):
    language = "typescript"
    extensions = (".ts", ".tsx", ".mts", ".cts")
    root_markers = ("package.json",)

    def checks(self, root: Path) -> list[Check]:
        has_tsconfig = (root / "tsconfig.json").is_file()
        deps = _dependencies(root)
        if "vitest" in deps:
            test_tool, test_args = "vitest", lambda out: ["run", "--reporter=junit", f"--outputFile={out}"]
        elif "jest" in deps:
            test_tool, test_args = "jest", lambda out: ["--json", f"--outputFile={out}"]
        else:
            test_tool, test_args = "", None
        return [
            Check("tsc", "static", "tsc", (lambda out: ["--noEmit", "--pretty", "false"]) if has_tsconfig else None, parse_tsc),
            Check("eslint", "static", "eslint", lambda out: ["-f", "json", "."], parse_eslint),
            Check("tests", "tests", test_tool, test_args, parse_tests),
        ]
