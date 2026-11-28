"""The review run behind the one review tool, and the baseline it compares to.

The caller names a task and a target; everything else (commit range, scope,
languages, which checks) is read from the state file and git.
"""

import json
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from zime.adapters import REGISTRY
from zime.adapters.base import CheckContext, CommandRunner, run_check, run_subprocess
from zime.check_status import check_completed
from zime.config import BlockOn, Config
from zime.errors import ZimeError
from zime.gitutil import changed_files, diff_text, head_commit, is_dirty
from zime.plan import CheckKind, PlanStep, scope_matches
from zime.project_roots import ProjectRoot, roots_for_files, roots_for_scopes
from zime.review_target import ReviewSubject, select_review_target
from zime.sarif import BaselineState, Finding, Level, apply_baseline, build_sarif, read_findings
from zime.state_store import TASKS_DIR, load_state, task_dir
from zime.yaml_io import dump_yaml

BASELINE_FILE = "baseline.sarif"
BASELINE_CHECK_KINDS = frozenset({CheckKind.STATIC})
EXPERIENCES_DIR = "docs/experiences/"
_LEVEL_ORDER = {Level.ERROR: 0, Level.WARNING: 1, Level.NOTE: 2}
_LEAST_SEVERE = len(_LEVEL_ORDER)


class ChecksOutcome(NamedTuple):
    """What every check reported, keyed by the name it is reported under."""

    findings: dict[str, list[Finding]]
    statuses: dict[str, str]

    def to_sarif(self) -> dict:
        return build_sarif(self.findings, self.statuses)

    def checks_that_did_not_run(self) -> list[str]:
        return [name for name, status in self.statuses.items() if not check_completed(status)]


def capture_baseline(
    root: Path, task_id: str, steps: list[PlanStep], config: Config, runner: CommandRunner = run_subprocess
) -> Path:
    """Record the static-check findings that exist before implementation starts.

    Tests are not run here, so a project without a test runner can still be
    approved. Refuses when any static check cannot run, so missing tools
    surface before step one.
    """
    outcome = _run_checks(root, roots_for_scopes(root, steps), BASELINE_CHECK_KINDS, config, runner)
    not_run = [f"{name}: {outcome.statuses[name]}" for name in outcome.checks_that_did_not_run()]
    if not_run:
        raise ZimeError(
            "cannot capture the baseline; these checks could not run: "
            + ", ".join(not_run)
            + ". Install or configure them (see sdlc.yaml 'commands'), then approve again."
        )
    baseline_path = task_dir(root, task_id) / BASELINE_FILE
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(baseline_path, outcome.to_sarif())
    return baseline_path


def run_review(root: Path, task_id: str, target: str, config: Config, runner: CommandRunner = run_subprocess) -> dict:
    """Run the checks for a step or the whole task and return the summary."""
    task_state = load_state(root, task_id)
    subject = select_review_target(target).describe(task_state)
    _require_reviewable_tree(root, subject)

    files = changed_files(root, subject.base_commit, subject.commit)
    project_roots = roots_for_files(root, files)
    outcome = _run_checks(root, project_roots, subject.check_kinds, config, runner)
    report = apply_baseline(outcome.to_sarif(), _load_baseline(root, task_id))

    summary = _summarize(
        subject=subject,
        languages=sorted({project_root.language for project_root in project_roots}),
        outcome=outcome,
        report=report,
        out_of_scope=_files_out_of_scope(files, subject, task_id),
        config=config,
        reviews_folder=f"{TASKS_DIR}/{task_id}/reviews",
    )
    _save_review(root, task_id, subject, report, summary)
    return summary


def _require_reviewable_tree(root: Path, subject: ReviewSubject) -> None:
    """The checks read the working tree, so it must be exactly the submitted commit."""
    uncommitted = is_dirty(root, (f"{TASKS_DIR}/",))
    if uncommitted:
        raise ZimeError("cannot review with uncommitted changes: " + ", ".join(uncommitted))
    head = head_commit(root)
    if head != subject.commit:
        raise ZimeError(
            f"HEAD is {head[:7]} but {subject.commit[:7]} was submitted for review; submit the current commit first"
        )


def _files_out_of_scope(files: list[str], subject: ReviewSubject, task_id: str) -> list[str]:
    """Changed files the step was not allowed to touch.

    The task's own folder and the experiences folder are always allowed.
    """
    always_allowed = (f"{TASKS_DIR}/{task_id}/", EXPERIENCES_DIR)
    scope = list(subject.scope)
    return sorted(file for file in files if not file.startswith(always_allowed) and not scope_matches(file, scope))


