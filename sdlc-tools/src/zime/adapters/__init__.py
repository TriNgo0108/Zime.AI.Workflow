"""Language adapters.

Adding a language: one adapter module, one line in REGISTRY, and one
`review/<language>/REVIEW.md` in the kit.
"""

import posixpath

from zime.adapters.base import LanguageAdapter
from zime.adapters.python import PythonAdapter
from zime.adapters.typescript import TypeScriptAdapter

REGISTRY: dict[str, LanguageAdapter] = {
    "python": PythonAdapter(),
    "typescript": TypeScriptAdapter(),
}


def adapter_for(path: str) -> LanguageAdapter | None:
    """The adapter that owns a file, chosen by its extension."""
    extension = posixpath.splitext(path.replace("\\", "/"))[1].lower()
    for adapter in REGISTRY.values():
        if extension in adapter.extensions:
            return adapter
    return None
