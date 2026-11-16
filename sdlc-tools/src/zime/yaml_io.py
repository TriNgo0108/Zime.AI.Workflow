"""Writing YAML the way every file in the pipeline is written."""

from enum import StrEnum

import yaml


class _EnumAwareDumper(yaml.SafeDumper):
    """A safe dumper that writes a StrEnum member as its plain text value."""


def _represent_enum(dumper: yaml.SafeDumper, member: StrEnum) -> yaml.Node:
    return dumper.represent_str(member.value)


_EnumAwareDumper.add_multi_representer(StrEnum, _represent_enum)


def dump_yaml(document: object) -> str:
    """Keys keep their order, and non-ASCII text is written as it is."""
    return yaml.dump(document, Dumper=_EnumAwareDumper, sort_keys=False, allow_unicode=True)
