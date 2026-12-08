"""The agent's read-only tools (docs/TOOLS.md). `run_tool` is the only entry point (convention 5).

Registered: `get_remit_claim`, `get_acknowledgment`, `lookup_code`, `get_payer_rules`, `get_coverage` and
`compute_dollars_at_stake`. `get_claim` and `find_prior_claims` are not registered yet: they wait for an architect
ruling (decisions/29.md), and until then a call to either is an error output like any unknown tool.

Nothing in this package writes, opens a network connection or imports the human-decision or audit code
(CLAUDE.md invariant 2); tests/agent/test_read_only.py checks it.
"""

from __future__ import annotations

import copy
from typing import Any

from triage.schema import ToolCallRecord
from triage.tools import corpus
from triage.tools.errors import ToolError
from triage.tools.readers import TOOLS
from triage.tools.schemas import DEFINITIONS, check_input

__all__ = ["TOOL_NAMES", "corpus", "run_tool", "tool_definitions"]

TOOL_NAMES: tuple[str, ...] = tuple(TOOLS)  # in docs/TOOLS.md order


def tool_definitions() -> list[dict[str, Any]]:
    """The model-facing definition of every registered tool (name, description, `strict: true`, input schema), in
    `TOOL_NAMES` order. Fresh copies: a caller may add to them (cache markers, for example) without changing ours."""
    return [copy.deepcopy(DEFINITIONS[name]) for name in TOOL_NAMES]


def _error(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


def _call(name: Any, tool_input: Any) -> tuple[Any, bool]:
    """(output, is_error). An unknown tool, a malformed input and a tool's own refusal are all error outputs."""
    if not isinstance(name, str) or name not in TOOLS:
        return _error("INVALID_INPUT", f"there is no tool named {name!r}; the tools are: {', '.join(TOOL_NAMES)}"), True
    try:
        check_input(name, tool_input)
        return TOOLS[name](**tool_input), False
    except ToolError as exc:
        return _error(exc.code, exc.message), True


def run_tool(name: str, input: dict, call_no: int) -> ToolCallRecord:  # `input` is the contract's name for it
    """Run one tool call and return its trajectory record, with `tool_call_id` = `tc-<call_no:03d>`.

    A failing call is a record with `is_error` set and `{"error": {"code", "message"}}` as output (convention 2);
    it does not raise. Only a call number outside 1..999 raises: that is the caller's bug, not the model's.
    """
    if isinstance(call_no, bool) or not isinstance(call_no, int) or not 1 <= call_no <= 999:
        raise ValueError(f"call_no must be an integer from 1 to 999, got {call_no!r}")
    output, is_error = _call(name, input)
    recorded = copy.deepcopy(input) if isinstance(input, dict) else {}
    return ToolCallRecord(
        tool_call_id=f"tc-{call_no:03d}", tool=str(name), input=recorded, output=output, is_error=is_error
    )
