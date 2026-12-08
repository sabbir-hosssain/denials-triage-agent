"""The read-only tools behind `run_tool` (docs/TOOLS.md; story #29).

Expected values come from the corpus files and the universe, read here independently of the tools, so a test still
holds after the data or a tool's internals change. `get_claim` and `find_prior_claims` follow the Gate 2b rulings
(decisions/gate-2b.md; docs/TOOLS.md §3, §7 and convention 7).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml
from jsonschema import Draft202012Validator

from triage.schema import (
    NON_DENIAL_ADJUSTMENTS,
    Acknowledgment,
    Claim,
    ClaimAdjudication,
    Coverage,
    RootCause,
    ToolCallRecord,
)
from triage.tools import TOOL_NAMES, corpus, run_tool, tool_definitions

ROOT = Path(__file__).resolve().parents[2]
X12 = ROOT / "data" / "x12"
UNIVERSE = ROOT / "data" / "universe"
CODES = ROOT / "data" / "codes"

CONTRACT_TOOLS = (
    "get_remit_claim", "get_acknowledgment", "get_claim", "lookup_code", "get_payer_rules", "get_coverage",
    "find_prior_claims", "compute_dollars_at_stake",
)  # fmt: skip
ERROR_CODES = {"INVALID_INPUT", "NOT_FOUND", "NOT_APPLICABLE"}
BASES = {
    "835: sum of denial adjustments",
    "835: charge - paid (no denial adjustment)",
    "277CA rejected: total_charge",
}
MONEY = re.compile(r"[0-9]+\.[0-9]{2}")

SCENARIOS = sorted(p.name for p in X12.iterdir() if p.is_dir())
WITH_835 = [s for s in SCENARIOS if (X12 / s / "835.edi").exists()]
WITHOUT_835 = [s for s in SCENARIOS if s not in WITH_835]
META = {s: json.loads((X12 / s / "meta.json").read_text()) for s in SCENARIOS}  # tests may read it; tools never do
ACK_FILES = {s: json.loads((X12 / s / "277ca.json").read_text()) for s in SCENARIOS}
PATIENTS = yaml.safe_load((UNIVERSE / "patients.yaml").read_text())["patients"]
MEMBERS = {c["member_id"]: p for p in PATIENTS for c in p["coverages"]}
PAYER_FILES = {
    data["payer_id"]: data
    for data in (yaml.safe_load(p.read_text()) for p in sorted((UNIVERSE / "payers").glob("*.yaml")))
}
RULE_TYPES = json.loads((ROOT / "config" / "payer_rules.schema.json").read_text())["$defs"]["rule"]["properties"][
    "type"
]["enum"]
CODE_FILES = {p.stem: yaml.safe_load(p.read_text()) for p in sorted(CODES.glob("*.yaml")) if p.stem != "mapping"}


def _code_cases() -> list[tuple[str, str, str]]:
    """(code_set as the tool names it, code, gist as the file gives it) for every code in data/codes/."""
    cases = []
    for name, data in CODE_FILES.items():
        code_set = "hcpcs_l2" if name == "zz_fictional" else name
        tables = [data["codes"]] + ([data["categories"]] if name == "claim_status" else [])
        for table in tables:
            for code, row in table.items():
                cases.append((code_set, str(code), row if isinstance(row, str) else row["gist"]))
    return cases


CODE_CASES = _code_cases()
COVERAGE_DATES = ("2024-01-01", "2026-02-28", "2026-03-01", "2026-05-31", "2026-06-01", "2026-06-30", "2026-12-08")
CLAIM_FILES = {s: json.loads((X12 / s / "claim.json").read_text()) for s in SCENARIOS}
PRIOR_SUBMISSIONS = yaml.safe_load((UNIVERSE / "prior_submissions.yaml").read_text())["prior_submissions"]
PARTIES = ("patient", "billing_provider", "rendering_provider")
WINDOWS = (0, 1, 30, 180, 365)
PRIOR_KEYS = {"claim_id", "submitted_on", "service_dates", "procedure_codes", "total_charge", "status"}
PRIOR_EVIDENCE = [s for s in SCENARIOS
                  if any(e.startswith("find_prior_claims:") for e in META[s]["label"]["evidence_expected"])]  # fmt: skip


def all_calls() -> list[tuple[str, dict[str, Any]]]:
    """A valid call of every registered tool over the whole corpus and universe (also used by test_read_only.py)."""
    calls: list[tuple[str, dict[str, Any]]] = []
    for sid in SCENARIOS:
        if sid in WITH_835:  # without an 835 the contract answer is NOT_FOUND, which has its own test
            calls.append(("get_remit_claim", {"scenario_id": sid}))
        for tool in ("get_acknowledgment", "compute_dollars_at_stake"):
            calls.append((tool, {"scenario_id": sid}))
        claim = CLAIM_FILES[sid]
        calls.append(("get_claim", {"claim_id": claim["claim_id"]}))
        for window in WINDOWS:
            calls.append(("find_prior_claims", {
                "scenario_id": sid, "patient_id": claim["patient"]["id"],
                "service_date": claim["lines"][0]["service_date"], "window_days": window}))  # fmt: skip
    for code_set, code, _ in CODE_CASES:
        calls.append(("lookup_code", {"code_set": code_set, "code": code}))
    for payer_id in PAYER_FILES:
        for rule_type in (None, *RULE_TYPES):
            calls.append(("get_payer_rules", {"payer_id": payer_id, "rule_type": rule_type}))
    for member_id in MEMBERS:
        for on_date in COVERAGE_DATES:
            calls.append(("get_coverage", {"member_id": member_id, "on_date": on_date}))
    return [call for call in calls if call[0] in TOOL_NAMES]


def call(tool: str, **tool_input: Any) -> Any:
    record = run_tool(tool, tool_input, 1)
    assert not record.is_error, record.output
    return record.output


def error(tool: str, tool_input: Any, code: str) -> None:
    record = run_tool(tool, tool_input, 1)
    assert record.is_error, record.output
    assert set(record.output) == {"error"} and set(record.output["error"]) == {"code", "message"}
    assert record.output["error"]["code"] == code, record.output
    assert isinstance(record.output["error"]["message"], str) and record.output["error"]["message"]


def resolve(value: Any, path: str) -> Any:
    """Follow an evidence path such as `lines[0].adjustments[0].carc`; a missing step raises."""
    for name, index in re.findall(r"([a-z_]+)|\[([0-9]+)\]", path):
        value = value[name] if name else value[int(index)]
    return value


def keys_in(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_in(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_in(v)}
    return set()


# ---------------------------------------------------------------- dispatcher and error conventions


def test_the_corpus_under_test_is_the_generated_one() -> None:
    assert len(SCENARIOS) == 40 and WITH_835 and WITHOUT_835


def test_exactly_the_eight_contract_tools_are_registered_in_contract_order() -> None:
    assert TOOL_NAMES == CONTRACT_TOOLS


@pytest.mark.parametrize("tool", CONTRACT_TOOLS)
def test_every_contract_tool_answers_a_valid_call_with_data(tool: str) -> None:
    """Registered is not enough: each tool has at least one call over the corpus that returns a result."""
    answers = [run_tool(t, i, 1) for t, i in all_calls() if t == tool][:5]
    assert answers and not any(record.is_error for record in answers)


@pytest.mark.parametrize("tool", ["resubmit_claim", "write_off", "", "GET_REMIT_CLAIM"])
def test_an_unknown_tool_is_an_error_output_not_an_exception(tool: str) -> None:
    error(tool, {"scenario_id": "S-001"}, "INVALID_INPUT")


@pytest.mark.parametrize(("call_no", "expected"), [(1, "tc-001"), (42, "tc-042"), (999, "tc-999")])
def test_run_tool_assigns_the_tool_call_id_and_returns_a_record(call_no: int, expected: str) -> None:
    tool_input = {"scenario_id": WITH_835[0]}
    record = run_tool("get_remit_claim", tool_input, call_no)
    assert isinstance(record, ToolCallRecord)
    assert (record.tool_call_id, record.tool, record.input, record.is_error) == (
        expected, "get_remit_claim", tool_input, False)  # fmt: skip
    assert record.input is not tool_input


@pytest.mark.parametrize("call_no", [0, -1, 1000, True, "1", 1.0, None])
def test_a_call_number_outside_1_to_999_is_a_programming_error(call_no: Any) -> None:
    with pytest.raises(ValueError):
        run_tool("get_remit_claim", {"scenario_id": "S-001"}, call_no)


def test_an_error_record_still_carries_its_call_id_tool_and_input() -> None:
    record = run_tool("get_remit_claim", {"scenario_id": "S-999"}, 7)
    assert (record.tool_call_id, record.tool, record.input, record.is_error) == (
        "tc-007", "get_remit_claim", {"scenario_id": "S-999"}, True)  # fmt: skip


def _prior(**changed: Any) -> dict[str, Any]:
    """A valid `find_prior_claims` input (S-021's own patient and service date) with some values replaced."""
    claim = CLAIM_FILES["S-021"]
    valid = {"scenario_id": "S-021", "patient_id": claim["patient"]["id"],
             "service_date": claim["lines"][0]["service_date"], "window_days": 30}  # fmt: skip
    return {**valid, **changed}


INVALID_INPUTS = [
    ("get_remit_claim", {}),
    ("get_remit_claim", {"scenario_id": "S-001", "extra": 1}),
    ("get_remit_claim", {"scenario_id": 1}),
    ("get_remit_claim", {"scenario_id": None}),
    ("get_remit_claim", {"scenario_id": "S-1"}),
    ("get_remit_claim", {"scenario_id": "s-001"}),
    ("get_remit_claim", {"scenario_id": "S-001 "}),
    ("get_remit_claim", {"scenario_id": "../x12/S-001"}),
    ("get_remit_claim", {"scenario_id": "S-001/../S-002"}),
    ("get_remit_claim", "S-001"),
    ("get_remit_claim", None),
    ("get_remit_claim", ["S-001"]),
    ("get_acknowledgment", {"scenario": "S-001"}),
    ("get_acknowledgment", {"scenario_id": "S-0001"}),
    ("compute_dollars_at_stake", {"scenario_id": ""}),
    ("lookup_code", {"code_set": "carc"}),
    ("lookup_code", {"code_set": "mapping", "code": "45"}),
    ("lookup_code", {"code_set": "zz_fictional", "code": "ZZ001"}),
    ("lookup_code", {"code_set": "cpt", "code": "ZZ001"}),
    ("lookup_code", {"code_set": "CARC", "code": "45"}),
    ("lookup_code", {"code_set": "carc", "code": 45}),
    ("lookup_code", {"code_set": "carc", "code": ""}),
    ("get_payer_rules", {"payer_id": "SH-PLAN-A"}),
    ("get_payer_rules", {"payer_id": "SH-PLAN-A", "rule_type": "no_such_type"}),
    ("get_payer_rules", {"payer_id": "SH-PLAN-A", "rule_type": 3}),
    ("get_payer_rules", {"payer_id": None, "rule_type": None}),
    ("get_coverage", {"member_id": "A100000001"}),
    ("get_coverage", {"member_id": "A100000001", "on_date": "2026-13-01"}),
    ("get_coverage", {"member_id": "A100000001", "on_date": "2026-02-30"}),
    ("get_coverage", {"member_id": "A100000001", "on_date": "20260101"}),
    ("get_coverage", {"member_id": "A100000001", "on_date": "2026-1-1"}),
    ("get_coverage", {"member_id": "A100000001", "on_date": "2026-01-01T00:00:00"}),
    ("get_coverage", {"member_id": "A100000001", "on_date": None}),
    ("get_coverage", {"member_id": "", "on_date": "2026-01-01"}),
    ("get_claim", {}),
    ("get_claim", {"scenario_id": "S-001"}),
    ("get_claim", {"claim_id": "TH-0001", "scenario_id": "S-001"}),
    ("get_claim", {"claim_id": ""}),
    ("get_claim", {"claim_id": None}),
    ("get_claim", {"claim_id": 1}),
    ("get_claim", {"claim_id": "th-0001"}),
    ("get_claim", {"claim_id": "TH-0001 "}),
    ("get_claim", {"claim_id": "../S-001/claim"}),
    ("get_claim", {"claim_id": "TH-000000000000000001"}),  # 21 characters; a claim ID has at most 20
    ("find_prior_claims", {"patient_id": "PT-0002", "service_date": "2026-01-12", "window_days": 3}),  # pre-Gate 2b
    ("find_prior_claims", _prior(scenario_id="S-21")),
    ("find_prior_claims", _prior(scenario_id="../S-021")),
    ("find_prior_claims", _prior(patient_id="")),
    ("find_prior_claims", _prior(patient_id="PT-2")),
    ("find_prior_claims", _prior(patient_id="pt-0002")),
    ("find_prior_claims", _prior(patient_id="A100000002")),
    ("find_prior_claims", _prior(service_date="2026-02-30")),
    ("find_prior_claims", _prior(service_date="20260112")),
    ("find_prior_claims", _prior(service_date=None)),
    ("find_prior_claims", _prior(window_days=-1)),
    ("find_prior_claims", _prior(window_days=366)),
    ("find_prior_claims", _prior(window_days="30")),
    ("find_prior_claims", _prior(window_days=30.0)),
    ("find_prior_claims", _prior(window_days=True)),
    ("find_prior_claims", _prior(window_days=None)),
    ("find_prior_claims", {**_prior(), "claim_id": "TH-0021"}),
]


@pytest.mark.parametrize(("tool", "tool_input"), INVALID_INPUTS, ids=lambda v: v if isinstance(v, str) else None)
def test_a_malformed_input_is_invalid_input(tool: str, tool_input: Any) -> None:
    error(tool, tool_input, "INVALID_INPUT")


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("get_remit_claim", {"scenario_id": "S-999"}),
        ("get_acknowledgment", {"scenario_id": "S-999"}),
        ("compute_dollars_at_stake", {"scenario_id": "S-000"}),
        ("lookup_code", {"code_set": "carc", "code": "999"}),
        ("lookup_code", {"code_set": "hcpcs_l2", "code": "99213"}),
        ("lookup_code", {"code_set": "icd10cm", "code": "45"}),
        ("get_payer_rules", {"payer_id": "SH-PLAN-Z", "rule_type": None}),
        ("get_coverage", {"member_id": "X100000001", "on_date": "2026-03-10"}),
        ("get_claim", {"claim_id": "TH-9999"}),
        ("get_claim", {"claim_id": "S-001"}),  # a scenario ID is not a claim ID
        ("find_prior_claims", _prior(scenario_id="S-999")),
        ("find_prior_claims", _prior(patient_id="PT-9999")),
    ],
)
def test_something_that_does_not_exist_is_not_found(tool: str, tool_input: dict) -> None:
    error(tool, tool_input, "NOT_FOUND")


