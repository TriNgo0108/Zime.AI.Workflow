"""A fake tool runner: canned ruff / pyright / pytest output, no real tools."""
import json
import subprocess
from pathlib import Path

import pytest

CLEAN_JUNIT = '<testsuites><testsuite name="pytest" tests="1"><testcase classname="t" name="ok"/></testsuite></testsuites>'


def ruff_out(*findings):
    results = [
        {
            "ruleId": rule,
            "level": level,
            "message": {"text": message},
            "locations": [{"physicalLocation": {"artifactLocation": {"uri": file}, "region": {"startLine": line}}}],
        }
        for rule, level, file, line, message in findings
    ]
    return json.dumps({"version": "2.1.0", "runs": [{"results": results}]})


def pyright_out(*findings):
    return json.dumps(
        {
            "generalDiagnostics": [
                {"file": file, "severity": severity, "message": message, "rule": rule, "range": {"start": {"line": line - 1}}}
                for rule, severity, file, line, message in findings
            ]
        }
    )


def make_runner(ruff=None, pyright=None, junit=CLEAN_JUNIT, calls=None):
    """Returns a runner that answers by tool name."""

    def runner(argv, cwd, timeout):
        tool = Path(argv[0]).stem
        if calls is not None:
            calls.append(tool)
        if tool == "ruff":
            out = ruff if ruff is not None else ruff_out()
            return subprocess.CompletedProcess(argv, 1 if '"ruleId"' in out else 0, out, "")
        if tool == "pyright":
            out = pyright if pyright is not None else pyright_out()
            return subprocess.CompletedProcess(argv, 0, out, "")
        if tool == "pytest":
            Path(argv[argv.index("--junitxml") + 1]).write_text(junit, encoding="utf-8")
            return subprocess.CompletedProcess(argv, 1 if "<failure" in junit else 0, "", "")
        raise AssertionError(f"unexpected tool {tool}")

    return runner


@pytest.fixture
def tools(monkeypatch):
    """Pretend every tool is installed, except the names added to the returned set."""
    missing: set[str] = set()
    monkeypatch.setattr(
        "zime.adapters.base.resolve_executable", lambda name, root: None if name in missing else name
    )
    return missing
