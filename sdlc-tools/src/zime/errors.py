"""The one exception this package raises."""


class ZimeError(Exception):
    """A refusal the user can act on. The CLI prints it without a traceback."""
