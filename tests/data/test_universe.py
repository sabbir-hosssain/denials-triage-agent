"""The synthetic universe (E3.1): providers, payers and their rule files, patients and coverage, charges, fee schedules.

These tests pin outcomes (valid against the frozen schema, codes only from data/codes/, everything synthetic), not the
particular invented values.
"""

import json
import re
from datetime import date
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

import jsonschema
import pytest
import yaml

from triage import codes
from triage.schema import Coverage, Party

ROOT = Path(__file__).resolve().parents[2]
UNIVERSE = ROOT / "data" / "universe"
PAYER_SCHEMA = json.loads((ROOT / "config" / "payer_rules.schema.json").read_text())
PAYER_FILES = {"A": "plan_a.yaml", "B": "plan_b.yaml", "C": "plan_c.yaml"}
MEMBER_ID_FORMAT = {"A": r"A[0-9]{9}", "B": r"B[0-9]{8}", "C": r"C[0-9]{3}[A-Z]{2}[0-9]{4}"}


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def _payers() -> dict[str, dict]:
    return {k: _yaml(UNIVERSE / "payers" / f) for k, f in PAYER_FILES.items()}


PROVIDERS = _yaml(UNIVERSE / "providers.yaml")
PATIENTS = _yaml(UNIVERSE / "patients.yaml")
CHARGES = _yaml(UNIVERSE / "chargemaster.yaml")
PAYERS = _payers()
ALL_RULES = [(k, r) for k, p in PAYERS.items() for r in p["rules"]]
PROCEDURES = codes.codes("hcpcs_l2") | codes.codes("zz_fictional")


# ------------------------------------------------------------------ synthetic marking and hygiene


@pytest.mark.parametrize("path", sorted(UNIVERSE.rglob("*.yaml")), ids=lambda p: p.name)
def test_every_universe_file_is_marked_synthetic(path: Path) -> None:
    assert _yaml(path)["synthetic"] is True


def test_every_provider_and_patient_record_is_marked_synthetic() -> None:
    records = [PROVIDERS["billing_provider"], *PROVIDERS["rendering_providers"], *PATIENTS["patients"]]
    records += [c for p in PATIENTS["patients"] for c in p["coverages"]]
    assert records and all(r["synthetic"] is True for r in records)


def test_no_personal_paths_or_cpt_shaped_codes_in_universe_files() -> None:
    for path in UNIVERSE.rglob("*.yaml"):
        text = path.read_text()
        assert "/Users/" not in text and "/home/" not in text, path
    assert not [c for c in CHARGES["charges"] if re.fullmatch(r"[0-9]{5}", c)]


# ------------------------------------------------------------------ providers


def test_billing_provider_is_telehealthsh_and_ids_fail_the_npi_check() -> None:
    bp = Party.model_validate(PROVIDERS["billing_provider"])  # raises if npi_like passes the check digit
    assert bp.name == "TeleHealthSH" and bp.role == "billing_provider" and bp.tax_id_like
    rendering = [Party.model_validate(r) for r in PROVIDERS["rendering_providers"]]
    assert len(rendering) >= 3 and all(r.role == "rendering_provider" for r in rendering)
    ids = [bp.npi_like, *(r.npi_like for r in rendering)]
    assert len(set(ids)) == len(ids)


# ------------------------------------------------------------------ payers and rules


def test_there_are_exactly_three_payers_with_the_expected_names_and_plan_types() -> None:
    got = {p["payer_id"]: (p["name"], p["plan_type"]) for p in PAYERS.values()}
    assert got == {
        "SH-PLAN-A": ("SH Plan A", "commercial"),
        "SH-PLAN-B": ("SH Plan B", "medicaid_mco"),
        "SH-PLAN-C": ("SH Plan C", "ma_like"),
    }


@pytest.mark.parametrize("key", sorted(PAYERS))
def test_payer_file_is_valid_against_the_schema(key: str) -> None:
    jsonschema.validate(PAYERS[key], PAYER_SCHEMA)


@pytest.mark.parametrize("key", sorted(PAYERS))
def test_rule_ids_are_unique_ordered_and_carry_the_plan_letter(key: str) -> None:
    ids = [r["id"] for r in PAYERS[key]["rules"]]
    # Unique, never renumbered (decisions/<#58>.md): a rule added after a removal gets a new number (C-16), and the
    # front-end-first order test below is the order requirement, so the ids need not be ascending.
    assert len(set(ids)) == len(ids)
    assert all(i.startswith(f"{key}-") for i in ids)


