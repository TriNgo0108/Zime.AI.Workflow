"""The `sdlc` MCP server. It exposes exactly one tool: review."""
from __future__ import annotations

from pathlib import Path

import yaml
from mcp.server.mcpserver import MCPServer

from .adapters.base import default_runner
from .config import load_config
from .errors import ZimeError
from .gitutil import repo_root
from .review import run_review

mcp = MCPServer("sdlc")


@mcp.tool()
def review(task_id: str, target: str) -> str:
    """Run the review for one step of a task, or for the whole task.

    target: a step number as text (for example "2"), or "final" for the final
    review of the whole task against its acceptance criteria.

    You supply nothing else. The server reads the task's state file and works
    out the commit range, the files in scope, the languages involved and which
    checks to run (static analysis and tests), then compares the findings with
    the baseline recorded before implementation started.

    Returns a YAML summary:
      blocking      how many things block approval. It must be 0 to approve.
                    Counts new error-level findings, failed tests, files changed
                    outside the step's scope, and checks that could not run.
      checks        each check and its status. Any status other than ok or
                    findings (tool-missing, timeout, not-configured,
                    tool-failure) means the check did not run and is blocking.
      rows          the new findings (rule, level, file, line, message), errors
                    first; `truncated: true` means there are more in the SARIF.
      out_of_scope  files changed that the step was not allowed to touch.
      languages     read `<language>/REVIEW.md` in the review skill for each.
      counts        new errors, new warnings, and findings unchanged from the baseline.
      sarif, diff   paths of the full SARIF 2.1.0 report and the diff under review.

    On failure it returns `error: <reason>` instead, for example when the step
    has not been submitted or there are uncommitted changes.
    """
    try:
        root = repo_root(Path.cwd())
        summary = run_review(root, task_id, target, load_config(root), runner=default_runner)
    except ZimeError as exc:
        return yaml.safe_dump({"error": str(exc)}, sort_keys=False, allow_unicode=True)
    return yaml.safe_dump(summary, sort_keys=False, allow_unicode=True)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