def test_every_call_returns_json_and_the_same_bytes_twice() -> None:
    """Convention 3: same inputs, same bytes out, also after the caches are dropped."""
    def dump() -> list[str]:
        return [json.dumps(run_tool(t, i, 1).model_dump(mode="json"), sort_keys=False) for t, i in all_calls()]

    first = dump()
    corpus.clear_caches()
    assert dump() == first and len(first) == len(all_calls()) > 100


def test_every_valid_call_succeeds_and_no_tool_mutates_its_input() -> None:
    for tool, tool_input in all_calls():
        before = json.dumps(tool_input)
        record = run_tool(tool, tool_input, 1)
        assert not record.is_error, (tool, tool_input, record.output)
        assert json.dumps(tool_input) == before
        assert not (isinstance(record.output, dict) and "error" in record.output)


def test_a_caller_cannot_change_a_later_result_by_editing_an_output() -> None:
    first = call("get_payer_rules", payer_id="SH-PLAN-A", rule_type=None)
    expected = json.dumps(first)
    first["rules"].clear()
    first["payer_id"] = "tampered"
    assert json.dumps(call("get_payer_rules", payer_id="SH-PLAN-A", rule_type=None)) == expected


# ---------------------------------------------------------------- 1. get_remit_claim


@pytest.mark.parametrize("sid", WITH_835)
def test_get_remit_claim_returns_the_canonical_claim_adjudication(sid: str) -> None:
    output = call("get_remit_claim", scenario_id=sid)
    claim = ClaimAdjudication.model_validate(output)
    assert output == claim.model_dump(mode="json")  # convention 5: money as strings, dates as ISO strings
    assert MONEY.fullmatch(output["charge"]) and MONEY.fullmatch(output["paid"])
    assert output["claim_id"] == ACK_FILES[sid]["claim_id"] and output["charge"] == ACK_FILES[sid]["total_charge"]
    assert output["payer_claim_ref"] == ACK_FILES[sid]["payer_claim_ref"]
    assert MEMBERS[output["member_id"]]["id"] == output["patient_id"]  # the patient lookup, as the generator built it