@pytest.mark.parametrize("key", sorted(PAYERS))
def test_frontend_rules_come_before_adjudication_rules(key: str) -> None:
    kinds = [r["type"].startswith("frontend_") for r in PAYERS[key]["rules"]]
    assert kinds == sorted(kinds, reverse=True) and kinds[0]


def _emits(rule: dict) -> list[dict]:
    return [v for k, v in rule.items() if k == "emit" or k.startswith("emit_")]


def _rule_procedures(rule: dict) -> list[str]:
    out = list(rule.get("codes", [])) + list(rule.get("allowed", {}))
    for pair in rule.get("pairs", []):
        out += [pair["primary"], pair["included"]]
    return out


@pytest.mark.parametrize(("key", "rule"), ALL_RULES, ids=lambda x: x if isinstance(x, str) else x["id"])
def test_every_code_a_rule_uses_is_in_data_codes(key: str, rule: dict) -> None:
    assert set(_rule_procedures(rule)) <= PROCEDURES
    status = codes.load("claim_status")
    for emit in _emits(rule):
        if "status_category" in emit:
            assert emit["status_category"] in status["categories"]
            assert status["categories"][emit["status_category"]]["rejection"] is True
            assert emit["status_code"] in {str(c) for c in status["codes"]}
        else:
            assert emit["group"] in codes.codes("group")
            assert emit["carc"] in codes.codes("carc")
            assert set(emit.get("rarcs", [])) <= codes.codes("rarc")


@pytest.mark.parametrize(("key", "rule"), ALL_RULES, ids=lambda x: x if isinstance(x, str) else x["id"])
def test_a_carc_that_needs_a_remark_code_always_gets_one(key: str, rule: dict) -> None:
    carc = codes.load("carc")["codes"]
    for emit in _emits(rule):
        if "carc" in emit and carc[emit["carc"]].get("rarc_needed"):
            assert emit.get("rarcs"), f"{rule['id']}: CARC {emit['carc']} needs a RARC"


@pytest.mark.parametrize("key", sorted(PAYERS))
def test_member_id_format_rule_is_a_valid_regex_and_matches_our_format(key: str) -> None:
    (rule,) = [r for r in PAYERS[key]["rules"] if r["type"] == "frontend_member_id_format"]
    assert rule["pattern"] == MEMBER_ID_FORMAT[key]
    re.compile(rule["pattern"])


@pytest.mark.parametrize("key", sorted(PAYERS))
def test_each_payer_covers_the_rule_types_scenarios_need(key: str) -> None:
    types = {r["type"] for r in PAYERS[key]["rules"]}
    needed = {"frontend_required_field", "frontend_member_id_format", "coverage_window", "timely_filing_days",
              "duplicate_window_days", "cob_secondary", "prior_auth_required", "non_covered_codes",
              "bundling_pairs", "fee_schedule"}
    if key != "C":  # Plan C's one requires_info rule became a prior_auth_required rule at Gate 2 (S-012 uses CO-197,
        needed.add("requires_info")  # and the schema's requires_info emit must carry a remark code; decisions/76.md)
    assert needed <= types


def test_plan_b_has_no_cost_share_rule_so_its_paid_claims_carry_only_the_contractual_write_down() -> None:
    # Orchestrator decision on #25 (decisions/25.md): the contractual trap needs a paid claim with no PR share.
    assert all(r["type"] != "cost_share" for r in PAYERS["B"]["rules"])
    assert all(any(r["type"] == "cost_share" for r in PAYERS[k]["rules"]) for k in ("A", "C"))


def test_cost_share_and_fee_schedule_traps_are_reachable() -> None:
    carcs = {(e["group"], e["carc"]) for _, r in ALL_RULES for e in _emits(r) if "carc" in e}
    assert {("PR", "1"), ("PR", "2"), ("PR", "3"), ("CO", "45")} <= carcs  # PR 1/2/3 come from Plans A and C


def test_a_pr_group_non_covered_rule_exists_for_the_bill_patient_route() -> None:
    rules = [r for _, r in ALL_RULES if r["type"] == "non_covered_codes" and r["emit"]["group"] == "PR"]
    assert rules


# ------------------------------------------------------------------ charges and fee schedules


def test_chargemaster_codes_are_from_data_codes_and_money_has_two_places() -> None:
    charges = CHARGES["charges"]
    assert set(charges) <= PROCEDURES
    assert all(re.fullmatch(r"[0-9]+\.[0-9]{2}", v) for v in charges.values())


