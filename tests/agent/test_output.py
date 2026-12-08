"""Story #31 (E4.3): the final answer is a validated `TriageProposal`, and anything else escalates.

The model here is scripted: no test calls a live model (invariant 5). The tools are the real ones, so every amount
in these tests comes from `compute_dollars_at_stake`, never from a number typed into this file (invariant 1).
"""

from __future__ import annotations

import ast
import copy
import json
import os
import subprocess
import sys
import typing
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from triage.agent import loop, output
from triage.schema import RootCause, Route, TriageProposal
from triage.tools import run_tool, tool_definitions

ROOT = Path(__file__).resolve().parents[2]
SCENARIO = "S-002"
PROMPT_ID = "test_prompt"
PROMPT_TEXT = "You triage one scenario with read-only tools.\n"
SAMPLING = {"temperature", "top_p", "top_k"}
UNSUPPORTED_KEYWORDS = {"minLength", "maxLength", "minimum", "maximum", "multipleOf", "pattern", "minItems",
                        "maxItems"}  # fmt: skip
DOLLARS_CALL = "tc-002"  # the scripted model's second call is compute_dollars_at_stake


def tool_dollars(scenario_id: str = SCENARIO) -> str:
    """What the real tool says is at stake, as the string the model is shown."""
    return run_tool("compute_dollars_at_stake", {"scenario_id": scenario_id}, 1).output["dollars_at_stake"]


# ---------------------------------------------------------------- a scripted model


