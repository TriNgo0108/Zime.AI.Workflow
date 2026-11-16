import subprocess
from pathlib import Path

import pytest

from zime.adapters.python import PythonAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "python"
ROOT = Path("C:/work/proj")  # the root the fixtures were recorded under
CHECKS = {c.name: c for c in PythonAdapter().checks(ROOT)}


def fx(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def parse(name: str, stdout: str = "", rc: int = 0, outfile: Path | None = None):
    proc = subprocess.CompletedProcess([name], rc, stdout, "")
    return CHECKS[name].parse(proc, outfile or Path("does-not-exist.xml"), ROOT, ROOT)


def test_kinds():
    assert {c.name: c.kind for c in CHECKS.values()} == {"ruff": "static", "pyright": "static", "pytest": "tests"}


def test_ruff_fixture():
    findings = parse("ruff", stdout=fx("ruff.sarif"), rc=1)
    assert [(f.rule, f.file, f.line) for f in findings] == [
        ("F401", "src/a.py", 1),
        ("F401", "src/a.py", 2),
        ("PLR0133", "tests/test_a.py", 2),
    ]
    assert findings[0].check == "ruff" and findings[0].level == "error" and "os" in findings[0].message


def test_ruff_clean():
    assert parse("ruff", stdout='{"version": "2.1.0", "runs": [{"results": []}]}', rc=0) == []


def test_ruff_garbage_is_tool_failure():
    with pytest.raises(ValueError):
        parse("ruff", stdout="Traceback (most recent call last)", rc=2)


def test_ruff_empty_output_is_tool_failure():
    with pytest.raises(ValueError):
        parse("ruff", stdout="", rc=0)


def test_pyright_fixture():
    findings = parse("pyright", stdout=fx("pyright.json"), rc=1)
    assert [(f.rule, f.file, f.line, f.level) for f in findings] == [
        ("reportAssignmentType", "src/a.py", 9, "error"),
        ("reportArgumentType", "src/a.py", 10, "error"),
    ]


def test_pyright_garbage_is_tool_failure():
    with pytest.raises(ValueError):
        parse("pyright", stdout="", rc=3)


def test_pyright_fatal_exit_without_diagnostics_is_tool_failure():
    with pytest.raises(ValueError):
        parse("pyright", stdout='{"generalDiagnostics": []}', rc=2)


def test_pytest_fixture():
    findings = parse("pytest", outfile=FIXTURES / "pytest-junit.xml", rc=1)
    assert [(f.rule, f.level, f.file, f.line) for f in findings] == [
        ("test-failure", "error", "tests/test_a.py", 1),
        ("test-failure", "error", "tests/test_a.py", 5),
    ]
    assert findings[0].message == "test_one: assert 1 == 2"


def test_pytest_no_tests_collected_is_clean():
    assert parse("pytest", rc=5) == []


def test_pytest_crash_is_tool_failure():
    with pytest.raises(ValueError):
        parse("pytest", rc=4)


def test_pytest_usage_error_with_stale_report_is_tool_failure():
    with pytest.raises(ValueError):
        parse("pytest", outfile=FIXTURES / "pytest-junit.xml", rc=2)


def test_pytest_arguments_write_the_report(tmp_path):
    args = CHECKS["pytest"].args(tmp_path / "r.xml")
    assert args[:2] == ["--junitxml", str(tmp_path / "r.xml")] and "junit_family=xunit1" in args
