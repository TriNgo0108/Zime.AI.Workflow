"""SARIF 2.1.0: the one format every check's output is converted to."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass

SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
VERSION = "2.1.0"
FINGERPRINT_KEY = "zime/v1"
RAN = ("ok", "findings")  # statuses that mean the check actually ran
LEVELS = ("error", "warning", "note")


@dataclass(frozen=True)
class Finding:
    check: str
    rule: str
    level: str  # error | warning | note
    file: str  # repo-relative with forward slashes; "" when the tool gave none
    line: int | None
    message: str


def fingerprint(f: Finding) -> str:
    """Identity of a finding that survives code moving up or down a file."""
    message = re.sub(r"\s+", " ", f.message).strip()
    return hashlib.sha1(f"{f.rule}\0{f.file}\0{message}".encode("utf-8")).hexdigest()


def _result(f: Finding) -> dict:
    result: dict = {
        "ruleId": f.rule,
        "level": f.level if f.level in LEVELS else "error",
        "message": {"text": f.message},
        "partialFingerprints": {FINGERPRINT_KEY: fingerprint(f)},
    }
    if f.file:
        physical: dict = {"artifactLocation": {"uri": f.file}}
        if f.line is not None:
            physical["region"] = {"startLine": f.line}
        result["locations"] = [{"physicalLocation": physical}]
    return result


def build_sarif(findings: dict[str, list[Finding]], statuses: dict[str, str]) -> dict:
    """One run per check. `statuses` decides which runs exist and their order."""
    names = list(statuses) + [n for n in findings if n not in statuses]
    runs = []
    for name in names:
        status = statuses.get(name, "findings" if findings.get(name) else "ok")
        runs.append(
            {
                "tool": {"driver": {"name": name}},
                "invocations": [{"executionSuccessful": status in RAN}],
                "properties": {"status": status},
                "results": [_result(f) for f in findings.get(name, [])],
            }
        )
    return {"$schema": SCHEMA, "version": VERSION, "runs": runs}


def read_statuses(sarif: dict) -> dict[str, str]:
    return {run["tool"]["driver"]["name"]: run.get("properties", {}).get("status", "ok") for run in sarif["runs"]}


def _finding(check: str, result: dict) -> Finding:
    file, line = "", None
    locations = result.get("locations") or []
    if locations:
        physical = locations[0].get("physicalLocation", {})
        file = physical.get("artifactLocation", {}).get("uri", "")
        line = physical.get("region", {}).get("startLine")
    return Finding(
        check=check,
        rule=result.get("ruleId") or check,
        level=result.get("level", "error"),
        file=file,
        line=line,
        message=result.get("message", {}).get("text", ""),
    )


def read_findings(sarif: dict) -> list[tuple[Finding, str]]:
    """Every finding with its baselineState ('new' when none was set)."""
    out = []
    for run in sarif["runs"]:
        check = run["tool"]["driver"]["name"]
        for result in run.get("results", []):
            out.append((_finding(check, result), result.get("baselineState", "new")))
    return out


def apply_baseline(sarif: dict, baseline: dict | None) -> dict:
    """Mark each result new or unchanged. Matching is a multiset: one baseline
    instance excuses one current instance, not all of them."""
    remaining: Counter[str] = Counter()
    if baseline is not None:
        remaining.update(fingerprint(f) for f, _ in read_findings(baseline))
    for run in sarif["runs"]:
        check = run["tool"]["driver"]["name"]
        for result in run.get("results", []):
            key = fingerprint(_finding(check, result))
            if remaining[key] > 0:
                remaining[key] -= 1
                result["baselineState"] = "unchanged"
            else:
                result["baselineState"] = "new"
    return sarif
