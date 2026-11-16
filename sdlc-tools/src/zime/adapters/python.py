from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ..sarif import Finding
from .base import Adapter, Check, parse_junit, to_repo_rel

_PYRIGHT_LEVELS = {"error": "error", "warning": "warning", "information": "note"}


def _json(text: str, tool: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{tool} did not print JSON: {exc}") from exc


def parse_ruff(proc: subprocess.CompletedProcess[str], outfile: Path, root: Path, repo_root: Path) -> list[Finding]:
    if proc.returncode not in (0, 1):
        raise ValueError(f"ruff exited with {proc.returncode}")
    data = _json(proc.stdout, "ruff")
    if not isinstance(data, dict) or "runs" not in data:
        raise ValueError("ruff output is not SARIF")
    findings: list[Finding] = []
    for run in data["runs"]:
        for result in run.get("results", []):
            file, line = "", None
            locations = result.get("locations") or []
            if locations:
                physical = locations[0].get("physicalLocation", {})
                uri = physical.get("artifactLocation", {}).get("uri", "")
                file = to_repo_rel(uri, root, repo_root) if uri else ""
                line = physical.get("region", {}).get("startLine")
            findings.append(
                Finding(
                    check="ruff",
                    rule=result.get("ruleId") or "ruff",
                    level=result.get("level", "error"),
                    file=file,
                    line=line,
                    message=result.get("message", {}).get("text", ""),
                )
            )
    return findings


def parse_pyright(proc: subprocess.CompletedProcess[str], outfile: Path, root: Path, repo_root: Path) -> list[Finding]:
    data = _json(proc.stdout, "pyright")
    if not isinstance(data, dict) or "generalDiagnostics" not in data:
        raise ValueError("pyright output has no generalDiagnostics")
    findings: list[Finding] = []
    for diag in data["generalDiagnostics"]:
        start = diag.get("range", {}).get("start", {})
        file = diag.get("file", "")
        findings.append(
            Finding(
                check="pyright",
                rule=diag.get("rule") or "pyright",
                level=_PYRIGHT_LEVELS.get(diag.get("severity", "error"), "error"),
                file=to_repo_rel(file, root, repo_root) if file else "",
                line=start["line"] + 1 if "line" in start else None,
                message=diag.get("message", ""),
            )
        )
    if proc.returncode not in (0, 1) and not findings:
        raise ValueError(f"pyright exited with {proc.returncode}")
    return findings


def parse_pytest(proc: subprocess.CompletedProcess[str], outfile: Path, root: Path, repo_root: Path) -> list[Finding]:
    if proc.returncode == 5:  # no tests collected
        return []
    if not outfile.is_file():
        raise ValueError(f"pytest exited with {proc.returncode} and wrote no report")
    if proc.returncode not in (0, 1):
        raise ValueError(f"pytest exited with {proc.returncode}")
    return parse_junit("pytest", outfile, root, repo_root, zero_based_lines=True)


class PythonAdapter(Adapter):
    language = "python"
    extensions = (".py", ".pyi")
    root_markers = ("pyproject.toml", "setup.py", "setup.cfg")

    def checks(self, root: Path) -> list[Check]:
        return [
            Check("ruff", "static", "ruff", lambda out: ["check", "--output-format", "sarif", "."], parse_ruff),
            Check("pyright", "static", "pyright", lambda out: ["--outputjson"], parse_pyright),
            Check(
                "pytest",
                "tests",
                "pytest",
                lambda out: ["--junitxml", str(out), "-o", "junit_family=xunit1", "-q"],
                parse_pytest,
            ),
        ]
