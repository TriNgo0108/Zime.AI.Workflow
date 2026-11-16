"""SARIF 2.1.0: the one format every check's output is converted to."""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple

from zime.check_status import CheckStatus, check_completed

SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
VERSION = "2.1.0"
FINGERPRINT_KEY = "zime/v1"


class Level(StrEnum):
    """How serious a finding is."""

    ERROR = "error"
    WARNING = "warning"
    NOTE = "note"


class BaselineState(StrEnum):
    """Whether a finding existed before the work began."""

    NEW = "new"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class Finding:
    check: str
    rule: str
    level: str  # error | warning | note
    file: str  # repo-relative with forward slashes; "" when the tool gave none
    line: int | None
    message: str


class JudgedFinding(NamedTuple):
    """A finding together with whether it is new since the baseline."""

    finding: Finding
    baseline_state: str


def fingerprint(finding: Finding) -> str:
    """Identity of a finding that survives code moving up or down a file."""
    normalized_message = re.sub(r"\s+", " ", finding.message).strip()
    identity = f"{finding.rule}\0{finding.file}\0{normalized_message}"
    return hashlib.sha1(identity.encode()).hexdigest()


def build_sarif(findings_by_check: dict[str, list[Finding]], statuses: dict[str, str]) -> dict:
    """One run per check. `statuses` decides which runs exist and their order."""
    check_names = list(statuses) + [name for name in findings_by_check if name not in statuses]
    runs = []
    for check_name in check_names:
        findings = findings_by_check.get(check_name, [])
        status = statuses.get(check_name, CheckStatus.FINDINGS if findings else CheckStatus.OK)
        runs.append(
            {
                "tool": {"driver": {"name": check_name}},
                "invocations": [{"executionSuccessful": check_completed(status)}],
                "properties": {"status": status},
                "results": [_to_sarif_result(finding) for finding in findings],
            }
        )
    return {"$schema": SCHEMA, "version": VERSION, "runs": runs}


def read_statuses(sarif: dict) -> dict[str, str]:
    return {_check_name(run): run.get("properties", {}).get("status", CheckStatus.OK) for run in sarif["runs"]}


def read_findings(sarif: dict) -> list[JudgedFinding]:
    """Every finding with its baseline state ('new' when none was set)."""
    judged_findings = []
    for run in sarif["runs"]:
        for result in run.get("results", []):
            finding = _from_sarif_result(_check_name(run), result)
            judged_findings.append(JudgedFinding(finding, result.get("baselineState", BaselineState.NEW)))
    return judged_findings


def apply_baseline(sarif: dict, baseline: dict | None) -> dict:
    """Mark each result new or unchanged.

    Matching is a multiset: one baseline instance excuses one current
    instance of the same finding, not all of them.
    """
    unmatched_baseline: Counter[str] = Counter()
    if baseline is not None:
        unmatched_baseline.update(fingerprint(judged.finding) for judged in read_findings(baseline))

    for run in sarif["runs"]:
        for result in run.get("results", []):
            identity = fingerprint(_from_sarif_result(_check_name(run), result))
            if unmatched_baseline[identity] > 0:
                unmatched_baseline[identity] -= 1
                result["baselineState"] = BaselineState.UNCHANGED
            else:
                result["baselineState"] = BaselineState.NEW
    return sarif


def _check_name(run: dict) -> str:
    return run["tool"]["driver"]["name"]


def _to_sarif_result(finding: Finding) -> dict:
    result: dict = {
        "ruleId": finding.rule,
        "level": finding.level if finding.level in tuple(Level) else Level.ERROR,
        "message": {"text": finding.message},
        "partialFingerprints": {FINGERPRINT_KEY: fingerprint(finding)},
    }
    if finding.file:
        physical_location: dict = {"artifactLocation": {"uri": finding.file}}
        if finding.line is not None:
            physical_location["region"] = {"startLine": finding.line}
        result["locations"] = [{"physicalLocation": physical_location}]
    return result


def _from_sarif_result(check_name: str, result: dict) -> Finding:
    file, line = "", None
    locations = result.get("locations") or []
    if locations:
        physical_location = locations[0].get("physicalLocation", {})
        file = physical_location.get("artifactLocation", {}).get("uri", "")
        line = physical_location.get("region", {}).get("startLine")
    return Finding(
        check=check_name,
        rule=result.get("ruleId") or check_name,
        level=result.get("level", Level.ERROR),
        file=file,
        line=line,
        message=result.get("message", {}).get("text", ""),
    )
