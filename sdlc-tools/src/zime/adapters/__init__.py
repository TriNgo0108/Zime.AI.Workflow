"""Language adapters. Adding a language: one adapter module, one line here,
and one `review/<language>/REVIEW.md` in the kit."""
from __future__ import annotations

import posixpath

from .base import Adapter
from .python import PythonAdapter
from .typescript import TypeScriptAdapter

REGISTRY: dict[str, Adapter] = {
    "python": PythonAdapter(),
    "typescript": TypeScriptAdapter(),
}


def adapter_for(path: str) -> Adapter | None:
    extension = posixpath.splitext(path.replace("\\", "/"))[1].lower()
    for adapter in REGISTRY.values():
        if extension in adapter.extensions:
            return adapter
    return None
