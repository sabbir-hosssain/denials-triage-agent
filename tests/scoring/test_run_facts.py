"""Story #38, scorer follow-ups: tool calls, fallbacks and an estimated cost per scenario for the agent.

What is pinned: cost is token counts times a price per million tokens, in Decimal, for a model the table names and
for no other; the run facts come from the agent lane's `output.replay_run_facts` (builtins only) and ride on the
answer; a scenario whose facts cannot be read keeps its answer and is named; a fallback is counted beside the
scores. What is not pinned: any price, any agent score, any token count.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Callable, Mapping
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from scoring import cost
from scoring import run as scoring_run
from scoring.metrics import Answer, score
from triage.agent import grounding, loop, output
from triage.baseline import corpus
from triage.schema import TriageProposal

ROOT = Path(__file__).resolve().parents[2]
PRICES = {"a-model": {"input_tokens": D(1), "output_tokens": D(2), "cache_creation_input_tokens": D(3),
                      "cache_read_input_tokens": D(4)}}  # fmt: skip
TOKENS = {"input_tokens": 8, "output_tokens": 1000, "cache_creation_input_tokens": 12000,
          "cache_read_input_tokens": 18000}  # fmt: skip
Facts = Callable[[str, str], Mapping[str, Any]]


def abstaining(scenario_id: str) -> TriageProposal:
    return TriageProposal.model_validate({
        "scenario_id": scenario_id, "is_denial": False, "root_cause": "abstain", "route": "escalate",
        "confidence": "low", "abstain": True, "rationale": "The evidence does not settle the root cause.",
        "claims": [{"statement": "A tool result of this run.", "tool_call_id": "tc-001"}], "dollars_at_stake": "1.00",
    })  # fmt: skip


def replay(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
    return abstaining(scenario_id), True


def facts_of(source: str = "model", tool_calls: Any = 7, **changed: Any) -> dict[str, Any]:
    return {"tool_calls": tool_calls, "api_turns": 3, **TOKENS, "source": source, **changed}


def fixed(found: Mapping[str, Any]) -> Facts:
    return lambda scenario_id, prompt_id: dict(found)


def ids(split: str) -> tuple[str, ...]:
    return tuple(corpus.scenario_ids(split))


# ---------------------------------------------------------------- the cost estimate


def test_the_cost_is_each_token_count_times_its_price_per_million_tokens() -> None:
    million = dict.fromkeys(PRICES["a-model"], 1_000_000)
    assert cost.estimate_usd(million, "a-model", PRICES) == D(10)
    assert cost.estimate_usd(dict.fromkeys(PRICES["a-model"], 1), "a-model", PRICES) == D("0.00001")
    only_output = dict.fromkeys(PRICES["a-model"], 0) | {"output_tokens": 500_000}
    assert cost.estimate_usd(only_output, "a-model", PRICES) == D(1)


def test_the_cost_is_exact_decimal_arithmetic_and_never_a_float() -> None:
    found = cost.estimate_usd(TOKENS, "a-model", PRICES)
    assert type(found) is D
    assert found == (D(8) * 1 + D(1000) * 2 + D(12000) * 3 + D(18000) * 4) / D(1_000_000)
    assert all(type(price) is D for table in cost.USD_PER_MILLION_TOKENS.values() for price in table.values())


@pytest.mark.parametrize("bad", [1.5, "8", True, None, -1, D(8)])
def test_a_token_count_that_is_not_a_whole_number_is_refused(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        cost.estimate_usd(TOKENS | {"input_tokens": bad}, "a-model", PRICES)


def test_a_missing_token_count_is_refused_not_read_as_zero() -> None:
    with pytest.raises(KeyError):
        cost.estimate_usd({k: v for k, v in TOKENS.items() if k != "cache_read_input_tokens"}, "a-model", PRICES)


def test_a_model_the_table_does_not_name_has_no_price() -> None:
    with pytest.raises(cost.UnknownPrice):
        cost.estimate_usd(TOKENS, "a-model-nobody-priced", PRICES)
    with pytest.raises(cost.UnknownPrice):
        cost.estimate_usd(TOKENS, "a-model-nobody-priced")


def test_the_price_table_names_the_agents_model_its_source_and_the_day_it_was_read() -> None:
    table = cost.USD_PER_MILLION_TOKENS[loop.MODEL]
    assert set(table) == set(cost.TOKEN_FIELDS) == set(TOKENS)
    assert all(price > 0 for price in table.values())
    assert cost.PRICE_SOURCE.startswith("https://")
    assert datetime.date.fromisoformat(cost.PRICE_READ) <= datetime.date.today()
    assert "estimate" in cost.LABEL and "list price" in cost.LABEL and "not a billed amount" in cost.LABEL


# ---------------------------------------------------------------- the run facts ride on the answer


def test_with_facts_an_answer_carries_tool_calls_source_and_the_estimated_cost() -> None:
    found = scoring_run.load_agent_answers("dev", replay=replay, facts=fixed(facts_of()))
    expected = cost.estimate_usd(TOKENS, loop.MODEL)
    assert [a.scenario_id for a in found] == list(ids("dev"))
    assert all((a.tool_calls, a.source, a.cost_usd) == (7, "model", expected) for a in found)
    assert all(type(a.cost_usd) is D for a in found)


def test_a_replay_injected_alone_reads_no_facts() -> None:
    found = scoring_run.load_agent_answers("dev", replay=replay)
    assert found == tuple(Answer.from_proposal(abstaining(sid), grounding_passed=True) for sid in ids("dev"))


def test_with_nothing_injected_the_facts_come_from_the_agent_lanes_entry_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[str, str]] = []

    def entry_point(scenario_id: str, prompt_id: str) -> dict[str, Any]:
        asked.append((scenario_id, prompt_id))
        return facts_of(tool_calls=5)

    monkeypatch.setattr(grounding, "replay_grounded", replay)
    monkeypatch.setattr(output, "replay_run_facts", entry_point)
    found = scoring_run.load_agent_answers("test")
    assert asked == [(sid, loop.DEFAULT_PROMPT_ID) for sid in ids("test")]
    assert [a.tool_calls for a in found] == [5] * len(ids("test"))


@pytest.mark.parametrize(
    "broken",
    [
        loop.MissingRecording("no recording"),
        KeyError("usage"),
        facts_of(tool_calls="7"),
        facts_of(tool_calls=7.0),
        facts_of(source="robot"),
        facts_of(output_tokens=12.5),
        {k: v for k, v in facts_of().items() if k != "output_tokens"},
        {k: v for k, v in facts_of().items() if k != "source"},
    ],
    ids=["no recording", "malformed", "count as text", "count as float", "unknown source", "float tokens",
         "a token count missing", "no source"],
)  # fmt: skip
def test_a_scenario_whose_facts_cannot_be_read_keeps_its_answer_and_is_named(
    broken: object, capsys: pytest.CaptureFixture[str]
) -> None:
    odd = ids("dev")[1]

    def facts(scenario_id: str, prompt_id: str) -> Mapping[str, Any]:
        if scenario_id != odd:
            return facts_of()
        if isinstance(broken, Exception):
            raise broken
        return broken

    found = scoring_run.replay_split("dev", replay=replay, facts=facts)
    by_id = {a.scenario_id: a for a in found.answers}
    assert set(by_id) == set(ids("dev")) and found.unanswered == ()
    assert by_id[odd] == Answer.from_proposal(abstaining(odd), grounding_passed=True)  # nothing guessed
    assert [gap.scenario_id for gap in found.without_facts] == [odd] and found.without_facts[0].reason
    assert all(a.tool_calls == 7 for sid, a in by_id.items() if sid != odd)
    scoring_run.load_agent_answers("dev", replay=replay, facts=facts)
    assert odd in capsys.readouterr().err


def test_a_model_with_no_price_gives_tool_calls_and_source_but_no_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop, "MODEL", "a-model-nobody-priced")
    found = scoring_run.replay_split("dev", replay=replay, facts=fixed(facts_of()))
    assert all((a.tool_calls, a.source, a.cost_usd) == (7, "model", None) for a in found.answers)
    assert [gap.scenario_id for gap in found.without_facts] == list(ids("dev"))


def test_no_facts_are_asked_for_a_scenario_with_no_answer() -> None:
    gone = ids("dev")[0]
    asked: list[str] = []

    def failing(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
        if scenario_id == gone:
            raise loop.MissingRecording("no recording")
        return replay(scenario_id, prompt_id)

    def facts(scenario_id: str, prompt_id: str) -> Mapping[str, Any]:
        asked.append(scenario_id)
        return facts_of()

    found = scoring_run.replay_split("dev", replay=failing, facts=facts)
    assert [gap.scenario_id for gap in found.unanswered] == [gone] and gone not in asked


# ---------------------------------------------------------------- the scorer counts them


def scored(facts: Facts | None) -> Any:
    answers = scoring_run.load_agent_answers("dev", replay=replay, facts=facts)
    return score("agent", "dev", scoring_run.load_truths("dev"), answers)


def test_fallbacks_are_counted_and_named_beside_the_scores() -> None:
    fell_back = set(ids("dev")[:2])

    def facts(scenario_id: str, prompt_id: str) -> Mapping[str, Any]:
        return facts_of(source="fallback" if scenario_id in fell_back else "model")

    result = scored(facts)
    assert result.fallbacks == 2 and set(result.fallback_ids) == fell_back
    assert scored(fixed(facts_of())).fallbacks == 0


def test_a_system_that_reports_no_source_has_no_fallback_count() -> None:
    assert scored(None).fallbacks is None and scored(None).fallback_ids == ()
    assert all(s.fallbacks is None for s in scoring_run.run(("dev",)))  # the baseline


def test_tool_calls_and_cost_per_scenario_are_means_over_the_answers() -> None:
    result = scored(fixed(facts_of()))
    each = cost.estimate_usd(TOKENS, loop.MODEL)
    assert result.tool_calls_per_scenario.rate == 7
    assert result.cost_per_scenario_usd.numerator == each * len(ids("dev"))
    assert result.cost_per_scenario_usd.rate == each


def test_the_printed_scores_show_fallbacks_and_call_the_cost_an_estimate() -> None:
    source = lambda split: scoring_run.load_agent_answers(split, replay=replay, facts=fixed(facts_of("fallback")))
    text = scoring_run.render(scoring_run.run(("dev",), agent=source))
    baseline, agent = text.split("\n\n")
    line = {ln.split()[0]: ln for ln in agent.splitlines()[1:]}
    assert f"{len(ids('dev'))} of {len(ids('dev'))}" in line["fallbacks"]
    assert "estimate" in line["cost_per_scenario_usd"] and "not a billed amount" in line["cost_per_scenario_usd"]
    assert "n/a" in {ln.split()[0]: ln for ln in baseline.splitlines()[1:]}["fallbacks"]


def test_scoring_with_facts_twice_gives_the_same_json() -> None:
    source = lambda split: scoring_run.load_agent_answers(split, replay=replay, facts=fixed(facts_of()))
    first = scoring_run.to_json(scoring_run.run(("dev", "test"), agent=source))
    assert first == scoring_run.to_json(scoring_run.run(("dev", "test"), agent=source))
    assert "e-" not in first.lower() and "E+" not in first  # no float or exponent form in what gate 5 compares


# ---------------------------------------------------------------- this checkout, and the lane boundary


@pytest.mark.parametrize("split", scoring_run.SPLITS)
def test_on_this_checkout_every_answer_carries_the_facts_of_its_own_recording(split: str) -> None:
    found = scoring_run.replay_split(split)
    assert found.without_facts == ()
    for answer in found.answers:
        facts = output.replay_run_facts(answer.scenario_id, found.prompt_id)
        assert (answer.tool_calls, answer.source) == (facts["tool_calls"], facts["source"])
        assert answer.cost_usd == cost.estimate_usd({f: facts[f] for f in cost.TOKEN_FIELDS}, loop.MODEL)


def test_scoring_names_no_lane_local_class_of_the_agent() -> None:
    local = ("AgentRun", "ProposalResult", "GroundingVerdict", "GroundingFailure", "RecordingKey")
    for source in sorted((ROOT / "scoring").glob("*.py")):
        text = source.read_text()
        assert not [name for name in local if re.search(rf"\b{name}\b", text)], source.name
        assert "replay_run(" not in text and "output.parse" not in text, source.name