@pytest.mark.parametrize("sid", WITH_835)
def test_get_remit_claim_output_balances_by_arithmetic(sid: str) -> None:
    """Invariant 6, checked on the tool output itself, not by trusting the validators."""
    output = call("get_remit_claim", scenario_id=sid)
    total = sum((Decimal(a["amount"]) for a in output["claim_adjustments"]), Decimal(0))
    for line in output["lines"]:
        line_total = sum((Decimal(a["amount"]) for a in line["adjustments"]), Decimal(0))
        assert Decimal(line["charge"]) - Decimal(line["paid"]) == line_total
        total += line_total
    assert Decimal(output["charge"]) - Decimal(output["paid"]) == total


@pytest.mark.parametrize("sid", WITHOUT_835)
def test_get_remit_claim_is_not_found_when_the_scenario_has_no_835(sid: str) -> None:
    error("get_remit_claim", {"scenario_id": sid}, "NOT_FOUND")


REMIT_EVIDENCE = [
    (s, e.split(":", 1)[1]) for s in SCENARIOS for e in META[s]["label"]["evidence_expected"]
    if e.startswith("get_remit_claim:")
]  # fmt: skip


@pytest.mark.parametrize(("sid", "path"), REMIT_EVIDENCE)
def test_every_get_remit_claim_evidence_path_resolves_in_the_tool_output(sid: str, path: str) -> None:
    resolve(call("get_remit_claim", scenario_id=sid), path)


