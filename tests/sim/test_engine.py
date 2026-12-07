"""E2.3 (#21): the adjudication engine turns an accepted Claim into a balanced ClaimAdjudication.

Fixtures are small inline payers written to tmp_path and loaded through the E2.1 loader, so they are valid
payer files; nothing here reads data/universe/ (lane:data). Tests pin outcomes: which lines are denied, with
which group, CARC and RARCs, by which rule, and that everything balances. They never pin what a line that is
NOT denied is paid: pricing (fee schedule, cost share) is E2.4.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from triage.schema import ZERO, Claim, ClaimAdjudication, Coverage, Party, ServiceLine
from triage.sim import engine, frontend, rules

PATIENT_NAME = "Synthetic Patient One"
MEMBER_ID = "SHA00000001"
SERVICE_DATE = date(2026, 3, 2)
SUBMITTED_ON = date(2026, 3, 5)
VISIT = "ZZ003"  # line 1 of the default claim
DRAW = "ZZ030"  # line 2 of the default claim
TASK_RULE_TYPES = ("coverage_window", "prior_auth_required", "timely_filing_days", "duplicate_window_days",
                   "non_covered_codes", "bundling_pairs", "requires_info", "cob_secondary")

COVERAGE = {"id": "A-30", "type": "coverage_window",
            "emit_before": {"group": "CO", "carc": "26"}, "emit_after": {"group": "CO", "carc": "27"}}
PRIOR_AUTH = {"id": "A-31", "type": "prior_auth_required", "codes": [VISIT], "emit": {"group": "CO", "carc": "197"}}
TIMELY = {"id": "A-32", "type": "timely_filing_days", "days": 90, "emit": {"group": "CO", "carc": "29"}}
DUPLICATE = {"id": "A-33", "type": "duplicate_window_days", "days": 7, "emit": {"group": "CO", "carc": "18"}}
NON_COVERED = {"id": "A-34", "type": "non_covered_codes", "codes": [VISIT],
               "emit": {"group": "CO", "carc": "96", "rarcs": ["N130"]}}
BUNDLING = {"id": "A-35", "type": "bundling_pairs", "pairs": [{"primary": VISIT, "included": DRAW}],
            "emit": {"group": "CO", "carc": "97", "rarcs": ["M15"]}}
COB = {"id": "A-37", "type": "cob_secondary", "emit": {"group": "OA", "carc": "22"}}
FORMAT_RULE = {"id": "A-02", "type": "frontend_member_id_format", "pattern": "SHA[0-9]{8}",
               "emit": {"status_category": "A7", "status_code": "164"}}


def requires_info(requires: str | None, code: str = VISIT) -> dict:
    rule = {"id": "A-36", "type": "requires_info", "codes": [code],
            "emit": {"group": "CO", "carc": "16", "rarcs": ["M76"]}}
    return rule if requires is None else {**rule, "requires": requires}


def payer(tmp_path: Path, *rule_list: dict, letter: str = "A") -> rules.PayerRules:
    data = {"payer_id": f"SH-PLAN-{letter}", "name": f"SH Plan {letter}", "plan_type": "commercial",
            "synthetic": True, "rules": list(rule_list)}
    path = tmp_path / f"plan_{letter.lower()}_{len(list(tmp_path.iterdir()))}.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return rules.load_payer(path)


def provider(role: str, npi_like: str) -> Party:
    return Party(id=f"PRV-{npi_like[-2:]}", name="TeleHealthSH", role=role, npi_like=npi_like,
                 tax_id_like="900000001")


def line(line_no: int, code: str, charge: str, service_date: date = SERVICE_DATE,
         modifiers: tuple[str, ...] = ()) -> ServiceLine:
    return ServiceLine(line_no=line_no, procedure_code=code, units=Decimal(1), charge=Decimal(charge),
                       service_date=service_date, modifiers=modifiers)


def claim(
    claim_id: str = "CLM-0001",
    lines: tuple[ServiceLine, ...] | None = None,
    patient_id: str = "PAT-001",
    payer_id: str = "SH-PLAN-A",
    member_id: str = MEMBER_ID,
    effective_from: date = date(2026, 1, 1),
    effective_to: date | None = None,
    is_primary: bool = True,
    submitted_on: date = SUBMITTED_ON,
    prior_auth_ref: str | None = None,
    diagnoses: tuple[str, ...] = ("J06.9",),
    frequency_code: str = "1",
) -> Claim:
    lines = lines or (line(1, VISIT, "120.00"), line(2, DRAW, "35.50"))
    return Claim(
        claim_id=claim_id,
        billing_provider=provider("billing_provider", "1000000001"),
        rendering_provider=provider("rendering_provider", "1000000002"),
        patient=Party(id=patient_id, name=PATIENT_NAME, role="patient", birth_date=date(1980, 1, 2), sex="F"),
        coverage=Coverage(payer_id=payer_id, member_id=member_id, plan_type="commercial",
                          effective_from=effective_from, effective_to=effective_to, is_primary=is_primary),
        diagnoses=diagnoses,
        lines=lines,
        total_charge=sum((ln.charge for ln in lines), ZERO),
        submitted_on=submitted_on,
        prior_auth_ref=prior_auth_ref,
        frequency_code=frequency_code,
    )


def run(tmp_path: Path, submitted: Claim, *rule_list: dict, history: tuple[Claim, ...] = ()) -> engine.AdjudicationResult:
    result = engine.adjudicate(submitted, payer(tmp_path, *rule_list), history=history)
    assert_balanced(result.adjudication, submitted)
    return result


def assert_balanced(adj: ClaimAdjudication, submitted: Claim) -> None:
    """Invariant 6, checked by hand and by the schema validators (a round trip re-runs every one of them)."""
    assert ClaimAdjudication.model_validate(adj.model_dump()) == adj
    assert adj.charge == submitted.total_charge
    assert [ln.line_no for ln in adj.lines] == [ln.line_no for ln in submitted.lines]
    for out, sent in zip(adj.lines, submitted.lines, strict=True):
        assert (out.procedure_code, out.modifiers, out.units, out.service_date, out.charge) == (
            sent.procedure_code, sent.modifiers, sent.units, sent.service_date, sent.charge)
        assert out.charge - out.paid == sum((a.amount for a in out.adjustments), ZERO)
        assert ZERO <= out.paid <= out.charge
    assert adj.paid == sum((ln.paid for ln in adj.lines), ZERO)
    assert adj.charge - adj.paid == sum((a.amount for a in adj.all_adjustments()), ZERO)
    assert adj.patient_responsibility == sum((a.amount for a in adj.all_adjustments() if a.group == "PR"), ZERO)


def denied_lines(adj: ClaimAdjudication) -> dict[int, tuple[str, str, tuple[str, ...]]]:
    """line_no -> (group, carc, rarcs) for every line that was denied in full."""
    found = {}
    for ln in adj.lines:
        if ln.paid == ZERO:
            assert len(ln.adjustments) == 1, "a denied line carries exactly one adjustment"
            assert ln.adjustments[0].amount == ln.charge
            assert ln.allowed == ZERO
            found[ln.line_no] = (ln.adjustments[0].group, ln.adjustments[0].carc, ln.rarcs)
    return found


def emits(rule: dict, key: str = "emit") -> tuple[str, str, tuple[str, ...]]:
    return rule[key]["group"], rule[key]["carc"], tuple(rule[key].get("rarcs", ()))


def assert_not_fired(result: engine.AdjudicationResult) -> None:
    assert result.rule_ids == ()
    assert denied_lines(result.adjudication) == {}
    assert result.adjudication.status == "paid"
    assert result.adjudication.paid > ZERO


# --- coverage_window ---------------------------------------------------------------------------------------

def test_coverage_window_denies_service_before_coverage_starts(tmp_path: Path) -> None:
    result = run(tmp_path, claim(effective_from=SERVICE_DATE + timedelta(days=1)), COVERAGE)
    assert denied_lines(result.adjudication) == {1: emits(COVERAGE, "emit_before"), 2: emits(COVERAGE, "emit_before")}
    assert result.adjudication.status == "denied"
    assert result.adjudication.paid == ZERO
    assert result.rule_ids == ("A-30",)


def test_coverage_window_denies_service_after_coverage_ends(tmp_path: Path) -> None:
    result = run(tmp_path, claim(effective_to=SERVICE_DATE - timedelta(days=1)), COVERAGE)
    assert denied_lines(result.adjudication) == {1: emits(COVERAGE, "emit_after"), 2: emits(COVERAGE, "emit_after")}
    assert result.adjudication.status == "denied"


@pytest.mark.parametrize("window", [
    {"effective_from": SERVICE_DATE},
    {"effective_to": SERVICE_DATE},
    {"effective_from": SERVICE_DATE, "effective_to": SERVICE_DATE},
    {},
])
def test_coverage_window_passes_service_on_or_inside_the_coverage_dates(tmp_path: Path, window: dict) -> None:
    assert_not_fired(run(tmp_path, claim(**window), COVERAGE))


def test_coverage_window_is_judged_per_line_service_date(tmp_path: Path) -> None:
    end = SERVICE_DATE
    lines = (line(1, VISIT, "120.00", end), line(2, DRAW, "35.50", end + timedelta(days=1)))
    result = run(tmp_path, claim(lines=lines, effective_to=end, submitted_on=end + timedelta(days=3)), COVERAGE)
    assert denied_lines(result.adjudication) == {2: emits(COVERAGE, "emit_after")}
    assert result.adjudication.status == "partially_paid"


# --- prior_auth_required -----------------------------------------------------------------------------------

def test_prior_auth_required_denies_a_listed_code_without_a_reference(tmp_path: Path) -> None:
    result = run(tmp_path, claim(), PRIOR_AUTH)
    assert denied_lines(result.adjudication) == {1: emits(PRIOR_AUTH)}
    assert result.adjudication.status == "partially_paid"
    assert result.rule_ids == ("A-31",)


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_prior_auth_reference_that_is_blank_counts_as_missing(tmp_path: Path, blank: str | None) -> None:
    result = run(tmp_path, claim(prior_auth_ref=blank), PRIOR_AUTH)
    assert denied_lines(result.adjudication) == {1: emits(PRIOR_AUTH)}


def test_prior_auth_required_passes_a_claim_that_carries_a_reference(tmp_path: Path) -> None:
    assert_not_fired(run(tmp_path, claim(prior_auth_ref="AUTH-0001"), PRIOR_AUTH))


def test_prior_auth_required_ignores_codes_that_are_not_listed(tmp_path: Path) -> None:
    assert_not_fired(run(tmp_path, claim(lines=(line(1, DRAW, "35.50"),)), PRIOR_AUTH))


# --- timely_filing_days ------------------------------------------------------------------------------------

def test_timely_filing_denies_a_claim_submitted_after_the_limit(tmp_path: Path) -> None:
    late = SERVICE_DATE + timedelta(days=TIMELY["days"] + 1)
    result = run(tmp_path, claim(submitted_on=late), TIMELY)
    assert denied_lines(result.adjudication) == {1: emits(TIMELY), 2: emits(TIMELY)}
    assert result.adjudication.status == "denied"
    assert result.rule_ids == ("A-32",)


def test_timely_filing_passes_a_claim_submitted_on_the_last_day(tmp_path: Path) -> None:
    last_day = SERVICE_DATE + timedelta(days=TIMELY["days"])
    assert_not_fired(run(tmp_path, claim(submitted_on=last_day), TIMELY))


# --- duplicate_window_days ---------------------------------------------------------------------------------

def test_duplicate_denies_a_service_the_payer_already_has_on_file(tmp_path: Path) -> None:
    earlier = claim("CLM-0000", submitted_on=SERVICE_DATE + timedelta(days=1))
    result = run(tmp_path, claim(), DUPLICATE, history=(earlier,))
    assert denied_lines(result.adjudication) == {1: emits(DUPLICATE), 2: emits(DUPLICATE)}
    assert result.adjudication.status == "denied"
    assert result.rule_ids == ("A-33",)


def test_duplicate_denies_only_the_lines_that_repeat_an_earlier_service(tmp_path: Path) -> None:
    earlier = claim("CLM-0000", lines=(line(1, DRAW, "35.50"),))
    result = run(tmp_path, claim(), DUPLICATE, history=(earlier,))
    assert denied_lines(result.adjudication) == {2: emits(DUPLICATE)}
    assert result.adjudication.status == "partially_paid"


def test_duplicate_window_covers_service_dates_up_to_the_limit_apart(tmp_path: Path) -> None:
    days = DUPLICATE["days"]
    for gap, expected in ((days, {1: emits(DUPLICATE)}), (-days, {1: emits(DUPLICATE)}), (days + 1, {}),
                          (-days - 1, {})):
        earlier = claim("CLM-0000", lines=(line(1, VISIT, "120.00", SERVICE_DATE - timedelta(days=gap)),),
                        submitted_on=SERVICE_DATE - timedelta(days=gap))
        result = run(tmp_path, claim(lines=(line(1, VISIT, "120.00"),)), DUPLICATE, history=(earlier,))
        assert denied_lines(result.adjudication) == expected, gap


def test_duplicate_window_of_zero_days_needs_the_same_service_date(tmp_path: Path) -> None:
    rule = {**DUPLICATE, "days": 0}
    same_day = claim("CLM-0000")
    next_day = claim("CLM-0000", lines=(line(1, VISIT, "120.00", SERVICE_DATE + timedelta(days=1)),))
    assert set(denied_lines(run(tmp_path, claim(), rule, history=(same_day,)).adjudication)) == {1, 2}
    assert_not_fired(run(tmp_path, claim(), rule, history=(next_day,)))


@pytest.mark.parametrize("other", [
    {"patient_id": "PAT-002"},  # another patient
    {"lines": (line(1, "ZZ001", "90.00"),)},  # another procedure
])
def test_duplicate_needs_the_same_patient_and_procedure(tmp_path: Path, other: dict) -> None:
    assert_not_fired(run(tmp_path, claim(), DUPLICATE, history=(claim("CLM-0000", **other),)))


def test_duplicate_ignores_claims_sent_to_another_payer(tmp_path: Path) -> None:
    elsewhere = claim("CLM-0000", payer_id="SH-PLAN-B")
    assert_not_fired(run(tmp_path, claim(), DUPLICATE, history=(elsewhere,)))


def test_duplicate_does_not_fire_with_no_history(tmp_path: Path) -> None:
    assert_not_fired(run(tmp_path, claim(), DUPLICATE))


def test_replacement_claim_is_not_a_duplicate_of_the_claim_it_replaces(tmp_path: Path) -> None:
    original = claim("CLM-0001")
    replacement = claim("CLM-0001", frequency_code="7", submitted_on=SUBMITTED_ON + timedelta(days=2))
    assert_not_fired(run(tmp_path, replacement, DUPLICATE, history=(original,)))
    other = claim("CLM-0000")
    assert set(denied_lines(run(tmp_path, replacement, DUPLICATE, history=(original, other)).adjudication)) == {1, 2}


# --- non_covered_codes -------------------------------------------------------------------------------------

def test_non_covered_code_is_denied_as_a_provider_write_off(tmp_path: Path) -> None:
    result = run(tmp_path, claim(), NON_COVERED)
    assert denied_lines(result.adjudication) == {1: emits(NON_COVERED)}
    assert result.adjudication.patient_responsibility == ZERO
    assert result.adjudication.status == "partially_paid"
    assert result.rule_ids == ("A-34",)


def test_non_covered_code_with_group_pr_becomes_patient_responsibility(tmp_path: Path) -> None:
    rule = {**NON_COVERED, "emit": {"group": "PR", "carc": "96"}}
    result = run(tmp_path, claim(), rule)
    assert denied_lines(result.adjudication) == {1: ("PR", "96", ())}
    assert result.adjudication.patient_responsibility == Decimal("120.00")  # the denied line's charge


def test_non_covered_rule_ignores_codes_that_are_not_listed(tmp_path: Path) -> None:
    assert_not_fired(run(tmp_path, claim(lines=(line(1, DRAW, "35.50"),)), NON_COVERED))


# --- bundling_pairs ----------------------------------------------------------------------------------------

def test_bundling_denies_the_included_line_and_leaves_the_primary(tmp_path: Path) -> None:
    result = run(tmp_path, claim(), BUNDLING)
    assert denied_lines(result.adjudication) == {2: emits(BUNDLING)}
    assert result.adjudication.status == "partially_paid"
    assert result.rule_ids == ("A-35",)


def test_bundling_needs_the_primary_code_on_the_claim(tmp_path: Path) -> None:
    assert_not_fired(run(tmp_path, claim(lines=(line(1, DRAW, "35.50"),)), BUNDLING))
    assert_not_fired(run(tmp_path, claim(lines=(line(1, "ZZ001", "90.00"), line(2, DRAW, "35.50"))), BUNDLING))


def test_bundling_needs_both_lines_on_the_same_service_date(tmp_path: Path) -> None:
    lines = (line(1, VISIT, "120.00"), line(2, DRAW, "35.50", SERVICE_DATE + timedelta(days=1)))
    assert_not_fired(run(tmp_path, claim(lines=lines), BUNDLING))


# --- requires_info -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("requires, present", [
    ("prior_auth_ref", {"prior_auth_ref": "AUTH-0001"}),
    ("second_diagnosis", {"diagnoses": ("J06.9", "I10")}),
    ("modifier", {"lines": (line(1, VISIT, "120.00", modifiers=("95",)), line(2, DRAW, "35.50"))}),
])
def test_requires_info_denies_until_the_claim_carries_what_is_required(
    tmp_path: Path, requires: str, present: dict
) -> None:
    rule = requires_info(requires)
    result = run(tmp_path, claim(), rule)
    assert denied_lines(result.adjudication) == {1: emits(rule)}
    assert result.adjudication.lines[0].rarcs == ("M76",)  # the RARC names the missing information
    assert result.rule_ids == ("A-36",)
    assert_not_fired(run(tmp_path, claim(**present), rule))


def test_requires_info_modifier_must_be_on_the_listed_line_itself(tmp_path: Path) -> None:
    lines = (line(1, VISIT, "120.00"), line(2, DRAW, "35.50", modifiers=("95",)))
    rule = requires_info("modifier")
    assert denied_lines(run(tmp_path, claim(lines=lines), rule).adjudication) == {1: emits(rule)}


def test_requires_info_without_a_requirement_always_asks_for_information(tmp_path: Path) -> None:
    rule = requires_info(None)
    full = claim(prior_auth_ref="AUTH-0001", diagnoses=("J06.9", "I10"),
                 lines=(line(1, VISIT, "120.00", modifiers=("95",)), line(2, DRAW, "35.50")))
    assert denied_lines(run(tmp_path, full, rule).adjudication) == {1: emits(rule)}


def test_requires_info_ignores_codes_that_are_not_listed(tmp_path: Path) -> None:
    assert_not_fired(run(tmp_path, claim(), requires_info("prior_auth_ref", code="ZZ001")))


# --- cob_secondary -----------------------------------------------------------------------------------------

def test_cob_secondary_denies_the_whole_claim_when_this_payer_is_not_primary(tmp_path: Path) -> None:
    result = run(tmp_path, claim(is_primary=False), COB)
    assert denied_lines(result.adjudication) == {1: emits(COB), 2: emits(COB)}
    assert result.adjudication.status == "denied"
    assert result.adjudication.paid == ZERO
    assert result.rule_ids == ("A-37",)


def test_cob_secondary_passes_a_claim_sent_to_the_primary_payer(tmp_path: Path) -> None:
    assert_not_fired(run(tmp_path, claim(is_primary=True), COB))


# --- list order --------------------------------------------------------------------------------------------

def test_the_first_rule_in_list_order_decides_a_line_that_fails_several(tmp_path: Path) -> None:
    submitted = claim(is_primary=False)  # line 1 fails prior auth, non-covered and COB; line 2 fails COB
    first = run(tmp_path, submitted, PRIOR_AUTH, NON_COVERED, COB)
    assert denied_lines(first.adjudication) == {1: emits(PRIOR_AUTH), 2: emits(COB)}
    assert first.rule_ids == ("A-31", "A-37")
    second = run(tmp_path, submitted, COB, NON_COVERED, PRIOR_AUTH)
    assert denied_lines(second.adjudication) == {1: emits(COB), 2: emits(COB)}
    assert second.rule_ids == ("A-37",)
    third = run(tmp_path, submitted, NON_COVERED, PRIOR_AUTH, COB)
    assert denied_lines(third.adjudication) == {1: emits(NON_COVERED), 2: emits(COB)}
    assert third.rule_ids == ("A-34", "A-37")


def test_a_denied_line_carries_one_reason_only(tmp_path: Path) -> None:
    result = run(tmp_path, claim(is_primary=False), NON_COVERED, PRIOR_AUTH, COB)
    assert result.adjudication.lines[0].rarcs == ("N130",)
    assert len(result.adjudication.lines[0].adjustments) == 1
    assert result.adjudication.claim_adjustments == ()


def test_different_lines_can_be_denied_by_different_rules(tmp_path: Path) -> None:
    result = run(tmp_path, claim(), BUNDLING, PRIOR_AUTH)
    assert denied_lines(result.adjudication) == {1: emits(PRIOR_AUTH), 2: emits(BUNDLING)}
    assert result.adjudication.status == "denied"
    assert result.rule_ids == ("A-35", "A-31")  # payer list order, not line order


def test_every_rule_type_in_one_payer_passes_a_clean_claim(tmp_path: Path) -> None:
    clean = claim(lines=(line(1, "ZZ001", "90.00"),))
    all_rules = (FORMAT_RULE, COVERAGE, PRIOR_AUTH, TIMELY, DUPLICATE, NON_COVERED, BUNDLING,
                 requires_info("modifier"), COB)
    assert_not_fired(run(tmp_path, clean, *all_rules))


def test_every_adjudication_rule_type_in_the_story_is_supported() -> None:
    assert set(TASK_RULE_TYPES) <= set(engine.DENIAL_CHECKS)
    assert set(TASK_RULE_TYPES) <= set(rules.schema()["$defs"]["rule"]["properties"]["type"]["enum"])


# --- the adjudication record -------------------------------------------------------------------------------

def test_adjudication_identifies_the_claim_without_the_patient_name(tmp_path: Path) -> None:
    submitted = claim()
    adj = run(tmp_path, submitted, FORMAT_RULE, NON_COVERED).adjudication
    assert (adj.claim_id, adj.patient_id, adj.member_id, adj.plan_type) == (
        "CLM-0001", "PAT-001", MEMBER_ID, "commercial")
    assert PATIENT_NAME not in adj.model_dump_json()


def test_payer_claim_ref_is_the_one_the_acknowledgment_gave(tmp_path: Path) -> None:
    plan = payer(tmp_path, FORMAT_RULE, NON_COVERED)
    ack = frontend.apply_frontend(claim(), plan, seed=7).acknowledgment
    assert engine.adjudicate(claim(), plan, seed=7).adjudication.payer_claim_ref == ack.payer_claim_ref
    assert engine.adjudicate(claim(), plan, seed=8).adjudication.payer_claim_ref != ack.payer_claim_ref


def test_same_inputs_give_the_same_result(tmp_path: Path) -> None:
    history = (claim("CLM-0000", lines=(line(1, DRAW, "35.50"),)),)
    first = engine.adjudicate(claim(), payer(tmp_path, DUPLICATE, NON_COVERED), history=history, seed=3)
    second = engine.adjudicate(claim(), payer(tmp_path, DUPLICATE, NON_COVERED), history=history, seed=3)
    assert first == second
    assert first.adjudication.model_dump_json() == second.adjudication.model_dump_json()


def test_pricing_rules_never_deny_a_line(tmp_path: Path) -> None:
    fee_schedule = {"id": "A-40", "type": "fee_schedule", "allowed": {VISIT: "88.00", DRAW: "20.00"},
                    "emit": {"group": "CO", "carc": "45"}}
    adj = run(tmp_path, claim(), fee_schedule).adjudication
    assert denied_lines(adj) == {}
    assert adj.status != "denied"
    assert all(ln.paid > ZERO for ln in adj.lines)


# --- guards ------------------------------------------------------------------------------------------------

def test_a_claim_the_front_end_rejects_is_never_adjudicated(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="A-02"):
        engine.adjudicate(claim(member_id="BAD"), payer(tmp_path, FORMAT_RULE, NON_COVERED))


def test_claim_for_another_payer_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="SH-PLAN-B"):
        engine.adjudicate(claim(payer_id="SH-PLAN-B"), payer(tmp_path, NON_COVERED))
