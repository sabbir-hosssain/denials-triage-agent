"""Scenario specs and labels (E3.2): 40 scenarios, 26 dev / 14 test, validated against the frozen label schema and
`ScenarioLabel`, and checked for self-consistency against the universe (patients, coverage, payer rules).

These tests pin outcomes (counts, coverage rules, consistency with the invented universe), not the particular invented
values. Labels come from the scenario design; nothing here reads the agent, its tools or prompts.
"""

import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import jsonschema
import pytest
import yaml

from triage import codes
from triage.schema import TAXONOMY, ScenarioLabel

ROOT = Path(__file__).resolve().parents[2]
SCEN_DIR = ROOT / "data" / "scenarios"
UNIVERSE = ROOT / "data" / "universe"
LABEL_SCHEMA = json.loads((ROOT / "data" / "labels.schema.json").read_text())
TODAY = date(2026, 12, 7)


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


SPECS = {p.stem: _yaml(p) for p in sorted(SCEN_DIR.glob("S-*.yaml"))}
PAYERS = {p["payer_id"]: p for p in (_yaml(f) for f in sorted((UNIVERSE / "payers").glob("*.yaml")))}
PATIENTS = {p["id"]: p for p in _yaml(UNIVERSE / "patients.yaml")["patients"]}
PROVIDERS = _yaml(UNIVERSE / "providers.yaml")
CHARGES = {k: Decimal(v) for k, v in _yaml(UNIVERSE / "chargemaster.yaml")["charges"].items()}
ALL = sorted(SPECS)
TOOLS = {"get_remit_claim", "get_acknowledgment", "get_claim", "lookup_code", "get_payer_rules", "get_coverage",
         "find_prior_claims", "compute_dollars_at_stake"}
CLASSES = set(TAXONOMY) - {"abstain"}
TRAPS = {"trap_contractual_adjustment", "trap_patient_responsibility"}


def _label(s: dict) -> dict:
    return s["label"]


def _cov(s: dict) -> dict | None:
    """The coverage record the claim's member ID points at."""
    for c in PATIENTS[s["claim"]["patient_id"]]["coverages"]:
        if c["member_id"] == s["claim"]["member_id"] and c["payer_id"] == s["payer_id"]:
            return c
    return None


def _lag(s: dict) -> int:
    first = min(date.fromisoformat(ln["service_date"]) for ln in s["claim"]["lines"])
    return (date.fromisoformat(s["claim"]["submitted_on"]) - first).days


# ------------------------------------------------------------------ corpus shape (SPEC §6)


def test_there_are_forty_scenarios_with_contiguous_ids_matching_filenames() -> None:
    assert ALL == [f"S-{i:03d}" for i in range(1, 41)]
    assert all(SPECS[k]["scenario_id"] == k for k in ALL)


def test_split_is_26_dev_and_14_test() -> None:
    assert Counter(s["split"] for s in SPECS.values()) == {"dev": 26, "test": 14}


def test_every_class_appears_in_test_and_each_trap_at_least_twice() -> None:
    test = Counter(_label(s)["root_cause"] for s in SPECS.values() if s["split"] == "test")
    assert all(test[c] >= 1 for c in CLASSES), {c: test[c] for c in CLASSES}
    assert all(test[t] >= 2 for t in TRAPS)


def test_every_class_also_appears_in_dev() -> None:
    dev = {_label(s)["root_cause"] for s in SPECS.values() if s["split"] == "dev"}
    assert CLASSES <= dev


def test_ten_to_fifteen_percent_are_ambiguous_and_test_has_one() -> None:
    amb = [s for s in SPECS.values() if _label(s)["is_ambiguous"]]
    assert 4 <= len(amb) <= 6
    assert any(s["split"] == "test" for s in amb)
    assert all(_label(s)["route"] == "escalate" or _label(s)["root_cause"] == "abstain" for s in amb)


# ------------------------------------------------------------------ schema validity


@pytest.mark.parametrize("sid", ALL)
def test_spec_validates_against_the_label_schema(sid: str) -> None:
    jsonschema.validate(SPECS[sid], LABEL_SCHEMA)


@pytest.mark.parametrize("sid", ALL)
def test_label_satisfies_scenariolabel_rules(sid: str) -> None:
    ScenarioLabel.model_validate({**_label(SPECS[sid]), "dollars_at_stake": "0.00"})


