"""Format checks shared by the parsers.

A source file that doesn't look as expected stops the pipeline with a clear
message. Parsers never guess: a changed layout is a reason to look, not to
carry on with numbers that may be wrong.
"""

from __future__ import annotations

from collections.abc import Iterable


class FormatError(Exception):
    """A source file isn't in the expected format."""


def require(ok: object, message: str) -> None:
    """Raise `FormatError` with the message unless `ok` is true."""
    if not ok:
        raise FormatError(message)


def require_not_none[T](value: T | None, message: str) -> T:
    """Return `value`; raise `FormatError` with the message if it is None.

    The same check as `require(value is not None, message)`, but the value comes back typed as
    present, so later lines need no cast.
    """
    if value is None:
        raise FormatError(message)
    return value


def examples(items: Iterable[object], n: int = 5) -> str:
    """A short, readable list of offending values for an error message."""
    values = list(items)
    shown = ", ".join(repr(x) for x in values[:n])
    return shown + (f" (and {len(values) - n} more)" if len(values) > n else "")
