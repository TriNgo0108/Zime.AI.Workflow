"""The `zime` command: the only way pipeline state changes."""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from zime import experiences, state
from zime.adapters.base import run_subprocess
from zime.config import load_config
from zime.errors import ZimeError
from zime.gitutil import head_commit, is_dirty, repo_root
from zime.next_action import next_action
from zime.plan import CheckKind, parse_plan, validate_plan
from zime.review import capture_baseline, run_review
from zime.state_store import STATE_FILE, TASKS_DIR, Stage, TaskStatus, load_state, task_dir, unfinished_tasks
from zime.yaml_io import dump_yaml

EXIT_OK = 0
EXIT_REFUSED = 1
CommandHandler = Callable[[argparse.Namespace], int]
_SEARCH_FILTERS = ("language", "tool", "path", "rule", "keyword")


def _find_repo_root() -> Path:
    return repo_root(Path.cwd())


def _print_next_action(task_state: dict) -> int:
    print(next_action(task_state))
    return EXIT_OK


def _read_task_file(root: Path, task_id: str, file_name: str) -> str:
    path = task_dir(root, task_id) / file_name
    if not path.exists():
        raise ZimeError(f"{TASKS_DIR}/{task_id}/{file_name} does not exist yet")
    return path.read_text(encoding="utf-8")


def _to_yaml(document: dict) -> str:
    return dump_yaml(document)


# --- command handlers ---------------------------------------------------------


def init_command(args: argparse.Namespace) -> int:
    return _print_next_action(state.init_task(_find_repo_root(), args.id, args.title))


def show_command(args: argparse.Namespace) -> int:
    root = _find_repo_root()
    if args.id:
        print(_to_yaml(load_state(root, args.id)), end="")
        return EXIT_OK
    tasks_folder = root / "docs" / "tasks"
    task_folders = (
        sorted(entry for entry in tasks_folder.iterdir() if (entry / STATE_FILE).exists())
        if tasks_folder.is_dir()
        else []
    )
    if not task_folders:
        print("no tasks")
    for task_folder in task_folders:
        print(_describe_task(root, task_folder.name))
    return EXIT_OK


def _describe_task(root: Path, task_id: str) -> str:
    try:
        task_state = load_state(root, task_id)
    except ZimeError as error:
        return f"{task_id}  error: {error}"
    return f"{task_state['id']}  {task_state['stage']}/{task_state['status']}  {task_state['title']}"


def resume_command(_args: argparse.Namespace) -> int:
    tasks = unfinished_tasks(_find_repo_root())
    if not tasks:
        print("no unfinished tasks")
    for task_state in tasks:
        if "error" in task_state:
            print(f"{task_state['id']}  error: {task_state['error']}")
        else:
            print(f"{task_state['id']}  {task_state['stage']}/{task_state['status']}  {next_action(task_state)}")
    return EXIT_OK


def next_command(args: argparse.Namespace) -> int:
    return _print_next_action(load_state(_find_repo_root(), args.id))


def stage_done_command(args: argparse.Namespace) -> int:
    return _print_next_action(state.stage_done(_find_repo_root(), args.id, args.stage))


def plan_check_command(args: argparse.Namespace) -> int:
    root = _find_repo_root()
    problems = validate_plan(
        _read_task_file(root, args.id, state.PLAN_FILE), _read_task_file(root, args.id, state.TICKET_FILE)
    )
    if not problems:
        print("plan ok")
        return EXIT_OK
    print(f"{state.PLAN_FILE} is not ready:")
    for problem in problems:
        print(f"  - {problem}")
    return EXIT_REFUSED


