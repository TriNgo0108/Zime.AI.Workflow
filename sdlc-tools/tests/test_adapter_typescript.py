import json
from pathlib import Path

from conftest import write
from zime.adapters import adapter_for
from zime.adapters.base import ParseOutcome, ToolRun
from zime.adapters.typescript import TypeScriptAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "typescript"
ROOT = Path("C:/work/proj")  # the root the fixtures were recorded under
NO_REPORT = Path("does-not-exist.out")


def checks_for(project_root: Path):
    return {check.name: check for check in TypeScriptAdapter().checks(project_root)}


CHECKS = checks_for(ROOT)


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def parse(check_name: str, stdout: str = "", return_code: int = 0, report_file: Path = NO_REPORT) -> ParseOutcome:
    return CHECKS[check_name].parser.parse(ToolRun(return_code, stdout, report_file, ROOT, ROOT))


def project(tmp_path: Path, package: dict, tsconfig: bool = True) -> Path:
    write(tmp_path, "package.json", json.dumps(package))
    if tsconfig:
        write(tmp_path, "tsconfig.json", "{}")
    return tmp_path


def test_kinds():
    assert {check.name: check.kind for check in CHECKS.values()} == {
        "tsc": "static",
        "eslint": "static",
        "tests": "tests",
    }


def test_tsc_fixture():
    findings = parse("tsc", stdout=fixture_text("tsc.txt"), return_code=1).findings
    assert [(finding.rule, finding.file, finding.line, finding.level) for finding in findings] == [
        ("TS2322", "src/a.ts", 4, "error"),
        ("TS2345", "src/a.ts", 5, "error"),
    ]
    assert findings[0].message == "Type 'string' is not assignable to type 'number'."


def test_tsc_clean():
    outcome = parse("tsc", stdout="")
    assert outcome.is_readable and outcome.findings == ()


def test_tsc_garbage_is_unreadable():
    outcome = parse("tsc", stdout="error TS5023: Unknown compiler option '--nonsenseflag'.", return_code=1)
    assert not outcome.is_readable


def test_tsc_not_configured_without_tsconfig(tmp_path):
    assert checks_for(project(tmp_path, {}, tsconfig=False))["tsc"].build_arguments is None


def test_tsc_configured_with_tsconfig(tmp_path):
    assert checks_for(project(tmp_path, {}))["tsc"].build_arguments(Path("x")) == ["--noEmit", "--pretty", "false"]


def test_eslint_fixture():
    findings = parse("eslint", stdout=fixture_text("eslint.json"), return_code=1).findings
    assert [(finding.rule, finding.level, finding.file, finding.line) for finding in findings] == [
        ("no-var", "warning", "src/b.js", 1),
        ("no-unused-vars", "error", "src/b.js", 1),
        ("no-var", "warning", "src/b.js", 2),
        ("no-unused-vars", "error", "src/b.js", 2),
    ]


def test_eslint_null_rule_gets_a_name():
    message = {"ruleId": None, "severity": 2, "message": "Parsing error", "line": 1}
    output = json.dumps([{"filePath": "src/a.ts", "messages": [message]}])
    assert parse("eslint", stdout=output, return_code=1).findings[0].rule == "eslint"


def test_eslint_garbage_is_unreadable():
    assert not parse("eslint", stdout="Oops! Something went wrong!", return_code=1).is_readable


def test_eslint_fatal_exit_is_unreadable_even_with_json():
    assert not parse("eslint", stdout="[]", return_code=2).is_readable


def test_tests_uses_vitest(tmp_path):
    check = checks_for(project(tmp_path, {"devDependencies": {"vitest": "1"}}))["tests"]
    assert check.executable == "vitest"
    assert check.build_arguments(Path("r.xml")) == ["run", "--reporter=junit", "--outputFile=r.xml"]


def test_tests_uses_jest(tmp_path):
    check = checks_for(project(tmp_path, {"devDependencies": {"jest": "29"}}))["tests"]
    assert check.executable == "jest" and check.build_arguments(Path("r.json")) == ["--json", "--outputFile=r.json"]


def test_tests_prefers_vitest_when_both_are_declared(tmp_path):
    package = {"dependencies": {"jest": "29"}, "devDependencies": {"vitest": "1"}}
    assert checks_for(project(tmp_path, package))["tests"].executable == "vitest"


def test_tests_not_configured(tmp_path):
    assert checks_for(project(tmp_path, {}))["tests"].build_arguments is None


def test_broken_package_json_means_not_configured(tmp_path):
    write(tmp_path, "package.json", "{ not json")
    assert checks_for(tmp_path)["tests"].build_arguments is None


def test_vitest_fixture():
    findings = parse("tests", report_file=FIXTURES / "vitest-junit.xml", return_code=1).findings
    assert [(finding.rule, finding.level, finding.file, finding.line) for finding in findings] == [
        ("test-failure", "error", "src/a.test.ts", 5),
        ("test-failure", "error", "src/a.test.ts", 8),
    ]
    assert findings[1].message == "throws: boom"


def test_jest_fixture():
    findings = parse("tests", report_file=FIXTURES / "jest.json", return_code=1).findings
    assert [(finding.file, finding.line) for finding in findings] == [("src/a.test.ts", 4), ("src/a.test.ts", None)]
    assert findings[1].message == "add throws: Error: boom"


def test_jest_suite_that_cannot_run_is_a_finding(tmp_path):
    suite = {
        "name": "src/x.test.ts",
        "status": "failed",
        "message": "SyntaxError: bad\n at ...",
        "assertionResults": [],
    }
    report = write(tmp_path, "r.json", json.dumps({"testResults": [suite]}))
    findings = parse("tests", report_file=report, return_code=1).findings
    assert findings[0].message == "suite failed to run: SyntaxError: bad"


def test_tests_missing_report_is_unreadable():
    assert not parse("tests", return_code=1).is_readable


def test_tests_garbage_report_is_unreadable(tmp_path):
    assert not parse("tests", report_file=write(tmp_path, "r.out", "not a report"), return_code=1).is_readable


def test_registered():
    assert adapter_for("src/a.tsx").language == "typescript"
    assert adapter_for("src/a.py").language == "python"