@pytest.mark.parametrize("sid", ALL)
def test_spec_is_synthetic_and_never_carries_dollars_at_stake(sid: str) -> None:
    text = (SCEN_DIR / f"{sid}.yaml").read_text()
    assert SPECS[sid]["synthetic"] is True
    assert "dollars_at_stake" not in text


@pytest.mark.parametrize("sid", ALL)
def test_text_has_no_dollar_figures_names_personal_paths_or_cpt_shaped_codes(sid: str) -> None:
    s = SPECS[sid]
    text = (SCEN_DIR / f"{sid}.yaml").read_text()
    prose = s["narrative"] + " " + _label(s)["label_rationale"] + " " + _label(s).get("ambiguity_note", "")
    assert not re.search(r"\$|\b\d+\.\d{2}\b", prose), "amounts come from code, never from the label text"
    assert "/Users/" not in text and "/home/" not in text
    assert not re.search(r"\b\d{5}\b", prose)
    parts = PATIENTS[s["claim"]["patient_id"]]["name"].lower().split()
    assert not any(p.strip("-") in text.lower() for p in parts if len(p) > 3)
    assert 1 <= len(re.findall(r"[.!?](?:\s|$)", s["narrative"])) <= 3


# ------------------------------------------------------------------ claim inputs agree with the universe


@pytest.mark.parametrize("sid", ALL)
def test_claim_inputs_come_from_the_universe_and_data_codes(sid: str) -> None:
    s = SPECS[sid]
    c = s["claim"]
    assert c["patient_id"] in PATIENTS
    assert c["rendering_provider_id"] in {p["id"] for p in PROVIDERS["rendering_providers"]}
    assert s["payer_id"] in PAYERS
    procedures = codes.codes("hcpcs_l2") | codes.codes("zz_fictional")
    assert set(c["diagnoses"]) <= codes.codes("icd10cm")
    for ln in c["lines"]:
        assert ln["procedure_code"] in procedures
        assert Decimal(ln["charge"]) == Decimal(ln["units"]) * CHARGES[ln["procedure_code"]]
        assert max(ln["diagnosis_pointers"]) <= len(c["diagnoses"])
        assert date.fromisoformat(ln["service_date"]) <= date.fromisoformat(c["submitted_on"]) <= TODAY


@pytest.mark.parametrize("sid", ALL)
def test_member_id_belongs_to_the_patient_unless_the_scenario_is_a_bad_id_rejection(sid: str) -> None:
    s = SPECS[sid]
    known = {c["member_id"] for c in PATIENTS[s["claim"]["patient_id"]]["coverages"]}
    bad_format = any(PAYERS[s["payer_id"]]["rules"][i]["id"] in s["rules_expected"]
                     for i, r in enumerate(PAYERS[s["payer_id"]]["rules"]) if r["type"] == "frontend_member_id_format")
    assert s["claim"]["member_id"] in known or bad_format


# ------------------------------------------------------------------ expected rules match what the claim would trigger


def _fires(rule: dict, s: dict) -> bool:
    """Whether a payer rule would fire, read from the claim and universe. Mirrors SPEC §5 (independent of the simulator)."""
    c = s["claim"]
    lines = c["lines"]
    codes_on_claim = {ln["procedure_code"] for ln in lines}
    kind = rule["type"]
    if kind == "frontend_required_field":
        omit_name = {"member_id": "member_id", "diagnoses": "diagnoses", "patient.birth_date": "patient.birth_date",
                     "rendering_provider": "rendering_provider", "billing_provider.tax_id_like": "billing_provider.tax_id_like"}
        return omit_name[rule["field"]] in c.get("omit_fields", [])
    if kind == "frontend_member_id_format":
        return re.fullmatch(rule["pattern"], c["member_id"]) is None
    if kind == "coverage_window":
        cov = _cov(s)
        on = date.fromisoformat(lines[0]["service_date"])
        return cov is not None and not (cov["effective_from"] <= on and (cov.get("effective_to") is None or on <= cov["effective_to"]))
    if kind == "duplicate_window_days":
        for pid in c.get("prior_claims", []):
            p = SPECS[pid]
            same = {(ln["procedure_code"], ln["service_date"]) for ln in p["claim"]["lines"]} & \
                   {(ln["procedure_code"], ln["service_date"]) for ln in lines}
            gap = (date.fromisoformat(c["submitted_on"]) - date.fromisoformat(p["claim"]["submitted_on"])).days
            if same and 0 <= gap <= rule["days"]:
                return True
        return False
    if kind == "timely_filing_days":
        return _lag(s) > rule["days"]
    if kind == "cob_secondary":
        cov = _cov(s)
        return cov is not None and cov.get("is_primary", True) is False
    if kind == "prior_auth_required":
        return bool(codes_on_claim & set(rule["codes"])) and not c.get("prior_auth_ref")
    if kind == "non_covered_codes":
        return bool(codes_on_claim & set(rule["codes"]))
    if kind == "bundling_pairs":
        return any(p["primary"] in codes_on_claim and p["included"] in codes_on_claim for p in rule["pairs"])
    if kind == "requires_info":
        on = [ln for ln in lines if ln["procedure_code"] in rule["codes"]]
        need = rule["requires"]
        if need == "second_diagnosis":
            return bool(on) and len(c["diagnoses"]) < 2
        if need == "modifier":
            return any(not ln.get("modifiers") for ln in on)
        return bool(on) and not c.get("prior_auth_ref")
    return False


