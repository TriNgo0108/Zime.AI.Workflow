"""The review run behind the one review tool, and the baseline it compares to.

The caller names a task and a target; everything else (commit range, scope,
languages, which checks) is read from the state file and git.
"""
from __future__ import annotations

import json
import re
import tempfile
from dataclasses import replace
from pathlib import Path

import yaml

from .adapters import REGISTRY, adapter_for
from .adapters.base import Runner, default_runner, find_root, run_check
from .config import Config
from .errors import ZimeError
from .gitutil import changed_files, diff_text, head_commit, is_dirty
from .plan import CHECK_KINDS, PlanStep, scope_matches
from .sarif import RAN, Finding, apply_baseline, build_sarif, read_findings
from .state import TASKS_DIR, find_step, load_state, review_name, task_dir

BASELINE_FILE = "baseline.sarif"
EXPERIENCES_DIR = "docs/experiences/"
_LEVEL_ORDER = {"error": 0, "warning": 1, "note": 2}
_GLOB = re.compile(r"[*?\[]")

Root = tuple[str, Path]  # (language, project root)


def _add(roots: list[Root], language: str, project_root: Path | None) -> None:
    if project_root is not None and (language, project_root) not in roots:
        roots.append((language, project_root))


def _roots_for_files(root: Path, files: list[str]) -> list[Root]:
    roots: list[Root] = []
    for file in files:
        adapter = adapter_for(file)
        if adapter is not None:
            _add(roots, adapter.language, find_root(file, root, adapter.root_markers))
    return roots


def _roots_for_scopes(root: Path, steps: list[PlanStep]) -> list[Root]:
    """Project roots a plan will touch, worked out before any file changes."""
    roots: list[Root] = []
    for step in steps:
        for entry in step.scope:
            adapter = adapter_for(entry)
            if adapter is not None:
                literal = entry if not _GLOB.search(entry) else _literal_prefix(entry) + "/_"
                _add(roots, adapter.language, find_root(literal, root, adapter.root_markers))
                continue
            # No extension to go by (a directory glob): include each language
            # that already has files under that directory.
            prefix = _literal_prefix(entry)
            folder = root / prefix if prefix else root
            for candidate in REGISTRY.values():
                if folder.is_dir() and any(
                    p.suffix.lower() in candidate.extensions for p in folder.rglob("*") if p.is_file()
                ):
                    _add(roots, candidate.language, find_root(f"{prefix}/_" if prefix else "_", root, candidate.root_markers))
    return roots


def _literal_prefix(entry: str) -> str:
    parts = []
    for part in entry.split("/"):
        if _GLOB.search(part):
            break
        parts.append(part)
    return "/".join(parts)


def _run_checks(
    root: Path, roots: list[Root], kinds: set[str], cfg: Config, runner: Runner
) -> tuple[dict[str, list[Finding]], dict[str, str]]:
    findings: dict[str, list[Finding]] = {}
    statuses: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="zime-review-") as tmp:
        for index, (language, project_root) in enumerate(roots):
            rel = project_root.relative_to(root).as_posix()
            for check in REGISTRY[language].checks(project_root):
                if check.kind not in kinds:
                    continue
                label = check.name if rel == "." else f"{check.name}@{rel}"
                status, found = run_check(check, language, project_root, root, cfg, Path(tmp) / str(index), runner)
                statuses[label] = status
                findings[label] = [replace(f, check=label) for f in found]
    return findings, statuses


def capture_baseline(
    root: Path, task_id: str, steps: list[PlanStep], cfg: Config, runner: Runner = default_runner
) -> Path:
    """Record the findings that exist before implementation starts. Refuses
    when any check cannot run, so missing tools surface before step one."""
    findings, statuses = _run_checks(root, _roots_for_scopes(root, steps), set(CHECK_KINDS), cfg, runner)
    broken = [f"{name}: {status}" for name, status in statuses.items() if status not in RAN]
    if broken:
        raise ZimeError(
            "cannot capture the baseline; these checks could not run: " + ", ".join(broken)
            + ". Install or configure them (see sdlc.yaml 'commands'), then approve again."
        )
    path = task_dir(root, task_id) / BASELINE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_sarif(findings, statuses), indent=2), encoding="utf-8", newline="\n")
    return path


