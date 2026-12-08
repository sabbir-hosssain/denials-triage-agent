"""The frozen contracts agree with each other: JSON schemas, gates, code subsets, the mapping and the taxonomy."""

import json
import re
from pathlib import Path

import jsonschema
import pytest
import yaml

from triage import codes, schema

ROOT = Path(__file__).resolve().parents[1]
PAYER_SCHEMA = json.loads((ROOT / "config/payer_rules.schema.json").read_text())
LABEL_SCHEMA = json.loads((ROOT / "data/labels.schema.json").read_text())


@pytest.mark.parametrize("doc", [PAYER_SCHEMA, LABEL_SCHEMA])
def test_json_schemas_are_valid(doc: dict) -> None:
    jsonschema.Draft202012Validator.check_schema(doc)


def test_payer_schema_accepts_a_minimal_payer_and_rejects_unknown_rule_types() -> None:
    payer = {"payer_id": "SH-PLAN-A", "name": "SH Plan A", "plan_type": "commercial", "synthetic": True, "rules": [
        {"id": "A-01", "type": "frontend_required_field", "field": "rendering_provider",
         "emit": {"status_category": "A6", "status_code": "164"}},
        {"id": "A-02", "type": "prior_auth_required", "codes": ["ZZ020"], "emit": {"group": "CO", "carc": "197"}},
        {"id": "A-03", "type": "fee_schedule", "allowed": {"ZZ003": "96.00"}, "emit": {"group": "CO", "carc": "45"}},
        {"id": "A-04", "type": "cost_share", "coinsurance_rate": "0.20",
         "emit_coinsurance": {"group": "PR", "carc": "2"}},
    ]}
    jsonschema.validate(payer, PAYER_SCHEMA)
    bad = {**payer, "rules": [{"id": "A-09", "type": "random_denial", "emit": {"group": "CO", "carc": "45"}}]}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, PAYER_SCHEMA)
    fee_pr = {**payer, "rules": [{"id": "A-03", "type": "fee_schedule", "allowed": {"ZZ003": "96.00"},
                                  "emit": {"group": "PR", "carc": "45"}}]}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(fee_pr, PAYER_SCHEMA)


def test_label_schema_rejects_hand_entered_dollars() -> None:
    spec = {"scenario_id": "S-001", "split": "dev", "synthetic": True, "narrative": "A routine visit paid at contract.",
            "payer_id": "SH-PLAN-A",
            "claim": {"patient_id": "PT-0001", "member_id": "SHA100001", "submitted_on": "2026-03-03",
                      "diagnoses": ["I10"], "lines": [{"procedure_code": "ZZ003", "units": "1", "charge": "150.00",
                                                        "service_date": "2026-03-02"}]},
            "rules_expected": ["A-03"],
            "label": {"root_cause": "trap_contractual_adjustment", "route": "no_action", "is_ambiguous": False,
                      "evidence_expected": ["get_remit_claim:lines[0].adjustments[0].carc"],
                      "label_rationale": "Paid at the fee schedule; CO-45 only."}}
    jsonschema.validate(spec, LABEL_SCHEMA)
    with_dollars = {**spec, "label": {**spec["label"], "dollars_at_stake": "54.00"}}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(with_dollars, LABEL_SCHEMA)


def test_label_schema_enums_match_the_taxonomy() -> None:
    props = LABEL_SCHEMA["properties"]["label"]["properties"]
    assert set(props["root_cause"]["enum"]) == set(schema.TAXONOMY)
    assert set(props["route"]["enum"]) == set(schema.Route.__args__)


def test_gates_are_the_spec_hard_gates_and_signed_off_split() -> None:
    gates = yaml.safe_load((ROOT / "scoring/gates.yaml").read_text())
    assert gates["hard"] == {"grounding_pass_rate_min": 1.0, "action_tools_max": 0, "trap_false_positive_max": 0,
                             "beats_baseline": {"root_cause_top1": "at_least",
                                                "dollar_weighted_route_accuracy": "strictly_above"},
                             "replay_deterministic": True, "oracle_pass_rate_min": 1.0, "balancing_failures_max": 0}
    corpus = gates["corpus"]
    assert (corpus["scenarios"], corpus["dev"], corpus["test"]) == (40, 26, 14)
    non_trap = len([k for k in schema.TAXONOMY if k != "abstain" and not k.startswith("trap_")])
    assert corpus["test"] >= non_trap * corpus["min_test_per_class"] + 2 * corpus["min_test_per_trap"] + 1