ADJUDICATION_DENIALS = {"coverage_window", "duplicate_window_days", "timely_filing_days", "cob_secondary",
                        "prior_auth_required", "non_covered_codes", "bundling_pairs", "requires_info"}
RULE_CLASS = {"coverage_window": "coverage_inactive", "duplicate_window_days": "duplicate_claim",
              "timely_filing_days": "timely_filing", "cob_secondary": "other_payer_primary",
              "prior_auth_required": "prior_auth_missing", "non_covered_codes": "non_covered_service",
              "bundling_pairs": "coding_bundling"}


def _rule_class(rule: dict) -> str:
    if rule["type"].startswith("frontend_"):
        return "frontend_rejection"
    if rule["type"] == "requires_info":
        return "prior_auth_missing" if rule["requires"] == "prior_auth_ref" else "missing_information"
    return RULE_CLASS[rule["type"]]


@pytest.mark.parametrize("sid", ALL)
def test_rules_expected_exist_and_are_exactly_the_denial_rules_the_claim_triggers(sid: str) -> None:
    s = SPECS[sid]
    rules = {r["id"]: r for r in PAYERS[s["payer_id"]]["rules"]}
    assert set(s["rules_expected"]) <= set(rules)
    expected = {i for i in s["rules_expected"] if rules[i]["type"].startswith("frontend_") or rules[i]["type"] in ADJUDICATION_DENIALS}
    triggered = {i for i, r in rules.items() if _fires(r, s)}
    assert expected == triggered, (sid, expected, triggered)


@pytest.mark.parametrize("sid", ALL)
def test_rules_expected_agree_with_the_label_class(sid: str) -> None:
    s = SPECS[sid]
    lab = _label(s)
    rules = {r["id"]: r for r in PAYERS[s["payer_id"]]["rules"]}
    exp = [rules[i] for i in s["rules_expected"]]
    if lab["root_cause"] == "trap_contractual_adjustment":
        assert {r["type"] for r in exp} == {"fee_schedule"}
        assert all(r["type"] != "cost_share" for r in rules.values()), "no PR share on this payer's paid claims"
    elif lab["root_cause"] == "trap_patient_responsibility":
        assert {r["type"] for r in exp} == {"fee_schedule", "cost_share"}
    elif lab["root_cause"] == "abstain":
        assert len({_rule_class(r) for r in exp}) >= 2
    else:
        assert {_rule_class(r) for r in exp} == {lab["root_cause"]}


# ------------------------------------------------------------------ class-specific consistency


@pytest.mark.parametrize("sid", ALL)
def test_frontend_rejections_cite_only_the_acknowledgment_and_others_cite_the_remit(sid: str) -> None:
    lab = _label(SPECS[sid])
    tools = {e.split(":")[0] for e in lab["evidence_expected"]}
    assert tools <= TOOLS
    if lab["root_cause"] == "frontend_rejection":
        assert "get_acknowledgment" in tools and "get_remit_claim" not in tools
    else:
        assert "get_remit_claim" in tools and "get_acknowledgment" not in tools
    # a duplicate cites its earlier claim; so does the one timely-filing appeal (S-021, Gate 2: its evidence is an
    # earlier timely submission). Nothing else needs find_prior_claims.
    cites_prior = lab["root_cause"] == "duplicate_claim" or (lab["root_cause"] == "timely_filing" and lab["route"] == "appeal")
    assert ("find_prior_claims" in tools) == cites_prior


