import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from conftest import write

from zime.adapters import adapter_for
from zime.adapters.base import Check, find_root, resolve_executable, run_check, to_repo_rel
from zime.config import Config
from zime.sarif import Finding

WIN_ROOT = Path("C:/work/proj")


def test_to_repo_rel_absolute(tmp_path):
    root = tmp_path / "pkg"
    assert to_repo_rel(str(root / "src" / "a.py"), root, tmp_path) == "pkg/src/a.py"


def test_to_repo_rel_backslash_relative(tmp_path):
    assert to_repo_rel("src\\a.py", tmp_path / "pkg", tmp_path) == "pkg/src/a.py"


def test_to_repo_rel_windows_drive_case_differs():
    assert to_repo_rel("c:\\work\\proj\\src\\a.py", WIN_ROOT, WIN_ROOT) == "src/a.py"


def test_to_repo_rel_file_uri():
    assert to_repo_rel("file:///C:/work/proj/src/my%20file.py", WIN_ROOT, WIN_ROOT) == "src/my file.py"


def test_to_repo_rel_outside_repo_is_left_recognisable():
    assert to_repo_rel("C:\\other\\lib.py", WIN_ROOT, WIN_ROOT) == "C:/other/lib.py"


def test_to_repo_rel_relative_at_repo_root(tmp_path):
    assert to_repo_rel("./src/a.py", tmp_path, tmp_path) == "src/a.py"


def test_find_root_for_missing_file(repo):
    write(repo, "pkg/pyproject.toml", "")
    assert find_root("pkg/src/new/a.py", repo, ("pyproject.toml",)) == repo / "pkg"


def test_find_root_at_repo_root(repo):
    write(repo, "pyproject.toml", "")
    assert find_root("src/a.py", repo, ("pyproject.toml",)) == repo


def test_find_root_none(repo):
    assert find_root("x/a.py", repo, ("pyproject.toml",)) is None


def test_resolve_prefers_project_tools(tmp_path):
    local = write(tmp_path, "node_modules/.bin/eslint", "")
    assert resolve_executable("eslint", tmp_path) == str(local)
    assert resolve_executable("no-such-tool-zz", tmp_path) is None


def fake(rc=0, out="", err=""):
    return lambda argv, cwd, timeout: subprocess.CompletedProcess(argv, rc, out, err)


CHECK = Check("x", "static", sys.executable, lambda outfile: [], lambda proc, outfile, root, repo: [])
ONE = [Finding("x", "R1", "error", "a.py", 1, "m")]


def run(check, tmp_path, runner=None, cfg=Config()):
    return run_check(check, "python", tmp_path, tmp_path, cfg, tmp_path / "out", runner or fake())


def test_status_ok(tmp_path):
    assert run(CHECK, tmp_path) == ("ok", [])


def test_status_findings(tmp_path):
    assert run(replace(CHECK, parse=lambda *a: ONE), tmp_path) == ("findings", ONE)


def test_status_tool_missing(tmp_path):
    assert run(replace(CHECK, tool="no-such-tool-zz"), tmp_path)[0] == "tool-missing"


def test_status_timeout(tmp_path):
    def boom(argv, cwd, timeout):
        raise subprocess.TimeoutExpired(argv, timeout)

    assert run(CHECK, tmp_path, boom)[0] == "timeout"


def test_status_not_configured(tmp_path):
    assert run(replace(CHECK, args=None), tmp_path)[0] == "not-configured"


def test_parse_error_is_tool_failure(tmp_path):
    def bad(*args):
        raise ValueError("garbage")

    assert run(replace(CHECK, parse=bad), tmp_path)[0] == "tool-failure"


def test_runner_receives_root_and_timeout(tmp_path):
    seen = {}

    def spy(argv, cwd, timeout):
        seen.update(argv=argv, cwd=cwd, timeout=timeout)
        return subprocess.CompletedProcess(argv, 0, "", "")

    run(replace(CHECK, args=lambda outfile: ["--flag"]), tmp_path, spy, Config(check_timeout_seconds=7))
    assert seen["cwd"] == tmp_path and seen["timeout"] == 7 and seen["argv"][1:] == ["--flag"]


def test_config_override_replaces_argv(tmp_path):
    seen = []
    cfg = Config(commands={"python": {"x": [sys.executable, "-c", "pass", "{outfile}"]}})

    def spy(argv, cwd, timeout):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    assert run(replace(CHECK, args=None), tmp_path, spy, cfg)[0] == "ok"
    assert seen[0][1:3] == ["-c", "pass"] and seen[0][3].endswith("x.out")


def test_adapter_for():
    assert adapter_for("a/b.py").language == "python"
    assert adapter_for("README.md") is None
