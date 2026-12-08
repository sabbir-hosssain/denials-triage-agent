"""The final answer as a validated `TriageProposal`, and the abstain path (story #31; docs/SPEC.md §8).

The proposal is asked for as a structured final response (`output_config.format` with a JSON schema), not as a
tool: it has no side effects (docs/TOOLS.md). `tool_choice` stays auto and no sampling parameter is sent
(invariant 5). The API keeps the answer inside the JSON schema; the rules a JSON schema cannot say (allowed route
per root cause, an abstaining proposal routes to escalate, 120 words, two-place money) are checked here by
`schema.TriageProposal` itself.

**An answer that is not a valid proposal is never repaired.** A run that did not finish, text that is not JSON, or
JSON that `TriageProposal` rejects becomes an abstaining proposal that routes to `escalate`, so a person looks at
it. This module computes no amount (invariant 1): the fallback copies `dollars_at_stake` from the run's own
`compute_dollars_at_stake` result and cites that call; when the run holds no such result there is no proposal
(`NoProposal`), because writing an amount here would be inventing one.

**Replay entry point for other lanes:** `replay_proposal(scenario_id, prompt_id) -> schema.TriageProposal`.

    TRIAGE_MODE=replay uv run python -m triage.agent.output S-002 --prompt <prompt_id>
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, ValidationError

from triage.agent import loop
from triage.schema import RootCause, Route, ToolCallRecord, TriageProposal

DOLLARS_TOOL = "compute_dollars_at_stake"

# Why a run has no usable answer. Fixed words with no digits: they go into the fallback's rationale, and the
# grounding checker (story #32) looks every number in a rationale up in a cited tool result.
NOT_FINISHED = "the run ended before the model finished its answer"
NOT_JSON = "the final answer was not a JSON object"
NOT_A_PROPOSAL = "the final answer did not fit the proposal schema"
OTHER_SCENARIO = "the final answer was about another scenario"


class NoProposal(loop.LoopError):
    """The run gave no valid proposal and holds no dollars-at-stake result to build an escalation from."""


class ProposalResult(BaseModel):
    """The proposal of one run and where it came from. Lane-local: other lanes read `replay_proposal`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal: TriageProposal
    source: Literal["model", "fallback"]  # fallback: the model's answer was unusable and the run was escalated
    problem: str | None = None  # for a fallback, what was wrong (may quote the validation error)


# ---------------------------------------------------------------- the format that is requested


