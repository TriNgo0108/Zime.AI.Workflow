import pytest
from conftest import write

from zime.config import Config, load_config
from zime.errors import ZimeError


def test_defaults_when_no_file(repo):
    assert load_config(repo) == Config()


def test_file_overrides(repo):
    write(repo, "sdlc.yaml", "max_fix_attempts: 5\ncommands:\n  python:\n    pytest: [pytest, -x]\n")
    cfg = load_config(repo)
    assert cfg.max_fix_attempts == 5
    assert cfg.commands["python"]["pytest"] == ["pytest", "-x"]


def test_unknown_key_refused(repo):
    write(repo, "sdlc.yaml", "max_fix_atempts: 5\n")
    with pytest.raises(ZimeError, match="max_fix_atempts"):
        load_config(repo)


def test_bad_block_on_refused(repo):
    write(repo, "sdlc.yaml", "block_on: info\n")
    with pytest.raises(ZimeError, match="block_on"):
        load_config(repo)


def test_not_yaml_refused(repo):
    write(repo, "sdlc.yaml", "a: [\n")
    with pytest.raises(ZimeError, match="sdlc.yaml"):
        load_config(repo)


def test_wrong_type_refused(repo):
    write(repo, "sdlc.yaml", "max_fix_attempts: many\n")
    with pytest.raises(ZimeError, match="max_fix_attempts"):
        load_config(repo)
