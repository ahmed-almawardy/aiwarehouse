"""Errors about one input of a form, so the dashboard can show the message under that input."""
from __future__ import annotations

from collections.abc import Sequence


class FieldValueError(ValueError):
    """A ValueError naming the input it is about (``field``), why (``reason``, a stable code the dashboard translates)
    and, for SKUs or photos, the values involved.

    Still a ValueError: callers that only show ``str(exc)`` keep working.
    """

    def __init__(self, message: str, *, field: str, reason: str = "", values: Sequence[str] = ()):
        super().__init__(message)
        self.field = field
        self.reason = reason
        self.values = [str(value) for value in values]

    def detail(self) -> dict:
        """HTTP 422 body: {code: invalid_field, message, field, reason, values}."""
        return {"code": "invalid_field", "message": str(self), "field": self.field, "reason": self.reason, "values": self.values}


def value_error_detail(exc: ValueError) -> str | dict:
    """The HTTP error detail of a ValueError: structured for a FieldValueError, its message otherwise."""
    return exc.detail() if isinstance(exc, FieldValueError) else str(exc)
