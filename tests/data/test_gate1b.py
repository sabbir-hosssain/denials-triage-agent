"""Gate 1b rulings applied to the universe and scenarios (decisions/gate-1b.md, story #58).

Outcomes pinned: every 837P stays valid X12 (only three fields may be omitted), denials are read from the lines as the
engine writes them, no CPT modifier 95, and a processed claim that pays 0.00 is deliberate.
"""

import re
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from triage.schema import ServiceLine
from triage.sim.pricing import price
from triage.sim.rules import load_payers

ROOT = Path(__file__).resolve().parents[2]
UNIVERSE = ROOT / "data" / "universe"
SPECS = {p.stem: yaml.safe_load(p.read_text()) for p in sorted((ROOT / "data" / "scenarios").glob("S-*.yaml"))}
PAYERS = {p.stem: yaml.safe_load(p.read_text()) for p in sorted((UNIVERSE / "payers").glob("*.yaml"))}
SIM_PAYERS = load_payers(UNIVERSE / "payers")
ALLOWED_OMISSIONS = {"rendering_provider", "billing_provider.npi_like", "patient.birth_date"}
REMOVED_RULES = {"A-01", "A-02", "B-01", "B-02", "C-01", "C-02", "C-04"}
ALL = sorted(SPECS)


def test_removed_rules_do_not_return_and_ids_are_never_reused() -> None:
    ids = {r["id"] for p in PAYERS.values() for r in p["rules"]}
    assert not ids & REMOVED_RULES
    for s in SPECS.values():
        assert not set(s["rules_expected"]) & REMOVED_RULES


def test_required_field_rules_name_only_fields_the_oracle_still_parses() -> None:
    fields = {r["field"] for p in PAYERS.values() for r in p["rules"] if r["type"] == "frontend_required_field"}
    assert fields <= ALLOWED_OMISSIONS


@pytest.mark.parametrize("plan", sorted(PAYERS))
def test_every_payer_rejects_a_missing_rendering_provider_with_a6_562(plan: str) -> None:
    rules = [r for r in PAYERS[plan]["rules"] if r.get("field") == "rendering_provider"]
    assert len(rules) == 1
    assert rules[0]["emit"] == {"status_category": "A6", "status_code": "562"}


@pytest.mark.parametrize("sid", ALL)
def test_omit_fields_stay_inside_the_allowed_set(sid: str) -> None:
    assert set(SPECS[sid]["claim"].get("omit_fields", [])) <= ALLOWED_OMISSIONS


def test_s020_is_a_member_id_format_failure_with_the_id_present() -> None:
    s = SPECS["S-020"]
    assert "omit_fields" not in s["claim"] and s["claim"]["member_id"]
    (rule,) = [r for r in PAYERS["plan_a"]["rules"] if r["type"] == "frontend_member_id_format"]
    assert re.fullmatch(rule["pattern"], s["claim"]["member_id"]) is None
    assert s["rules_expected"] == [rule["id"]] and rule["emit"]["status_category"] == "A7"


def test_s031_is_a_missing_rendering_provider_under_plan_c() -> None:
    s = SPECS["S-031"]
    assert s["payer_id"] == "SH-PLAN-C" and s["claim"]["omit_fields"] == ["rendering_provider"]
    (rule,) = [r for r in PAYERS["plan_c"]["rules"] if r["id"] in s["rules_expected"]]
    assert rule["field"] == "rendering_provider" and rule["emit"]["status_code"] == "562"


@pytest.mark.parametrize("sid", ALL)
def test_evidence_never_points_at_claim_level_adjustments(sid: str) -> None:
    """The engine writes every adjustment and RARC on the lines (decisions/21.md, 22.md; gate-1b)."""
    for path in SPECS[sid]["label"]["evidence_expected"]:
        assert "claim_adjustments" not in path and "claim_rarcs" not in path


def _priced(sid: str):
    s = SPECS[sid]
    lines = [ServiceLine(line_no=i + 1, procedure_code=ln["procedure_code"], modifiers=tuple(ln["modifiers"]),
                         units=Decimal(ln["units"]), charge=Decimal(ln["charge"]), service_date=ln["service_date"],
                         diagnosis_pointers=tuple(ln["diagnosis_pointers"])) for i, ln in enumerate(s["claim"]["lines"])]
    return price(lines, SIM_PAYERS[s["payer_id"]]).lines[1]


@pytest.mark.parametrize("sid", [i for i in ALL if SPECS[i]["label"]["root_cause"] == "trap_patient_responsibility"])
def test_patient_responsibility_evidence_points_at_a_pr_adjustment_the_engine_writes(sid: str) -> None:
    line = _priced(sid)
    paths = [p for p in SPECS[sid]["label"]["evidence_expected"] if ".adjustments[" in p]
    assert paths
    for path in paths:
        index = int(re.search(r"adjustments\[(\d+)\]", path).group(1))
        assert line.adjustments[index].group == "PR"


@pytest.mark.parametrize("sid", [i for i in ALL if SPECS[i]["label"]["root_cause"] == "trap_contractual_adjustment"])
def test_contractual_trap_has_only_the_co_45_adjustment_and_pays_something(sid: str) -> None:
    line = _priced(sid)
    assert [(a.group, a.carc) for a in line.adjustments] == [("CO", "45")]
    assert line.paid > 0


def test_no_scenario_is_a_processed_claim_paying_zero() -> None:
    """Pricing alone would leave a 0.00 payment only for S-017, which Plan C denies outright (CO-204, rule C-12), so it
    is a denied claim, not a processed one. No other scenario's payable lines price to 0.00."""
    zero = [sid for sid in ALL if SPECS[sid]["label"]["root_cause"] != "frontend_rejection" and _priced(sid).paid == 0]
    assert zero == ["S-017"]
    assert SPECS["S-017"]["rules_expected"] == ["C-12"] and SPECS["S-017"]["label"]["root_cause"] == "non_covered_service"


def test_modifier_95_is_not_used_in_universe_or_scenarios() -> None:
    for path in [*UNIVERSE.glob("*.yaml"), *UNIVERSE.glob("payers/*.yaml")]:
        assert not re.search(r"""modifiers?\b[^\n]*['"\[ ,]95['"\],\s]""", path.read_text()), path
    for sid, s in SPECS.items():
        assert all("95" not in ln["modifiers"] for ln in s["claim"]["lines"]), sid
