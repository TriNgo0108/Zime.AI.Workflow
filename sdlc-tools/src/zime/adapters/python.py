"""Python: ruff, pyright and pytest."""

from pathlib import Path

from zime.adapters.base import Check, LanguageAdapter, OutputParser, ParseOutcome, ToolRun, decode_json
from zime.adapters.junit import JunitDialect, read_junit_report
from zime.plan import CheckKind
from zime.sarif import Finding, Level

# Exit codes that mean the tool ran normally: 0 = clean, 1 = it found problems.
_RAN_NORMALLY = (0, 1)
PYTEST_NO_TESTS_COLLECTED = 5
_PYRIGHT_LEVELS = {"error": Level.ERROR, "warning": Level.WARNING, "information": Level.NOTE}
_PYTEST_DIALECT = JunitDialect(lines_are_zero_based=True)


class RuffSarifParser(OutputParser):
    """`ruff check --output-format sarif` prints a SARIF document on stdout."""

    def parse(self, tool_run: ToolRun) -> ParseOutcome:
        if tool_run.return_code not in _RAN_NORMALLY:
            return ParseOutcome.unreadable(f"ruff exited with {tool_run.return_code}")
        document = decode_json(tool_run.stdout)
        if not isinstance(document, dict) or "runs" not in document:
            return ParseOutcome.unreadable("ruff output is not SARIF")
        return ParseOutcome.parsed(
            [self._to_finding(result, tool_run) for run in document["runs"] for result in run.get("results", [])]
        )

    @staticmethod
    def _to_finding(result: dict, tool_run: ToolRun) -> Finding:
        file, line = "", None
        locations = result.get("locations") or []
        if locations:
            physical_location = locations[0].get("physicalLocation", {})
            uri = physical_location.get("artifactLocation", {}).get("uri", "")
            file = tool_run.repo_relative(uri) if uri else ""
            line = physical_location.get("region", {}).get("startLine")
        return Finding(
            check="",
            rule=result.get("ruleId") or "ruff",
            level=result.get("level", Level.ERROR),
            file=file,
            line=line,
            message=result.get("message", {}).get("text", ""),
        )


class PyrightJsonParser(OutputParser):
    """`pyright --outputjson` prints its diagnostics as JSON on stdout."""

    def parse(self, tool_run: ToolRun) -> ParseOutcome:
        document = decode_json(tool_run.stdout)
        if not isinstance(document, dict) or "generalDiagnostics" not in document:
            return ParseOutcome.unreadable("pyright output has no generalDiagnostics")
        findings = [self._to_finding(diagnostic, tool_run) for diagnostic in document["generalDiagnostics"]]
        if tool_run.return_code not in _RAN_NORMALLY and not findings:
            return ParseOutcome.unreadable(f"pyright exited with {tool_run.return_code}")
        return ParseOutcome.parsed(findings)

    @staticmethod
    def _to_finding(diagnostic: dict, tool_run: ToolRun) -> Finding:
        start = diagnostic.get("range", {}).get("start", {})
        file = diagnostic.get("file", "")
        return Finding(
            check="",
            rule=diagnostic.get("rule") or "pyright",
            level=_PYRIGHT_LEVELS.get(diagnostic.get("severity", "error"), Level.ERROR),
            file=tool_run.repo_relative(file) if file else "",
            line=start["line"] + 1 if "line" in start else None,  # pyright counts lines from 0
            message=diagnostic.get("message", ""),
        )


class PytestReportParser(OutputParser):
    """`pytest --junitxml` writes a JUnit report to the report file."""

    def parse(self, tool_run: ToolRun) -> ParseOutcome:
        if tool_run.return_code == PYTEST_NO_TESTS_COLLECTED:
            return ParseOutcome.parsed([])
        if not tool_run.report_file.is_file():
            return ParseOutcome.unreadable(f"pytest exited with {tool_run.return_code} and wrote no report")
        if tool_run.return_code not in _RAN_NORMALLY:
            return ParseOutcome.unreadable(f"pytest exited with {tool_run.return_code}")
        return read_junit_report(tool_run, _PYTEST_DIALECT)


def _ruff_arguments(_report_file: Path) -> list[str]:
    return ["check", "--output-format", "sarif", "."]


def _pyright_arguments(_report_file: Path) -> list[str]:
    return ["--outputjson"]


def _pytest_arguments(report_file: Path) -> list[str]:
    return ["--junitxml", str(report_file), "-o", "junit_family=xunit1", "-q"]


class PythonAdapter(LanguageAdapter):
    language = "python"
    extensions = (".py", ".pyi")
    root_markers = ("pyproject.toml", "setup.py", "setup.cfg")

    def checks(self, project_root: Path) -> list[Check]:  # noqa: ARG002 - the checks do not depend on the project
        return [
            Check("ruff", CheckKind.STATIC, "ruff", _ruff_arguments, RuffSarifParser()),
            Check("pyright", CheckKind.STATIC, "pyright", _pyright_arguments, PyrightJsonParser()),
            Check("pytest", CheckKind.TESTS, "pytest", _pytest_arguments, PytestReportParser()),
        ]