# ---------------------------------------------------------------- 2. get_acknowledgment


@pytest.mark.parametrize("sid", SCENARIOS)
def test_get_acknowledgment_returns_the_sidecar_as_a_canonical_acknowledgment(sid: str) -> None:
    output = call("get_acknowledgment", scenario_id=sid)
    assert output == ACK_FILES[sid] == Acknowledgment.model_validate(output).model_dump(mode="json")
    assert output["accepted"] == (sid in WITH_835)
    for entry in META[sid]["label"]["evidence_expected"]:
        if entry.startswith("get_acknowledgment:"):
            resolve(output, entry.split(":", 1)[1])


@pytest.fixture
def partial_corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A corpus folder the generator never writes: S-001 has no 277ca.json, S-002 an accepted one and no 835."""
    (tmp_path / "S-001").mkdir()
    (tmp_path / "S-002").mkdir()
    accepted = next(s for s in SCENARIOS if ACK_FILES[s]["accepted"])
    (tmp_path / "S-002" / "277ca.json").write_text((X12 / accepted / "277ca.json").read_text())
    monkeypatch.setattr(corpus, "X12_DIR", tmp_path)
    corpus.clear_caches()
    yield tmp_path
    monkeypatch.undo()
    corpus.clear_caches()


def test_get_acknowledgment_says_null_when_none_was_issued(partial_corpus: Path) -> None:
    assert call("get_acknowledgment", scenario_id="S-001") == {"acknowledgment": None}


# ---------------------------------------------------------------- 3. get_claim


def _without_names(claim: dict[str, Any]) -> dict[str, Any]:
    """The claim file's content with the three party names taken out, built here and not by the tool."""
    expected = json.loads(json.dumps(claim))
    for party in PARTIES:
        if expected[party] is not None:
            del expected[party]["name"]
    return expected


def test_the_claim_files_carry_party_names_and_one_claim_has_no_rendering_provider() -> None:
    """What `get_claim` has to remove is really there, and the null rendering provider is exercised."""
    assert all(claim["patient"]["name"] and claim["billing_provider"]["name"] for claim in CLAIM_FILES.values())
    assert sum(claim["rendering_provider"] is None for claim in CLAIM_FILES.values()) >= 1
    assert sum(bool((claim["rendering_provider"] or {}).get("name")) for claim in CLAIM_FILES.values()) >= 30
    assert len({claim["claim_id"] for claim in CLAIM_FILES.values()}) == len(CLAIM_FILES)


@pytest.mark.parametrize("sid", SCENARIOS)
def test_get_claim_returns_the_submitted_claim_without_party_names(sid: str) -> None:
    on_file = CLAIM_FILES[sid]
    output = call("get_claim", claim_id=on_file["claim_id"])
    assert output == _without_names(on_file)
    for party in PARTIES:
        if on_file[party] is None:
            assert output[party] is None
        else:
            assert "name" not in output[party] and output[party]["id"] == on_file[party]["id"]
    assert output["patient"]["id"].startswith("PT-")  # TOOLS §3: patient.id kept
    assert "name" not in keys_in(output)
    restored = json.loads(json.dumps(output))  # with the names put back it is the canonical Claim, nothing else lost
    for party in PARTIES:
        if restored[party] is not None:
            restored[party]["name"] = on_file[party]["name"]
    assert Claim.model_validate(restored).model_dump(mode="json") == on_file


@pytest.mark.parametrize("sid", SCENARIOS)
def test_get_claim_output_carries_no_name_from_the_claim_file(sid: str) -> None:
    """Invariant 4 on the one tool whose source holds names in clear: none of them, whole or in part, comes out."""
    on_file = CLAIM_FILES[sid]
    names = [on_file[party]["name"] for party in PARTIES if on_file[party] is not None]
    parts = {part for name in names for part in name.replace("-", " ").split() if len(part) >= 4}
    text = json.dumps(run_tool("get_claim", {"claim_id": on_file["claim_id"]}, 1).model_dump(mode="json")).lower()
    assert not [name for name in {*names, *parts} if name.lower() in text]