def plan_approve_command(args: argparse.Namespace) -> int:
    root = _find_repo_root()
    task_state = load_state(root, args.id)
    if task_state["stage"] != Stage.PLAN or task_state["status"] != TaskStatus.AWAITING_APPROVAL:
        raise ZimeError(
            f"only a plan in status awaiting-approval can be approved; "
            f"task is at {task_state['stage']}/{task_state['status']}"
        )
    # The baseline and the starting commit must describe the same code, so
    # nothing outside the task folders may be uncommitted at approval.
    uncommitted = is_dirty(root, (f"{TASKS_DIR}/",))
    if uncommitted:
        raise ZimeError("commit or stash these changes before approving the plan: " + ", ".join(uncommitted))

    plan_text = _read_task_file(root, args.id, state.PLAN_FILE)
    problems = validate_plan(plan_text, _read_task_file(root, args.id, state.TICKET_FILE))
    if problems:
        raise ZimeError(f"{state.PLAN_FILE} changed and is no longer valid:\n  - " + "\n  - ".join(problems))
    steps = parse_plan(plan_text)
    # Baseline first: a missing tool must leave the task awaiting approval.
    capture_baseline(root, args.id, steps, load_config(root), runner=run_subprocess)
    return _print_next_action(state.approve_plan(root, args.id, head_commit(root), steps))


def step_start_command(args: argparse.Namespace) -> int:
    return _print_next_action(state.step_start(_find_repo_root(), args.id, args.step))


def step_submit_command(args: argparse.Namespace) -> int:
    return _print_next_action(state.step_submit(_find_repo_root(), args.id, args.step))


def step_verdict_command(args: argparse.Namespace) -> int:
    root = _find_repo_root()
    return _print_next_action(state.step_verdict(root, args.id, args.step, args.verdict, load_config(root)))


def step_add_command(args: argparse.Namespace) -> int:
    return _print_next_action(state.step_add(_find_repo_root(), args.id, args.name, args.scope, args.checks))


def final_start_command(args: argparse.Namespace) -> int:
    return _print_next_action(state.final_start(_find_repo_root(), args.id))


def final_verdict_command(args: argparse.Namespace) -> int:
    root = _find_repo_root()
    return _print_next_action(state.final_verdict(root, args.id, args.verdict, load_config(root)))


def unblock_command(args: argparse.Namespace) -> int:
    return _print_next_action(state.unblock(_find_repo_root(), args.id, args.reset_attempts))


def review_command(args: argparse.Namespace) -> int:
    root = _find_repo_root()
    summary = run_review(root, args.id, args.target, load_config(root), runner=run_subprocess)
    print(_to_yaml(summary), end="")
    return EXIT_OK


def experience_search_command(args: argparse.Namespace) -> int:
    root = _find_repo_root()
    query = experiences.ExperienceQuery(
        stages=tuple(args.stage),
        languages=tuple(args.language),
        tools=tuple(args.tool),
        paths=tuple(args.path),
        rules=tuple(args.rule),
        keywords=tuple(args.keyword),
    )
    result = experiences.search(root, query, load_config(root).experiences_per_dispatch)
    for file_name in result.malformed_files:
        print(f"zime: skipped malformed experience {experiences.EXPERIENCES_DIR}/{file_name}", file=sys.stderr)
    if not result.matches:
        print("no experience match")
    for experience in result.matches:
        print(experiences.render_match(experience))
    return EXIT_OK


def experience_add_command(args: argparse.Namespace) -> int:
    root = _find_repo_root()
    entry_path = experiences.add(root, args.id, Path(args.file), update=args.update)
    print(entry_path.relative_to(root).as_posix())
    return EXIT_OK


def mcp_command(_args: argparse.Namespace) -> int:
    # Imported here so the other commands do not load the MCP machinery.
    from zime import server  # noqa: PLC0415

    server.main()
    return EXIT_OK


# --- parser -------------------------------------------------------------------


def _add_command(
    subcommands: argparse._SubParsersAction, name: str, handler: CommandHandler, help_text: str
) -> argparse.ArgumentParser:
    command_parser = subcommands.add_parser(name, help=help_text)
    command_parser.set_defaults(handler=handler)
    return command_parser


def _add_group(subcommands: argparse._SubParsersAction, name: str, help_text: str) -> argparse._SubParsersAction:
    return subcommands.add_parser(name, help=help_text).add_subparsers(dest="action", required=True)


