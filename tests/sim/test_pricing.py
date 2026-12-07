"""E2.4 (#22): fee schedule and cost share price the lines no rule denied.

Fixtures are small inline payers written to tmp_path and loaded through the E2.1 loader, so they are valid
payer files; nothing here reads data/universe/ (lane:data). The amounts in a test are that test's own inputs
(an invented fee, deductible, copay and rate), and every expected figure is worked out from those inputs in
the test, so the tests pin the pricing rules of decisions/22.md, not any payer's numbers.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from triage.schema import (
    NON_DENIAL_ADJUSTMENTS,
    ZERO,
    Adjustment,
    Claim,
    ClaimAdjudication,
    Coverage,
    Party,
    ServiceLine,
)
from triage.sim import engine, pricing, rules

SERVICE_DATE = date(2026, 3, 2)
VISIT = "ZZ003"
DRAW = "ZZ030"
CENT = Decimal("0.01")

DEDUCTIBLE_EMIT = {"group": "PR", "carc": "1"}
COINSURANCE_EMIT = {"group": "PR", "carc": "2"}
COPAY_EMIT = {"group": "PR", "carc": "3"}
NON_COVERED = {"id": "A-34", "type": "non_covered_codes", "codes": [VISIT], "emit": {"group": "CO", "carc": "96"}}


def fee_schedule(allowed: dict[str, str], rule_id: str = "A-40", emit: dict | None = None) -> dict:
    return {"id": rule_id, "type": "fee_schedule", "allowed": allowed, "emit": emit or {"group": "CO", "carc": "45"}}


def cost_share(deductible: str | None = None, copay: str | None = None, rate: str | None = None,
               rule_id: str = "A-41") -> dict:
    rule: dict = {"id": rule_id, "type": "cost_share"}
    if deductible is not None:
        rule |= {"deductible": deductible, "emit_deductible": DEDUCTIBLE_EMIT}
    if copay is not None:
        rule |= {"copay": copay, "emit_copay": COPAY_EMIT}
    if rate is not None:
        rule |= {"coinsurance_rate": rate, "emit_coinsurance": COINSURANCE_EMIT}
    return rule


def payer(tmp_path: Path, *rule_list: dict) -> rules.PayerRules:
    data = {"payer_id": "SH-PLAN-A", "name": "SH Plan A", "plan_type": "commercial", "synthetic": True,
            "rules": list(rule_list)}
    path = tmp_path / f"plan_a_{len(list(tmp_path.iterdir()))}.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return rules.load_payer(path)


def line(line_no: int, code: str, charge: str, units: str = "1") -> ServiceLine:
    return ServiceLine(line_no=line_no, procedure_code=code, units=Decimal(units), charge=Decimal(charge),
                       service_date=SERVICE_DATE)


def claim(*lines: ServiceLine) -> Claim:
    return Claim(
        claim_id="CLM-0001",
        billing_provider=Party(id="PRV-01", name="TeleHealthSH", role="billing_provider", npi_like="1000000001",
                               tax_id_like="900000001"),
        patient=Party(id="PAT-001", name="Synthetic Patient One", role="patient", birth_date=date(1980, 1, 2)),
        coverage=Coverage(payer_id="SH-PLAN-A", member_id="SHA00000001", plan_type="commercial",
                          effective_from=date(2026, 1, 1)),
        diagnoses=("J06.9",),
        lines=lines,
        total_charge=sum((ln.charge for ln in lines), ZERO),
        submitted_on=date(2026, 3, 5),
    )


def adj(emit: dict, amount: str | Decimal) -> Adjustment:
    return Adjustment(group=emit["group"], carc=emit["carc"], amount=Decimal(amount))


def total(priced: pricing.Pricing, carc: str) -> Decimal:
    return sum((a.amount for p in priced.lines.values() for a in p.adjustments if a.carc == carc), ZERO)


# --- fee schedule ------------------------------------------------------------------------------------------

def test_fee_schedule_allows_the_scheduled_amount_and_adjusts_the_difference(tmp_path: Path) -> None:
    rule = fee_schedule({VISIT: "88.00"}, emit={"group": "CO", "carc": "45", "rarcs": ["N130"]})
    priced = pricing.price([line(1, VISIT, "120.00")], payer(tmp_path, rule))
    one = priced.lines[1]
    assert one.allowed == Decimal("88.00")
    assert one.paid == Decimal("88.00")  # no cost share: the payer pays the allowed amount
    assert one.adjustments == (adj(rule["emit"], Decimal("120.00") - Decimal("88.00")),)
    assert one.rarcs == ("N130",)
    assert priced.rule_ids == ("A-40",)


def test_fee_schedule_adjustment_carries_the_rules_own_carc(tmp_path: Path) -> None:
    rule = fee_schedule({VISIT: "88.00"}, emit={"group": "CO", "carc": "97"})
    one = pricing.price([line(1, VISIT, "120.00")], payer(tmp_path, rule)).lines[1]
    assert [(a.group, a.carc) for a in one.adjustments] == [("CO", "97")]


def test_fee_schedule_amount_is_per_unit(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "88.00"}))
    one = pricing.price([line(1, VISIT, "400.00", units="3")], plan).lines[1]
    assert one.allowed == 3 * Decimal("88.00")
    assert one.adjustments[0].amount == Decimal("400.00") - 3 * Decimal("88.00")


def test_fee_schedule_prices_each_line_by_its_own_code(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "88.00", DRAW: "20.00"}))
    priced = pricing.price([line(1, VISIT, "120.00"), line(2, DRAW, "35.50")], plan)
    assert (priced.lines[1].allowed, priced.lines[2].allowed) == (Decimal("88.00"), Decimal("20.00"))


@pytest.mark.parametrize("charge", ["88.00", "60.00"])
def test_fee_schedule_never_allows_more_than_the_charge(tmp_path: Path, charge: str) -> None:
    priced = pricing.price([line(1, VISIT, charge)], payer(tmp_path, fee_schedule({VISIT: "88.00"})))
    assert priced.lines[1].allowed == Decimal(charge)
    assert priced.lines[1].paid == Decimal(charge)
    assert priced.lines[1].adjustments == ()  # no negative and no 0.00 adjustment
    assert priced.rule_ids == ()  # a rule that adjusted nothing did not fire


def test_fee_schedule_rounds_a_fraction_of_a_cent_half_up(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "10.01"}))
    one = pricing.price([line(1, VISIT, "50.00", units="0.5")], plan).lines[1]
    assert one.allowed == Decimal("5.01")  # 5.005 -> 5.01 (decisions/22.md)


def test_a_code_missing_from_the_fee_schedule_is_an_error(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "88.00"}))
    with pytest.raises(pricing.PricingError, match=DRAW):
        pricing.price([line(1, DRAW, "35.50")], plan)


def test_without_a_fee_schedule_the_charge_is_allowed(tmp_path: Path) -> None:
    priced = pricing.price([line(1, VISIT, "120.00")], payer(tmp_path, NON_COVERED | {"codes": [DRAW]}))
    assert priced.lines[1] == pricing.PricedLine(allowed=Decimal("120.00"), paid=Decimal("120.00"))
    assert priced.rule_ids == ()


# --- cost share --------------------------------------------------------------------------------------------

def test_cost_share_takes_deductible_then_copay_then_coinsurance_from_the_allowed_amount(tmp_path: Path) -> None:
    fee = fee_schedule({VISIT: "100.00"})
    plan = payer(tmp_path, fee, cost_share(deductible="40.00", copay="20.00", rate="0.10"))
    priced = pricing.price([line(1, VISIT, "120.00")], plan)
    after_copay = Decimal("100.00") - Decimal("40.00") - Decimal("20.00")
    coinsurance = after_copay * Decimal("0.10")
    assert priced.lines[1].adjustments == (
        adj(fee["emit"], "20.00"),
        adj(DEDUCTIBLE_EMIT, "40.00"),
        adj(COPAY_EMIT, "20.00"),
        adj(COINSURANCE_EMIT, coinsurance),
    )
    assert priced.lines[1].allowed == Decimal("100.00")  # cost share does not change the allowed amount
    assert priced.lines[1].paid == after_copay - coinsurance
    assert priced.rule_ids == ("A-40", "A-41")


def test_coinsurance_applies_to_what_remains_not_to_the_whole_allowed_amount(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "100.00"}), cost_share(copay="20.00", rate="0.50"))
    priced = pricing.price([line(1, VISIT, "100.00")], plan)
    assert total(priced, "2") == (Decimal("100.00") - Decimal("20.00")) * Decimal("0.50")


def test_deductible_never_exceeds_the_allowed_amount_and_nothing_goes_negative(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "30.00"}), cost_share(deductible="40.00", copay="20.00", rate="0.10"))
    one = pricing.price([line(1, VISIT, "50.00")], plan).lines[1]
    assert one.adjustments[1:] == (adj(DEDUCTIBLE_EMIT, "30.00"),)  # capped; no 0.00 copay or coinsurance
    assert one.paid == ZERO


def test_copay_never_exceeds_what_the_deductible_left(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "50.00"}), cost_share(deductible="40.00", copay="20.00"))
    one = pricing.price([line(1, VISIT, "50.00")], plan).lines[1]
    assert one.adjustments == (adj(DEDUCTIBLE_EMIT, "40.00"), adj(COPAY_EMIT, "10.00"))
    assert one.paid == ZERO


def test_deductible_and_copay_are_taken_once_per_claim_in_line_order(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "30.00", DRAW: "50.00"}), cost_share(deductible="40.00", copay="15.00"))
    priced = pricing.price([line(1, VISIT, "30.00"), line(2, DRAW, "50.00")], plan)
    assert total(priced, "1") == Decimal("40.00")
    assert total(priced, "3") == Decimal("15.00")
    assert priced.lines[1].adjustments == (adj(DEDUCTIBLE_EMIT, "30.00"),)  # line 1 is used up by the deductible
    assert priced.lines[2].adjustments == (adj(DEDUCTIBLE_EMIT, "10.00"), adj(COPAY_EMIT, "15.00"))
    assert (priced.lines[1].paid, priced.lines[2].paid) == (ZERO, Decimal("25.00"))


def test_coinsurance_rounds_a_fraction_of_a_cent_half_up(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "10.05"}), cost_share(rate="0.10"))
    one = pricing.price([line(1, VISIT, "10.05")], plan).lines[1]
    assert one.adjustments == (adj(COINSURANCE_EMIT, "1.01"),)  # 1.005 -> 1.01 (decisions/22.md)
    assert one.paid == Decimal("10.05") - Decimal("1.01")


def test_full_coinsurance_leaves_nothing_to_pay(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "88.00"}), cost_share(rate="1.0"))
    one = pricing.price([line(1, VISIT, "88.00")], plan).lines[1]
    assert (one.paid, one.adjustments) == (ZERO, (adj(COINSURANCE_EMIT, "88.00"),))


def test_cost_share_works_on_the_charge_when_the_payer_has_no_fee_schedule(tmp_path: Path) -> None:
    priced = pricing.price([line(1, VISIT, "120.00")], payer(tmp_path, cost_share(copay="20.00")))
    assert priced.lines[1].adjustments == (adj(COPAY_EMIT, "20.00"),)
    assert priced.lines[1].paid == Decimal("100.00")
    assert priced.rule_ids == ("A-41",)


def test_the_fee_schedule_is_applied_before_cost_share_wherever_the_rules_sit_in_the_file(tmp_path: Path) -> None:
    fee, share = fee_schedule({VISIT: "100.00"}), cost_share(deductible="40.00", rate="0.20")
    lines = [line(1, VISIT, "120.00")]
    first, second = pricing.price(lines, payer(tmp_path, fee, share)), pricing.price(lines, payer(tmp_path, share, fee))
    assert first.lines == second.lines
    assert second.rule_ids == ("A-41", "A-40")  # rule IDs stay in payer file order


def test_a_cost_share_rule_that_takes_nothing_did_not_fire(tmp_path: Path) -> None:
    plan = payer(tmp_path, fee_schedule({VISIT: "88.00"}), cost_share(deductible="0.00", copay="0.00", rate="0.0"))
    priced = pricing.price([line(1, VISIT, "88.00")], plan)
    assert priced.lines[1] == pricing.PricedLine(allowed=Decimal("88.00"), paid=Decimal("88.00"))
    assert priced.rule_ids == ()


def test_a_cost_share_amount_without_its_emit_is_an_error(tmp_path: Path) -> None:
    rule = {"id": "A-41", "type": "cost_share", "copay": "20.00"}  # the schema does not require emit_copay
    with pytest.raises(pricing.PricingError, match="A-41.*emit_copay"):
        pricing.price([line(1, VISIT, "120.00")], payer(tmp_path, rule))


def test_no_lines_to_price_is_not_an_error(tmp_path: Path) -> None:
    priced = pricing.price([], payer(tmp_path, fee_schedule({VISIT: "88.00"}), cost_share(deductible="40.00")))
    assert (dict(priced.lines), priced.rule_ids) == ({}, ())


# --- every amount, for any inputs ---------------------------------------------------------------------------

cents = st.integers(min_value=0, max_value=50_000).map(lambda n: Decimal(n) / 100)
line_inputs = st.tuples(st.integers(min_value=1, max_value=50_000).map(lambda n: Decimal(n) / 100),  # charge
                        st.sampled_from(["1", "2", "0.5", "1.25", "3"]))  # units


@given(lines=st.lists(line_inputs, min_size=1, max_size=4), fee=cents, deductible=cents, copay=cents,
       rate=st.integers(min_value=0, max_value=10_000).map(lambda n: Decimal(n) / 10_000))
def test_priced_lines_balance_and_are_never_negative(
    lines: list[tuple[Decimal, str]], fee: Decimal, deductible: Decimal, copay: Decimal, rate: Decimal
) -> None:
    share = {"deductible": f"{deductible:.2f}", "copay": f"{copay:.2f}", "coinsurance_rate": f"{rate:.4f}",
             "emit_deductible": DEDUCTIBLE_EMIT, "emit_copay": COPAY_EMIT, "emit_coinsurance": COINSURANCE_EMIT}
    plan = rules.PayerRules("SH-PLAN-A", "SH Plan A", "commercial", (
        rules.Rule("A-40", "fee_schedule", None, MappingProxyType({"allowed": {VISIT: f"{fee:.2f}"},
                                                                    "emit": {"group": "CO", "carc": "45"}})),
        rules.Rule("A-41", "cost_share", None, MappingProxyType(share)),
    ), Path("inline"))
    sent = [ServiceLine(line_no=i, procedure_code=VISIT, units=Decimal(units), charge=charge, service_date=SERVICE_DATE)
            for i, (charge, units) in enumerate(lines, start=1)]
    priced = pricing.price(sent, plan)
    for ln in sent:
        out = priced.lines[ln.line_no]
        amounts = [out.allowed, out.paid, *(a.amount for a in out.adjustments)]
        assert all(type(a) is Decimal and a == a.quantize(CENT) for a in amounts)  # Decimal, whole cents
        assert ZERO <= out.paid <= out.allowed <= ln.charge
        assert all(a.amount > ZERO for a in out.adjustments)
        assert ln.charge - out.paid == sum((a.amount for a in out.adjustments), ZERO)  # invariant 6
        assert ln.charge - out.allowed == sum((a.amount for a in out.adjustments if a.group == "CO"), ZERO)
    allowed = sum((p.allowed for p in priced.lines.values()), ZERO)
    assert total(priced, "1") == min(deductible, allowed)  # once per claim, never more than is there
    assert total(priced, "3") == min(copay, allowed - total(priced, "1"))


# --- through the engine ------------------------------------------------------------------------------------

def test_engine_prices_payable_lines_and_reports_the_pricing_rules(tmp_path: Path) -> None:
    fee, share = fee_schedule({VISIT: "100.00", DRAW: "20.00"}), cost_share(copay="20.00", rate="0.10")
    submitted = claim(line(1, VISIT, "120.00"), line(2, DRAW, "35.50"))
    plan = payer(tmp_path, fee, share)
    result = engine.adjudicate(submitted, plan)
    out = result.adjudication
    priced = pricing.price(submitted.lines, plan)
    assert ClaimAdjudication.model_validate(out.model_dump()) == out  # every schema balance check holds
    assert [(ln.allowed, ln.paid, ln.adjustments, ln.rarcs) for ln in out.lines] == [
        (p.allowed, p.paid, p.adjustments, p.rarcs) for p in priced.lines.values()]
    assert out.status == "paid"
    assert out.paid == sum((ln.paid for ln in out.lines), ZERO)
    assert out.patient_responsibility == total(priced, "3") + total(priced, "2") > ZERO
    assert out.claim_adjustments == ()
    assert result.rule_ids == ()  # no denial rule fired
    assert result.pricing_rule_ids == ("A-40", "A-41")


def test_a_denied_line_is_not_priced_and_uses_none_of_the_deductible(tmp_path: Path) -> None:
    plan = payer(tmp_path, NON_COVERED, fee_schedule({VISIT: "100.00", DRAW: "50.00"}), cost_share(deductible="40.00"))
    result = engine.adjudicate(claim(line(1, VISIT, "120.00"), line(2, DRAW, "50.00")), plan)
    denied, paid = result.adjudication.lines
    assert denied.adjustments == (adj(NON_COVERED["emit"], "120.00"),)  # the denial only: no CO-45, no PR
    assert (denied.allowed, denied.paid) == (ZERO, ZERO)
    assert paid.adjustments == (adj(DEDUCTIBLE_EMIT, "40.00"),)  # the whole deductible lands on the payable line
    assert result.adjudication.status == "partially_paid"
    assert result.adjudication.patient_responsibility == Decimal("40.00")
    assert (result.rule_ids, result.pricing_rule_ids) == (("A-34",), ("A-41",))


def test_a_fully_denied_claim_has_no_pricing(tmp_path: Path) -> None:
    plan = payer(tmp_path, NON_COVERED, fee_schedule({VISIT: "100.00"}), cost_share(deductible="40.00"))
    result = engine.adjudicate(claim(line(1, VISIT, "120.00")), plan)
    assert result.adjudication.status == "denied"
    assert result.adjudication.patient_responsibility == ZERO
    assert result.pricing_rule_ids == ()


# --- a claim that pays 0.00 (Gate 1b, decisions/gate-1b.md; #68) ------------------------------------------------

def test_a_claim_whose_whole_allowed_amount_goes_to_the_deductible_is_paid_at_zero(tmp_path: Path) -> None:
    """Processed, not denied: the contractual write-down and the deductible use up the charge; the payer pays 0.00."""
    fee, share = fee_schedule({VISIT: "30.00"}), cost_share(deductible="40.00")
    submitted = claim(line(1, VISIT, "50.00"))
    result = engine.adjudicate(submitted, payer(tmp_path, fee, share))
    out = result.adjudication
    assert ClaimAdjudication.model_validate(out.model_dump()) == out  # the schema validator is the authority
    assert (out.status, out.paid) == ("paid", ZERO)
    assert out.lines[0].adjustments == (
        adj(fee["emit"], Decimal("50.00") - Decimal("30.00")),  # CO-45: charge less the scheduled amount
        adj(DEDUCTIBLE_EMIT, "30.00"),  # PR-1: all of the allowed amount
    )
    assert {(a.group, a.carc) for a in out.all_adjustments()} <= NON_DENIAL_ADJUSTMENTS
    assert out.charge - out.paid == sum((a.amount for a in out.all_adjustments()), ZERO)  # invariant 6
    assert out.patient_responsibility == out.lines[0].allowed == Decimal("30.00")
    assert (result.rule_ids, result.pricing_rule_ids) == ((), ("A-40", "A-41"))  # no denial rule fired


def test_a_claim_that_pays_zero_because_it_was_denied_is_denied_never_paid(tmp_path: Path) -> None:
    """The same pricing rules as above, but the 0.00 comes from a denial: the status says so."""
    plan = payer(tmp_path, NON_COVERED, fee_schedule({VISIT: "30.00"}), cost_share(deductible="40.00"))
    result = engine.adjudicate(claim(line(1, VISIT, "50.00")), plan)
    out = result.adjudication
    assert ClaimAdjudication.model_validate(out.model_dump()) == out
    assert (out.status, out.paid) == ("denied", ZERO)
    assert out.lines[0].adjustments == (adj(NON_COVERED["emit"], "50.00"),)
    assert result.rule_ids == ("A-34",)


def test_a_claim_with_a_denied_line_that_pays_zero_is_never_called_paid(tmp_path: Path) -> None:
    """One line denied, the other used up by the deductible. Gate 1b allows `paid` at 0.00 only when no adjustment
    is a denial, so whatever the engine does with this claim (decisions/68.md), it does not call it paid."""
    plan = payer(tmp_path, NON_COVERED, fee_schedule({VISIT: "100.00", DRAW: "30.00"}), cost_share(deductible="40.00"))
    try:
        out = engine.adjudicate(claim(line(1, VISIT, "120.00"), line(2, DRAW, "50.00")), plan).adjudication
    except pricing.PricingError:
        return
    assert out.status != "paid"
    assert ClaimAdjudication.model_validate(out.model_dump()) == out
