"""Adjudication engine: the second stage of the payer simulator (docs/SPEC.md §5).

A claim the front end accepted is judged line by line against the payer's denial rules, in file order. The
first rule a line fails denies that line in full: it pays nothing and carries one adjustment for the whole
charge with that rule's group and CARC, plus the rule's RARCs. A denied line is not looked at again, so every
denied line has exactly one reason. Rules that judge the whole claim (cob_secondary) deny every line still
open.

Lines no rule denies are payable and are priced together by sim/pricing.py (fee_schedule, then cost_share).
A claim with no denied line that pricing leaves at 0.00 paid is processed, not denied: its status is `paid`
(Gate 1b), and the ClaimAdjudication validator accepts that only when every adjustment is cost share or
contractual. A claim with a denied line whose other lines pay 0.00 is still refused (decisions/68.md).

Pure function of (claim, payer rules, history, seed): no clock, no randomness, no I/O. `history` is the
claims this payer already has on file, which only the duplicate rule reads. Amounts are copied from the
claim or summed with Decimal; the ClaimAdjudication validators check every balance (invariant 6).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from triage.schema import ZERO, Adjustment, Claim, ClaimAdjudication, LineAdjudication, ServiceLine
from triage.sim.frontend import apply_frontend
from triage.sim.pricing import PricedLine, PricingError, price
from triage.sim.rules import PayerRules, Rule

Emit = Mapping[str, Any]  # an `emit_adj` object of config/payer_rules.schema.json: group, carc, optional rarcs


@dataclass(frozen=True)
class AdjudicationResult:
    adjudication: ClaimAdjudication
    rule_ids: tuple[str, ...]  # the denial rules that fired, in payer file order; empty when nothing was denied
    pricing_rule_ids: tuple[str, ...] = ()  # the fee_schedule and cost_share rules that adjusted a payable line


def adjudicate(claim: Claim, payer: PayerRules, history: Sequence[Claim] = (), seed: int = 0) -> AdjudicationResult:
    """Adjudicate one claim. `history` holds the claims the payer received before this one (never this one)."""
    ack = apply_frontend(claim, payer, seed).acknowledgment
    if not ack.accepted or ack.payer_claim_ref is None:
        raise ValueError(f"claim {claim.claim_id} was rejected at the front end and is never adjudicated: {ack.message}")
    denials, rule_ids = _denials(claim, payer, history)
    pricing = price([ln for ln in claim.lines if ln.line_no not in denials], payer)
    lines = tuple(_denied(ln, denials[ln.line_no]) if ln.line_no in denials
                  else _payable(ln, pricing.lines[ln.line_no]) for ln in claim.lines)
    paid = sum((ln.paid for ln in lines), ZERO)
    if paid == ZERO and 0 < len(denials) < len(lines):
        raise PricingError(f"claim {claim.claim_id}: some lines are denied and the payable lines pay 0.00 after cost "
                           f"share; the schema accepts neither paid nor partially_paid for it, and no ruling says "
                           f"it is denied (decisions/68.md)")
    adjudication = ClaimAdjudication(
        claim_id=claim.claim_id,
        payer_claim_ref=ack.payer_claim_ref,
        patient_id=claim.patient.id,
        member_id=claim.coverage.member_id,
        plan_type=claim.coverage.plan_type,
        status=_status(len(denials), len(lines)),
        charge=claim.total_charge,
        paid=paid,
        patient_responsibility=sum((a.amount for ln in lines for a in ln.adjustments if a.group == "PR"), ZERO),
        lines=lines,
    )
    return AdjudicationResult(adjudication, rule_ids, pricing.rule_ids)


def _denials(claim: Claim, payer: PayerRules, history: Sequence[Claim]) -> tuple[dict[int, Emit], tuple[str, ...]]:
    """line_no -> the emit of the first rule (file order) that denies the line, and the IDs of the rules that fired."""
    denials: dict[int, Emit] = {}
    fired: list[str] = []
    for rule in payer.rules:
        check = DENIAL_CHECKS.get(rule.type)  # front-end and pricing rules have no denial check
        if check is None:
            continue
        hits = {ln.line_no: emit for ln in claim.lines
                if ln.line_no not in denials and (emit := check(claim, ln, rule, history)) is not None}
        if hits:
            denials.update(hits)
            fired.append(rule.id)
    return denials, tuple(fired)


def _status(denied: int, total: int) -> str:
    if denied == total:
        return "denied"
    return "partially_paid" if denied else "paid"


def _denied(line: ServiceLine, emit: Emit) -> LineAdjudication:
    return _line(line, allowed=ZERO, paid=ZERO,
                 adjustments=(Adjustment(group=emit["group"], carc=emit["carc"], amount=line.charge),),
                 rarcs=tuple(emit.get("rarcs", ())))


def _payable(line: ServiceLine, priced: PricedLine) -> LineAdjudication:
    return _line(line, allowed=priced.allowed, paid=priced.paid, adjustments=priced.adjustments, rarcs=priced.rarcs)


def _line(line: ServiceLine, **amounts: Any) -> LineAdjudication:
    return LineAdjudication(line_no=line.line_no, procedure_code=line.procedure_code, modifiers=line.modifiers,
                            units=line.units, service_date=line.service_date, charge=line.charge, **amounts)


# --- denial checks: (claim, line, rule, history) -> the emit to apply to the line, or None ------------------


def _coverage_window(claim: Claim, line: ServiceLine, rule: Rule, history: Sequence[Claim]) -> Emit | None:
    if claim.coverage.active_on(line.service_date):
        return None
    before = line.service_date < claim.coverage.effective_from
    return rule.params["emit_before" if before else "emit_after"]


def _prior_auth_required(claim: Claim, line: ServiceLine, rule: Rule, history: Sequence[Claim]) -> Emit | None:
    listed = line.procedure_code in rule.params["codes"]
    return rule.params["emit"] if listed and not _has_prior_auth(claim) else None


def _timely_filing_days(claim: Claim, line: ServiceLine, rule: Rule, history: Sequence[Claim]) -> Emit | None:
    late = (claim.submitted_on - line.service_date).days > rule.params["days"]
    return rule.params["emit"] if late else None


def _duplicate_window_days(claim: Claim, line: ServiceLine, rule: Rule, history: Sequence[Claim]) -> Emit | None:
    """A line repeats an earlier one when this payer already has a claim for the same patient with the same
    procedure code and a service date at most `days` days away. A replacement (frequency code 7) is not a
    duplicate of the claim it replaces."""
    for earlier in history:
        if earlier.patient.id != claim.patient.id or earlier.coverage.payer_id != claim.coverage.payer_id:
            continue
        if claim.frequency_code == "7" and earlier.claim_id == claim.claim_id:
            continue
        for other in earlier.lines:
            same_code = other.procedure_code == line.procedure_code
            if same_code and abs((other.service_date - line.service_date).days) <= rule.params["days"]:
                return rule.params["emit"]
    return None


def _non_covered_codes(claim: Claim, line: ServiceLine, rule: Rule, history: Sequence[Claim]) -> Emit | None:
    return rule.params["emit"] if line.procedure_code in rule.params["codes"] else None


def _bundling_pairs(claim: Claim, line: ServiceLine, rule: Rule, history: Sequence[Claim]) -> Emit | None:
    """The `included` line is denied when the claim has another line with the pair's `primary` code on the
    same service date."""
    primaries = {pair["primary"] for pair in rule.params["pairs"] if pair["included"] == line.procedure_code}
    for other in claim.lines:
        same_day = other.service_date == line.service_date
        if other.line_no != line.line_no and same_day and other.procedure_code in primaries:
            return rule.params["emit"]
    return None


def _requires_info(claim: Claim, line: ServiceLine, rule: Rule, history: Sequence[Claim]) -> Emit | None:
    if line.procedure_code not in rule.params["codes"]:
        return None
    carried = _CARRIED.get(rule.params.get("requires"))  # no `requires`: nothing on a claim can satisfy the rule
    return None if carried and carried(claim, line) else rule.params["emit"]


def _cob_secondary(claim: Claim, line: ServiceLine, rule: Rule, history: Sequence[Claim]) -> Emit | None:
    return None if claim.coverage.is_primary else rule.params["emit"]


def _has_prior_auth(claim: Claim) -> bool:
    return bool(claim.prior_auth_ref and claim.prior_auth_ref.strip())


# The `requires` values config/payer_rules.schema.json allows, and what satisfies each.
_CARRIED: Mapping[str | None, Callable[[Claim, ServiceLine], bool]] = {
    "prior_auth_ref": lambda claim, line: _has_prior_auth(claim),
    "modifier": lambda claim, line: bool(line.modifiers),
    "second_diagnosis": lambda claim, line: len(claim.diagnoses) >= 2,
}

DenialCheck = Callable[[Claim, ServiceLine, Rule, Sequence[Claim]], Emit | None]
DENIAL_CHECKS: Mapping[str, DenialCheck] = {
    "coverage_window": _coverage_window,
    "prior_auth_required": _prior_auth_required,
    "timely_filing_days": _timely_filing_days,
    "duplicate_window_days": _duplicate_window_days,
    "non_covered_codes": _non_covered_codes,
    "bundling_pairs": _bundling_pairs,
    "requires_info": _requires_info,
    "cob_secondary": _cob_secondary,
}
