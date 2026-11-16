from dataclasses import replace

from zime.sarif import Finding, apply_baseline, build_sarif, fingerprint, read_findings, read_statuses

F = Finding("ruff", "E501", "error", "src/a.py", 10, "line too  long")


def _sarif(*findings, status="findings"):
    return build_sarif({"ruff": list(findings)}, {"ruff": status})


def test_fingerprint_ignores_line_and_whitespace():
    assert fingerprint(F) == fingerprint(replace(F, line=99, message="line too long"))
    assert fingerprint(F) != fingerprint(replace(F, file="src/b.py"))
    assert fingerprint(F) != fingerprint(replace(F, rule="E502"))


def test_build_has_schema_and_one_run_per_check():
    s = build_sarif({"ruff": [F], "pytest": []}, {"ruff": "findings", "pytest": "timeout"})
    assert s["version"] == "2.1.0" and "sarif-2.1.0" in s["$schema"]
    assert [r["tool"]["driver"]["name"] for r in s["runs"]] == ["ruff", "pytest"]
    assert s["runs"][0]["invocations"][0]["executionSuccessful"] is True
    assert s["runs"][1]["invocations"][0]["executionSuccessful"] is False
    assert read_statuses(s) == {"ruff": "findings", "pytest": "timeout"}


def test_result_shape():
    result = _sarif(F)["runs"][0]["results"][0]
    assert result["ruleId"] == "E501" and result["level"] == "error"
    assert result["message"]["text"] == "line too  long"
    location = result["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "src/a.py" and location["region"]["startLine"] == 10
    assert result["partialFingerprints"]["zime/v1"] == fingerprint(F)


def test_roundtrip():
    assert read_findings(_sarif(F)) == [(F, "new")]


def test_finding_without_file_or_line_roundtrips():
    g = Finding("pytest", "test-failure", "error", "", None, "boom")
    s = build_sarif({"pytest": [g]}, {"pytest": "findings"})
    assert read_findings(s)[0][0] == g
    assert "locations" not in s["runs"][0]["results"][0]


def test_status_without_findings_still_gets_a_run():
    s = build_sarif({}, {"pyright": "tool-missing"})
    assert read_statuses(s) == {"pyright": "tool-missing"} and read_findings(s) == []


def test_baseline_marks_unchanged_when_line_moved():
    now = apply_baseline(_sarif(replace(F, line=42)), _sarif(F))
    assert read_findings(now)[0][1] == "unchanged"


def test_baseline_is_a_multiset():
    now = apply_baseline(_sarif(F, replace(F, line=11)), _sarif(F))
    assert sorted(state for _, state in read_findings(now)) == ["new", "unchanged"]


def test_baseline_matches_across_check_names():
    base = build_sarif({"ruff@pkg": [F]}, {"ruff@pkg": "findings"})
    assert read_findings(apply_baseline(_sarif(F), base))[0][1] == "unchanged"


def test_no_baseline_means_all_new():
    assert read_findings(apply_baseline(_sarif(F), None))[0][1] == "new"