def test_code_subsets_have_the_proposed_sizes_and_shapes() -> None:
    assert len(codes.codes("carc")) == 31 and len(codes.codes("rarc")) == 18
    assert codes.codes("group") == {"CO", "PR", "OA", "PI"}
    assert "15" not in codes.codes("carc")  # deactivated (x12.org, checked 30 Nov 2026)
    for code in codes.codes("carc"):
        assert re.fullmatch(r"[0-9]{1,3}|[A-Z][0-9]{1,2}", code)
    for code in codes.codes("rarc"):
        assert re.fullmatch(r"(M|MA|N)[0-9]{1,4}", code)
    for code in codes.codes("hcpcs_l2") | codes.codes("zz_fictional"):
        schema.ServiceLine(line_no=1, procedure_code=code, units=1, charge="1.00", service_date="2026-01-01")


def test_every_mapping_row_uses_subset_codes_and_a_real_class() -> None:
    m = codes.mapping()
    assert m["frontend"]["root_cause"] == "frontend_rejection"
    categories = codes.load("claim_status")["categories"]
    assert {c for c, v in categories.items() if v["rejection"]} == set(m["frontend"]["rejection_categories"])
    keys = set()
    for row in m["rows"]:
        assert row["group"] in codes.codes("group")
        assert row["carc"] in codes.codes("carc"), row
        assert row.get("rarc") is None or row["rarc"] in codes.codes("rarc"), row
        assert row["root_cause"] in schema.TAXONOMY and row["root_cause"] != "abstain"
        key = (row["group"], row["carc"], row.get("rarc"))
        assert key not in keys, f"duplicate mapping row {key}"
        keys.add(key)


def test_every_class_except_abstain_and_frontend_is_reachable_from_an_835_code() -> None:
    mapped = {row["root_cause"] for row in codes.mapping()["rows"]}
    assert mapped == set(schema.TAXONOMY) - {"abstain", "frontend_rejection"}


def test_every_carc_and_rarc_in_the_subset_is_used_somewhere() -> None:
    m = codes.mapping()
    assert {row["carc"] for row in m["rows"]} == codes.codes("carc")
    used_rarcs = {row["rarc"] for row in m["rows"] if row.get("rarc")}
    assert used_rarcs <= codes.codes("rarc")


def test_x12_subset_names_only_supported_versions() -> None:
    text = (ROOT / "docs/X12_SUBSET.md").read_text()
    for version in ("005010X222A1", "005010X214", "005010X221A1"):
        assert version in text
    assert "ISA15 `T`" in text


def test_no_cpt_shaped_procedure_code_in_contracts() -> None:
    """D10: no CPT. Five-digit numeric codes may appear only as non-procedure values (dates, IDs) in docs.
    Gate 1b: CPT modifiers are out too; the two-digit numeric telehealth modifier must not reappear in tests or code."""
    for path in [*ROOT.glob("tests/**/*.py"), *ROOT.glob("src/**/*.py")]:
        assert not re.search(r"HC:[A-Z0-9]{5}:95\b|\(\"95\",\)", path.read_text()), path
    paths = [*ROOT.glob("data/codes/*.yaml"), *ROOT.glob("docs/*.md"), ROOT / "CLAUDE.md", ROOT / "README.md"]
    for path in paths:
        assert not re.search(r"HC:\d{5}\b|procedure_code[\"']?:\s*[\"']?\d{5}\b", path.read_text()), path


def test_non_denial_adjustments_equal_the_trap_rows_of_the_mapping() -> None:
    """Gate 1b: the zero-pay rule in schema.py and the trap rows in mapping.yaml must not drift apart."""
    traps = {(r["group"], r["carc"]) for r in codes.mapping()["rows"] if r["root_cause"].startswith("trap_")}
    assert traps == set(schema.NON_DENIAL_ADJUSTMENTS)


def test_front_end_omissions_keep_the_837p_structurally_valid() -> None:
    """Gate 1b (#50): only situational fields the oracle still parses without may be omitted."""
    allowed = {"rendering_provider", "billing_provider.npi_like", "patient.birth_date"}
    omit = LABEL_SCHEMA["properties"]["claim"]["properties"]["omit_fields"]["items"]["enum"]
    rule = next(o for o in PAYER_SCHEMA["$defs"]["rule"]["oneOf"]
                if o["properties"]["type"].get("const") == "frontend_required_field")
    assert set(omit) == allowed == set(rule["properties"]["field"]["enum"])