def _text(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


def proposal_format() -> dict[str, Any]:
    """The `output_config.format` value: `TriageProposal` as a JSON schema the API accepts.

    Written out by hand, not taken from `TriageProposal.model_json_schema()`: structured output rejects length and
    pattern keywords and needs every object closed. The taxonomy lists are read from schema.py, never retyped.
    A new dict on every call, so a caller cannot change what the next request sends.
    """
    claim = {
        "type": "object",
        "properties": {
            "statement": _text("One fact the proposal rests on, in at most 300 characters."),
            "tool_call_id": _text("The tool_call_id of the tool result of this run that shows it, like tc-001."),
        },
        "required": ["statement", "tool_call_id"],
        "additionalProperties": False,
    }
    properties = {
        "scenario_id": _text("The scenario being triaged, like S-001."),
        "is_denial": {"type": "boolean"},
        "root_cause": {"type": "string", "enum": list(get_args(RootCause))},
        "route": {"type": "string", "enum": list(get_args(Route))},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "abstain": {"type": "boolean", "description": "True when the evidence does not settle the root cause."},
        "rationale": _text("At most 120 words. Every number in it appears in a cited tool result."),
        "claims": {"type": "array", "items": claim, "description": "At least one."},
        "dollars_at_stake": _text("Copied from the compute_dollars_at_stake result, as a string like 125.00."),
    }
    schema = {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    return {"type": "json_schema", "schema": schema}


# ---------------------------------------------------------------- from a run to a proposal


def _read(run: loop.AgentRun) -> tuple[TriageProposal | None, str | None, str | None]:
    """The model's proposal, or the fixed reason there is none and the detail behind it."""
    if not run.completed:
        return None, NOT_FINISHED, f"stop_reason {run.stop_reason}"
    try:
        data = json.loads(run.final_text or "")
    except ValueError as exc:
        return None, NOT_JSON, str(exc)
    if not isinstance(data, dict):
        return None, NOT_JSON, f"a JSON {type(data).__name__}"
    if not isinstance(data.get("dollars_at_stake"), str):
        return None, NOT_A_PROPOSAL, "dollars_at_stake must be a string copied from the tool result"
    try:
        proposal = TriageProposal.model_validate(data)
    except ValidationError as exc:
        return None, NOT_A_PROPOSAL, str(exc)
    if proposal.scenario_id != run.scenario_id:
        return None, OTHER_SCENARIO, f"{proposal.scenario_id}, not {run.scenario_id}"
    return proposal, None, None


def _dollars_call(run: loop.AgentRun) -> ToolCallRecord | None:
    """The run's latest successful `compute_dollars_at_stake` result for its own scenario."""
    for call in reversed(run.tool_calls):
        ours = isinstance(call.output, dict) and call.output.get("scenario_id") == run.scenario_id
        if call.tool == DOLLARS_TOOL and not call.is_error and ours and "dollars_at_stake" in call.output:
            return call
    return None


def _escalation(run: loop.AgentRun, reason: str) -> TriageProposal:
    """An abstaining proposal for a run with no usable answer. The amount is copied, never worked out."""
    call = _dollars_call(run)
    if call is None:
        raise NoProposal(f"{run.prompt_id}/{run.scenario_id}: {reason}, and the run has no {DOLLARS_TOOL} result "
                         "to copy the amount from; no proposal was made")  # fmt: skip
    return TriageProposal.model_validate({
        "scenario_id": run.scenario_id,
        "is_denial": False,
        "root_cause": "abstain",
        "route": "escalate",
        "confidence": "low",
        "abstain": True,
        "rationale": f"No usable proposal: {reason}. Escalated for a billing specialist to triage by hand.",
        "claims": [{"statement": "Dollars at stake as the tool computed them.", "tool_call_id": call.tool_call_id}],
        "dollars_at_stake": call.output["dollars_at_stake"],
    })  # fmt: skip


def parse(run: loop.AgentRun) -> ProposalResult:
    """The run's proposal: the model's when it is valid, otherwise an escalation. Raises `NoProposal`."""
    proposal, reason, detail = _read(run)
    if proposal is not None:
        return ProposalResult(proposal=proposal, source="model")
    return ProposalResult(proposal=_escalation(run, reason), source="fallback", problem=f"{reason}: {detail}")


def proposal_from_run(run: loop.AgentRun) -> TriageProposal:
    return parse(run).proposal


# ---------------------------------------------------------------- running the loop with the format


def replay_run(scenario_id: str, prompt_id: str, *, recordings_dir: Path = loop.RECORDINGS_DIR,
               prompts_dir: Path = loop.PROMPTS_DIR) -> loop.AgentRun:  # fmt: skip
    """The recorded structured run, with no model call."""
    return loop.replay(scenario_id, prompt_id, recordings_dir=recordings_dir, prompts_dir=prompts_dir,
                       output_format=proposal_format())  # fmt: skip


def record_run(scenario_id: str, prompt_id: str, *, send: loop.Transport | None = None,
               recordings_dir: Path = loop.RECORDINGS_DIR, prompts_dir: Path = loop.PROMPTS_DIR) -> loop.AgentRun:  # fmt: skip
    """Run one scenario against the model with the format and write its recording. Only when TRIAGE_MODE=live."""
    return loop.record(scenario_id, prompt_id, send=send, recordings_dir=recordings_dir, prompts_dir=prompts_dir,
                       output_format=proposal_format())  # fmt: skip


def replay_proposal(scenario_id: str, prompt_id: str, *, recordings_dir: Path = loop.RECORDINGS_DIR,
                    prompts_dir: Path = loop.PROMPTS_DIR) -> TriageProposal:  # fmt: skip
    """The agent's replayed answer for one scenario, in a schema.py type. Never calls a model, whatever the mode.

    Raises `loop.MissingRecording`, `loop.ReplayMismatch` or `NoProposal` (all `loop.LoopError`).
    """
    return proposal_from_run(replay_run(scenario_id, prompt_id, recordings_dir=recordings_dir, prompts_dir=prompts_dir))


def replay_run_facts(scenario_id: str, prompt_id: str, *, recordings_dir: Path = loop.RECORDINGS_DIR,
                     prompts_dir: Path = loop.PROMPTS_DIR) -> dict[str, int | str]:  # fmt: skip
    """What a replayed run used, in builtins, for the scorer and the results report (story #34, for #38).

    `tool_calls` is how many tool calls the run made; `api_turns` and the four token counts are the API's own
    figures as the recording holds them; `source` says whether the proposal is the model's or the fallback
    escalation. Counts only: no cost is worked out here or anywhere in this package. Never calls a model.
    Raises what `replay_proposal` raises.
    """
    run = replay_run(scenario_id, prompt_id, recordings_dir=recordings_dir, prompts_dir=prompts_dir)
    return {"tool_calls": len(run.tool_calls), **run.usage.model_dump(mode="json"), "source": parse(run).source}


# ---------------------------------------------------------------- command line


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m triage.agent.output",
                                     description="Run the agent on one scenario and print its proposal.")  # fmt: skip
    parser.add_argument("scenario_id")
    parser.add_argument("--prompt", required=True, help="a file name under prompts/, without .md")
    parser.add_argument("--prompts-dir", type=Path, default=loop.PROMPTS_DIR)
    parser.add_argument("--recordings-dir", type=Path, default=loop.RECORDINGS_DIR)
    args = parser.parse_args(argv)
    try:
        action = record_run if loop.mode() == "live" else replay_run
        run = action(args.scenario_id, args.prompt, recordings_dir=args.recordings_dir, prompts_dir=args.prompts_dir)
        result = parse(run)
    except (loop.LoopError, ValueError, FileNotFoundError) as exc:
        print(f"triage.agent.output: {exc}", file=sys.stderr)
        return 1
    summary = {"mode": loop.mode(), "prompt_id": run.prompt_id, "stop_reason": run.stop_reason,
               "source": result.source, "problem": result.problem,
               "proposal": result.proposal.model_dump(mode="json"), **run.usage.model_dump(mode="json")}  # fmt: skip
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
