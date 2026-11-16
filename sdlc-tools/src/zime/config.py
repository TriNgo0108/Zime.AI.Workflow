from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path

import yaml

from .errors import ZimeError

CONFIG_FILE = "sdlc.yaml"


@dataclass(frozen=True)
class Config:
    max_fix_attempts: int = 3
    max_final_rounds: int = 2
    block_on: str = "error"
    summary_row_cap: int = 30
    check_timeout_seconds: int = 600
    experiences_per_dispatch: int = 3
    # language -> check name -> full argv
    commands: dict[str, dict[str, list[str]]] = field(default_factory=dict)


_INT_KEYS = {f.name for f in fields(Config) if f.type == "int"}


def load_config(repo_root: Path) -> Config:
    path = repo_root / CONFIG_FILE
    if not path.exists():
        return Config()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ZimeError(f"{CONFIG_FILE} is not valid YAML: {exc}") from exc
    if data is None:
        return Config()
    if not isinstance(data, dict):
        raise ZimeError(f"{CONFIG_FILE} must be a mapping of settings")

    known = {f.name for f in fields(Config)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ZimeError(
            f"{CONFIG_FILE}: unknown setting(s) {', '.join(unknown)}; known: {', '.join(sorted(known))}"
        )
    for key in _INT_KEYS & set(data):
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ZimeError(f"{CONFIG_FILE}: {key} must be a non-negative whole number, got {value!r}")
    if "block_on" in data and data["block_on"] not in ("error", "warning"):
        raise ZimeError(f"{CONFIG_FILE}: block_on must be 'error' or 'warning', got {data['block_on']!r}")
    if "commands" in data:
        _check_commands(data["commands"])
    return Config(**data)


def _check_commands(commands: object) -> None:
    problem = f"{CONFIG_FILE}: commands must map language -> check name -> list of arguments"
    if not isinstance(commands, dict):
        raise ZimeError(problem)
    for checks in commands.values():
        if not isinstance(checks, dict):
            raise ZimeError(problem)
        for argv in checks.values():
            if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
                raise ZimeError(problem)
