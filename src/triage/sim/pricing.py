"""Pricing: fee schedule and cost share for the lines no rule denied (docs/SPEC.md §5; E2.4).

Fee schedule first: a line's allowed amount is the scheduled amount per unit times its units, never more
than the charge; the difference is one adjustment with the fee-schedule rule's group and CARC. Then cost
share, taken from the allowed amount in the order config/payer_rules.schema.json gives: deductible, copay,
coinsurance. Deductible and copay are per claim, so they are used up across the lines in line order;
coinsurance is the rule's rate on what is left of each line. The payer pays the rest.

No amount is ever negative and no 0.00 adjustment is written. Money is Decimal only; an amount that is not a
whole number of cents is rounded half up, per line (decisions/22.md). Pure function of (lines, payer rules).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from triage.schema import ZERO, Adjustment, ServiceLine
from triage.sim.rules import PayerRules, Rule

CENT = Decimal("0.01")
# cost_share parts in the order the schema applies them: (amount key, emit key)
_PER_CLAIM = (("deductible", "emit_deductible"), ("copay", "emit_copay"))
_RATE = ("coinsurance_rate", "emit_coinsurance")


class PricingError(ValueError):
    """The payer's pricing rules cannot price this claim; the message names the rule or the claim."""


@dataclass(frozen=True)
class PricedLine:
    allowed: Decimal
    paid: Decimal
    adjustments: tuple[Adjustment, ...] = ()  # fee schedule first, then deductible, copay, coinsurance
    rarcs: tuple[str, ...] = ()  # RARCs of the pricing rules that adjusted the line, without repeats


@dataclass(frozen=True)
class Pricing:
    lines: Mapping[int, PricedLine]  # line_no -> priced line, in the order the lines were given
    rule_ids: tuple[str, ...]  # the pricing rules that adjusted at least one line, in payer file order


class _Open:
    """A line being priced: what is left of its allowed amount, and the adjustments taken so far."""

    def __init__(self, line: ServiceLine) -> None:
        self.line = line
        self.allowed = self.left = line.charge
        self.adjustments: list[Adjustment] = []
        self.rarcs: list[str] = []

    def take(self, amount: Decimal, emit: Mapping[str, Any]) -> bool:
        if amount <= ZERO:
            return False
        self.left -= amount
        self.adjustments.append(Adjustment(group=emit["group"], carc=emit["carc"], amount=amount))
        self.rarcs += [rarc for rarc in emit.get("rarcs", ()) if rarc not in self.rarcs]
        return True

    def priced(self) -> PricedLine:
        return PricedLine(self.allowed, self.left, tuple(self.adjustments), tuple(self.rarcs))


def price(lines: Sequence[ServiceLine], payer: PayerRules) -> Pricing:
    """Price the payable lines of one claim (the lines no rule denied), in the order given."""
    open_lines = [_Open(line) for line in lines]
    fired: set[str] = set()
    schedules = [rule for rule in payer.rules if rule.type == "fee_schedule"]
    for item in open_lines if schedules else ():  # no fee schedule: the charge is the allowed amount
        rule = _schedule_for(item.line, schedules)
        if _apply_fee_schedule(item, rule):
            fired.add(rule.id)
    for rule in payer.rules:
        if rule.type == "cost_share" and _apply_cost_share(open_lines, rule):
            fired.add(rule.id)
    return Pricing({item.line.line_no: item.priced() for item in open_lines},
                   tuple(rule.id for rule in payer.rules if rule.id in fired))


def _cents(amount: Decimal) -> Decimal:
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _schedule_for(line: ServiceLine, schedules: Sequence[Rule]) -> Rule:
    """The first fee schedule (file order) that lists the line's code."""
    for rule in schedules:
        if line.procedure_code in rule.params["allowed"]:
            return rule
    ids = ", ".join(rule.id for rule in schedules)
    raise PricingError(f"procedure code {line.procedure_code} (line {line.line_no}) is on no fee schedule of the "
                       f"payer (rule {ids}); a payable line cannot be priced")


def _apply_fee_schedule(item: _Open, rule: Rule) -> bool:
    """Set the line's allowed amount from the schedule; True when that left a difference to adjust."""
    scheduled = _cents(Decimal(rule.params["allowed"][item.line.procedure_code]) * item.line.units)
    item.allowed = min(item.line.charge, scheduled)  # `left` starts at the charge; take() brings it down to this
    return item.take(item.line.charge - item.allowed, rule.params["emit"])


def _apply_cost_share(open_lines: Sequence[_Open], rule: Rule) -> bool:
    """Apply one cost_share rule to the claim's lines; True when it adjusted any line."""
    took = False
    for key, emit_key in _PER_CLAIM:
        budget = Decimal(rule.params.get(key, "0"))
        for item in open_lines:
            share = min(budget, item.left)
            if share > ZERO:
                took |= item.take(share, _emit(rule, key, emit_key))
                budget -= share
    rate = Decimal(rule.params.get(_RATE[0], "0"))
    for item in open_lines:
        share = _cents(item.left * rate)
        if share > ZERO:
            took |= item.take(share, _emit(rule, *_RATE))
    return took


def _emit(rule: Rule, key: str, emit_key: str) -> Mapping[str, Any]:
    emit = rule.params.get(emit_key)
    if emit is None:  # the schema makes every cost_share emit optional
        raise PricingError(f"rule {rule.id}: {key} applies but the rule has no {emit_key}, so the adjustment "
                           f"has no group or CARC")
    return emit
