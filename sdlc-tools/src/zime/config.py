"""Tunable settings, read from an optional `sdlc.yaml` at the repository root."""

from dataclasses import dataclass, field, fields
from enum import StrEnum
from pathlib import Path

import yaml

from zime.errors import ZimeError

CONFIG_FILE = "sdlc.yaml"
_WHOLE_NUMBER_SETTINGS = (
    "max_fix_attempts",
    "max_final_rounds",
    "summary_row_cap",
    "check_timeout_seconds",
    "experiences_per_dispatch",
)


class BlockOn(StrEnum):
    """The least serious new finding that blocks a review."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Config:
    max_fix_attempts: int = 3
    max_final_rounds: int = 2
    block_on: str = BlockOn.ERROR
    summary_row_cap: int = 30
    check_timeout_seconds: int = 600
    experiences_per_dispatch: int = 3
    # language -> check name -> full command line
    commands: dict[str, dict[str, list[str]]] = field(default_factory=dict)


def load_config(repo_root: Path) -> Config:
    config_path = repo_root / CONFIG_FILE
    if not config_path.exists():
        return Config()
    try:
        settings = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ZimeError(f"{CONFIG_FILE} is not valid YAML: {error}") from error
    if settings is None:
        return Config()

    problem = _find_settings_problem(settings)
    if problem:
        raise ZimeError(f"{CONFIG_FILE}: {problem}")
    return Config(**settings)


def _find_settings_problem(settings: object) -> str | None:
    """The first thing wrong with the settings, or None when they are usable."""
    if not isinstance(settings, dict):
        return "the file must be a mapping of settings"

    known_settings = {setting.name for setting in fields(Config)}
    unknown_settings = sorted(set(settings) - known_settings)
    if unknown_settings:
        return f"unknown setting(s) {', '.join(unknown_settings)}; known: {', '.join(sorted(known_settings))}"

    for name in _WHOLE_NUMBER_SETTINGS:
        if name in settings and not _is_whole_number(settings[name]):
            return f"{name} must be a non-negative whole number, got {settings[name]!r}"

    if settings.get("block_on", BlockOn.ERROR) not in tuple(BlockOn):
        return f"block_on must be '{BlockOn.ERROR}' or '{BlockOn.WARNING}', got {settings['block_on']!r}"

    if "commands" in settings and not _is_command_table(settings["commands"]):
        return "commands must map language -> check name -> list of arguments"
    return None


def _is_whole_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_command_table(commands: object) -> bool:
    if not isinstance(commands, dict):
        return False
    for checks in commands.values():
        if not isinstance(checks, dict):
            return False
        for command_line in checks.values():
            is_text_list = isinstance(command_line, list) and all(isinstance(part, str) for part in command_line)
            if not is_text_list or not command_line:
                return False
    return True