def _add_task_commands(subcommands: argparse._SubParsersAction) -> None:
    init_parser = _add_command(subcommands, "init", init_command, "create a task")
    init_parser.add_argument("id")
    init_parser.add_argument("--title", required=True)

    show_parser = _add_command(subcommands, "show", show_command, "print one task's state, or list all tasks")
    show_parser.add_argument("id", nargs="?")

    _add_command(subcommands, "resume", resume_command, "list unfinished tasks with their next action")
    _add_command(subcommands, "next", next_command, "print the next action for a task").add_argument("id")

    unblock_parser = _add_command(
        subcommands, "unblock", unblock_command, "resume a blocked task after the human decides"
    )
    unblock_parser.add_argument("id")
    unblock_parser.add_argument("--reset-attempts", action="store_true")


def _add_stage_and_plan_commands(subcommands: argparse._SubParsersAction) -> None:
    stage_commands = _add_group(subcommands, "stage", "finish intake, research or plan")
    stage_done_parser = _add_command(stage_commands, "done", stage_done_command, "mark a stage finished")
    stage_done_parser.add_argument("id")
    stage_done_parser.add_argument("stage")

    plan_commands = _add_group(subcommands, "plan", "check or approve the plan")
    _add_command(plan_commands, "check", plan_check_command, "validate plan.md").add_argument("id")
    _add_command(
        plan_commands, "approve", plan_approve_command, "record human approval, capture the baseline, import the steps"
    ).add_argument("id")


def _add_step_commands(subcommands: argparse._SubParsersAction) -> None:
    step_commands = _add_group(subcommands, "step", "move a step")
    for name, handler, help_text in (
        ("start", step_start_command, "begin a pending step"),
        ("submit", step_submit_command, "submit the current commit for review"),
    ):
        step_parser = _add_command(step_commands, name, handler, help_text)
        step_parser.add_argument("id")
        step_parser.add_argument("step", type=int)

    verdict_parser = _add_command(step_commands, "verdict", step_verdict_command, "record the reviewer's verdict")
    verdict_parser.add_argument("id")
    verdict_parser.add_argument("step", type=int)
    verdict_parser.add_argument("verdict", choices=[verdict.value for verdict in state.Verdict])

    add_parser = _add_command(step_commands, "add", step_add_command, "add a fix step after a failed final review")
    add_parser.add_argument("id")
    add_parser.add_argument("--name", required=True)
    add_parser.add_argument("--scope", nargs="+", required=True)
    add_parser.add_argument("--checks", nargs="+", default=[kind.value for kind in CheckKind])


def _add_review_commands(subcommands: argparse._SubParsersAction) -> None:
    final_commands = _add_group(subcommands, "final", "move the final review")
    _add_command(final_commands, "start", final_start_command, "start the final review").add_argument("id")
    final_verdict_parser = _add_command(final_commands, "verdict", final_verdict_command, "record the final verdict")
    final_verdict_parser.add_argument("id")
    final_verdict_parser.add_argument("verdict", choices=[verdict.value for verdict in state.Verdict])

    review_parser = _add_command(
        subcommands, "review", review_command, "run the review for a step or 'final' and print the summary"
    )
    review_parser.add_argument("id")
    review_parser.add_argument("target")


def _add_experience_commands(subcommands: argparse._SubParsersAction) -> None:
    experience_commands = _add_group(subcommands, "exp", "experiences")
    search_parser = _add_command(
        experience_commands, "search", experience_search_command, "find experiences by metadata"
    )
    search_parser.add_argument(
        "--stage", nargs="+", required=True, choices=[stage.value for stage in experiences.ExperienceStage]
    )
    for filter_name in _SEARCH_FILTERS:
        search_parser.add_argument(f"--{filter_name}", nargs="+", default=[])

    add_parser = _add_command(experience_commands, "add", experience_add_command, "add an experience from a draft file")
    add_parser.add_argument("id")
    add_parser.add_argument("--file", required=True)
    add_parser.add_argument("--update", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zime", description="Zime SDLC pipeline: guarded task state and review.")
    subcommands = parser.add_subparsers(dest="command", required=True)
    _add_task_commands(subcommands)
    _add_stage_and_plan_commands(subcommands)
    _add_step_commands(subcommands)
    _add_review_commands(subcommands)
    _add_experience_commands(subcommands)
    _add_command(subcommands, "mcp", mcp_command, "run the sdlc MCP server on stdio")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except ZimeError as error:
        print(f"zime: {error}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