GET_CLAIM_EVIDENCE = [
    (s, e.split(":", 1)[1]) for s in SCENARIOS for e in META[s]["label"]["evidence_expected"]
    if e.startswith("get_claim:")
]  # fmt: skip


@pytest.mark.parametrize(("sid", "path"), GET_CLAIM_EVIDENCE)
def test_every_get_claim_evidence_path_resolves_in_the_tool_output(sid: str, path: str) -> None:
    assert len(GET_CLAIM_EVIDENCE) > 10
    resolve(call("get_claim", claim_id=CLAIM_FILES[sid]["claim_id"]), path)


@pytest.mark.parametrize("sid", SCENARIOS)
def test_get_claim_is_reachable_from_what_a_run_already_holds(sid: str) -> None:
    """A run starts with a scenario ID; the claim ID it needs is on the acknowledgment (and on the remit)."""
    ack = call("get_acknowledgment", scenario_id=sid)
    claim = call("get_claim", claim_id=ack["claim_id"])
    assert claim["total_charge"] == ack["total_charge"]
    if sid in WITH_835:
        remit = call("get_remit_claim", scenario_id=sid)
        assert (claim["claim_id"], claim["patient"]["id"]) == (remit["claim_id"], remit["patient_id"])


def test_get_claim_has_no_claim_object_for_an_earlier_submission_outside_the_corpus() -> None:
    """Only the 40 scenario claims have a claim file; an earlier submission is listed by `find_prior_claims` only."""
    assert PRIOR_SUBMISSIONS
    for prior in PRIOR_SUBMISSIONS:
        error("get_claim", {"claim_id": prior["claim_id"]}, "NOT_FOUND")


# ---------------------------------------------------------------- 4. lookup_code


@pytest.mark.parametrize(("code_set", "code", "gist"), CODE_CASES)
def test_lookup_code_returns_our_gist_for_every_code_in_the_subset(code_set: str, code: str, gist: str) -> None:
    output = call("lookup_code", code_set=code_set, code=code)
    assert set(output) == {"code_set", "code", "gist", "source"}
    assert (output["code_set"], output["code"], output["gist"]) == (code_set, code, gist)
    assert isinstance(output["source"], str) and output["source"]
    if not code.startswith("ZZ"):
        assert output["source"].startswith("https://")


def test_lookup_code_covers_every_code_set_of_the_contract() -> None:
    assert {c[0] for c in CODE_CASES} == {"carc", "rarc", "group", "claim_status", "hcpcs_l2", "icd10cm"}
    assert any(c[1].startswith("ZZ") for c in CODE_CASES if c[0] == "hcpcs_l2")
    assert {"A6", "562"} <= {c[1] for c in CODE_CASES if c[0] == "claim_status"}


def test_lookup_code_never_returns_the_root_cause_mapping() -> None:
    classes = set(get_args(RootCause))
    for code_set, code, _ in CODE_CASES:
        text = json.dumps(call("lookup_code", code_set=code_set, code=code))
        assert not [c for c in classes if c in text], (code_set, code)


# ---------------------------------------------------------------- 5. get_payer_rules


@pytest.mark.parametrize("payer_id", sorted(PAYER_FILES))
def test_get_payer_rules_returns_the_payers_rules_as_written(payer_id: str) -> None:
    output = call("get_payer_rules", payer_id=payer_id, rule_type=None)
    assert set(output) == {"payer_id", "rules"} and output["payer_id"] == payer_id
    assert output["rules"] == PAYER_FILES[payer_id]["rules"]  # same rules, same order
    Draft202012Validator(json.loads((ROOT / "config" / "payer_rules.schema.json").read_text())).validate(
        {**{k: PAYER_FILES[payer_id][k] for k in ("payer_id", "name", "plan_type", "synthetic")}, **output}
    )


@pytest.mark.parametrize("payer_id", sorted(PAYER_FILES))
@pytest.mark.parametrize("rule_type", RULE_TYPES)
def test_get_payer_rules_filters_by_rule_type(payer_id: str, rule_type: str) -> None:
    output = call("get_payer_rules", payer_id=payer_id, rule_type=rule_type)
    assert output["rules"] == [r for r in PAYER_FILES[payer_id]["rules"] if r["type"] == rule_type]


def test_some_payer_has_no_rule_of_some_type_so_the_empty_list_is_exercised() -> None:
    assert any(not [r for r in data["rules"] if r["type"] == t] for data in PAYER_FILES.values() for t in RULE_TYPES)


# ---------------------------------------------------------------- 6. get_coverage


def _expected_coverage(member_id: str, on: date) -> tuple[list[Coverage], list[Coverage]]:
    records = [Coverage.model_validate(c) for c in MEMBERS[member_id]["coverages"]]
    active = [c for c in records if c.effective_from <= on and (c.effective_to is None or on <= c.effective_to)]
    return active, records


def _edge_dates(member_id: str) -> list[date]:
    days = {date(2026, 6, 15)}
    for c in MEMBERS[member_id]["coverages"]:
        for edge in (c["effective_from"], c.get("effective_to")):
            if edge is not None:
                days |= {edge - timedelta(days=1), edge, edge + timedelta(days=1)}
    return sorted(days)


