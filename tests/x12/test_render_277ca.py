"""E1.4 (#16): render a canonical Acknowledgment as a 277CA file (docs/X12_SUBSET.md §3) and write `277ca.json`.

No oracle covers 277CA (decisions/M0.md), so the golden files in tests/fixtures/x12/277ca/ were written by hand
from §3 before the renderer existed, and the structural tests read the file with a tokenizer of their own. The
one oracle-marked test at the end pins that documented gap; it never parses a 277CA with the oracle.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from triage import codes
from triage.schema import Acknowledgment, Claim, Coverage, Party, ServiceLine
from triage.x12 import envelope as env
from triage.x12 import render_277ca as r

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "x12" / "277ca"
SECTION_3_SEGMENTS = {"BHT", "HL", "NM1", "TRN", "STC", "REF", "DTP"}
ENVELOPE_SEGMENTS = {"ISA", "GS", "ST", "SE", "GE", "IEA"}
REJECTION_CATEGORIES = ("A3", "A6", "A7", "A8")  # the issue's task list and §3


@dataclass(frozen=True)
class Case:
    ack: Acknowledgment
    claim: Claim
    payer: Party
    scenario_number: int
    created: datetime

    def render(self, **overrides) -> str:
        args = {"ack": self.ack, "claim": self.claim, "payer": self.payer}
        args.update({k: overrides.pop(k) for k in list(overrides) if k in args})
        kwargs = {"scenario_number": self.scenario_number, "created": self.created, **overrides}
        return r.render_277ca(args["ack"], args["claim"], args["payer"], **kwargs)


def _payer(letter: str) -> Party:
    return Party(id=f"SH-PLAN-{letter}", name=f"SH Plan {letter}", role="payer")


def _claim(claim_id: str, letter: str, patient: tuple[str, str], member_id: str, plan_type: str,
           lines: tuple[tuple[str, date], ...], submitted_on: date) -> Claim:  # fmt: skip
    codes_in_order = ("ZZ003", "ZZ030")
    service_lines = tuple(
        ServiceLine(line_no=i + 1, procedure_code=codes_in_order[i], units=Decimal(1), charge=Decimal(charge),
                    service_date=day)
        for i, (charge, day) in enumerate(lines)
    )
    return Claim(
        claim_id=claim_id,
        billing_provider=Party(id="BP-001", name="TeleHealthSH", role="billing_provider", npi_like="1000000001",
                               tax_id_like="900000001"),
        rendering_provider=Party(id="RP-001", name="Dr. Marisol Quenby", role="rendering_provider",
                                 npi_like="1000000002"),
        patient=Party(id=patient[0], name=patient[1], role="patient", birth_date=date(1984, 3, 12), sex="F"),
        coverage=Coverage(payer_id=f"SH-PLAN-{letter}", member_id=member_id, plan_type=plan_type,
                          effective_from=date(2025, 1, 1)),
        diagnoses=("J06.9",),
        lines=service_lines,
        total_charge=sum((ln.charge for ln in service_lines), Decimal("0.00")),
        submitted_on=submitted_on,
    )


def _accepted() -> Case:
    claim = _claim("TH-0007", "A", ("PT-0001", "Odalys Brenwick"), "A100000001", "commercial",
                   (("120.00", date(2026, 3, 2)), ("35.50", date(2026, 3, 4))), date(2026, 3, 5))  # fmt: skip
    ack = Acknowledgment(claim_id="TH-0007", accepted=True, status_category="A2", status_code="20",
                         message="SH Plan A took the claim in for adjudication.", total_charge=Decimal("155.50"),
                         payer_claim_ref="SHPLANA3F9C2A71B0D4")  # fmt: skip
    return Case(ack, claim, _payer("A"), 7, datetime(2026, 3, 6, 10, 15))


def _rejected_missing_member_id() -> Case:
    claim = _claim("TH-0021", "B", ("PT-0002", "Tavish Lorrimer"), "", "medicaid_mco",
                   (("120.00", date(2026, 4, 10)),), date(2026, 4, 11))  # fmt: skip
    ack = Acknowledgment(claim_id="TH-0021", accepted=False, status_category="A6", status_code="164",
                         message="SH Plan B rejected the claim: the member ID is missing.",
                         total_charge=Decimal("120.00"))  # fmt: skip
    return Case(ack, claim, _payer("B"), 21, datetime(2026, 4, 11, 14, 30))


def _rejected_member_id_format() -> Case:
    claim = _claim("TH-0033", "C", ("PT-0003", "Perpetua Nolwenn"), "C12345", "ma_like",
                   (("150.00", date(2026, 5, 14)), ("60.25", date(2026, 5, 15))), date(2026, 5, 18))  # fmt: skip
    ack = Acknowledgment(claim_id="TH-0033", accepted=False, status_category="A7", status_code="164",
                         message="SH Plan C rejected the claim: the member ID has the wrong format.",
                         total_charge=Decimal("210.25"))  # fmt: skip
    return Case(ack, claim, _payer("C"), 33, datetime(2026, 5, 19, 8, 0))


CASES = {
    "accepted": _accepted,
    "rejected_missing_member_id": _rejected_missing_member_id,
    "rejected_member_id_format": _rejected_member_id_format,
}


def _rejected_with(category: str, code: str) -> Case:
    base = _rejected_member_id_format()
    ack = base.ack.model_copy(update={"status_category": category, "status_code": code})
    return Case(ack, base.claim, base.payer, base.scenario_number, base.created)


def _segments(text: str) -> list[list[str]]:
    """Independent tokenizer for the tests: split on the §1 delimiters without using the code under test."""
    return [seg.split("*") for seg in text.removesuffix("~").split("~")]


def _body(text: str) -> list[list[str]]:
    return [seg for seg in _segments(text) if seg[0] not in ENVELOPE_SEGMENTS]


def _all(text: str, segment_id: str) -> list[list[str]]:
    return [seg for seg in _segments(text) if seg[0] == segment_id]


def _one(text: str, segment_id: str) -> list[str]:
    (segment,) = _all(text, segment_id)
    return segment


def _loops(text: str) -> list[list[list[str]]]:
    """The body after BHT, cut at each HL: one list of segments per HL loop."""
    loops: list[list[list[str]]] = []
    for segment in _body(text)[1:]:
        if segment[0] == "HL":
            loops.append([])
        loops[-1].append(segment)
    return loops


# ---------------------------------------------------------------- golden files


@pytest.mark.parametrize("name", sorted(CASES))
def test_golden_file(name: str) -> None:
    golden = (FIXTURES / f"{name}.277ca").read_text().removesuffix("\n")
    assert CASES[name]().render() == golden


@pytest.mark.parametrize("name", sorted(CASES))
def test_golden_files_are_well_formed_envelopes(name: str) -> None:
    case = CASES[name]()
    envelope, body = env.parse((FIXTURES / f"{name}.277ca").read_text())
    assert envelope.transaction_set == "277"
    assert envelope.scenario_number == case.scenario_number
    assert body[0][0] == "BHT"


def test_golden_set_has_one_accepted_and_two_rejected_claims() -> None:
    assert sorted(case().ack.accepted for case in CASES.values()) == [False, False, True]


def test_render_is_byte_identical_across_runs() -> None:
    assert _accepted().render() == _accepted().render()


# ---------------------------------------------------------------- envelope, counts and control numbers


@pytest.mark.parametrize("name", sorted(CASES))
def test_envelope_is_a_277ca_from_the_payer_to_the_provider(name: str) -> None:
    case = CASES[name]()
    text = case.render()
    isa, gs, st_ = _one(text, "ISA"), _one(text, "GS"), _one(text, "ST")
    payer_isa_id = case.payer.id.replace("-", "")
    assert (isa[6].rstrip(), isa[8].rstrip()) == (payer_isa_id, "TELEHEALTHSH")
    assert (gs[1], gs[2], gs[3], gs[8]) == ("HN", payer_isa_id, "TELEHEALTHSH", "005010X214")
    assert (st_[1], st_[3]) == ("277", "005010X214")
    assert isa[15] == "T"


@given(scenario_number=st.integers(min_value=1, max_value=999))
def test_control_numbers_come_from_the_scenario_number(scenario_number: int) -> None:
    text = _accepted().render(scenario_number=scenario_number)
    isa, gs, st_ = _one(text, "ISA"), _one(text, "GS"), _one(text, "ST")
    assert isa[13] == _one(text, "IEA")[2] == f"{scenario_number:09d}"
    assert gs[6] == _one(text, "GE")[2] == str(scenario_number)
    assert st_[2] == _one(text, "SE")[2] == f"{scenario_number:04d}"


@pytest.mark.parametrize("name", sorted(CASES))
def test_se01_counts_the_segments_from_st_to_se(name: str) -> None:
    ids = [seg[0] for seg in _segments(CASES[name]().render())]
    assert int(_one(CASES[name]().render(), "SE")[1]) == ids.index("SE") - ids.index("ST") + 1


def test_a_rejected_file_is_one_segment_shorter_than_an_accepted_one() -> None:
    accepted = int(_one(_accepted().render(), "SE")[1])
    rejected = int(_one(_rejected_member_id_format().render(), "SE")[1])
    assert accepted - rejected == 1  # the REF*1K


@pytest.mark.parametrize("name", sorted(CASES))
def test_one_interchange_one_group_one_set_and_only_section_3_segments(name: str) -> None:
    text = CASES[name]().render()
    ids = [seg[0] for seg in _segments(text)]
    assert [ids.count(i) for i in ("ISA", "GS", "ST", "SE", "GE", "IEA")] == [1] * 6
    assert {seg[0] for seg in _body(text)} <= SECTION_3_SEGMENTS
    assert "\n" not in text and "\r" not in text and text.endswith("~")


# ---------------------------------------------------------------- HL hierarchy


@pytest.mark.parametrize("name", sorted(CASES))
def test_hl_hierarchy(name: str) -> None:
    hls = _all(CASES[name]().render(), "HL")
    assert [hl[1] for hl in hls] == ["1", "2", "3", "4"]  # IDs run 1..n in file order
    assert [hl[2] for hl in hls] == ["", "1", "2", "3"]  # each level hangs off the one before
    assert [hl[3] for hl in hls] == ["20", "21", "19", "PT"]  # source, receiver, billing provider, patient
    assert [hl[4:] for hl in hls] == [["1"], ["1"], ["1"], []]  # every level but the last has a child


@pytest.mark.parametrize("name", sorted(CASES))
def test_hl_child_flag_agrees_with_the_parent_pointers(name: str) -> None:
    hls = _all(CASES[name]().render(), "HL")
    parents = {hl[2] for hl in hls}
    for hl in hls:
        assert (hl[4:] == ["1"]) == (hl[1] in parents)


@pytest.mark.parametrize("name", sorted(CASES))
def test_each_loop_carries_the_section_3_segments_in_order(name: str) -> None:
    case = CASES[name]()
    loops = [[seg[0] for seg in loop] for loop in _loops(case.render())]
    claim_status = ["TRN", "STC", "REF", "DTP"] if case.ack.accepted else ["TRN", "STC", "DTP"]
    assert loops == [
        ["HL", "NM1", "TRN", "DTP", "DTP"],
        ["HL", "NM1", "TRN", "STC"],
        ["HL", "NM1"],
        ["HL", "NM1", *claim_status],
    ]


@pytest.mark.parametrize("name", sorted(CASES))
def test_body_opens_with_one_bht(name: str) -> None:
    case = CASES[name]()
    body = _body(case.render())
    assert body[0] == ["BHT", "0085", "08", case.claim.claim_id, case.created.strftime("%Y%m%d"),
                       case.created.strftime("%H%M"), "TH"]  # fmt: skip
    assert [seg[0] for seg in body].count("BHT") == 1


# ---------------------------------------------------------------- parties


@pytest.mark.parametrize("name", sorted(CASES))
def test_party_segments(name: str) -> None:
    case = CASES[name]()
    source, receiver, provider, patient = (loop[1] for loop in _loops(case.render()))
    assert source == ["NM1", "PR", "2", case.payer.name, "", "", "", "", "PI", case.payer.id]
    assert receiver == ["NM1", "41", "2", "TELEHEALTHSH", "", "", "", "", "46", "TELEHEALTHSH"]
    assert provider == ["NM1", "85", "2", "TeleHealthSH", "", "", "", "", "XX", "1000000001"]
    assert patient[:3] == ["NM1", "QC", "1"]


def test_patient_name_is_last_then_first_with_the_member_id() -> None:
    patient = _loops(_accepted().render())[3][1]
    assert patient == ["NM1", "QC", "1", "Brenwick", "Odalys", "", "", "", "MI", "A100000001"]


@pytest.mark.parametrize("member_id", ["", "   "])
def test_a_missing_member_id_leaves_no_dangling_qualifier(member_id: str) -> None:
    case = _rejected_missing_member_id()
    claim = case.claim.model_copy(update={"coverage": case.claim.coverage.model_copy(update={"member_id": member_id})})
    patient = _loops(case.render(claim=claim))[3][1]
    assert patient == ["NM1", "QC", "1", "Lorrimer", "Tavish"]


# ---------------------------------------------------------------- dates and traces


def test_received_and_processed_dates() -> None:
    case = _rejected_member_id_format()
    dtps = {seg[1]: seg[2:] for seg in _loops(case.render())[0] if seg[0] == "DTP"}
    assert dtps == {"050": ["D8", "20260518"], "009": ["D8", "20260519"]}  # submitted_on, then the file's date


def test_service_date_range_runs_from_the_first_to_the_last_line() -> None:
    assert _loops(_accepted().render())[3][-1] == ["DTP", "472", "RD8", "20260302-20260304"]


def test_service_date_range_does_not_depend_on_line_order() -> None:
    case = _accepted()
    first, second = case.claim.lines
    swapped = case.claim.model_copy(update={"lines": (
        first.model_copy(update={"service_date": second.service_date}),
        second.model_copy(update={"service_date": first.service_date}),
    )})  # fmt: skip
    assert _loops(case.render(claim=swapped))[3][-1] == ["DTP", "472", "RD8", "20260302-20260304"]


def test_a_single_service_date_is_still_a_range() -> None:
    assert _loops(_rejected_missing_member_id().render())[3][-1] == ["DTP", "472", "RD8", "20260410-20260410"]


@pytest.mark.parametrize("name", sorted(CASES))
def test_trace_segments(name: str) -> None:
    case = CASES[name]()
    traces = [[seg for seg in loop if seg[0] == "TRN"] for loop in _loops(case.render())]
    assert [[trn[1] for trn in loop] for loop in traces] == [["1"], ["2"], [], ["2"]]
    assert traces[3][0][2] == case.claim.claim_id  # the claim's own trace is its claim ID
    assert traces[0][0][2] == traces[1][0][2] != ""  # source and receiver quote the same batch trace


# ---------------------------------------------------------------- status


@pytest.mark.parametrize("name", sorted(CASES))
def test_batch_receipt_status(name: str) -> None:
    case = CASES[name]()
    (stc,) = [seg for seg in _loops(case.render())[1] if seg[0] == "STC"]
    assert stc == ["STC", "A1:19", case.created.strftime("%Y%m%d"), "WQ", f"{case.claim.total_charge:.2f}"]


def test_accepted_claim_status_is_a2_20_with_the_payer_claim_ref() -> None:
    case = _accepted()
    claim_loop = _loops(case.render())[3]
    assert ["STC", "A2:20", "20260306", "WQ", "155.50"] in claim_loop
    assert ["REF", "1K", case.ack.payer_claim_ref] in claim_loop
    assert len(_all(case.render(), "REF")) == 1


@pytest.mark.parametrize("category", REJECTION_CATEGORIES)
@pytest.mark.parametrize("code", ["21", "33", "164", "562"])
def test_rejected_claim_status_carries_the_category_and_code_and_no_ref(category: str, code: str) -> None:
    case = _rejected_with(category, code)
    text = case.render()
    assert ["STC", f"{category}:{code}", "20260519", "U", "210.25"] in _loops(text)[3]
    assert _all(text, "REF") == []


def test_rejection_categories_tested_here_are_the_ones_in_the_code_list() -> None:
    assert set(REJECTION_CATEGORIES) == codes.rejection_categories()


@given(cents=st.integers(min_value=1, max_value=9_999_999))
def test_amounts_are_copied_with_two_places(cents: int) -> None:
    case = _rejected_missing_member_id()
    amount = Decimal(cents) / 100
    line = case.claim.lines[0].model_copy(update={"charge": amount})
    claim = case.claim.model_copy(update={"lines": (line,), "total_charge": amount})
    ack = case.ack.model_copy(update={"total_charge": amount})
    amounts = [stc[4] for stc in _all(case.render(ack=ack, claim=claim), "STC")]
    assert amounts == [f"{amount:.2f}"] * 2


# ---------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    "update",
    [
        {"status_category": "A9"},  # not in data/codes/claim_status.yaml
        {"status_code": "999"},  # not in data/codes/claim_status.yaml
        {"status_category": "A1"},  # in the list, but neither accepted nor a rejection
        {"status_category": "A2"},  # the accepted category on a rejected claim
    ],
)
def test_rejected_acknowledgment_with_a_wrong_status_is_refused(update: dict) -> None:
    case = _rejected_member_id_format()
    with pytest.raises(r.Render277caError):
        case.render(ack=case.ack.model_copy(update=update))


@pytest.mark.parametrize("update", [{"status_category": "A7"}, {"status_code": "19"}, {"status_category": "A1"}])
def test_accepted_acknowledgment_must_be_a2_20(update: dict) -> None:
    case = _accepted()
    with pytest.raises(r.Render277caError):
        case.render(ack=case.ack.model_copy(update=update))


def test_accepted_acknowledgment_without_a_payer_claim_ref_is_refused() -> None:
    case = _accepted()
    with pytest.raises(r.Render277caError):
        case.render(ack=case.ack.model_copy(update={"payer_claim_ref": None}))  # model_copy skips validation


def test_rejected_acknowledgment_with_a_payer_claim_ref_is_refused() -> None:
    case = _rejected_member_id_format()
    with pytest.raises(r.Render277caError):
        case.render(ack=case.ack.model_copy(update={"payer_claim_ref": "SHPLANC000000000000"}))


def test_acknowledgment_for_another_claim_is_refused() -> None:
    case = _accepted()
    with pytest.raises(r.Render277caError):
        case.render(ack=case.ack.model_copy(update={"claim_id": "TH-0008"}))


def test_acknowledgment_with_another_total_is_refused() -> None:
    case = _accepted()
    with pytest.raises(r.Render277caError):
        case.render(ack=case.ack.model_copy(update={"total_charge": Decimal("155.51")}))


def test_another_payer_than_the_claims_is_refused() -> None:
    with pytest.raises(r.Render277caError):
        _accepted().render(payer=_payer("B"))


def test_a_party_that_is_not_one_of_the_three_payers_is_refused() -> None:
    case = _accepted()
    stranger = Party(id="SH-PLAN-D", name="SH Plan D", role="payer")
    claim = case.claim.model_copy(update={"coverage": case.claim.coverage.model_copy(update={"payer_id": "SH-PLAN-D"})})
    with pytest.raises(r.Render277caError):
        case.render(claim=claim, payer=stranger)


def test_a_file_dated_before_the_claim_was_submitted_is_refused() -> None:
    with pytest.raises(r.Render277caError):
        _accepted().render(created=datetime(2026, 3, 4, 10, 15))


# ---------------------------------------------------------------- 277ca.json


@pytest.mark.parametrize("name", sorted(CASES))
def test_json_helper_writes_the_canonical_acknowledgment(name: str, tmp_path: Path) -> None:
    ack = CASES[name]().ack
    path = r.write_277ca_json(ack, tmp_path)
    assert path == tmp_path / "277ca.json"
    assert Acknowledgment.model_validate_json(path.read_text()) == ack


def test_json_helper_matches_the_golden_file(tmp_path: Path) -> None:
    path = r.write_277ca_json(_accepted().ack, tmp_path)
    assert path.read_text() == (FIXTURES / "accepted.277ca.json").read_text()


def test_json_money_is_a_two_place_string(tmp_path: Path) -> None:
    data = json.loads(r.write_277ca_json(_rejected_missing_member_id().ack, tmp_path).read_text())
    assert data["total_charge"] == "120.00"
    assert data["payer_claim_ref"] is None
    assert data["synthetic"] is True


def test_json_helper_is_byte_identical_across_runs(tmp_path: Path) -> None:
    first = r.write_277ca_json(_accepted().ack, tmp_path).read_bytes()
    assert r.write_277ca_json(_accepted().ack, tmp_path).read_bytes() == first


# ---------------------------------------------------------------- oracle coverage (documented gap)


@pytest.mark.oracle
def test_pinned_oracle_does_not_cover_277ca() -> None:
    """decisions/M0.md: x12sdk 3.2.0 has no 005010X214, so nothing here is ever parsed with it. The 835 and 837P
    versions are checked alongside so this can't pass just because the lookup changed shape."""
    from importlib.metadata import version

    from x12sdk import support

    assert version("x12sdk") == "3.2.0"
    assert env.VERSIONS["277"] == "005010X214"
    assert "005010X214" not in support.X12_IMPLEMENTATION_VERSIONS
    with pytest.raises(KeyError):
        support.get_latest_implementation_version("005010X214")
    assert env.VERSIONS["835"] in support.X12_IMPLEMENTATION_VERSIONS
    assert env.VERSIONS["837"] in support.X12_IMPLEMENTATION_VERSIONS
