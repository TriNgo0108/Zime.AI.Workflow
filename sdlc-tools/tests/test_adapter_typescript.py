import json
import subprocess
from pathlib import Path

import pytest
from conftest import write

from zime.adapters import adapter_for
from zime.adapters.typescript import TypeScriptAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "typescript"
ROOT = Path("C:/work/proj")  # the root the fixtures were recorded under


def checks_for(root: Path):
    return {c.name: c for c in TypeScriptAdapter().checks(root)}


CHECKS = checks_for(ROOT)


def fx(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def parse(name: str, stdout: str = "", rc: int = 0, outfile: Path | None = None):
    proc = subprocess.CompletedProcess([name], rc, stdout, "")
    return CHECKS[name].parse(proc, outfile or Path("does-not-exist.out"), ROOT, ROOT)


def project(tmp_path: Path, package: dict, tsconfig: bool = True) -> Path:
    write(tmp_path, "package.json", json.dumps(package))
    if tsconfig:
        write(tmp_path, "tsconfig.json", "{}")
    return tmp_path


def test_kinds():
    assert {c.name: c.kind for c in CHECKS.values()} == {"tsc": "static", "eslint": "static", "tests": "tests"}


def test_tsc_fixture():
    findings = parse("tsc", stdout=fx("tsc.txt"), rc=1)
    assert [(f.rule, f.file, f.line, f.level) for f in findings] == [
        ("TS2322", "src/a.ts", 4, "error"),
        ("TS2345", "src/a.ts", 5, "error"),
    ]
    assert findings[0].message == "Type 'string' is not assignable to type 'number'."


def test_tsc_clean():
    assert parse("tsc", stdout="", rc=0) == []


def test_tsc_garbage_is_tool_failure():
    with pytest.raises(ValueError):
        parse("tsc", stdout="error TS5023: Unknown compiler option '--nonsenseflag'.", rc=1)


def test_tsc_not_configured_without_tsconfig(tmp_path):
    assert checks_for(project(tmp_path, {}, tsconfig=False))["tsc"].args is None


def test_tsc_configured_with_tsconfig(tmp_path):
    assert checks_for(project(tmp_path, {}))["tsc"].args(Path("x")) == ["--noEmit", "--pretty", "false"]


def test_eslint_fixture():
    findings = parse("eslint", stdout=fx("eslint.json"), rc=1)
    assert [(f.rule, f.level, f.file, f.line) for f in findings] == [
        ("no-var", "warning", "src/b.js", 1),
        ("no-unused-vars", "error", "src/b.js", 1),
        ("no-var", "warning", "src/b.js", 2),
        ("no-unused-vars", "error", "src/b.js", 2),
    ]


def test_eslint_null_rule_gets_a_name():
    out = json.dumps([{"filePath": "src/a.ts", "messages": [{"ruleId": None, "severity": 2, "message": "Parsing error", "line": 1}]}])
    assert parse("eslint", stdout=out, rc=1)[0].rule == "eslint"


def test_eslint_garbage_is_tool_failure():
    with pytest.raises(ValueError):
        parse("eslint", stdout="Oops! Something went wrong!", rc=2)


def test_eslint_fatal_exit_is_tool_failure_even_with_json():
    with pytest.raises(ValueError):
        parse("eslint", stdout="[]", rc=2)


def test_tests_uses_vitest(tmp_path):
    check = checks_for(project(tmp_path, {"devDependencies": {"vitest": "1"}}))["tests"]
    assert check.tool == "vitest" and check.args(Path("r.xml")) == ["run", "--reporter=junit", "--outputFile=r.xml"]


def test_tests_uses_jest(tmp_path):
    check = checks_for(project(tmp_path, {"devDependencies": {"jest": "29"}}))["tests"]
    assert check.tool == "jest" and check.args(Path("r.json")) == ["--json", "--outputFile=r.json"]


def test_tests_not_configured(tmp_path):
    assert checks_for(project(tmp_path, {}))["tests"].args is None


def test_broken_package_json_means_not_configured(tmp_path):
    write(tmp_path, "package.json", "{ not json")
    assert checks_for(tmp_path)["tests"].args is None


def test_vitest_fixture():
    findings = parse("tests", outfile=FIXTURES / "vitest-junit.xml", rc=1)
    assert [(f.rule, f.level, f.file, f.line) for f in findings] == [
        ("test-failure", "error", "src/a.test.ts", 5),
        ("test-failure", "error", "src/a.test.ts", 8),
    ]
    assert findings[1].message == "throws: boom"


def test_jest_fixture():
    findings = parse("tests", outfile=FIXTURES / "jest.json", rc=1)
    assert [(f.file, f.line) for f in findings] == [("src/a.test.ts", 4), ("src/a.test.ts", None)]
    assert findings[1].message == "add throws: Error: boom"


def test_jest_suite_that_cannot_run_is_a_finding(tmp_path):
    report = write(tmp_path, "r.json", json.dumps({"testResults": [
        {"name": "src/x.test.ts", "status": "failed", "message": "SyntaxError: bad\n at ...", "assertionResults": []}
    ]}))
    findings = parse("tests", outfile=report, rc=1)
    assert findings[0].message == "suite failed to run: SyntaxError: bad"


def test_tests_missing_report_is_tool_failure():
    with pytest.raises(ValueError):
        parse("tests", rc=1)


def test_tests_garbage_report_is_tool_failure(tmp_path):
    with pytest.raises(ValueError):
        parse("tests", outfile=write(tmp_path, "r.out", "not a report"), rc=1)


def test_registered():
    assert adapter_for("src/a.tsx").language == "typescript"
    assert adapter_for("src/a.py").language == "python"
