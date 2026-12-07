"""E2.1 (#19): payer-rule loading, schema validation and the data/codes/ membership check.

Fixtures are small inline payers written to tmp_path; nothing here reads data/universe/ (lane:data).
Tests pin outcomes (loads / fails, and what the error names), never the wording of a message.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from triage import codes
from triage.sim import rules

ACK = {"status_category": "A6", "status_code": "21"}

PAYER: dict = {
    "payer_id": "SH-PLAN-A",
    "name": "SH Plan A",
    "plan_type": "commercial",
    "synthetic": True,
    "rules": [
        {"id": "A-01", "type": "frontend_required_field", "field": "rendering_provider", "emit": ACK},
        {"id": "A-02", "type": "frontend_member_id_format", "pattern": "SHA[0-9]{8}",
         "emit": {"status_category": "A7", "status_code": "164"}},
        {"id": "A-03", "type": "coverage_window",
         "emit_before": {"group": "CO", "carc": "26"}, "emit_after": {"group": "CO", "carc": "27"}},
        {"id": "A-04", "type": "prior_auth_required", "codes": ["ZZ020"], "emit": {"group": "CO", "carc": "197"}},
        {"id": "A-05", "type": "timely_filing_days", "days": 90, "emit": {"group": "CO", "carc": "29"}},
        {"id": "A-06", "type": "duplicate_window_days", "days": 30, "emit": {"group": "OA", "carc": "18"}},
        {"id": "A-07", "type": "non_covered_codes", "codes": ["G0447"],
         "emit": {"group": "PR", "carc": "96", "rarcs": ["N130"]}},
        {"id": "A-08", "type": "bundling_pairs", "pairs": [{"primary": "ZZ003", "included": "ZZ030"}],
         "emit": {"group": "CO", "carc": "97", "rarcs": ["M15"]}},
        {"id": "A-09", "type": "requires_info", "codes": ["ZZ011"], "requires": "modifier",
         "emit": {"group": "CO", "carc": "16", "rarcs": ["MA130"]}},
        {"id": "A-10", "type": "cob_secondary", "emit": {"group": "OA", "carc": "22"}},
        {"id": "A-11", "type": "fee_schedule", "allowed": {"ZZ003": "80.00"}, "emit": {"group": "CO", "carc": "45"}},
        {"id": "A-12", "type": "cost_share", "copay": "20.00", "emit_copay": {"group": "PR", "carc": "3"},
         "note": "Invented flat copay."},
    ],
}


def write(tmp_path: Path, payer: dict, name: str = "plan_a.yaml") -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(payer, sort_keys=False))
    return path


def payer_with(index: int, **changes: object) -> dict:
    """A copy of PAYER with keys of rule `index` replaced (value None removes the key)."""
    payer = copy.deepcopy(PAYER)
    for key, value in changes.items():
        if value is None:
            del payer["rules"][index][key]
        else:
            payer["rules"][index][key] = value
    return payer


def absent(code_set: str, candidates: list[str]) -> str:
    """A well-formed code that is not in data/codes/, whatever the frozen subset holds."""
    return next(c for c in candidates if codes.missing(code_set, [c]))


def failure(tmp_path: Path, payer: dict) -> str:
    path = write(tmp_path, payer)
    with pytest.raises(rules.RulesError) as excinfo:
        rules.load_payer(path)
    message = str(excinfo.value)
    assert path.name in message
    return message


# --- loading -----------------------------------------------------------------------------------------------

def test_valid_payer_loads_with_rules_in_file_order(tmp_path: Path) -> None:
    path = write(tmp_path, PAYER)
    payer = rules.load_payer(path)
    assert (payer.payer_id, payer.name, payer.plan_type) == ("SH-PLAN-A", "SH Plan A", "commercial")
    assert payer.source == path
    assert [r.id for r in payer.rules] == [r["id"] for r in PAYER["rules"]]
    assert [r.type for r in payer.rules] == [r["type"] for r in PAYER["rules"]]


def test_fixture_covers_every_rule_type_in_the_frozen_schema(tmp_path: Path) -> None:
    schema_types = set(rules.schema()["$defs"]["rule"]["properties"]["type"]["enum"])
    assert {r.type for r in rules.load_payer(write(tmp_path, PAYER)).rules} == schema_types


def test_rule_parameters_are_kept_and_read_only(tmp_path: Path) -> None:
    payer = rules.load_payer(write(tmp_path, PAYER))
    by_id = {r.id: r for r in payer.rules}
    assert by_id["A-05"].params["days"] == 90
    assert by_id["A-11"].params["allowed"] == {"ZZ003": "80.00"}  # money stays a string; the engine makes Decimals
    assert by_id["A-12"].note == "Invented flat copay."
    assert "id" not in by_id["A-05"].params and "type" not in by_id["A-05"].params
    with pytest.raises(TypeError):
        by_id["A-05"].params["days"] = 1  # type: ignore[index]


def test_every_code_a_loaded_rule_emits_exists_in_data_codes(tmp_path: Path) -> None:
    payer = rules.load_payer(write(tmp_path, PAYER))
    emitted = [pair for rule in payer.rules for pair in rules.emitted(rule.params)]
    assert {code_set for code_set, _ in emitted} == {
        "group", "carc", "rarc", "claim_status", "claim_status_category", "procedure"}
    for code_set, value in emitted:
        assert codes.missing(code_set, [value]) == (), (code_set, value)


# --- codes a rule emits must exist in data/codes/ -------------------------------------------------------------

UNKNOWN_CODE_CASES = [
    # (rule index, key to replace, builder taking the unknown code, code set, well-formed candidates)
    (4, "emit", lambda c: {"group": "CO", "carc": c}, "carc", ["15", "999", "998"]),
    (2, "emit_after", lambda c: {"group": "CO", "carc": c}, "carc", ["15", "999", "998"]),
    (11, "emit_copay", lambda c: {"group": "PR", "carc": c}, "carc", ["15", "999", "998"]),
    (6, "emit", lambda c: {"group": "PR", "carc": "96", "rarcs": ["N130", c]}, "rarc", ["N9999", "N9998"]),
    (0, "emit", lambda c: {"status_category": "A6", "status_code": c}, "claim_status", ["99999", "99998"]),
    (0, "emit", lambda c: {"status_category": c, "status_code": "21"}, "claim_status_category", ["Z9", "Z8"]),
    (3, "codes", lambda c: ["ZZ020", c], "procedure", ["ZZ999", "ZZ998"]),
    (6, "codes", lambda c: [c], "procedure", ["G9999", "G9998"]),
    (7, "pairs", lambda c: [{"primary": "ZZ003", "included": c}], "procedure", ["ZZ999", "ZZ998"]),
    (7, "pairs", lambda c: [{"primary": c, "included": "ZZ030"}], "procedure", ["ZZ999", "ZZ998"]),
    (10, "allowed", lambda c: {c: "80.00"}, "procedure", ["ZZ999", "ZZ998"]),
]


@pytest.mark.parametrize(("index", "key", "build", "code_set", "candidates"), UNKNOWN_CODE_CASES)
def test_code_outside_data_codes_is_refused_naming_file_rule_and_code(
    tmp_path: Path, index: int, key: str, build, code_set: str, candidates: list[str]
) -> None:
    bad = absent(code_set, candidates)
    message = failure(tmp_path, payer_with(index, **{key: build(bad)}))
    assert PAYER["rules"][index]["id"] in message
    assert bad in message


def test_frontend_rule_must_emit_a_rejection_category(tmp_path: Path) -> None:
    accepted = next(c for c, row in codes.load("claim_status")["categories"].items() if not row["rejection"])
    message = failure(tmp_path, payer_with(0, emit={"status_category": accepted, "status_code": "21"}))
    assert "A-01" in message and accepted in message


# --- schema violations ---------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("index", "changes"),
    [
        (4, {"days": None}),  # required parameter missing
        (4, {"days": 0}),  # below the schema minimum
        (4, {"surprise": 1}),  # unknown key
        (4, {"emit": {"group": "CO", "carc": 29}}),  # unquoted CARC parsed by YAML as an int
        (4, {"emit": {"group": "XX", "carc": "29"}}),  # not a group code
        (10, {"allowed": {"ZZ003": 80.0}}),  # money must be a two-decimal string, never a float
        (10, {"emit": {"group": "PR", "carc": "45"}}),  # fee-schedule write-off is contractual (CO) only
        (8, {"emit": {"group": "CO", "carc": "16"}}),  # requires_info must carry a RARC
        (0, {"field": "patient.name"}),  # not a field the simulator may test
        (9, {"type": "made_up_rule"}),  # unknown rule type
    ],
)
def test_schema_violation_is_refused_naming_file_and_rule(tmp_path: Path, index: int, changes: dict) -> None:
    assert PAYER["rules"][index]["id"] in failure(tmp_path, payer_with(index, **changes))


def test_missing_parameter_is_named_in_the_error(tmp_path: Path) -> None:
    assert "days" in failure(tmp_path, payer_with(4, days=None))


def test_rule_without_an_id_is_named_by_position(tmp_path: Path) -> None:
    assert "#3" in failure(tmp_path, payer_with(2, id=None))


@pytest.mark.parametrize("key", ["payer_id", "name", "plan_type", "synthetic", "rules"])
def test_missing_top_level_key_is_refused(tmp_path: Path, key: str) -> None:
    payer = copy.deepcopy(PAYER)
    del payer[key]
    assert key in failure(tmp_path, payer)


@pytest.mark.parametrize(
    "changes",
    [{"synthetic": False}, {"name": "A Real Payer"}, {"payer_id": "SH-PLAN-D"}, {"rules": []}],
)
def test_non_synthetic_or_unknown_payer_is_refused(tmp_path: Path, changes: dict) -> None:
    failure(tmp_path, {**copy.deepcopy(PAYER), **changes})


def test_every_problem_in_a_file_is_reported_at_once(tmp_path: Path) -> None:
    payer = payer_with(4, days=None)
    payer["rules"][5]["emit"] = {"group": "OA", "carc": absent("carc", ["15", "999"])}
    payer["rules"][9]["surprise"] = True
    message = failure(tmp_path, payer)
    assert all(rule_id in message for rule_id in ("A-05", "A-06", "A-10"))


# --- checks the schema cannot express ------------------------------------------------------------------------

def test_duplicate_rule_id_is_refused(tmp_path: Path) -> None:
    assert "A-01" in failure(tmp_path, payer_with(1, id="A-01"))


def test_member_id_pattern_must_compile(tmp_path: Path) -> None:
    assert "A-02" in failure(tmp_path, payer_with(1, pattern="SHA[0-9"))


# --- files ---------------------------------------------------------------------------------------------------

def test_unparseable_yaml_is_refused_naming_the_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.yaml"
    path.write_text("payer_id: [unclosed\n")
    with pytest.raises(rules.RulesError, match="broken.yaml"):
        rules.load_payer(path)


def test_file_that_is_not_a_mapping_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "list.yaml"
    path.write_text("- just\n- a list\n")
    with pytest.raises(rules.RulesError, match="list.yaml"):
        rules.load_payer(path)


def test_missing_file_is_refused_naming_the_file(tmp_path: Path) -> None:
    with pytest.raises(rules.RulesError, match="nowhere.yaml"):
        rules.load_payer(tmp_path / "nowhere.yaml")


def plan_b() -> dict:
    payer = copy.deepcopy(PAYER)
    payer.update(payer_id="SH-PLAN-B", name="SH Plan B", plan_type="medicaid_mco")
    for rule in payer["rules"]:
        rule["id"] = "B" + rule["id"][1:]
    return payer


def test_directory_loads_every_payer_keyed_by_payer_id(tmp_path: Path) -> None:
    write(tmp_path, plan_b(), "plan_b.yaml")
    write(tmp_path, PAYER, "plan_a.yaml")
    payers = rules.load_payers(tmp_path)
    assert list(payers) == ["SH-PLAN-A", "SH-PLAN-B"]
    assert payers["SH-PLAN-B"].rules[0].id == "B-01"


def test_directory_with_two_files_for_one_payer_is_refused_naming_both(tmp_path: Path) -> None:
    write(tmp_path, PAYER, "plan_a.yaml")
    write(tmp_path, PAYER, "plan_a_copy.yaml")
    with pytest.raises(rules.RulesError) as excinfo:
        rules.load_payers(tmp_path)
    assert "plan_a.yaml" in str(excinfo.value) and "plan_a_copy.yaml" in str(excinfo.value)


def test_directory_reports_problems_from_every_file(tmp_path: Path) -> None:
    write(tmp_path, payer_with(4, days=None), "plan_a.yaml")
    bad_b = plan_b()
    del bad_b["rules"][5]["emit"]
    write(tmp_path, bad_b, "plan_b.yaml")
    with pytest.raises(rules.RulesError) as excinfo:
        rules.load_payers(tmp_path)
    message = str(excinfo.value)
    assert all(part in message for part in ("plan_a.yaml", "A-05", "plan_b.yaml", "B-06"))


def test_directory_without_payer_files_is_refused(tmp_path: Path) -> None:
    with pytest.raises(rules.RulesError):
        rules.load_payers(tmp_path)


# --- codes.py ------------------------------------------------------------------------------------------------

def test_missing_returns_only_codes_outside_the_set_in_input_order() -> None:
    bad = absent("carc", ["15", "999"])
    assert codes.missing("carc", ["45", bad, "97"]) == (bad,)
    assert codes.missing("group", ["CO", "PR"]) == ()


def test_procedure_set_is_hcpcs_plus_fictional_codes() -> None:
    assert codes.codes("procedure") == codes.codes("hcpcs_l2") | codes.codes("zz_fictional")


def test_claim_status_categories_are_their_own_set() -> None:
    assert codes.codes("claim_status_category") == frozenset(codes.load("claim_status")["categories"])
    assert codes.rejection_categories() < codes.codes("claim_status_category")
    assert "A2" not in codes.rejection_categories()  # A2 = accepted (x12.org, data/codes/claim_status.yaml)


def test_unknown_code_set_is_an_error() -> None:
    with pytest.raises(KeyError):
        codes.missing("not_a_code_set", ["ZZ001"])
