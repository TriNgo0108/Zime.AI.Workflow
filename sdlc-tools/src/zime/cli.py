"""The `zime` command: the only way pipeline state changes."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from . import experiences, state
from .adapters.base import default_runner
from .config import load_config
from .errors import ZimeError
from .gitutil import head_commit, is_dirty, repo_root
from .plan import parse_plan, validate_plan
from .review import capture_baseline, run_review


def _root() -> Path:
    return repo_root(Path.cwd())


def _print_next(st: dict) -> None:
    print(state.next_action(st))


def _read(root: Path, task_id: str, name: str) -> str:
    path = state.task_dir(root, task_id) / name
    if not path.exists():
        raise ZimeError(f"{state.TASKS_DIR}/{task_id}/{name} does not exist yet")
    return path.read_text(encoding="utf-8")


# --- handlers ---------------------------------------------------------------

def cmd_init(args) -> int:
    _print_next(state.init_task(_root(), args.id, args.title))
    return 0


def cmd_show(args) -> int:
    root = _root()
    if args.id:
        print(yaml.safe_dump(state.load_state(root, args.id), sort_keys=False, allow_unicode=True), end="")
        return 0
    base = root / "docs" / "tasks"
    folders = sorted(p for p in base.iterdir() if (p / state.STATE_FILE).exists()) if base.is_dir() else []
    if not folders:
        print("no tasks")
    for folder in folders:
        try:
            st = state.load_state(root, folder.name)
            print(f"{st['id']}  {st['stage']}/{st['status']}  {st['title']}")
        except ZimeError as exc:
            print(f"{folder.name}  error: {exc}")
    return 0


def cmd_resume(args) -> int:
    tasks = state.unfinished(_root())
    if not tasks:
        print("no unfinished tasks")
    for st in tasks:
        if "error" in st:
            print(f"{st['id']}  error: {st['error']}")
        else:
            print(f"{st['id']}  {st['stage']}/{st['status']}  {state.next_action(st)}")
    return 0


def cmd_next(args) -> int:
    _print_next(state.load_state(_root(), args.id))
    return 0


def cmd_stage_done(args) -> int:
    _print_next(state.stage_done(_root(), args.id, args.stage))
    return 0


def cmd_plan_check(args) -> int:
    root = _root()
    problems = validate_plan(_read(root, args.id, "plan.md"), _read(root, args.id, "ticket.md"))
    if problems:
        print("plan.md is not ready:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("plan ok")
    return 0


def cmd_plan_approve(args) -> int:
    root = _root()
    st = state.load_state(root, args.id)
    if st["stage"] != "plan" or st["status"] != "awaiting-approval":
        raise ZimeError(
            f"only a plan in status awaiting-approval can be approved; task is at {st['stage']}/{st['status']}"
        )
    # The baseline and the starting commit must describe the same code, so
    # nothing outside the task folders may be uncommitted at approval.
    dirty = is_dirty(root, (f"{state.TASKS_DIR}/",))
    if dirty:
        raise ZimeError("commit or stash these changes before approving the plan: " + ", ".join(dirty))
    plan_text = _read(root, args.id, "plan.md")
    problems = validate_plan(plan_text, _read(root, args.id, "ticket.md"))
    if problems:
        raise ZimeError("plan.md changed and is no longer valid:\n  - " + "\n  - ".join(problems))
    steps = parse_plan(plan_text)
    # Baseline first: a missing tool must leave the task awaiting approval.
    capture_baseline(root, args.id, steps, load_config(root), runner=default_runner)
    _print_next(state.approve_plan(root, args.id, head_commit(root), steps))
    return 0


def cmd_step_start(args) -> int:
    _print_next(state.step_start(_root(), args.id, args.step))
    return 0


def cmd_step_submit(args) -> int:
    _print_next(state.step_submit(_root(), args.id, args.step))
    return 0


def cmd_step_verdict(args) -> int:
    root = _root()
    _print_next(state.step_verdict(root, args.id, args.step, args.verdict, load_config(root)))
    return 0


def cmd_step_add(args) -> int:
    _print_next(state.step_add(_root(), args.id, args.name, args.scope, args.checks))
    return 0


def cmd_final_start(args) -> int:
    _print_next(state.final_start(_root(), args.id))
    return 0


def cmd_final_verdict(args) -> int:
    root = _root()
    _print_next(state.final_verdict(root, args.id, args.verdict, load_config(root)))
    return 0


def cmd_unblock(args) -> int:
    _print_next(state.unblock(_root(), args.id, args.reset_attempts))
    return 0


def cmd_review(args) -> int:
    root = _root()
    summary = run_review(root, args.id, args.target, load_config(root), runner=default_runner)
    print(yaml.safe_dump(summary, sort_keys=False, allow_unicode=True), end="")
    return 0


def cmd_exp_search(args) -> int:
    root = _root()
    matches, skipped = experiences.search(
        root, args.stage, args.language, args.tool, args.path, args.rule, args.keyword,
        load_config(root).experiences_per_dispatch,
    )
    for name in skipped:
        print(f"zime: skipped malformed experience {experiences.EXPERIENCES_DIR}/{name}", file=sys.stderr)
    if not matches:
        print("no experience match")
    for entry in matches:
        print(experiences.render_match(entry))
    return 0


def cmd_exp_add(args) -> int:
    root = _root()
    path = experiences.add(root, args.id, Path(args.file), update=args.update)
    print(path.relative_to(root).as_posix())
    return 0


def cmd_mcp(args) -> int:
    from . import server  # imported here so the CLI works without starting MCP machinery

    server.main()
    return 0


# --- parser -----------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zime", description="Zime SDLC pipeline: guarded task state and review.")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(parent, name, handler, help_text):
        p = parent.add_parser(name, help=help_text)
        p.set_defaults(handler=handler)
        return p

    p = add(sub, "init", cmd_init, "create a task")
    p.add_argument("id")
    p.add_argument("--title", required=True)

    p = add(sub, "show", cmd_show, "print one task's state, or list all tasks")
    p.add_argument("id", nargs="?")

    add(sub, "resume", cmd_resume, "list unfinished tasks with their next action")

    p = add(sub, "next", cmd_next, "print the next action for a task")
    p.add_argument("id")

    stage = sub.add_parser("stage", help="finish intake, research or plan").add_subparsers(dest="action", required=True)
    p = add(stage, "done", cmd_stage_done, "mark a stage finished")
    p.add_argument("id")
    p.add_argument("stage")

    plan = sub.add_parser("plan", help="check or approve the plan").add_subparsers(dest="action", required=True)
    p = add(plan, "check", cmd_plan_check, "validate plan.md")
    p.add_argument("id")
    p = add(plan, "approve", cmd_plan_approve, "record human approval, capture the baseline, import the steps")
    p.add_argument("id")

    step = sub.add_parser("step", help="move a step").add_subparsers(dest="action", required=True)
    for name, handler, help_text in (
        ("start", cmd_step_start, "begin a pending step"),
        ("submit", cmd_step_submit, "submit the current commit for review"),
    ):
        p = add(step, name, handler, help_text)
        p.add_argument("id")
        p.add_argument("step", type=int)
    p = add(step, "verdict", cmd_step_verdict, "record the reviewer's verdict")
    p.add_argument("id")
    p.add_argument("step", type=int)
    p.add_argument("verdict", choices=state.VERDICTS)
    p = add(step, "add", cmd_step_add, "add a fix step after a failed final review")
    p.add_argument("id")
    p.add_argument("--name", required=True)
    p.add_argument("--scope", nargs="+", required=True)
    p.add_argument("--checks", nargs="+", default=["static", "tests"])

    final = sub.add_parser("final", help="move the final review").add_subparsers(dest="action", required=True)
    p = add(final, "start", cmd_final_start, "start the final review")
    p.add_argument("id")
    p = add(final, "verdict", cmd_final_verdict, "record the final verdict")
    p.add_argument("id")
    p.add_argument("verdict", choices=state.VERDICTS)

    p = add(sub, "unblock", cmd_unblock, "resume a blocked task after the human decides")
    p.add_argument("id")
    p.add_argument("--reset-attempts", action="store_true")

    p = add(sub, "review", cmd_review, "run the review for a step or 'final' and print the summary")
    p.add_argument("id")
    p.add_argument("target")

    exp = sub.add_parser("exp", help="experiences").add_subparsers(dest="action", required=True)
    p = add(exp, "search", cmd_exp_search, "find experiences by metadata")
    p.add_argument("--stage", nargs="+", required=True, choices=experiences.EXP_STAGES)
    for flag in ("language", "tool", "path", "rule", "keyword"):
        p.add_argument(f"--{flag}", nargs="+", default=[])
    p = add(exp, "add", cmd_exp_add, "add an experience from a draft file")
    p.add_argument("id")
    p.add_argument("--file", required=True)
    p.add_argument("--update", action="store_true")

    add(sub, "mcp", cmd_mcp, "run the sdlc MCP server on stdio")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except ZimeError as exc:
        print(f"zime: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
