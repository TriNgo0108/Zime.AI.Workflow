import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from conftest import write
from zime.adapters import adapter_for
from zime.adapters.base import (
    Check,
    CheckContext,
    OutputParser,
    ParseOutcome,
    decode_json,
    find_project_root,
    first_line,
    read_text_file,
    resolve_executable,
    run_check,
    to_repo_relative_path,
)
from zime.check_status import CheckStatus
from zime.config import Config
from zime.sarif import Finding

WIN_ROOT = Path("C:/work/proj")


# --- paths ------------------------------------------------------------------


def test_to_repo_relative_path_absolute(tmp_path):
    project = tmp_path / "pkg"
    assert to_repo_relative_path(str(project / "src" / "a.py"), project, tmp_path) == "pkg/src/a.py"


def test_to_repo_relative_path_backslash_relative(tmp_path):
    assert to_repo_relative_path("src\\a.py", tmp_path / "pkg", tmp_path) == "pkg/src/a.py"


def test_to_repo_relative_path_windows_drive_case_differs():
    assert to_repo_relative_path("c:\\work\\proj\\src\\a.py", WIN_ROOT, WIN_ROOT) == "src/a.py"


def test_to_repo_relative_path_file_uri():
    assert to_repo_relative_path("file:///C:/work/proj/src/my%20file.py", WIN_ROOT, WIN_ROOT) == "src/my file.py"


def test_to_repo_relative_path_outside_repo_is_left_recognisable():
    assert to_repo_relative_path("C:\\other\\lib.py", WIN_ROOT, WIN_ROOT) == "C:/other/lib.py"


def test_to_repo_relative_path_relative_at_repo_root(tmp_path):
    assert to_repo_relative_path("./src/a.py", tmp_path, tmp_path) == "src/a.py"


def test_find_project_root_for_missing_file(repo):
    write(repo, "pkg/pyproject.toml", "")
    assert find_project_root("pkg/src/new/a.py", repo, ("pyproject.toml",)) == repo / "pkg"


def test_find_project_root_at_repo_root(repo):
    write(repo, "pyproject.toml", "")
    assert find_project_root("src/a.py", repo, ("pyproject.toml",)) == repo


def test_find_project_root_none(repo):
    assert find_project_root("x/a.py", repo, ("pyproject.toml",)) is None


def test_resolve_prefers_project_tools(tmp_path):
    local_tool = write(tmp_path, "node_modules/.bin/eslint", "")
    assert resolve_executable("eslint", tmp_path) == str(local_tool)
    assert resolve_executable("no-such-tool-zz", tmp_path) is None


# --- small helpers ----------------------------------------------------------


def test_decode_json_returns_none_for_garbage():
    assert decode_json('{"a": 1}') == {"a": 1}
    assert decode_json("Traceback") is None


def test_read_text_file_returns_none_when_missing(tmp_path):
    assert read_text_file(tmp_path / "nope") is None
    assert read_text_file(write(tmp_path, "a.txt", "hi")) == "hi"


def test_first_line():
    assert first_line("\n  boom  \nmore") == "boom"
    assert first_line("   ") == "failed"


# --- run_check --------------------------------------------------------------

ONE_FINDING = [Finding("", "R1", "error", "a.py", 1, "m")]


class FixedParser(OutputParser):
    """Returns the outcome it was given, whatever the tool printed."""

    def __init__(self, outcome: ParseOutcome) -> None:
        self.outcome = outcome

    def parse(self, tool_run):
        return self.outcome


def fake_runner(return_code=0, stdout=""):
    return lambda command_line, working_directory, timeout: subprocess.CompletedProcess(
        command_line, return_code, stdout, ""
    )


CHECK = Check("x", "static", sys.executable, lambda report_file: [], FixedParser(ParseOutcome.parsed([])))


def run(check, tmp_path, runner=None, config=None):
    context = CheckContext("python", tmp_path, tmp_path, config or Config(), tmp_path / "reports")
    return run_check(check, context, runner or fake_runner())


def test_status_ok(tmp_path):
    assert run(CHECK, tmp_path) == (CheckStatus.OK, [])


def test_status_findings_are_stamped_with_the_check_name(tmp_path):
    result = run(replace(CHECK, parser=FixedParser(ParseOutcome.parsed(ONE_FINDING))), tmp_path)
    assert result.status == CheckStatus.FINDINGS
    assert result.findings == [Finding("x", "R1", "error", "a.py", 1, "m")]


def test_status_tool_missing(tmp_path):
    assert run(replace(CHECK, executable="no-such-tool-zz"), tmp_path).status == CheckStatus.TOOL_MISSING


def test_status_timeout(tmp_path):
    def times_out(command_line, working_directory, timeout):
        raise subprocess.TimeoutExpired(command_line, timeout)

    assert run(CHECK, tmp_path, times_out).status == CheckStatus.TIMEOUT


def test_status_tool_missing_when_it_cannot_start(tmp_path):
    def cannot_start(command_line, working_directory, timeout):
        raise OSError("not executable")

    assert run(CHECK, tmp_path, cannot_start).status == CheckStatus.TOOL_MISSING


def test_status_not_configured(tmp_path):
    assert run(replace(CHECK, build_arguments=None), tmp_path).status == CheckStatus.NOT_CONFIGURED


def test_unreadable_output_is_tool_failure(tmp_path):
    unreadable = FixedParser(ParseOutcome.unreadable("garbage"))
    assert run(replace(CHECK, parser=unreadable), tmp_path) == (CheckStatus.TOOL_FAILURE, [])


def test_parser_receives_the_tool_run(tmp_path):
    seen = {}

    class Spy(OutputParser):
        def parse(self, tool_run):
            seen["tool_run"] = tool_run
            return ParseOutcome.parsed([])

    run(replace(CHECK, parser=Spy()), tmp_path, fake_runner(return_code=3, stdout="out"))
    tool_run = seen["tool_run"]
    assert (tool_run.return_code, tool_run.stdout, tool_run.project_root) == (3, "out", tmp_path)
    assert tool_run.report_file.name == "x.out"


def test_runner_receives_root_and_timeout(tmp_path):
    seen = {}

    def spy(command_line, working_directory, timeout):
        seen.update(command_line=command_line, working_directory=working_directory, timeout=timeout)
        return subprocess.CompletedProcess(command_line, 0, "", "")

    run(replace(CHECK, build_arguments=lambda report_file: ["--flag"]), tmp_path, spy, Config(check_timeout_seconds=7))
    assert seen["working_directory"] == tmp_path and seen["timeout"] == 7
    assert seen["command_line"][1:] == ["--flag"]


def test_config_override_replaces_the_command(tmp_path):
    seen = []
    config = Config(commands={"python": {"x": [sys.executable, "-c", "pass", "{outfile}"]}})

    def spy(command_line, working_directory, timeout):
        seen.append(command_line)
        return subprocess.CompletedProcess(command_line, 0, "", "")

    assert run(replace(CHECK, build_arguments=None), tmp_path, spy, config).status == CheckStatus.OK
    assert seen[0][1:3] == ["-c", "pass"] and seen[0][3].endswith("x.out")


def test_adapter_for():
    assert adapter_for("a/b.py").language == "python"
    assert adapter_for("README.md") is None
