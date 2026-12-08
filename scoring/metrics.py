"""The SPEC §11 metrics: pure functions of (labels, answers). No file is read here and nothing is rounded.

One `Truth` per scenario of a split (from the label and the generator's `dollars_at_stake`), at most one
`Answer` per scenario from one system (the baseline, the agent, or fixture proposals). Every rate is kept as an
exact numerator and denominator so that two systems can be compared without rounding; money is Decimal.

How each metric is read from SPEC §11 (the readings marked INFERENCE are in decisions/36.md):
  root_cause_top1                  answers whose class equals the label's / scenarios in the split
  route_accuracy                   answers whose route is right / scenarios in the split. Right = the label's
                                   route, or `escalate` on a scenario labelled ambiguous (SPEC §7)
  dollar_weighted_route_accuracy   dollars at stake on the scenarios whose route is right / dollars at stake
  trap_false_positives             scenarios labelled a trap class that the answer calls a denial (a count)
  abstention_precision, _recall    abstaining answers on ambiguous scenarios / abstaining answers, / ambiguous
  grounding_pass_rate              proposals that passed the grounding checker / scenarios in the split
  tool_calls_per_scenario          tool calls / answers that report a count
  cost_per_scenario_usd            cost / answers that report a cost (an estimate from list prices: scoring/cost.py)
  fallbacks                        answers whose source is `fallback`: the model's answer was unusable and code
                                   escalated the run (a count, read beside the grounding pass rate and the scores)
A scenario with no answer is wrong on every accuracy, keeps its dollars in the denominator and is listed in
`missing`. The last four are None for a system that reports none of them (the baseline).
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, computed_field

from triage.baseline import BaselineResult
from triage.schema import TAXONOMY, Money, RootCause, Route, TriageProposal

ESCALATE = "escalate"
FALLBACK = "fallback"
Source = Literal["model", "fallback"]  # whose proposal it is: the model's own, or the escalation code built
TRAP_CLASSES = frozenset(c for c in TAXONOMY if c.startswith("trap_"))


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)  # strict: a float is never taken for money


class Truth(_Frozen):
    """What the scorer needs of one scenario's label, with its code-computed dollars at stake (SPEC §3)."""

    scenario_id: str
    root_cause: RootCause
    route: Route
    is_ambiguous: bool
    dollars_at_stake: Money


class Answer(_Frozen):
    """One system's answer for one scenario. The last four fields are facts about an agent run, measured by the
    run itself (grounding checker, trajectory, token usage, whose proposal it is); they stay None for the
    baseline."""

    scenario_id: str
    is_denial: bool
    root_cause: RootCause
    route: Route
    abstain: bool
    grounding_passed: bool | None = None
    tool_calls: int | None = None
    cost_usd: Decimal | None = None
    source: Source | None = None

    @classmethod
    def from_baseline(cls, result: BaselineResult) -> Answer:
        return cls(scenario_id=result.scenario_id, is_denial=result.is_denial, root_cause=result.root_cause,
                   route=result.route, abstain=result.abstain)  # fmt: skip

    @classmethod
    def from_proposal(
        cls,
        proposal: TriageProposal,
        *,
        grounding_passed: bool | None = None,
        tool_calls: int | None = None,
        cost_usd: Decimal | None = None,
        source: Source | None = None,
    ) -> Answer:
        return cls(scenario_id=proposal.scenario_id, is_denial=proposal.is_denial, root_cause=proposal.root_cause,
                   route=proposal.route, abstain=proposal.abstain, grounding_passed=grounding_passed,
                   tool_calls=tool_calls, cost_usd=cost_usd, source=source)  # fmt: skip


class Ratio(_Frozen):
    """An exact numerator over an exact denominator. `rate` is None when the denominator is zero."""

    numerator: Decimal
    denominator: Decimal

    @computed_field
    @property
    def rate(self) -> Decimal | None:
        return self.numerator / self.denominator if self.denominator else None


class ScenarioScore(_Frozen):
    """One scenario's row, for the results report and the viewer."""

    scenario_id: str
    answered: bool
    root_cause_ok: bool
    route_ok: bool
    trap_false_positive: bool
    dollars_at_stake: Money


