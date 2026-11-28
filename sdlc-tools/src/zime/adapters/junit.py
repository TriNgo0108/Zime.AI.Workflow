"""Failed tests from a JUnit XML report, the format pytest and vitest both write."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from zime.adapters.base import ParseOutcome, ToolRun, first_line
from zime.sarif import Finding, Level

TEST_FAILURE_RULE = "test-failure"
_FAILURE_ELEMENTS = ("failure", "error")


@dataclass(frozen=True)
class JunitDialect:
    """How one test runner fills in a JUnit report."""

    # pytest numbers lines from 0; other runners from 1.
    lines_are_zero_based: bool = False
    # vitest puts the test file in `classname` and the line only in the failure text.
    classname_is_file: bool = False


def read_junit_report(tool_run: ToolRun, dialect: JunitDialect) -> ParseOutcome:
    try:
        report = ET.parse(tool_run.report_file)
    except (ET.ParseError, OSError) as error:
        return ParseOutcome.unreadable(f"unreadable JUnit XML: {error}")

    findings = []
    for test_case in report.iter("testcase"):
        failure = _find_failure(test_case)
        if failure is not None:
            findings.append(_to_finding(test_case, failure, tool_run, dialect))
    return ParseOutcome.parsed(findings)


def _find_failure(test_case: ET.Element) -> ET.Element | None:
    for element_name in _FAILURE_ELEMENTS:
        failure = test_case.find(element_name)
        if failure is not None:
            return failure
    return None


def _to_finding(test_case: ET.Element, failure: ET.Element, tool_run: ToolRun, dialect: JunitDialect) -> Finding:
    file = test_case.get("file") or ""
    line = _line_attribute(test_case, dialect)
    if not file and dialect.classname_is_file:
        file = test_case.get("classname") or ""
        line = _line_in_failure_text(file, failure.text or "")

    test_name = test_case.get("name") or "test"
    summary = first_line(failure.get("message") or failure.text or "")
    return Finding(
        check="",
        rule=TEST_FAILURE_RULE,
        level=Level.ERROR,
        file=tool_run.repo_relative(file) if file else "",
        line=line,
        message=f"{test_name}: {summary}",
    )


def _line_attribute(test_case: ET.Element, dialect: JunitDialect) -> int | None:
    raw_line = test_case.get("line")
    if raw_line is None or not raw_line.isdigit():
        return None
    return int(raw_line) + (1 if dialect.lines_are_zero_based else 0)


def _line_in_failure_text(file: str, failure_text: str) -> int | None:
    """vitest prints the location as '<file>:<line>:<column>' inside the failure text."""
    if not file:
        return None
    location = re.search(re.escape(file) + r":(\d+):\d+", failure_text)
    return int(location.group(1)) if location else None