@pytest.mark.parametrize("member_id", sorted(MEMBERS))
def test_get_coverage_lists_every_record_of_the_member_and_the_active_ones(member_id: str) -> None:
    for on in _edge_dates(member_id):
        output = call("get_coverage", member_id=member_id, on_date=on.isoformat())
        assert set(output) == {"member_id", "on_date", "active", "all"}
        assert (output["member_id"], output["on_date"]) == (member_id, on.isoformat())
        active, records = _expected_coverage(member_id, on)
        got_all = [Coverage.model_validate(c) for c in output["all"]]
        got_active = [Coverage.model_validate(c) for c in output["active"]]
        assert sorted(got_all, key=repr) == sorted(records, key=repr)
        assert sorted(got_active, key=repr) == sorted(active, key=repr)
        assert output["all"] == [c.model_dump(mode="json") for c in got_all]
        assert got_all == sorted(got_all, key=lambda c: (c.effective_from, c.payer_id, c.member_id))  # convention 4
        assert [c for c in output["all"] if c in output["active"]] == output["active"]


def test_get_coverage_shows_a_change_of_payer_and_a_second_coverage() -> None:
    """The two cases the contract names: coverage changes and coordination of benefits."""
    changed = next(m for m, p in MEMBERS.items() if any(c.get("effective_to") for c in p["coverages"])
                   and len({c["payer_id"] for c in p["coverages"]}) > 1)  # fmt: skip
    ended = next(c for c in MEMBERS[changed]["coverages"] if c.get("effective_to"))
    after = call("get_coverage", member_id=changed, on_date=(ended["effective_to"] + timedelta(days=1)).isoformat())
    assert len(after["all"]) == 2 and ended["payer_id"] not in {c["payer_id"] for c in after["active"]}
    both = next(m for m, p in MEMBERS.items() if {c.get("is_primary") for c in p["coverages"]} == {True, False})
    output = call("get_coverage", member_id=both, on_date="2026-06-15")
    assert {c["is_primary"] for c in output["active"]} == {True, False}
    assert len({c["payer_id"] for c in output["active"]}) == 2


@pytest.mark.parametrize("sid", [s for s in WITH_835 if "get_coverage:all" in META[s]["label"]["evidence_expected"]])
def test_coverage_evidence_is_reachable_from_the_remit(sid: str) -> None:
    """The member ID and service date a run reads from `get_remit_claim` are enough to call `get_coverage`."""
    remit = call("get_remit_claim", scenario_id=sid)
    output = call("get_coverage", member_id=remit["member_id"], on_date=remit["lines"][0]["service_date"])
    assert output["all"]


# ---------------------------------------------------------------- 7. find_prior_claims


def _submissions() -> list[dict[str, Any]]:
    """Every submission the payers saw, built here from the claim files and the universe, not by the tool:
    the 40 scenario claims and the earlier submissions that are not scenarios."""
    rows = []
    for sid, claim in CLAIM_FILES.items():
        status = call("get_remit_claim", scenario_id=sid)["status"] if sid in WITH_835 else "rejected"
        rows.append({
            "patient_id": claim["patient"]["id"], "claim_id": claim["claim_id"], "submitted_on": claim["submitted_on"],
            "service_dates": sorted({line["service_date"] for line in claim["lines"]}),
            "procedure_codes": [line["procedure_code"] for line in claim["lines"]],
            "total_charge": claim["total_charge"], "status": status})  # fmt: skip
    for prior in PRIOR_SUBMISSIONS:
        rows.append({
            "patient_id": prior["patient_id"], "claim_id": prior["claim_id"],
            "submitted_on": prior["submitted_on"].isoformat(),
            "service_dates": sorted(d.isoformat() for d in prior["service_dates"]),
            "procedure_codes": list(prior["procedure_codes"]), "total_charge": str(prior["total_charge"]),
            "status": prior["status"]})  # fmt: skip
    return rows


def _expected_priors(sid: str, patient_id: str, service_date: str, window: int) -> list[dict[str, Any]]:
    on, own = date.fromisoformat(service_date), CLAIM_FILES[sid]["submitted_on"]
    found = [
        {key: row[key] for key in row if key != "patient_id"}
        for row in _submissions()
        if row["patient_id"] == patient_id and row["submitted_on"] < own
        and any(abs((date.fromisoformat(d) - on).days) <= window for d in row["service_dates"])
    ]  # fmt: skip
    found.sort(key=lambda c: c["claim_id"])
    return sorted(found, key=lambda c: c["submitted_on"], reverse=True)  # stable: most recent first, then claim_id


def _priors(sid: str, window: int, **changed: Any) -> list[dict[str, Any]]:
    claim = CLAIM_FILES[sid]
    tool_input = {"scenario_id": sid, "patient_id": claim["patient"]["id"],
                  "service_date": claim["lines"][0]["service_date"], "window_days": window, **changed}  # fmt: skip
    output = call("find_prior_claims", **tool_input)
    assert set(output) == {"claims"}
    return output["claims"]


@pytest.mark.parametrize("sid", SCENARIOS)
def test_find_prior_claims_lists_only_earlier_submissions_most_recent_first(sid: str) -> None:
    own = CLAIM_FILES[sid]
    by_id = {row["claim_id"]: row for row in _submissions()}
    for window in WINDOWS:
        claims = _priors(sid, window)
        assert claims == _expected_priors(sid, own["patient"]["id"], own["lines"][0]["service_date"], window)
        for claim in claims:
            assert set(claim) == PRIOR_KEYS and MONEY.fullmatch(claim["total_charge"])
            assert claim["claim_id"] != own["claim_id"]  # never the scenario's own claim
            assert claim["submitted_on"] < own["submitted_on"]  # never anything submitted on or after it
            assert by_id[claim["claim_id"]]["patient_id"] == own["patient"]["id"]
        order = [(-date.fromisoformat(c["submitted_on"]).toordinal(), c["claim_id"]) for c in claims]
        assert order == sorted(order)