def _load_baseline(root: Path, task_id: str) -> dict | None:
    path = task_dir(root, task_id) / BASELINE_FILE
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ZimeError(f"{TASKS_DIR}/{task_id}/{BASELINE_FILE} is not valid JSON: {exc}") from exc


def run_review(root: Path, task_id: str, target: str, cfg: Config, runner: Runner = default_runner) -> dict:
    state = load_state(root, task_id)
    name = review_name(state, target)

    if target == "final":
        final = state["final_review"]
        if final["status"] != "review":
            raise ZimeError(f"the final review is {final['status']}, not in review; run: zime final start {task_id}")
        commit, base = final["commit"], state["base_commit"]
        scope = [entry for step in state["steps"] for entry in step["scope"]]
        kinds = set(CHECK_KINDS)
    else:
        step = find_step(state, int(target))
        if step["status"] != "review":
            raise ZimeError(f"step {step['id']} is {step['status']}, not in review; submit it first")
        commit, base = step["commit"], state["base_commit"]
        for earlier in state["steps"]:
            if earlier["id"] == step["id"]:
                break
            if earlier["commit"]:
                base = earlier["commit"]
        scope, kinds = step["scope"], set(step["checks"])

    dirty = is_dirty(root, (f"{TASKS_DIR}/",))
    if dirty:
        raise ZimeError("cannot review with uncommitted changes: " + ", ".join(dirty))
    head = head_commit(root)
    if head != commit:
        raise ZimeError(
            f"HEAD is {head[:7]} but {commit[:7]} was submitted for review; submit the current commit first"
        )

    files = changed_files(root, base, commit)
    allowed_prefixes = (f"{TASKS_DIR}/{task_id}/", EXPERIENCES_DIR)
    out_of_scope = sorted(
        f for f in files if not f.startswith(allowed_prefixes) and not scope_matches(f, scope)
    )

    roots = _roots_for_files(root, files)
    findings, statuses = _run_checks(root, roots, kinds, cfg, runner)
    sarif = apply_baseline(build_sarif(findings, statuses), _load_baseline(root, task_id))

    blocking_levels = {"error", "warning"} if cfg.block_on == "warning" else {"error"}
    judged = read_findings(sarif)
    new = [f for f, baseline_state in judged if baseline_state == "new"]
    new.sort(key=lambda f: (_LEVEL_ORDER.get(f.level, 3), f.file, f.line or 0, f.rule))
    failed_checks = [n for n, status in statuses.items() if status not in RAN]
    blocking = sum(1 for f in new if f.level in blocking_levels) + len(out_of_scope) + len(failed_checks)

    reviews = task_dir(root, task_id) / "reviews"
    reviews.mkdir(parents=True, exist_ok=True)
    rel_reviews = f"{TASKS_DIR}/{task_id}/reviews"
    summary = {
        "target": target,
        "name": name,
        "commit": commit,
        "languages": sorted({language for language, _ in roots}),
        "checks": [{"name": n, "status": status} for n, status in statuses.items()],
        "counts": {
            "new_errors": sum(1 for f in new if f.level == "error"),
            "new_warnings": sum(1 for f in new if f.level == "warning"),
            "unchanged": len(judged) - len(new),
        },
        "out_of_scope": out_of_scope,
        "blocking": blocking,
        "rows": [
            {"check": f.check, "rule": f.rule, "level": f.level, "file": f.file, "line": f.line, "message": f.message}
            for f in new[: cfg.summary_row_cap]
        ],
        "truncated": len(new) > cfg.summary_row_cap,
        "sarif": f"{rel_reviews}/{name}.sarif",
        "diff": f"{rel_reviews}/{name}.diff",
    }
    (reviews / f"{name}.sarif").write_text(json.dumps(sarif, indent=2), encoding="utf-8", newline="\n")
    (reviews / f"{name}.diff").write_text(diff_text(root, base, commit), encoding="utf-8", newline="\n")
    (reviews / f"{name}.summary.yaml").write_text(
        yaml.safe_dump(summary, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )
    return summary
