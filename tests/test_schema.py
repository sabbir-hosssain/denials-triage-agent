"""The canonical model's invariants (SPEC §3, §7–§9): balancing, taxonomy, proposal and decision rules."""

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from triage import schema as s

DAY = date(2026, 3, 2)


def _party(role: str = "billing_provider", **kw) -> s.Party:
    base = {"id": "TH-BP", "name": "TeleHealthSH", "role": role}
    if role in ("billing_provider", "rendering_provider"):
        base["npi_like"] = "1900000001"
    return s.Party(**{**base, **kw})


def _line(**kw) -> s.LineAdjudication:
    base = {"line_no": 1, "procedure_code": "ZZ003", "units": D(1), "service_date": DAY, "charge": D("150.00"),
                "allowed": D("96.00"), "paid": D("76.80"),
                "adjustments": (s.Adjustment(group="CO", carc="45", amount=D("54.00")),
                             s.Adjustment(group="PR", carc="2", amount=D("19.20")))}
    return s.LineAdjudication(**{**base, **kw})


def _claim_adj(**kw) -> s.ClaimAdjudication:
    base = {"claim_id": "TH-0001", "payer_claim_ref": "A-1", "patient_id": "PT-0001", "member_id": "SHA100001",
                "plan_type": "commercial", "status": "paid", "charge": D("150.00"), "paid": D("76.80"),
                "patient_responsibility": D("19.20"), "lines": (_line(),)}
    return s.ClaimAdjudication(**{**base, **kw})


def test_npi_like_must_fail_the_real_check_digit() -> None:
    assert _party().npi_like == "1900000001"
    with pytest.raises(ValidationError):
        _party(npi_like="1234567893")  # passes the NPI Luhn check, so it could be a real NPI


def test_providers_need_an_npi_like() -> None:
    with pytest.raises(ValidationError):
        s.Party(id="R1", name="Dr Example", role="rendering_provider")


def test_line_and_claim_balance() -> None:
    claim = _claim_adj()
    assert claim.patient_responsibility == D("19.20")
    with pytest.raises(ValidationError):
        _line(paid=D("80.00"))
    with pytest.raises(ValidationError):
        _claim_adj(paid=D("80.00"))
    with pytest.raises(ValidationError):
        _claim_adj(patient_responsibility=D("0.00"))


def test_claim_level_denial_without_lines_balances() -> None:
    denied = _claim_adj(status="denied", paid=D("0.00"), patient_responsibility=D("0.00"), lines=(),
                        claim_adjustments=(s.Adjustment(group="CO", carc="197", amount=D("150.00")),))
    assert denied.all_adjustments()[0].carc == "197"
    with pytest.raises(ValidationError):
        _claim_adj(status="denied")  # pays 76.80


def test_money_has_two_places() -> None:
    with pytest.raises(ValidationError):
        s.Adjustment(group="CO", carc="45", amount=D("1.005"))


def test_remit_total_and_payment_method() -> None:
    payer, payee = _party("payer", id="SH-PLAN-A", name="SH Plan A"), _party()
    remit = s.Remit(payer=payer, payee=payee, payment_amount=D("76.80"), payment_method="CHK", payment_date=DAY,
                    trace_number="T1", claims=(_claim_adj(),))
    assert remit.payment_amount == D("76.80")
    with pytest.raises(ValidationError):
        s.Remit(payer=payer, payee=payee, payment_amount=D("70.00"), payment_method="CHK", payment_date=DAY,
                trace_number="T1", claims=(_claim_adj(),))
    with pytest.raises(ValidationError):
        s.Remit(payer=payer, payee=payee, payment_amount=D("76.80"), payment_method="NON", payment_date=DAY,
                trace_number="T1", claims=(_claim_adj(),))


def test_claim_total_and_pointers() -> None:
    cov = s.Coverage(payer_id="SH-PLAN-A", member_id="SHA100001", plan_type="commercial", effective_from=DAY)
    line = s.ServiceLine(line_no=1, procedure_code="G2211", units=D(1), charge=D("40.00"), service_date=DAY)
    patient = s.Party(id="PT-0001", name="Synthetic Patient", role="patient")
    ok = s.Claim(claim_id="TH-0001", billing_provider=_party(), patient=patient, coverage=cov, diagnoses=("I10",),
                 lines=(line,), total_charge=D("40.00"), submitted_on=DAY)
    assert ok.coverage.active_on(DAY)
    with pytest.raises(ValidationError):
        s.Claim(claim_id="TH-0001", billing_provider=_party(), patient=patient, coverage=cov, diagnoses=("I10",),
                lines=(line,), total_charge=D("41.00"), submitted_on=DAY)


@pytest.mark.parametrize("code", ["99213", "0001U"])
def test_cpt_shaped_codes_are_rejected(code: str) -> None:
    with pytest.raises(ValidationError):
        s.ServiceLine(line_no=1, procedure_code=code, units=D(1), charge=D("1.00"), service_date=DAY)


