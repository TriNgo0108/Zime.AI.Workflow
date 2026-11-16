"""The outcomes a check can have. A status is a value, never an exception."""

OK = "ok"
FINDINGS = "findings"
TOOL_MISSING = "tool-missing"
TIMEOUT = "timeout"
NOT_CONFIGURED = "not-configured"
TOOL_FAILURE = "tool-failure"

# The check ran to the end and its result can be trusted.
COMPLETED_STATUSES = frozenset({OK, FINDINGS})


def check_completed(status: str) -> bool:
    """False means the check did not run, which always blocks a review."""
    return status in COMPLETED_STATUSES
