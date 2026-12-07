"""E2.2 (#20): front-end edits turn a canonical Claim into an accepted or rejected Acknowledgment.

Fixtures are small inline payers written to tmp_path and loaded through the E2.1 loader, so they are valid
payer files; nothing here reads data/universe/ (lane:data). Tests pin outcomes (accepted / rejected, which
codes, which rule), never the wording of a message or the exact text of a payer claim reference.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from triage import codes
from triage.schema import Acknowledgment, Claim, Coverage, Party, ServiceLine
from triage.sim import frontend, rules

PATIENT_NAME = "Synthetic Patient One"
MEMBER_ID = "SHA00000001"
ADJUDICATION_RULE = {"id": "A-50", "type": "cob_secondary", "emit": {"group": "OA", "carc": "22"}}
FORMAT_RULE = {"id": "A-20", "type": "frontend_member_id_format", "pattern": "SHA[0-9]{8}",
               "emit": {"status_category": "A7", "status_code": "164"}}
REQUIRED_FIELDS = rules.schema()["$defs"]["rule"]["oneOf"][0]["properties"]["field"]["enum"]


def required_rule(field: str, rule_id: str = "A-10", category: str = "A6", code: str = "21") -> dict:
    return {"id": rule_id, "type": "frontend_required_field", "field": field,
            "emit": {"status_category": category, "status_code": code}}


def payer(tmp_path: Path, *rule_list: dict, letter: str = "A") -> rules.PayerRules:
    data = {"payer_id": f"SH-PLAN-{letter}", "name": f"SH Plan {letter}", "plan_type": "commercial",
            "synthetic": True, "rules": list(rule_list)}
    path = tmp_path / f"plan_{letter.lower()}_{len(list(tmp_path.iterdir()))}.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return rules.load_payer(path)


def provider(role: str, npi_like: str) -> Party:
    return Party(id=f"PRV-{npi_like[-2:]}", name="TeleHealthSH", role=role, npi_like=npi_like,
                 tax_id_like="900000001")


def claim(claim_id: str = "CLM-0001", member_id: str = MEMBER_ID, payer_id: str = "SH-PLAN-A") -> Claim:
    return Claim(
        claim_id=claim_id,
        billing_provider=provider("billing_provider", "1000000001"),
        rendering_provider=provider("rendering_provider", "1000000002"),
        patient=Party(id="PAT-001", name=PATIENT_NAME, role="patient", birth_date=date(1980, 1, 2), sex="F"),
        coverage=Coverage(payer_id=payer_id, member_id=member_id, plan_type="commercial",
                          effective_from=date(2026, 1, 1)),
        diagnoses=("J06.9",),
        lines=(
            ServiceLine(line_no=1, procedure_code="ZZ003", units=Decimal(1), charge=Decimal("120.00"),
                        service_date=date(2026, 3, 2)),
            ServiceLine(line_no=2, procedure_code="ZZ030", units=Decimal(1), charge=Decimal("35.50"),
                        service_date=date(2026, 3, 2)),
        ),
        total_charge=Decimal("155.50"),
        submitted_on=date(2026, 3, 5),
    )


def without(base: Claim, field: str) -> Claim:
    """A copy of the claim with one required field missing. model_copy skips validation, so this also builds
    the claims the canonical model itself would refuse (no diagnoses, a provider with no ID)."""
    if field == "member_id":
        return base.model_copy(update={"coverage": base.coverage.model_copy(update={"member_id": ""})})
    if field == "diagnoses":
        return base.model_copy(update={"diagnoses": ()})
    if field == "rendering_provider":
        return base.model_copy(update={"rendering_provider": None})
    parent, attr = field.split(".")
    return base.model_copy(update={parent: getattr(base, parent).model_copy(update={attr: None})})


def assert_rejected(result: frontend.FrontendResult, submitted: Claim, rule: dict) -> None:
    ack = result.acknowledgment
    assert isinstance(ack, Acknowledgment)
    assert ack.accepted is False
    assert ack.payer_claim_ref is None
    assert (ack.status_category, ack.status_code) == (rule["emit"]["status_category"], rule["emit"]["status_code"])
    assert ack.claim_id == submitted.claim_id
    assert ack.total_charge == submitted.total_charge
    assert result.rule_id == rule["id"]


# --- rejections --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_missing_required_field_is_rejected_with_the_rules_emit_codes(tmp_path: Path, field: str) -> None:
    rule = required_rule(field)
    submitted = without(claim(), field)
    assert_rejected(frontend.apply_frontend(submitted, payer(tmp_path, rule)), submitted, rule)


@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_required_field_rule_passes_a_claim_that_carries_the_field(tmp_path: Path, field: str) -> None:
    result = frontend.apply_frontend(claim(), payer(tmp_path, required_rule(field)))
    assert result.acknowledgment.accepted is True
    assert result.rule_id is None


def test_rejection_uses_the_codes_of_the_rule_that_fired_not_fixed_ones(tmp_path: Path) -> None:
    rule = required_rule("patient.birth_date", category="A7", code="158")
    submitted = without(claim(), "patient.birth_date")
    assert_rejected(frontend.apply_frontend(submitted, payer(tmp_path, rule)), submitted, rule)


def test_blank_member_id_fails_the_format_rule(tmp_path: Path) -> None:
    """Gate 1b (#50): a missing member ID is no longer a required-field edit; it fails the payer's format edit."""
    submitted = claim(member_id="   ")
    assert_rejected(frontend.apply_frontend(submitted, payer(tmp_path, FORMAT_RULE)), submitted, FORMAT_RULE)


@pytest.mark.parametrize("member_id", ["SHB00000001", "SHA0000001", "SHA00000001X", "xSHA00000001", "sha00000001"])
def test_member_id_that_does_not_fully_match_the_pattern_is_rejected(tmp_path: Path, member_id: str) -> None:
    submitted = claim(member_id=member_id)
    assert_rejected(frontend.apply_frontend(submitted, payer(tmp_path, FORMAT_RULE)), submitted, FORMAT_RULE)


def test_member_id_that_matches_the_pattern_is_accepted(tmp_path: Path) -> None:
    result = frontend.apply_frontend(claim(), payer(tmp_path, FORMAT_RULE))
    assert result.acknowledgment.accepted is True


def test_first_failing_rule_in_file_order_decides_the_rejection(tmp_path: Path) -> None:
    required = required_rule("rendering_provider")
    submitted = without(claim(member_id=""), "rendering_provider")  # fails both rules
    assert_rejected(frontend.apply_frontend(submitted, payer(tmp_path, required, FORMAT_RULE)), submitted, required)
    assert_rejected(frontend.apply_frontend(submitted, payer(tmp_path, FORMAT_RULE, required)), submitted,
                    FORMAT_RULE)


def test_a_passing_rule_before_a_failing_one_does_not_hide_the_failure(tmp_path: Path) -> None:
    submitted = claim(member_id="BAD")
    rule_list = (required_rule("rendering_provider"), ADJUDICATION_RULE, FORMAT_RULE)
    assert_rejected(frontend.apply_frontend(submitted, payer(tmp_path, *rule_list)), submitted, FORMAT_RULE)


# --- acceptance --------------------------------------------------------------------------------------------

def test_claim_passing_every_frontend_rule_is_accepted(tmp_path: Path) -> None:
    rule_list = [required_rule(field, rule_id=f"A-{i:02d}") for i, field in enumerate(REQUIRED_FIELDS, start=1)]
    submitted = claim()
    result = frontend.apply_frontend(submitted, payer(tmp_path, *rule_list, FORMAT_RULE, ADJUDICATION_RULE))
    ack = result.acknowledgment
    assert ack.accepted is True
    assert ack.payer_claim_ref
    assert ack.claim_id == submitted.claim_id
    assert ack.total_charge == submitted.total_charge
    assert result.rule_id is None


def test_accepted_status_is_the_accepted_category_in_data_codes(tmp_path: Path) -> None:
    ack = frontend.apply_frontend(claim(), payer(tmp_path, FORMAT_RULE)).acknowledgment
    assert codes.load("claim_status")["categories"][ack.status_category]["accepted"] is True
    assert not codes.missing("claim_status", [ack.status_code])
    assert ack.status_category not in codes.rejection_categories()


def test_adjudication_rules_never_reject_at_the_front_end(tmp_path: Path) -> None:
    submitted = without(without(claim(member_id="BAD"), "rendering_provider"), "patient.birth_date")
    result = frontend.apply_frontend(submitted, payer(tmp_path, ADJUDICATION_RULE))
    assert result.acknowledgment.accepted is True


# --- payer_claim_ref and determinism -----------------------------------------------------------------------

def test_same_inputs_give_the_same_acknowledgment(tmp_path: Path) -> None:
    plan = payer(tmp_path, FORMAT_RULE)
    first = frontend.apply_frontend(claim(), plan, seed=7)
    second = frontend.apply_frontend(claim(), payer(tmp_path, FORMAT_RULE), seed=7)
    assert first == second
    assert first.acknowledgment.payer_claim_ref == second.acknowledgment.payer_claim_ref
    rejected = claim(member_id="BAD")
    assert frontend.apply_frontend(rejected, plan, seed=7) == frontend.apply_frontend(rejected, plan, seed=7)


REF_SCRIPT = (
    "import sys\n"
    "from triage.schema import Claim\n"
    "from triage.sim import frontend\n"
    "claim = Claim.model_validate_json(sys.stdin.read())\n"
    "print(frontend.payer_claim_ref(claim, sys.argv[1], int(sys.argv[2])))\n"
)


@pytest.mark.parametrize("hash_seed", ["0", "1", "4242"])
def test_payer_claim_ref_is_the_same_in_a_fresh_process(tmp_path: Path, hash_seed: str) -> None:
    """Two calls in one process would agree even if the reference came from Python's per-process salted
    hash(); a new interpreter with its own PYTHONHASHSEED would not."""
    submitted = claim()
    here = frontend.apply_frontend(submitted, payer(tmp_path, FORMAT_RULE), seed=7).acknowledgment.payer_claim_ref
    fresh = subprocess.run(
        [sys.executable, "-c", REF_SCRIPT, "SH-PLAN-A", "7"],
        input=submitted.model_dump_json(),
        env={**os.environ, "PYTHONHASHSEED": hash_seed},
        capture_output=True, text=True, check=True,
    )
    assert here
    assert fresh.stdout.strip() == here


def test_payer_claim_ref_differs_by_claim_seed_and_payer(tmp_path: Path) -> None:
    plan_a = payer(tmp_path, required_rule("rendering_provider"))
    plan_b = payer(tmp_path, required_rule("rendering_provider", rule_id="B-10"), letter="B")

    def ref(submitted: Claim, plan: rules.PayerRules, seed: int = 0) -> str | None:
        return frontend.apply_frontend(submitted, plan, seed=seed).acknowledgment.payer_claim_ref

    refs = {
        ref(claim("CLM-0001"), plan_a),
        ref(claim("CLM-0002"), plan_a),
        ref(claim("CLM-0001"), plan_a, seed=1),
        ref(claim("CLM-0001", payer_id="SH-PLAN-B"), plan_b),
    }
    assert None not in refs
    assert len(refs) == 4


def test_payer_claim_ref_is_safe_to_place_in_an_x12_element(tmp_path: Path) -> None:
    ack = frontend.apply_frontend(claim(), payer(tmp_path, FORMAT_RULE)).acknowledgment
    assert re.fullmatch(r"[A-Z0-9]{1,50}", ack.payer_claim_ref or "")


# --- messages and guards -----------------------------------------------------------------------------------

@pytest.mark.parametrize("member_id", [MEMBER_ID, "BAD", ""])
def test_message_is_our_own_words_and_carries_no_patient_data(tmp_path: Path, member_id: str) -> None:
    submitted = claim(member_id=member_id)
    ack = frontend.apply_frontend(submitted, payer(tmp_path, required_rule("rendering_provider"), FORMAT_RULE)).acknowledgment
    assert ack.message.strip()
    assert PATIENT_NAME not in ack.message
    assert not member_id or member_id not in ack.message
    assert ack.message != codes.load("claim_status")["codes"][ack.status_code]["gist"]


def test_claim_for_another_payer_is_refused_not_acknowledged(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="SH-PLAN-B"):
        frontend.apply_frontend(claim(payer_id="SH-PLAN-B"), payer(tmp_path, FORMAT_RULE))


def test_every_required_field_in_the_frozen_schema_is_supported() -> None:
    assert set(frontend.REQUIRED_FIELDS) == set(REQUIRED_FIELDS)