def test_the_history_under_test_has_scenario_claims_and_earlier_submissions() -> None:
    """The cases the test above relies on exist: a patient with several claims, and a non-scenario submission."""
    rows = _submissions()
    assert len(rows) == len(CLAIM_FILES) + len(PRIOR_SUBMISSIONS) > len(CLAIM_FILES)
    assert len({row["claim_id"] for row in rows}) == len(rows)
    assert len(PRIOR_EVIDENCE) >= 4
    assert any(_priors(sid, 365) and not _priors(sid, 0) for sid in SCENARIOS)  # the window decides something
    assert any(len(_priors(sid, 365)) >= 2 for sid in SCENARIOS)  # the order decides something


@pytest.mark.parametrize("sid", PRIOR_EVIDENCE)
@pytest.mark.parametrize("window", WINDOWS)
def test_the_first_prior_claim_is_the_earlier_submission_of_the_same_service(sid: str, window: int) -> None:
    """Gate 2b: `claims[0]` is the evidence the labels cite, whatever window the run asks for."""
    own, claims = CLAIM_FILES[sid], _priors(sid, window)
    for entry in META[sid]["label"]["evidence_expected"]:
        if entry.startswith("find_prior_claims:"):
            resolve({"claims": claims}, entry.split(":", 1)[1])
    first = claims[0]
    assert first["service_dates"] == sorted({line["service_date"] for line in own["lines"]})
    assert first["procedure_codes"] == [line["procedure_code"] for line in own["lines"]]
    assert first["total_charge"] == own["total_charge"]
    assert first["status"] in {"paid", "partially_paid", "denied", "reversed", "rejected"}  # its remit, or rejected


def test_an_earlier_submission_from_the_universe_is_listed_with_its_rejection() -> None:
    """S-021's appeal evidence (data/labels_card.md): the first, rejected submission, which is not a scenario."""
    (prior,) = [p for p in PRIOR_SUBMISSIONS if p["patient_id"] == CLAIM_FILES["S-021"]["patient"]["id"]]
    first = _priors("S-021", 0)[0]
    assert (first["claim_id"], first["status"]) == (prior["claim_id"], "rejected")
    assert first["claim_id"] not in {claim["claim_id"] for claim in CLAIM_FILES.values()}


@pytest.mark.parametrize("sid", PRIOR_EVIDENCE)
def test_the_earlier_claim_never_sees_its_later_duplicate(sid: str) -> None:
    """Hard gate 3: a run on the original must not be shown the duplicate that was submitted after it."""
    later = CLAIM_FILES[sid]
    earlier = [s for s, c in CLAIM_FILES.items() if c["claim_id"] == _priors(sid, 0)[0]["claim_id"]]
    for original in earlier:  # empty when the earlier submission is not a scenario
        seen = {claim["claim_id"] for window in WINDOWS for claim in _priors(original, window)}
        assert later["claim_id"] not in seen


def test_two_scenarios_with_the_same_patient_and_date_get_different_answers() -> None:
    """Why the input has `scenario_id` (#80): the same other three inputs, a different own claim."""
    pairs = [(a, b) for a in SCENARIOS for b in PRIOR_EVIDENCE
             if a != b and CLAIM_FILES[a]["patient"]["id"] == CLAIM_FILES[b]["patient"]["id"]
             and CLAIM_FILES[a]["lines"][0]["service_date"] == CLAIM_FILES[b]["lines"][0]["service_date"]]  # fmt: skip
    assert len(pairs) >= 3
    for original, duplicate in pairs:
        assert _priors(original, 0) != _priors(duplicate, 0)
        assert CLAIM_FILES[original]["claim_id"] in {c["claim_id"] for c in _priors(duplicate, 0)}


def test_find_prior_claims_accepts_the_whole_window_range_and_another_patient() -> None:
    """`patient_id` decides whose history is listed; `scenario_id` only fixes the "submitted before" cut-off."""
    sid = PRIOR_EVIDENCE[0]
    assert _priors(sid, 0) and _priors(sid, 365)
    latest = max(SCENARIOS, key=lambda s: CLAIM_FILES[s]["submitted_on"])
    service_date = CLAIM_FILES[latest]["lines"][0]["service_date"]
    others = sorted({c["patient"]["id"] for c in CLAIM_FILES.values()} - {CLAIM_FILES[latest]["patient"]["id"]})
    answers = {other: _priors(latest, 365, patient_id=other) for other in others}
    assert answers == {other: _expected_priors(latest, other, service_date, 365) for other in others}
    assert sum(bool(claims) for claims in answers.values()) >= 3


def test_a_patient_with_no_earlier_claim_gets_an_empty_list() -> None:
    quiet = [sid for sid in SCENARIOS if not _expected_priors(
        sid, CLAIM_FILES[sid]["patient"]["id"], CLAIM_FILES[sid]["lines"][0]["service_date"], 365)]  # fmt: skip
    assert quiet
    for sid in quiet:
        assert _priors(sid, 365) == []
    never_billed = sorted({p["id"] for p in PATIENTS} - {row["patient_id"] for row in _submissions()})
    assert never_billed and _priors(SCENARIOS[0], 365, patient_id=never_billed[0]) == []


# ---------------------------------------------------------------- 8. compute_dollars_at_stake


@pytest.mark.parametrize("sid", SCENARIOS)
def test_compute_dollars_at_stake_equals_the_generators_value(sid: str) -> None:
    """Hand-off from Gate 2: the tool recomputes from the 835 or the 277CA and must agree with meta.json."""
    output = call("compute_dollars_at_stake", scenario_id=sid)
    assert set(output) == {"scenario_id", "dollars_at_stake", "basis"} and output["scenario_id"] == sid
    assert MONEY.fullmatch(output["dollars_at_stake"]) and output["basis"] in BASES
    assert output["dollars_at_stake"] == META[sid]["dollars_at_stake"] == META[sid]["label"]["dollars_at_stake"]