def tool_use(block_id: str, name: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    return {"type": "tool_use", "id": block_id, "name": name, "input": tool_input}


def response(content: list[dict[str, Any]], stop_reason: str, n: int) -> dict[str, Any]:
    tokens = {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 0,
              "cache_creation_input_tokens": 0}  # fmt: skip
    return {"id": f"msg_{n:03d}", "type": "message", "role": "assistant", "model": loop.MODEL, "content": content,
            "stop_reason": stop_reason, "stop_sequence": None, "usage": tokens}  # fmt: skip


def answer(**changes: Any) -> dict[str, Any]:
    """A final answer that fits the schema; `changes` replace fields, and a value of `...` removes one."""
    base: dict[str, Any] = {
        "scenario_id": SCENARIO,
        "is_denial": True,
        "root_cause": "coding_bundling",
        "route": "appeal",
        "confidence": "medium",
        "abstain": False,
        "rationale": "The remit carries a bundling adjustment; the amount at stake is the tool's figure.",
        "claims": [
            {"statement": "The remit claim was read.", "tool_call_id": "tc-001"},
            {"statement": "The dollars at stake were computed by the tool.", "tool_call_id": DOLLARS_CALL},
        ],
        "dollars_at_stake": tool_dollars(),
    }
    merged = base | changes
    return {key: value for key, value in merged.items() if value is not ...}


def script(final_text: str | None, stop_reason: str = "end_turn", first_calls: list[dict[str, Any]] | None = None):
    calls = first_calls if first_calls is not None else [
        tool_use("toolu_a", "get_remit_claim", {"scenario_id": SCENARIO}),
        tool_use("toolu_b", "compute_dollars_at_stake", {"scenario_id": SCENARIO}),
    ]  # fmt: skip
    last = [] if final_text is None else [{"type": "text", "text": final_text}]
    return [response(calls, "tool_use", 1), response(last, stop_reason, 2)]


class Scripted:
    """A transport that answers from a list and keeps every request it was sent."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def __call__(self, request: dict[str, Any]) -> dict[str, Any]:
        self.requests.append(copy.deepcopy(request))
        return copy.deepcopy(self.responses[len(self.requests) - 1])


@pytest.fixture
def dirs(tmp_path: Path) -> dict[str, Path]:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / f"{PROMPT_ID}.md").write_text(PROMPT_TEXT)
    return {"prompts_dir": prompts, "recordings_dir": tmp_path / "recordings"}


@pytest.fixture
def record(dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch):
    """Record a structured run from a scripted model; the mode is back to replay afterwards."""

    def go(responses: list[dict[str, Any]]) -> tuple[loop.AgentRun, Scripted]:
        model = Scripted(responses)
        monkeypatch.setenv("TRIAGE_MODE", "live")
        run = output.record_run(SCENARIO, PROMPT_ID, send=model, **dirs)
        monkeypatch.setenv("TRIAGE_MODE", "replay")
        return run, model

    return go


def _walk(value: Any) -> typing.Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for inner in value.values():
            yield from _walk(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _walk(inner)


# ---------------------------------------------------------------- the format that is requested


def test_the_format_is_a_json_schema_with_exactly_the_proposals_fields() -> None:
    fmt = output.proposal_format()
    assert fmt["type"] == "json_schema"
    schema = fmt["schema"]
    assert schema["type"] == "object"
    assert set(schema["properties"]) == set(TriageProposal.model_fields)
    assert set(schema["required"]) == set(TriageProposal.model_fields)
    claim = schema["properties"]["claims"]["items"]
    assert set(claim["properties"]) == set(claim["required"]) == {"statement", "tool_call_id"}


def test_the_formats_taxonomy_is_the_schemas_taxonomy() -> None:
    properties = output.proposal_format()["schema"]["properties"]
    assert properties["root_cause"]["enum"] == list(typing.get_args(RootCause))
    assert properties["route"]["enum"] == list(typing.get_args(Route))
    assert properties["confidence"]["enum"] == ["low", "medium", "high"]


def test_money_is_asked_for_as_a_string_never_a_number() -> None:
    assert output.proposal_format()["schema"]["properties"]["dollars_at_stake"]["type"] == "string"


def test_the_format_uses_only_what_structured_output_supports() -> None:
    """Every object is closed, and no keyword the API rejects in an output schema is used."""
    for node in _walk(output.proposal_format()["schema"]):
        if node.get("type") == "object":
            assert node.get("additionalProperties") is False
        assert not UNSUPPORTED_KEYWORDS & set(node), sorted(UNSUPPORTED_KEYWORDS & set(node))


def test_the_format_is_the_same_value_on_every_call_and_cannot_be_changed_by_a_caller() -> None:
    first = output.proposal_format()
    first["schema"]["properties"].clear()
    assert output.proposal_format()["schema"]["properties"]


# ---------------------------------------------------------------- what is sent (invariant 5)


def test_a_structured_run_asks_for_the_format_on_every_request_and_keeps_tool_choice_auto(record) -> None:
    _, model = record(script(json.dumps(answer())))
    assert len(model.requests) == 2
    for request in model.requests:
        assert request["output_config"] == {"format": output.proposal_format()}
        assert request["tool_choice"] == {"type": "auto"}
        assert request["tools"] == tool_definitions()
        assert not SAMPLING & set(request)


def test_the_final_answer_is_not_a_tool(record) -> None:
    """TOOLS.md: the proposal comes through a structured final response, not a ninth tool."""
    _, model = record(script(json.dumps(answer())))
    assert [tool["name"] for tool in model.requests[0]["tools"]] == [tool["name"] for tool in tool_definitions()]


def test_a_plain_loop_run_still_sends_no_output_config() -> None:
    """The request shape of story #30 is untouched, so its recordings keep replaying."""
    assert "output_config" not in loop.build_request(PROMPT_TEXT, [{"role": "user", "content": "x"}])


def test_a_structured_recording_does_not_replay_as_a_plain_run(record, dirs: dict[str, Path]) -> None:
    record(script(json.dumps(answer())))
    with pytest.raises(loop.ReplayMismatch):
        loop.replay(SCENARIO, PROMPT_ID, **dirs)


# ---------------------------------------------------------------- a valid final answer


def test_a_final_answer_that_fits_the_schema_is_returned_as_a_triage_proposal(record) -> None:
    run, _ = record(script(json.dumps(answer())))
    result = output.parse(run)
    assert type(result.proposal) is TriageProposal
    assert result.proposal == TriageProposal.model_validate(answer())
    assert result.source == "model" and result.problem is None
    assert output.proposal_from_run(run) == result.proposal


def test_dollars_at_stake_is_what_the_model_copied_from_the_tool(record) -> None:
    run, _ = record(script(json.dumps(answer())))
    assert output.proposal_from_run(run).dollars_at_stake == Decimal(tool_dollars())
    assert run.tool_calls[1].tool == "compute_dollars_at_stake"
    assert run.tool_calls[1].output["dollars_at_stake"] == tool_dollars()


@pytest.mark.parametrize("root_cause", ["abstain", "coding_bundling"])
def test_a_model_that_abstains_gets_route_escalate(record, root_cause: str) -> None:
    said = answer(abstain=True, root_cause=root_cause, route="escalate", confidence="low")
    run, _ = record(script(json.dumps(said)))
    result = output.parse(run)
    assert result.source == "model"
    assert result.proposal.abstain is True and result.proposal.route == "escalate"
    assert result.proposal.root_cause == root_cause


# ---------------------------------------------------------------- the abstain path


def assert_escalated(result: output.ProposalResult, run: loop.AgentRun) -> None:
    proposal = result.proposal
    assert type(proposal) is TriageProposal
    assert result.source == "fallback" and result.problem
    assert proposal.scenario_id == run.scenario_id
    assert proposal.abstain is True
    assert proposal.root_cause == "abstain"
    assert proposal.route == "escalate"
    assert proposal.confidence == "low"
    assert proposal.is_denial is False
    # the amount is the tool's, and the one claim cites the call it came from
    assert proposal.dollars_at_stake == Decimal(tool_dollars())
    assert [claim.tool_call_id for claim in proposal.claims] == [DOLLARS_CALL]
    # nothing in the words is a number the grounding checker would have to find in a tool result
    assert not any(ch.isdigit() for ch in proposal.rationale + proposal.claims[0].statement)


BAD_ANSWERS: dict[str, str] = {
    "not_json": "The claim was denied for bundling; appeal it.",
    "prose_around_json": "Here is my answer:\n" + json.dumps({"route": "appeal"}),
    "a_json_list": json.dumps([1, 2]),
    "a_missing_field": json.dumps(answer(confidence=...)),
    "an_unknown_field": json.dumps(answer(next_step="resubmit")),
    "an_unknown_root_cause": json.dumps(answer(root_cause="payer_error")),
    "an_unknown_route": json.dumps(answer(route="resubmit_now")),
    "abstain_with_another_route": json.dumps(answer(abstain=True, route="appeal")),
    "root_cause_abstain_without_abstain": json.dumps(answer(root_cause="abstain", route="escalate", is_denial=False)),
    "a_route_the_root_cause_does_not_allow": json.dumps(answer(route="bill_patient")),
    "is_denial_against_the_taxonomy": json.dumps(answer(is_denial=False)),
    "a_rationale_that_is_too_long": json.dumps(answer(rationale=" ".join(["word"] * 200))),
    "no_claims": json.dumps(answer(claims=[])),
    "a_malformed_tool_call_id": json.dumps(answer(claims=[{"statement": "x", "tool_call_id": "call-1"}])),
    "money_as_a_number": json.dumps(answer(dollars_at_stake=125.5)),
    "money_with_three_places": json.dumps(answer(dollars_at_stake="125.555")),
    "another_scenario": json.dumps(answer(scenario_id="S-003")),
}


@pytest.mark.parametrize("name", sorted(BAD_ANSWERS))
def test_a_final_answer_that_does_not_fit_escalates(record, name: str) -> None:
    run, _ = record(script(BAD_ANSWERS[name]))
    assert run.completed
    assert_escalated(output.parse(run), run)


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal", "pause_turn"])
def test_a_run_that_did_not_finish_escalates_even_when_its_text_would_fit(record, stop_reason: str) -> None:
    run, _ = record(script(json.dumps(answer()), stop_reason))
    assert not run.completed
    assert_escalated(output.parse(run), run)


def test_a_run_that_ended_with_no_text_escalates(record) -> None:
    run, _ = record(script(None))
    assert run.final_text is None
    assert_escalated(output.parse(run), run)


def test_the_fallback_says_why_without_changing_what_the_proposal_is(record) -> None:
    cut_short, _ = record(script(json.dumps(answer()), "max_tokens"))
    not_json, _ = record(script("no json here"))
    first, second = output.parse(cut_short), output.parse(not_json)
    assert first.problem != second.problem
    assert first.proposal.route == second.proposal.route == "escalate"
    assert len(first.proposal.rationale.split()) <= 120


def test_with_no_dollars_result_in_the_run_there_is_no_proposal_and_no_invented_amount(record) -> None:
    """The fallback copies the amount from the run; when the run has none it raises, it does not write one."""
    only_the_remit = [tool_use("toolu_a", "get_remit_claim", {"scenario_id": SCENARIO})]
    run, _ = record(script("not json", first_calls=only_the_remit))
    with pytest.raises(output.NoProposal):
        output.parse(run)


def test_a_failed_dollars_call_or_one_for_another_scenario_is_not_used(record) -> None:
    calls = [
        tool_use("toolu_a", "compute_dollars_at_stake", {"scenario_id": "S-003"}),
        tool_use("toolu_b", "compute_dollars_at_stake", {"scenario_id": "S-999"}),
    ]
    run, _ = record(script("not json", first_calls=calls))
    assert not run.tool_calls[0].is_error and run.tool_calls[1].is_error
    with pytest.raises(output.NoProposal):
        output.parse(run)


def test_no_proposal_is_a_loop_error_so_callers_that_catch_run_failures_catch_it() -> None:
    assert issubclass(output.NoProposal, loop.LoopError)


# ---------------------------------------------------------------- replay, for other lanes


def _must_not_be_called(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("replay called a live model")


def test_replay_proposal_gives_the_recorded_proposal_without_a_model(
    record, dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    run, _ = record(script(json.dumps(answer())))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(loop, "live_transport", _must_not_be_called)
    proposal = output.replay_proposal(SCENARIO, PROMPT_ID, **dirs)
    assert type(proposal) is TriageProposal
    assert proposal == output.proposal_from_run(run)
    assert output.replay_run(SCENARIO, PROMPT_ID, **dirs) == run


def test_replay_proposal_replays_even_when_the_mode_is_live(
    record, dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    record(script(json.dumps(answer())))
    monkeypatch.setenv("TRIAGE_MODE", "live")
    monkeypatch.setattr(loop, "live_transport", _must_not_be_called)
    assert output.replay_proposal(SCENARIO, PROMPT_ID, **dirs).scenario_id == SCENARIO


def test_replay_proposal_escalates_a_recorded_answer_that_does_not_fit(record, dirs: dict[str, Path]) -> None:
    record(script("not json"))
    proposal = output.replay_proposal(SCENARIO, PROMPT_ID, **dirs)
    assert proposal.abstain and proposal.route == "escalate"


def test_replay_proposal_fails_on_a_missing_recording(dirs: dict[str, Path]) -> None:
    with pytest.raises(loop.MissingRecording):
        output.replay_proposal(SCENARIO, PROMPT_ID, **dirs)


def test_what_other_lanes_call_returns_only_a_schema_type() -> None:
    """lane:scoring reads the agent's answer through this function and never imports a class of this lane."""
    assert typing.get_type_hints(output.replay_proposal)["return"] is TriageProposal
    assert typing.get_type_hints(output.proposal_from_run)["return"] is TriageProposal


def test_recording_a_structured_run_is_refused_outside_live_mode(
    dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIAGE_MODE", "replay")
    model = Scripted(script(json.dumps(answer())))
    with pytest.raises(loop.LoopError):
        output.record_run(SCENARIO, PROMPT_ID, send=model, **dirs)
    assert model.requests == []


# ---------------------------------------------------------------- command line


def _cli(scenario_id: str, dirs: dict[str, Path]) -> subprocess.CompletedProcess[str]:
    args = [scenario_id, "--prompt", PROMPT_ID, "--prompts-dir", str(dirs["prompts_dir"]),
            "--recordings-dir", str(dirs["recordings_dir"])]  # fmt: skip
    code = (
        "import sys; from triage.agent import output; "
        f"code = output.main({args!r}); "
        "assert 'anthropic' not in sys.modules, 'replay imported the SDK'; sys.exit(code)"
    )
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"} | {"TRIAGE_MODE": "replay"}
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env, check=False)


def test_the_command_line_prints_the_replayed_proposal_without_a_key_or_the_sdk(record, dirs: dict[str, Path]) -> None:
    run, _ = record(script(json.dumps(answer())))
    done = _cli(SCENARIO, dirs)
    assert done.returncode == 0, done.stderr
    printed = json.loads(done.stdout)
    assert TriageProposal.model_validate(printed["proposal"]) == output.proposal_from_run(run)
    assert printed["source"] == "model" and printed["mode"] == "replay"


def test_the_command_line_fails_on_a_scenario_with_no_recording(dirs: dict[str, Path]) -> None:
    done = _cli("S-004", dirs)
    assert done.returncode != 0
    assert "recording" in done.stderr.lower() and not done.stdout


# ---------------------------------------------------------------- invariant 1: no arithmetic here


def test_the_output_module_does_no_arithmetic() -> None:
    """Amounts are copied from a tool result. This module has no operator that could compute one."""
    tree = ast.parse((ROOT / "src" / "triage" / "agent" / "output.py").read_text())
    for node in ast.walk(tree):
        assert not isinstance(node, ast.AugAssign), f"line {node.lineno}: augmented assignment"
        if isinstance(node, ast.BinOp):
            assert isinstance(node.op, ast.BitOr), f"line {node.lineno}: arithmetic operator"  # `X | None` in types
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"sum", "float", "round", "Decimal"}, f"line {node.lineno}: {node.func.id}()"
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = {alias.name for alias in node.names} | {getattr(node, "module", None)}
            assert "decimal" not in names, "the output module never handles Decimal itself"