@pytest.mark.parametrize("key", sorted(PAYERS))
def test_fee_schedule_covers_every_charged_code_and_never_exceeds_the_charge(key: str) -> None:
    (rule,) = [r for r in PAYERS[key]["rules"] if r["type"] == "fee_schedule"]
    charges = CHARGES["charges"]
    assert set(rule["allowed"]) == set(charges)
    assert all(Decimal(rule["allowed"][c]) <= Decimal(charges[c]) for c in charges)
    assert rule["emit"] == {"group": "CO", "carc": "45"}


# ------------------------------------------------------------------ patients and coverage


def _coverages(patient: dict) -> list[Coverage]:
    return [Coverage.model_validate(c) for c in patient["coverages"]]


def test_patients_validate_against_the_schema_with_unique_ids_and_members() -> None:
    patients = [Party.model_validate({**p, "role": "patient"}) for p in _strip(PATIENTS)]
    ids = [p.id for p in patients]
    assert len(patients) >= 24 and len(set(ids)) == len(ids)
    members = [c.member_id for p in PATIENTS["patients"] for c in _coverages(p)]
    assert len(set(members)) == len(members)
    assert all(p.birth_date and p.birth_date < date(2026, 1, 1) and p.sex for p in patients)
    assert len({p.name for p in patients}) == len(patients)


def _strip(doc: dict) -> list[dict]:
    return [{k: v for k, v in p.items() if k != "coverages"} for p in doc["patients"]]


def test_every_member_id_matches_its_payers_front_end_format() -> None:
    letter = {"SH-PLAN-A": "A", "SH-PLAN-B": "B", "SH-PLAN-C": "C"}
    plan_type = {p["payer_id"]: p["plan_type"] for p in PAYERS.values()}
    for p in PATIENTS["patients"]:
        for c in _coverages(p):
            assert re.fullmatch(MEMBER_ID_FORMAT[letter[c.payer_id]], c.member_id), (p["id"], c.member_id)
            assert c.plan_type == plan_type[c.payer_id]


def test_patient_ids_do_not_contain_names() -> None:
    for p in PATIENTS["patients"]:
        parts = re.split(r"[\s-]+", p["name"].lower())
        assert not any(part in p["id"].lower() for part in parts if len(part) > 2)


def test_universe_has_active_terminated_future_secondary_and_switched_coverage() -> None:
    by_payer = {"SH-PLAN-A": 0, "SH-PLAN-B": 0, "SH-PLAN-C": 0}
    terminated = future = secondary = switched = 0
    for p in PATIENTS["patients"]:
        covs = _coverages(p)
        for c in covs:
            if c.effective_to is None and c.effective_from <= date(2026, 1, 1) and c.is_primary:
                by_payer[c.payer_id] += 1
            terminated += c.effective_to is not None and c.effective_to < date(2026, 12, 1)
            future += c.effective_from > date(2026, 6, 1)
            secondary += not c.is_primary
        switched += len(covs) == 2 and all(c.effective_to or c.effective_from > date(2025, 12, 31) for c in covs) and \
            covs[0].effective_to is not None and covs[1].effective_from > covs[0].effective_to
    assert all(n >= 4 for n in by_payer.values()), by_payer
    assert terminated >= 3 and future >= 1 and secondary >= 2 and switched >= 1


def test_terminated_coverage_is_inactive_after_its_end_date_and_active_before() -> None:
    for p in PATIENTS["patients"]:
        for c in _coverages(p):
            if c.effective_to is not None:
                assert c.active_on(c.effective_to) and not c.active_on(date.fromordinal(c.effective_to.toordinal() + 1))
            assert c.effective_to is None or c.effective_to >= c.effective_from


def test_every_patient_has_exactly_one_primary_coverage_at_any_time_it_has_one() -> None:
    for p in PATIENTS["patients"]:
        primaries = [c for c in _coverages(p) if c.is_primary]
        ordered = sorted(primaries, key=lambda c: c.effective_from)
        for earlier, later in pairwise(ordered):
            assert earlier.effective_to is not None and earlier.effective_to < later.effective_from, p["id"]


# ------------------------------------------------------------------ E3.1 task 2: INFERENCE verification record


def test_decision_file_records_a_verdict_for_every_inference_code() -> None:
    decision = (ROOT / "decisions" / "24.md").read_text()
    pending = []
    for name in ("hcpcs_l2", "icd10cm"):
        pending += [c for c, v in codes.load(name)["codes"].items() if str(v.get("status", "")).startswith("INFERENCE")]
    assert pending
    assert [c for c in pending if c not in decision] == []