@pytest.mark.parametrize("sid", WITH_835)
def test_the_basis_follows_spec_3_for_a_claim_on_an_835(sid: str) -> None:
    remit = call("get_remit_claim", scenario_id=sid)
    every = remit["claim_adjustments"] + [a for line in remit["lines"] for a in line["adjustments"]]
    denials = [Decimal(a["amount"]) for a in every if (a["group"], a["carc"]) not in NON_DENIAL_ADJUSTMENTS]
    output = call("compute_dollars_at_stake", scenario_id=sid)
    if denials:
        assert output["basis"] == "835: sum of denial adjustments"
        assert Decimal(output["dollars_at_stake"]) == sum(denials)
    else:
        assert output["basis"] == "835: charge - paid (no denial adjustment)"
        assert Decimal(output["dollars_at_stake"]) == Decimal(remit["charge"]) - Decimal(remit["paid"])


def test_both_835_bases_occur_in_the_corpus() -> None:
    seen = {call("compute_dollars_at_stake", scenario_id=s)["basis"] for s in SCENARIOS}
    assert seen == BASES


@pytest.mark.parametrize("sid", WITHOUT_835)
def test_a_rejected_claim_has_its_total_charge_at_stake(sid: str) -> None:
    output = call("compute_dollars_at_stake", scenario_id=sid)
    assert output["basis"] == "277CA rejected: total_charge"
    assert output["dollars_at_stake"] == ACK_FILES[sid]["total_charge"]


def test_dollars_at_stake_is_not_applicable_without_a_remit_or_a_rejection(partial_corpus: Path) -> None:
    error("compute_dollars_at_stake", {"scenario_id": "S-001"}, "NOT_APPLICABLE")  # nothing was issued
    error("compute_dollars_at_stake", {"scenario_id": "S-002"}, "NOT_APPLICABLE")  # accepted, no 835 yet


# ---------------------------------------------------------------- model-facing schemas (convention 1)

FORBIDDEN_KEYWORDS = {
    "pattern", "format", "minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "multipleOf", "minItems", "maxItems", "uniqueItems", "oneOf", "not", "$ref",
}  # fmt: skip


def _schemas(node: Any) -> list[dict]:
    """Every schema object in a schema, itself included."""
    found = [node]
    for prop in node.get("properties", {}).values():
        found += _schemas(prop)
    for option in node.get("anyOf", []):
        found += _schemas(option)
    if "items" in node:
        found += _schemas(node["items"])
    return found


def test_there_is_one_strict_definition_per_registered_tool() -> None:
    definitions = tool_definitions()
    assert [d["name"] for d in definitions] == list(TOOL_NAMES)
    for definition in definitions:
        assert set(definition) == {"name", "description", "strict", "input_schema"}
        assert definition["strict"] is True and len(definition["description"]) > 40
    assert len(definitions) <= 20  # the documented limit on strict tools per request


@pytest.mark.parametrize("definition", tool_definitions(), ids=lambda d: d["name"])
def test_an_input_schema_follows_the_strict_conventions(definition: dict) -> None:
    schema = definition["input_schema"]
    assert schema["type"] == "object"
    Draft202012Validator.check_schema(schema)
    for node in _schemas(schema):
        assert not FORBIDDEN_KEYWORDS & set(node), node
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])  # every property is required
        if "anyOf" in node:  # an optional input is anyOf [type, null], with no sibling `type`
            assert "type" not in node and "properties" not in node
            assert [o["type"] for o in node["anyOf"]][-1] == "null" and len(node["anyOf"]) == 2
        if "enum" in node:
            assert all(isinstance(v, str) and v == v.lower() for v in node["enum"])  # casing is not guaranteed


def test_the_schemas_stay_inside_the_documented_complexity_limits() -> None:
    nodes = [n for d in tool_definitions() for n in d["input_schema"]["properties"].values()]
    assert sum("anyOf" in n or isinstance(n.get("type"), list) for n in nodes) <= 16


def test_every_valid_call_matches_its_schema_and_every_property_is_exercised() -> None:
    validators = {d["name"]: Draft202012Validator(d["input_schema"]) for d in tool_definitions()}
    seen: dict[str, set[str]] = {name: set() for name in validators}
    for tool, tool_input in all_calls():
        validators[tool].validate(tool_input)
        seen[tool] |= set(tool_input)
    for definition in tool_definitions():
        assert seen[definition["name"]] == set(definition["input_schema"]["properties"])


def test_tool_definitions_are_fresh_copies() -> None:
    first = tool_definitions()
    first[0]["input_schema"]["properties"].clear()
    first[0]["name"] = "tampered"
    assert tool_definitions()[0]["name"] == TOOL_NAMES[0] and tool_definitions()[0]["input_schema"]["properties"]


def test_lookup_code_schema_lists_exactly_the_contract_code_sets() -> None:
    (definition,) = [d for d in tool_definitions() if d["name"] == "lookup_code"]
    assert set(definition["input_schema"]["properties"]["code_set"]["enum"]) == {
        "carc", "rarc", "group", "claim_status", "hcpcs_l2", "icd10cm"}  # fmt: skip


def test_no_output_has_a_name_field() -> None:
    """Convention 4: parties' `name` fields are removed from every output."""
    for tool, tool_input in all_calls():
        assert "name" not in keys_in(run_tool(tool, tool_input, 1).output), (tool, tool_input)