def test_taxonomy_has_eleven_classes_plus_abstain() -> None:
    assert len(s.TAXONOMY) == 12 and "abstain" in s.TAXONOMY
    traps = [k for k in s.TAXONOMY if k.startswith("trap_")]
    assert traps == ["trap_contractual_adjustment", "trap_patient_responsibility"]
    assert not any(s.TAXONOMY[t][0] for t in traps) and not s.TAXONOMY["frontend_rejection"][0]
    assert s.HUMAN_DECIDES.isdisjoint({"no_action", "investigate", "escalate"})


def test_label_route_must_fit_the_class() -> None:
    ok = s.ScenarioLabel(root_cause="trap_contractual_adjustment", route="no_action", dollars_at_stake=D("54.00"),
                         evidence_expected=("get_remit_claim:lines[0].adjustments[0]",), label_rationale="CO-45 only")
    assert not ok.is_denial
    with pytest.raises(ValidationError):
        s.ScenarioLabel(root_cause="trap_contractual_adjustment", route="appeal", dollars_at_stake=D("54.00"),
                        evidence_expected=("x:y",), label_rationale="wrong route")
    with pytest.raises(ValidationError):
        s.ScenarioLabel(root_cause="abstain", route="escalate", dollars_at_stake=D("1.00"),
                        evidence_expected=("x:y",), label_rationale="not marked ambiguous")
    amb = s.ScenarioLabel(root_cause="coverage_inactive", route="escalate", dollars_at_stake=D("1.00"),
                          is_ambiguous=True, ambiguity_note="CARC 31 could be a typo", evidence_expected=("x:y",),
                          label_rationale="ambiguous")
    assert amb.is_denial


def _proposal(**kw) -> s.TriageProposal:
    base = {"scenario_id": "S-001", "is_denial": False, "root_cause": "trap_contractual_adjustment", "route": "no_action",
                "confidence": "high", "abstain": False, "rationale": "CO-45 is a contractual write-down.",
                "claims": (s.ProposalClaim(statement="Line 1 has CO-45 54.00", tool_call_id="tc-001"),),
                "dollars_at_stake": D("54.00")}
    return s.TriageProposal(**{**base, **kw})


def test_proposal_rules() -> None:
    assert _proposal().route == "no_action"
    with pytest.raises(ValidationError):
        _proposal(is_denial=True)  # a trap is never a denial
    with pytest.raises(ValidationError):
        _proposal(abstain=True)  # abstaining routes to escalate
    with pytest.raises(ValidationError):
        _proposal(claims=())
    with pytest.raises(ValidationError):
        _proposal(rationale="word " * 121)
    assert _proposal(root_cause="abstain", abstain=True, route="escalate", confidence="low").abstain


def test_human_decision_rules() -> None:
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    sha = "0" * 64
    assert s.HumanDecision(scenario_id="S-001", proposal_sha256=sha, decision="accept", reviewer_id="REV-01",
                           decided_at=now).route is None
    with pytest.raises(ValidationError):
        s.HumanDecision(scenario_id="S-001", proposal_sha256=sha, decision="override", route="write_off",
                        reviewer_id="REV-01", decided_at=now)  # no reason
    with pytest.raises(ValidationError):
        s.HumanDecision(scenario_id="S-001", proposal_sha256=sha, decision="accept", reviewer_id="REV-01",
                        decided_at=datetime(2026, 12, 1))  # no offset


def test_processed_claim_paying_zero_is_paid_only_without_denial_adjustments() -> None:
    """Gate 1b: the whole allowed amount going to the deductible is processed, not denied (trap_patient_responsibility)."""
    deductible_only = _line(paid=D("0.00"), adjustments=(s.Adjustment(group="CO", carc="45", amount=D("54.00")),
                                                         s.Adjustment(group="PR", carc="1", amount=D("96.00"))))
    claim = _claim_adj(paid=D("0.00"), patient_responsibility=D("96.00"), lines=(deductible_only,))
    assert claim.status == "paid" and claim.paid == D("0.00")
    with pytest.raises(ValidationError):
        _claim_adj(status="partially_paid", paid=D("0.00"), patient_responsibility=D("96.00"), lines=(deductible_only,))
    denial_line = _line(paid=D("0.00"), adjustments=(s.Adjustment(group="CO", carc="197", amount=D("150.00")),))
    with pytest.raises(ValidationError):
        _claim_adj(paid=D("0.00"), patient_responsibility=D("0.00"), lines=(denial_line,))  # a denial, not "paid"


def test_no_ach_payments_in_build_3() -> None:
    payer, payee = _party("payer", id="SH-PLAN-A", name="SH Plan A"), _party()
    with pytest.raises(ValidationError):
        s.Remit(payer=payer, payee=payee, payment_amount=D("76.80"), payment_method="ACH", payment_date=DAY,
                trace_number="T1", claims=(_claim_adj(),))
