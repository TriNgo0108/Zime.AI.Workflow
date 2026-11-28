"""TypeScript: tsc, eslint, and vitest or jest."""

import re
from pathlib import Path

from zime.adapters.base import (
    ArgumentBuilder,
    Check,
    LanguageAdapter,
    OutputParser,
    ParseOutcome,
    ToolRun,
    decode_json,
    first_line,
    read_text_file,
)
from zime.adapters.junit import TEST_FAILURE_RULE, JunitDialect, read_junit_report
from zime.plan import CheckKind
from zime.sarif import Finding, Level

# Exit codes that mean the tool ran normally: 0 = clean, 1 = it found problems.
_RAN_NORMALLY = (0, 1)
ESLINT_ERROR_SEVERITY = 2
_TSC_DIAGNOSTIC_LINE = re.compile(r"^(.+?)\((\d+),\d+\): (error|warning) (TS\d+): (.*)$")
_VITEST_DIALECT = JunitDialect(classname_is_file=True)
_XML_START = "<"


class TscOutputParser(OutputParser):
    """`tsc --pretty false` prints one line per diagnostic: file(line,col): error TS1234: message."""

    def parse(self, tool_run: ToolRun) -> ParseOutcome:
        findings = []
        for output_line in tool_run.stdout.splitlines():
            diagnostic = _TSC_DIAGNOSTIC_LINE.match(output_line.strip())
            if diagnostic:
                file, line, level, rule, message = diagnostic.groups()
                findings.append(Finding("", rule, level, tool_run.repo_relative(file), int(line), message))
        if tool_run.return_code != 0 and not findings:
            # For example "error TS5023: Unknown compiler option": nothing was checked.
            return ParseOutcome.unreadable(f"tsc exited with {tool_run.return_code} and reported no file diagnostics")
        return ParseOutcome.parsed(findings)


class EslintJsonParser(OutputParser):
    """`eslint -f json` prints a list of per-file results on stdout."""

    def parse(self, tool_run: ToolRun) -> ParseOutcome:
        if tool_run.return_code not in _RAN_NORMALLY:
            return ParseOutcome.unreadable(f"eslint exited with {tool_run.return_code}")
        file_results = decode_json(tool_run.stdout)
        if not isinstance(file_results, list):
            return ParseOutcome.unreadable("eslint output is not a list of file results")

        findings = []
        for file_result in file_results:
            file_path = file_result.get("filePath")
            file = tool_run.repo_relative(file_path) if file_path else ""
            findings += [self._to_finding(message, file) for message in file_result.get("messages", [])]
        return ParseOutcome.parsed(findings)

    @staticmethod
    def _to_finding(message: dict, file: str) -> Finding:
        return Finding(
            check="",
            rule=message.get("ruleId") or "eslint",
            level=Level.ERROR if message.get("severity") == ESLINT_ERROR_SEVERITY else Level.WARNING,
            file=file,
            line=message.get("line"),
            message=message.get("message", ""),
        )


class JestReportParser(OutputParser):
    """`jest --json --outputFile` writes one JSON document with a result per test file."""

    def parse(self, tool_run: ToolRun) -> ParseOutcome:
        report = decode_json(read_text_file(tool_run.report_file) or "")
        if not isinstance(report, dict) or not isinstance(report.get("testResults"), list):
            return ParseOutcome.unreadable("unreadable jest report")

        findings = []
        for suite in report["testResults"]:
            file = tool_run.repo_relative(suite["name"]) if suite.get("name") else ""
            failed_tests = [test for test in suite.get("assertionResults", []) if test.get("status") == "failed"]
            findings += [self._failed_test_finding(test, file) for test in failed_tests]
            if suite.get("status") == "failed" and not failed_tests:
                # The file could not even run (syntax error, failed import).
                findings.append(
                    self._finding(file, None, f"suite failed to run: {first_line(suite.get('message') or '')}")
                )
        return ParseOutcome.parsed(findings)

    def _failed_test_finding(self, test: dict, file: str) -> Finding:
        location = test.get("location") or {}
        failure_messages = test.get("failureMessages") or [""]
        test_name = test.get("fullName") or test.get("title") or "test"
        return self._finding(file, location.get("line"), f"{test_name}: {first_line(failure_messages[0])}")

    @staticmethod
    def _finding(file: str, line: int | None, message: str) -> Finding:
        return Finding("", TEST_FAILURE_RULE, Level.ERROR, file, line, message)


class VitestReportParser(OutputParser):
    """`vitest run --reporter=junit` writes a JUnit report to the report file."""

    def parse(self, tool_run: ToolRun) -> ParseOutcome:
        return read_junit_report(tool_run, _VITEST_DIALECT)


class TestReportParser(OutputParser):
    """Reads whichever report the test runner wrote.

    The format is recognised from the content, so a command set in sdlc.yaml
    can use either runner.
    """

    __test__ = False  # not a pytest test class, despite the name

    def parse(self, tool_run: ToolRun) -> ParseOutcome:
        report_text = read_text_file(tool_run.report_file)
        if report_text is None:
            return ParseOutcome.unreadable(f"the test runner exited with {tool_run.return_code} and wrote no report")
        format_parser = VitestReportParser() if report_text.lstrip().startswith(_XML_START) else JestReportParser()
        return format_parser.parse(tool_run)


def _tsc_arguments(_report_file: Path) -> list[str]:
    return ["--noEmit", "--pretty", "false"]


def _eslint_arguments(_report_file: Path) -> list[str]:
    return ["-f", "json", "."]


def _vitest_arguments(report_file: Path) -> list[str]:
    return ["run", "--reporter=junit", f"--outputFile={report_file}"]


def _jest_arguments(report_file: Path) -> list[str]:
    return ["--json", f"--outputFile={report_file}"]


# Test runners in order of preference, recognised by their package name.
_TEST_RUNNERS: tuple[tuple[str, ArgumentBuilder], ...] = (
    ("vitest", _vitest_arguments),
    ("jest", _jest_arguments),
)


def _declared_packages(project_root: Path) -> set[str]:
    """Package names in package.json's dependencies and devDependencies."""
    manifest = decode_json(read_text_file(project_root / "package.json") or "")
    if not isinstance(manifest, dict):
        return set()
    packages: set[str] = set()
    for section in ("dependencies", "devDependencies"):
        if isinstance(manifest.get(section), dict):
            packages.update(manifest[section])
    return packages


class TypeScriptAdapter(LanguageAdapter):
    language = "typescript"
    extensions = (".ts", ".tsx", ".mts", ".cts")
    root_markers = ("package.json",)

    def checks(self, project_root: Path) -> list[Check]:
        has_tsconfig = (project_root / "tsconfig.json").is_file()
        return [
            Check("tsc", CheckKind.STATIC, "tsc", _tsc_arguments if has_tsconfig else None, TscOutputParser()),
            Check("eslint", CheckKind.STATIC, "eslint", _eslint_arguments, EslintJsonParser()),
            self._tests_check(project_root),
        ]

    @staticmethod
    def _tests_check(project_root: Path) -> Check:
        packages = _declared_packages(project_root)
        for runner_name, build_arguments in _TEST_RUNNERS:
            if runner_name in packages:
                return Check("tests", CheckKind.TESTS, runner_name, build_arguments, TestReportParser())
        # No known runner: the check exists but is not configured, which blocks a review.
        return Check("tests", CheckKind.TESTS, "", None, TestReportParser())