def _run_checks(
    root: Path, project_roots: list[ProjectRoot], check_kinds: frozenset[str], config: Config, runner: CommandRunner
) -> ChecksOutcome:
    findings: dict[str, list[Finding]] = {}
    statuses: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="zime-review-") as report_folder:
        for index, project_root in enumerate(project_roots):
            context = CheckContext(
                language=project_root.language,
                project_root=project_root.directory,
                repo_root=root,
                config=config,
                report_directory=Path(report_folder) / str(index),
            )
            for check in REGISTRY[project_root.language].checks(project_root.directory):
                if check.kind not in check_kinds:
                    continue
                result = run_check(check, context, runner)
                reported_name = _reported_check_name(check.name, project_root, root)
                statuses[reported_name] = result.status
                findings[reported_name] = [replace(finding, check=reported_name) for finding in result.findings]
    return ChecksOutcome(findings, statuses)


def _reported_check_name(check_name: str, project_root: ProjectRoot, root: Path) -> str:
    """In a repository with several projects, the name says which project the check ran in."""
    location = project_root.directory.relative_to(root).as_posix()
    return check_name if location == "." else f"{check_name}@{location}"


def _load_baseline(root: Path, task_id: str) -> dict | None:
    baseline_path = task_dir(root, task_id) / BASELINE_FILE
    if not baseline_path.is_file():
        return None
    try:
        return json.loads(baseline_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ZimeError(f"{TASKS_DIR}/{task_id}/{BASELINE_FILE} is not valid JSON: {error}") from error


def _summarize(  # noqa: PLR0913 - one keyword argument per part of the summary
    *,
    subject: ReviewSubject,
    languages: list[str],
    outcome: ChecksOutcome,
    report: dict,
    out_of_scope: list[str],
    config: Config,
    reviews_folder: str,
) -> dict:
    judged_findings = read_findings(report)
    new_findings = [judged.finding for judged in judged_findings if judged.baseline_state == BaselineState.NEW]
    new_findings.sort(key=_severity_then_location)

    blocking_levels = {Level.ERROR, Level.WARNING} if config.block_on == BlockOn.WARNING else {Level.ERROR}
    blocking_findings = [finding for finding in new_findings if finding.level in blocking_levels]
    blocking = len(blocking_findings) + len(out_of_scope) + len(outcome.checks_that_did_not_run())

    return {
        "target": subject.target,
        "name": subject.name,
        "commit": subject.commit,
        "languages": languages,
        "checks": [{"name": name, "status": status} for name, status in outcome.statuses.items()],
        "counts": {
            "new_errors": sum(1 for finding in new_findings if finding.level == Level.ERROR),
            "new_warnings": sum(1 for finding in new_findings if finding.level == Level.WARNING),
            "unchanged": len(judged_findings) - len(new_findings),
        },
        "out_of_scope": out_of_scope,
        "blocking": blocking,
        "rows": [_to_row(finding) for finding in new_findings[: config.summary_row_cap]],
        "truncated": len(new_findings) > config.summary_row_cap,
        "sarif": f"{reviews_folder}/{subject.name}.sarif",
        "diff": f"{reviews_folder}/{subject.name}.diff",
    }


def _severity_then_location(finding: Finding) -> tuple[int, str, int, str]:
    return (_LEVEL_ORDER.get(finding.level, _LEAST_SEVERE), finding.file, finding.line or 0, finding.rule)


def _to_row(finding: Finding) -> dict:
    return {
        "check": finding.check,
        "rule": finding.rule,
        "level": finding.level,
        "file": finding.file,
        "line": finding.line,
        "message": finding.message,
    }


def _save_review(root: Path, task_id: str, subject: ReviewSubject, report: dict, summary: dict) -> None:
    reviews = task_dir(root, task_id) / "reviews"
    reviews.mkdir(parents=True, exist_ok=True)
    _write_json(reviews / f"{subject.name}.sarif", report)
    _write_text(reviews / f"{subject.name}.diff", diff_text(root, subject.base_commit, subject.commit))
    _write_text(reviews / f"{subject.name}.summary.yaml", dump_yaml(summary))


def _write_json(path: Path, document: dict) -> None:
    _write_text(path, json.dumps(document, indent=2))


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")