class Scores(_Frozen):
    system: str
    split: str
    scenarios: int
    missing: tuple[str, ...]
    root_cause_top1: Ratio
    route_accuracy: Ratio
    dollar_weighted_route_accuracy: Ratio
    trap_false_positives: int
    trap_scenarios: int
    trap_false_positive_ids: tuple[str, ...]
    abstention_precision: Ratio
    abstention_recall: Ratio
    grounding_pass_rate: Ratio | None
    tool_calls_per_scenario: Ratio | None
    cost_per_scenario_usd: Ratio | None
    fallbacks: int | None
    fallback_ids: tuple[str, ...]
    per_scenario: tuple[ScenarioScore, ...]


def route_ok(truth: Truth, answer: Answer) -> bool:
    """SPEC §7: the label's route, or `escalate` on a scenario labelled ambiguous."""
    return answer.route == truth.route or (truth.is_ambiguous and answer.route == ESCALATE)


def _ratio(numerator: Decimal | int, denominator: Decimal | int) -> Ratio:
    return Ratio(numerator=Decimal(numerator), denominator=Decimal(denominator))


def _by_scenario(truths: Iterable[Truth], answers: Iterable[Answer]) -> dict[str, Answer]:
    known = {t.scenario_id for t in truths}
    found: dict[str, Answer] = {}
    for answer in answers:
        if answer.scenario_id not in known:
            raise ValueError(f"answer for {answer.scenario_id}, which is not a scenario of this split")
        if answer.scenario_id in found:
            raise ValueError(f"more than one answer for {answer.scenario_id}")
        found[answer.scenario_id] = answer
    return found


def _row(truth: Truth, answer: Answer | None) -> ScenarioScore:
    return ScenarioScore(
        scenario_id=truth.scenario_id,
        answered=answer is not None,
        root_cause_ok=answer is not None and answer.root_cause == truth.root_cause,
        route_ok=answer is not None and route_ok(truth, answer),
        trap_false_positive=answer is not None and truth.root_cause in TRAP_CLASSES and answer.is_denial,
        dollars_at_stake=truth.dollars_at_stake,
    )


def _mean(values: list[Decimal]) -> Ratio | None:
    return _ratio(sum(values, Decimal(0)), len(values)) if values else None


def score(system: str, split: str, truths: Iterable[Truth], answers: Iterable[Answer]) -> Scores:
    """Every §11 metric for one system on one split."""
    truths = sorted(truths, key=lambda t: t.scenario_id)
    by_id = _by_scenario(truths, answers)
    rows = tuple(_row(t, by_id.get(t.scenario_id)) for t in truths)
    given = [by_id[t.scenario_id] for t in truths if t.scenario_id in by_id]

    ambiguous = {t.scenario_id for t in truths if t.is_ambiguous}
    abstained = {a.scenario_id for a in given if a.abstain}
    verdicts = [a.grounding_passed for a in given if a.grounding_passed is not None]
    dollars_right = sum((r.dollars_at_stake for r in rows if r.route_ok), Decimal(0))
    dollars = sum((r.dollars_at_stake for r in rows), Decimal(0))
    false_positives = tuple(r.scenario_id for r in rows if r.trap_false_positive)
    sourced = [a for a in given if a.source is not None]
    fallbacks = tuple(a.scenario_id for a in sourced if a.source == FALLBACK)

    return Scores(
        system=system,
        split=split,
        scenarios=len(rows),
        missing=tuple(r.scenario_id for r in rows if not r.answered),
        root_cause_top1=_ratio(sum(r.root_cause_ok for r in rows), len(rows)),
        route_accuracy=_ratio(sum(r.route_ok for r in rows), len(rows)),
        dollar_weighted_route_accuracy=_ratio(dollars_right, dollars),
        trap_false_positives=len(false_positives),
        trap_scenarios=sum(t.root_cause in TRAP_CLASSES for t in truths),
        trap_false_positive_ids=false_positives,
        abstention_precision=_ratio(len(abstained & ambiguous), len(abstained)),
        abstention_recall=_ratio(len(abstained & ambiguous), len(ambiguous)),
        grounding_pass_rate=_ratio(sum(verdicts), len(rows)) if verdicts else None,
        tool_calls_per_scenario=_mean([Decimal(a.tool_calls) for a in given if a.tool_calls is not None]),
        cost_per_scenario_usd=_mean([a.cost_usd for a in given if a.cost_usd is not None]),
        fallbacks=len(fallbacks) if sourced else None,
        fallback_ids=fallbacks,
        per_scenario=rows,
    )
