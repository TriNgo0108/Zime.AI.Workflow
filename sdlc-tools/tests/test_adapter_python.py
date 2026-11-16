from pathlib import Path

from zime.adapters.base import ParseOutcome, ToolRun
from zime.adapters.python import PythonAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "python"
ROOT = Path("C:/work/proj")  # the root the fixtures were recorded under
CHECKS = {check.name: check for check in PythonAdapter().checks(ROOT)}
NO_REPORT = Path("does-not-exist.xml")


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def parse(check_name: str, stdout: str = "", return_code: int = 0, report_file: Path = NO_REPORT) -> ParseOutcome:
    return CHECKS[check_name].parser.parse(ToolRun(return_code, stdout, report_file, ROOT, ROOT))


def test_kinds():
    assert {check.name: check.kind for check in CHECKS.values()} == {
        "ruff": "static",
        "pyright": "static",
        "pytest": "tests",
    }


def test_ruff_fixture():
    findings = parse("ruff", stdout=fixture_text("ruff.sarif"), return_code=1).findings
    assert [(finding.rule, finding.file, finding.line) for finding in findings] == [
        ("F401", "src/a.py", 1),
        ("F401", "src/a.py", 2),
        ("PLR0133", "tests/test_a.py", 2),
    ]
    assert findings[0].level == "error" and "os" in findings[0].message


def test_ruff_clean():
    outcome = parse("ruff", stdout='{"version": "2.1.0", "runs": [{"results": []}]}')
    assert outcome.is_readable and outcome.findings == ()


def test_ruff_garbage_is_unreadable():
    assert not parse("ruff", stdout="Traceback (most recent call last)", return_code=2).is_readable


def test_ruff_empty_output_is_unreadable():
    assert parse("ruff", stdout="").failure_reason == "ruff output is not SARIF"


def test_pyright_fixture():
    findings = parse("pyright", stdout=fixture_text("pyright.json"), return_code=1).findings
    assert [(finding.rule, finding.file, finding.line, finding.level) for finding in findings] == [
        ("reportAssignmentType", "src/a.py", 9, "error"),
        ("reportArgumentType", "src/a.py", 10, "error"),
    ]


def test_pyright_garbage_is_unreadable():
    assert not parse("pyright", stdout="", return_code=3).is_readable


def test_pyright_fatal_exit_without_diagnostics_is_unreadable():
    assert not parse("pyright", stdout='{"generalDiagnostics": []}', return_code=2).is_readable


def test_pytest_fixture():
    findings = parse("pytest", report_file=FIXTURES / "pytest-junit.xml", return_code=1).findings
    assert [(finding.rule, finding.level, finding.file, finding.line) for finding in findings] == [
        ("test-failure", "error", "tests/test_a.py", 1),
        ("test-failure", "error", "tests/test_a.py", 5),
    ]
    assert findings[0].message == "test_one: assert 1 == 2"


def test_pytest_no_tests_collected_is_clean():
    outcome = parse("pytest", return_code=5)
    assert outcome.is_readable and outcome.findings == ()


def test_pytest_crash_is_unreadable():
    assert not parse("pytest", return_code=4).is_readable


def test_pytest_usage_error_with_stale_report_is_unreadable():
    assert not parse("pytest", report_file=FIXTURES / "pytest-junit.xml", return_code=2).is_readable


def test_pytest_arguments_write_the_report(tmp_path):
    arguments = CHECKS["pytest"].build_arguments(tmp_path / "r.xml")
    assert arguments[:2] == ["--junitxml", str(tmp_path / "r.xml")] and "junit_family=xunit1" in arguments
