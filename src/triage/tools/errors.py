"""Tool errors (docs/TOOLS.md convention 2): a failing call is an output, never an exception the model's run sees."""

from __future__ import annotations

from typing import Literal

ErrorCode = Literal["INVALID_INPUT", "NOT_FOUND", "NOT_APPLICABLE"]


class ToolError(Exception):
    """Raised inside a tool; `run_tool` turns it into `{"error": {"code", "message"}}` with `is_error` set.

    The message is our own words. It may quote the model's own input, never a value read from a file.
    """

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