@pytest.mark.parametrize("sid", ALL)
def test_only_frontend_rejections_omit_fields_or_use_a_malformed_member_id(sid: str) -> None:
    s = SPECS[sid]
    odd = bool(s["claim"].get("omit_fields")) or _cov(s) is None
    assert odd == (_label(s)["root_cause"] == "frontend_rejection")


def test_timely_filing_routes_are_valid_and_a_later_claim_never_gets_the_gentler_route() -> None:
    late: dict[str, list[int]] = {"appeal": [], "write_off": []}
    for s in SPECS.values():
        lab = _label(s)
        if lab["root_cause"] != "timely_filing":
            continue
        days = next(r["days"] for r in PAYERS[s["payer_id"]]["rules"] if r["type"] == "timely_filing_days")
        assert _lag(s) > days
        late[lab["route"]].append(_lag(s) - days)  # KeyError if the route is outside the class's allowed routes
    assert late["appeal"] and late["write_off"]
    assert max(late["appeal"]) < min(late["write_off"])


@pytest.mark.parametrize("sid", [k for k in ALL if SPECS[k]["label"]["root_cause"] != "timely_filing"])
def test_no_other_scenario_is_accidentally_late(sid: str) -> None:
    s = SPECS[sid]
    days = next(r["days"] for r in PAYERS[s["payer_id"]]["rules"] if r["type"] == "timely_filing_days")
    assert _lag(s) <= days


@pytest.mark.parametrize("sid", [k for k in ALL if SPECS[k]["label"]["root_cause"] == "duplicate_claim"])
def test_duplicates_point_at_an_earlier_clean_paid_claim_in_the_same_split(sid: str) -> None:
    s = SPECS[sid]
    assert s["claim"]["prior_claims"]
    for pid in s["claim"]["prior_claims"]:
        p = SPECS[pid]
        assert pid < sid
        assert p["split"] == s["split"] and p["payer_id"] == s["payer_id"]
        assert p["claim"]["patient_id"] == s["claim"]["patient_id"]
        assert _label(p)["root_cause"] in TRAPS, "the earlier claim was paid cleanly"
        assert date.fromisoformat(p["claim"]["submitted_on"]) < date.fromisoformat(s["claim"]["submitted_on"])


@pytest.mark.parametrize("sid", [k for k in ALL if SPECS[k]["label"]["root_cause"] == "coverage_inactive"])
def test_coverage_route_matches_whether_another_coverage_is_active(sid: str) -> None:
    s = SPECS[sid]
    on = date.fromisoformat(s["claim"]["lines"][0]["service_date"])
    others = [c for c in PATIENTS[s["claim"]["patient_id"]]["coverages"]
              if c["payer_id"] != s["payer_id"] and c["effective_from"] <= on and (c.get("effective_to") is None or on <= c["effective_to"])]
    assert _label(s)["route"] == ("bill_other_payer" if others else "investigate")


@pytest.mark.parametrize("sid", [k for k in ALL if SPECS[k]["label"]["root_cause"] == "other_payer_primary"])
def test_other_payer_scenarios_bill_a_patient_whose_other_coverage_is_primary(sid: str) -> None:
    s = SPECS[sid]
    covs = PATIENTS[s["claim"]["patient_id"]]["coverages"]
    billed = next(c for c in covs if c["payer_id"] == s["payer_id"])
    assert billed.get("is_primary", True) is False
    assert any(c.get("is_primary", True) and c["payer_id"] != s["payer_id"] for c in covs)


def test_a_pr_group_non_covered_scenario_exists_for_bill_patient() -> None:
    routes = {_label(s)["route"] for s in SPECS.values() if _label(s)["root_cause"] == "non_covered_service"}
    assert "bill_patient" in routes and "write_off" in routes


def test_the_label_card_states_the_limits_and_who_wrote_the_labels() -> None:
    text = (ROOT / "data" / "labels_card.md").read_text().lower()
    for phrase in ("labelled corpus", "limits", "non-biller", "synthetic", "not a biller", "judgement"):
        assert phrase in text, phrase
    assert "coder-authored" not in text and "biller-authored" not in text
    assert "/users/" not in text


def test_the_evidence_tools_exist_in_the_tool_contract() -> None:
    contract = (ROOT / "docs" / "TOOLS.md").read_text()
    assert all(f"`{t}`" in contract for t in TOOLS)
