"""Oracle conformance (docs/X12_SUBSET.md §5, E1.6): the pinned x12sdk reads every 837P and 835 fixture, and the
§5 key values it reads equal our canonical objects.

Fixtures are found by listing tests/fixtures/x12/837p/ and tests/fixtures/x12/835/, so a file added there is
checked without editing this module; a fixture with no canonical object is a failure. The canonical objects are the
ones the renderer tests already hold: `<name>.json` next to each 837P, and the `CASES` of test_render_835.py for
each 835. For an 835 our own parser's reading of the file is compared with the oracle's as well.

Both sides are reduced to the same plain dictionary of §5 values and compared whole, so a failure prints both
outputs. A disagreement is never fixed here or in the renderer: stop and report both (CLAUDE.md invariant 7).
277CA files are never given to the oracle (tests/x12/test_render_277ca.py pins that gap).
"""

from datetime import date, datetime
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from test_render_835 import CASES as CASES_835  # the canonical Remit and Claim of each 835 fixture
from test_render_835 import claim_denial_case, line_bundling_case, paid_case
from test_render_837p import case as case_837p  # the canonical Claim of each 837P fixture, from its .json

from triage.schema import Address, Adjustment, Claim, Party, Remit
from triage.x12 import envelope as env
from triage.x12 import parse_835 as p835
from triage.x12 import render_835 as r835
from triage.x12 import render_837p as r837

pytestmark = pytest.mark.oracle

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "x12"
FILES_835 = sorted((FIXTURES / "835").glob("*.835"))
FILES_837P = sorted((FIXTURES / "837p").glob("*.edi"))
NAMES_835 = [path.stem for path in FILES_835]
NAMES_837P = [path.stem for path in FILES_837P]
CLP_STATUS = {"paid": "1", "partially_paid": "1", "denied": "4"}  # §4: CLP02 for each canonical status
D = Decimal
KeyValues = dict[str, Any]


# ---------------------------------------------------------------- the oracle's reading


def _oracle_model(text: str):
    """The one transaction set x12sdk finds in the file. Any parse or validation error propagates."""
    from x12sdk.io import X12ModelReader

    with X12ModelReader(text, allow_paths=False) as reader:
        models = list(reader.models())
    assert len(models) == 1, f"expected one transaction set, the oracle found {len(models)}"
    return models[0]


def _oracle(text: str) -> dict:
    return _oracle_model(text).model_dump(exclude_none=True)


def _plain(value) -> str:
    return getattr(value, "value", value)  # the oracle returns some codes as enums


def _day(value) -> date:
    return value if isinstance(value, date) else datetime.strptime(str(value), "%Y%m%d").date()


def _oracle_adjustments(cas_segments: list[dict]) -> list[tuple[str, str, Decimal]]:
    """Every (group, CARC, amount), CAS by CAS and pair by pair, in file order."""
    found = []
    for cas in cas_segments:
        group = _plain(cas["adjustment_group_code"])
        for i in range(1, 7):
            if f"adjustment_reason_code_{i}" in cas:
                found.append((group, cas[f"adjustment_reason_code_{i}"], D(cas[f"monetary_amount_{i}"])))
    return found


def _oracle_835_line(loop_2110: dict) -> KeyValues:
    svc = loop_2110["svc_segment"]
    (dtm,) = loop_2110["dtm_segment"]
    return {
        "procedure_code": svc["composite_medical_procedure_identifier_1"].split(":")[1],
        "charge": D(svc["line_item_charge_amount"]),
        "paid": D(svc["line_item_provider_payment_amount"]),
        "units": D(svc["units_of_service_paid_count"]),
        "service_date": _day(dtm["production_date"]),
        "adjustments": _oracle_adjustments(loop_2110.get("cas_segment", [])),
        "rarcs": [lq["form_identifier"] for lq in loop_2110.get("lq_segment", [])],
    }


def oracle_835_key_values(text: str) -> KeyValues:
    parsed = _oracle(text)
    (loop_2000,) = parsed["loop_2000"]
    (loop_2100,) = loop_2000["loop_2100"]
    clp = loop_2100["clp_segment"]
    moa = loop_2100.get("moa_segment", {})
    remark_slots = [f"claim_payment_remark_code_{i}" for i in range(1, 6)]
    return {
        "payment_amount": D(parsed["header"]["bpr_segment"]["total_actual_provider_payment_amount"]),
        "claim_id": clp["patient_control_number"],
        "clp_status": _plain(clp["claim_status_code"]),
        "total_charge": D(clp["total_claim_charge_amount"]),
        "paid": D(clp["claim_payment_amount"]),
        "patient_responsibility": D(clp["patient_responsibility_amount"]),
        "claim_adjustments": _oracle_adjustments(loop_2100.get("cas_segment", [])),
        "claim_rarcs": [moa[slot] for slot in remark_slots if slot in moa],
        "lines": [_oracle_835_line(loop) for loop in loop_2100.get("loop_2110", [])],
    }


def oracle_837p_key_values(text: str) -> KeyValues:
    parsed = _oracle(text)
    (loop_2000a,) = parsed["loop_2000a"]
    (loop_2000b,) = loop_2000a["loop_2000b"]
    (loop_2300,) = loop_2000b["loop_2300"]
    clm = loop_2300["clm_segment"]
    lines = []
    for loop_2400 in loop_2300["loop_2400"]:
        sv1 = loop_2400["sv1_segment"]
        (dtp,) = loop_2400["dtp_segment"]
        lines.append(
            {
                "procedure_code": sv1["product_service_id_qualifier"].split(":")[1],
                "charge": D(sv1["line_item_charge_amount"]),
                "units": D(sv1["service_unit_count"]),
                "service_date": _day(dtp["date_time_period"]),
            }
        )
    return {
        "claim_id": clm["patient_control_number"],
        "total_charge": D(clm["total_claim_charge_amount"]),
        "lines": lines,
    }


# ---------------------------------------------------------------- our canonical objects


def _triples(adjustments: tuple[Adjustment, ...]) -> list[tuple[str, str, Decimal]]:
    return [(a.group, a.carc, a.amount) for a in adjustments]


def canonical_835_key_values(remit: Remit) -> KeyValues:
    (adjudication,) = remit.claims
    return {
        "payment_amount": remit.payment_amount,
        "claim_id": adjudication.claim_id,
        "clp_status": CLP_STATUS[adjudication.status],
        "total_charge": adjudication.charge,
        "paid": adjudication.paid,
        "patient_responsibility": adjudication.patient_responsibility,
        "claim_adjustments": _triples(adjudication.claim_adjustments),
        "claim_rarcs": list(adjudication.claim_rarcs),
        "lines": [
            {
                "procedure_code": line.procedure_code,
                "charge": line.charge,
                "paid": line.paid,
                "units": line.units,
                "service_date": line.service_date,
                "adjustments": _triples(line.adjustments),
                "rarcs": list(line.rarcs),
            }
            for line in adjudication.lines
        ],
    }


def canonical_837p_key_values(claim: Claim) -> KeyValues:
    return {
        "claim_id": claim.claim_id,
        "total_charge": claim.total_charge,
        "lines": [
            {"procedure_code": line.procedure_code, "charge": line.charge, "units": line.units,
             "service_date": line.service_date}
            for line in claim.lines
        ],
    }  # fmt: skip


def _any_adjustment_order(values: KeyValues) -> KeyValues:
    """The same values with each adjustment list sorted. The 835 writes one CAS per group, so adjustments of one
    group that weren't adjacent in the canonical tuple are adjacent in the file (decisions/15.md); every
    (group, CARC, amount) must still be there, the same number of times."""
    lines = [{**line, "adjustments": sorted(line["adjustments"])} for line in values["lines"]]
    return {**values, "claim_adjustments": sorted(values["claim_adjustments"]), "lines": lines}


def _lookups(remit: Remit, claim: Claim) -> dict:
    """What an 835 doesn't carry and `parse_835` takes from its caller (decisions/17.md)."""
    return {
        "patient_ids": {claim.coverage.member_id: claim.patient.id},
        "payee_ids": {remit.payee.npi_like: remit.payee.id},
    }


def _edit(model, **changes):
    return model.model_copy(update=changes)


# ---------------------------------------------------------------- the fixture set


def test_the_oracle_is_the_pinned_version() -> None:
    assert version("x12sdk") == "3.2.0"


def test_there_are_fixtures_of_both_kinds_and_nothing_else_in_their_folders() -> None:
    """A fixture saved under another extension would be skipped by the listing above, so none may exist."""
    assert FILES_835 and FILES_837P
    assert {path.suffix for path in (FIXTURES / "835").iterdir()} == {".835"}
    assert {path.suffix for path in (FIXTURES / "837p").iterdir()} == {".edi", ".json"}


def test_every_835_fixture_has_a_canonical_remit_and_every_remit_a_fixture() -> None:
    assert set(NAMES_835) == set(CASES_835)


def test_every_837p_fixture_has_a_canonical_claim_and_every_claim_a_fixture() -> None:
    assert set(NAMES_837P) == {path.stem for path in (FIXTURES / "837p").glob("*.json")}


def test_no_fixture_carries_a_cpt_shaped_procedure_code() -> None:
    """X12_SUBSET (top note): x12sdk's own generators emit CPT codes, so a file they produced is never a fixture."""
    for path in FILES_835 + FILES_837P:
        for segment in path.read_text().split("~"):
            elements = segment.split("*")
            if elements[0] in ("SV1", "SVC"):
                code = elements[1].split(":")[1]
                assert not code[0].isdigit(), f"{path.name}: CPT-shaped code {code}"


# ---------------------------------------------------------------- 837P fixtures (§5)


@pytest.mark.parametrize("name", NAMES_837P)
def test_oracle_parses_the_837p_fixture_as_the_professional_claim_set(name: str) -> None:
    text = (FIXTURES / "837p" / f"{name}.edi").read_text()  # as stored, trailing newline included (§1)
    st = _oracle(text)["header"]["st_segment"]
    assert st["transaction_set_identifier_code"] == "837"
    assert st["implementation_convention_reference"] == env.VERSIONS["837"]


@pytest.mark.parametrize("name", NAMES_837P)
def test_oracle_agrees_with_the_canonical_claim_on_the_837p_key_values(name: str) -> None:
    claim, _, _ = case_837p(name)
    text = (FIXTURES / "837p" / f"{name}.edi").read_text()
    assert oracle_837p_key_values(text) == canonical_837p_key_values(claim)


def _replacement(claim: Claim) -> Claim:
    return _edit(claim, frequency_code="7")


def _secondary(claim: Claim) -> Claim:
    return _edit(claim, coverage=_edit(claim.coverage, is_primary=False))


def _fractional_units(claim: Claim) -> Claim:
    return _edit(claim, lines=(_edit(claim.lines[0], units=D("1.5")), *claim.lines[1:]))


def _four_modifiers_and_pointers(claim: Claim) -> Claim:
    line = _edit(claim.lines[0], modifiers=("GT", "U1", "U2", "U3"), diagnosis_pointers=(1, 2, 1, 2))
    return _edit(claim, lines=(line, *claim.lines[1:]))


VARIANTS_837P = {
    "replacement claim": _replacement,
    "secondary coverage": _secondary,
    "fractional units": _fractional_units,
    "four modifiers and four pointers": _four_modifiers_and_pointers,
}


@pytest.mark.parametrize("variant", sorted(VARIANTS_837P))
def test_oracle_agrees_on_rendered_837p_files_the_fixtures_do_not_cover(variant: str) -> None:
    claim, payer, kw = case_837p("modifiers_two_dx")
    claim = VARIANTS_837P[variant](claim)
    text = r837.render_837p(claim, payer, **kw)
    assert oracle_837p_key_values(text) == canonical_837p_key_values(claim)


# ---------------------------------------------------------------- 835 fixtures (§5)


@pytest.mark.parametrize("name", NAMES_835)
def test_oracle_parses_the_835_fixture_as_the_claim_payment_set(name: str) -> None:
    text = (FIXTURES / "835" / f"{name}.835").read_text()  # as stored, trailing newline included (§1)
    st = _oracle(text)["header"]["st_segment"]
    assert st["transaction_set_identifier_code"] == "835"
    assert st["implementation_convention_reference"] == env.VERSIONS["835"]


@pytest.mark.parametrize("name", NAMES_835)
def test_oracle_agrees_with_the_canonical_remit_on_the_835_key_values(name: str) -> None:
    remit, _, _ = CASES_835[name]()
    text = (FIXTURES / "835" / f"{name}.835").read_text()
    assert _any_adjustment_order(oracle_835_key_values(text)) == _any_adjustment_order(canonical_835_key_values(remit))


@pytest.mark.parametrize("name", NAMES_835)
def test_oracle_and_our_835_parser_read_the_same_key_values_from_the_fixture(name: str) -> None:
    """Both read the same file, so here the adjustments must agree in order too."""
    remit, claim, _ = CASES_835[name]()
    text = (FIXTURES / "835" / f"{name}.835").read_text()
    ours = p835.parse_835(text, **_lookups(remit, claim))
    assert oracle_835_key_values(text) == canonical_835_key_values(ours)


PLAN_C = Party(id="SH-PLAN-C", name="SH Plan C", role="payer", tax_id_like="900000013",
               address=Address(line1="3 Payer Plaza", city="Easton", state="CA", zip="90000"))  # fmt: skip


def _adj(group: str, carc: str, amount: str) -> Adjustment:
    return Adjustment(group=group, carc=carc, amount=D(amount))


def _with_adjudication(remit: Remit, **changes) -> Remit:
    return _edit(remit, claims=(_edit(remit.claims[0], **changes),))


def _with_line(remit: Remit, index: int, **changes) -> Remit:
    lines = list(remit.claims[0].lines)
    lines[index] = _edit(lines[index], **changes)
    return _with_adjudication(remit, lines=tuple(lines))


def _plan_c() -> tuple[Remit, Claim, dict]:
    """No 835 fixture is from SH Plan C: envelope sender SHPLANC, CLP06 `16`."""
    remit, claim, kw = paid_case()
    return _with_adjudication(_edit(remit, payer=PLAN_C), plan_type="ma_like"), claim, kw


def _five_claim_rarcs() -> tuple[Remit, Claim, dict]:
    remit, claim, kw = claim_denial_case()
    return _with_adjudication(remit, claim_rarcs=("MA04", "N479", "N4", "N130", "N30")), claim, kw


def _six_adjustments_in_one_cas() -> tuple[Remit, Claim, dict]:
    remit, claim, kw = claim_denial_case()
    six = (_adj("CO", "A1", "25.00"), _adj("CO", "16", "25.00"), _adj("CO", "96", "25.00"),
           _adj("CO", "109", "25.00"), _adj("CO", "204", "25.00"), _adj("CO", "252", "25.00"))  # fmt: skip
    return _with_adjudication(remit, claim_adjustments=six), claim, kw


def _two_line_rarcs() -> tuple[Remit, Claim, dict]:
    remit, claim, kw = line_bundling_case()
    return _with_line(remit, 1, rarcs=("M15", "N20")), claim, kw


def _other_adjustment_groups() -> tuple[Remit, Claim, dict]:
    """The fixtures use CO and PR; the schema also allows OA and PI."""
    remit, claim, kw = line_bundling_case()
    return _with_line(remit, 1, adjustments=(_adj("OA", "18", "20.00"), _adj("PI", "97", "15.00"))), claim, kw


def _modifiers_and_fractional_units() -> tuple[Remit, Claim, dict]:
    remit, claim, kw = paid_case()
    return _with_line(remit, 0, modifiers=("GT", "U1"), units=D("1.5")), claim, kw


def _replacement_claim() -> tuple[Remit, Claim, dict]:
    remit, claim, kw = paid_case()
    return remit, _edit(claim, frequency_code="7"), kw


def _groups_not_adjacent() -> tuple[Remit, Claim, dict]:
    """PR, CO, PR in the canonical tuple; the file has one CAS for PR and one for CO."""
    remit, claim, kw = paid_case()
    mixed = (_adj("PR", "3", "20.00"), _adj("CO", "45", "62.00"), _adj("PR", "2", "6.80"))
    return _with_line(remit, 0, adjustments=mixed), claim, kw


VARIANTS_835 = {
    "SH Plan C": _plan_c,
    "five claim RARCs": _five_claim_rarcs,
    "six adjustments in one CAS": _six_adjustments_in_one_cas,
    "two line RARCs": _two_line_rarcs,
    "OA and PI groups": _other_adjustment_groups,
    "modifiers and fractional units": _modifiers_and_fractional_units,
    "replacement claim": _replacement_claim,
    "groups not adjacent": _groups_not_adjacent,
}


@pytest.mark.parametrize("variant", sorted(VARIANTS_835))
def test_oracle_agrees_on_rendered_835_files_the_fixtures_do_not_cover(variant: str) -> None:
    remit, claim, kw = VARIANTS_835[variant]()
    text = r835.render_835(remit, claim, **kw)
    assert _any_adjustment_order(oracle_835_key_values(text)) == _any_adjustment_order(canonical_835_key_values(remit))


@pytest.mark.parametrize("variant", sorted(VARIANTS_835))
def test_oracle_and_our_835_parser_read_the_same_key_values_from_rendered_files(variant: str) -> None:
    remit, claim, kw = VARIANTS_835[variant]()
    text = r835.render_835(remit, claim, **kw)
    ours = p835.parse_835(text, **_lookups(remit, claim))
    assert oracle_835_key_values(text) == canonical_835_key_values(ours)


# ---------------------------------------------------------------- the comparison itself notices a difference

# Each entry changes one §5 value in a fixture file and leaves the file one the oracle still reads: the amounts that
# the oracle balances itself are moved between two places so the totals stay the same.
EDITS_835 = {
    "payment amount": ("line_bundling_denial", [("BPR*I*90.00*", "BPR*I*91.00*")]),
    "claim ID": ("line_bundling_denial", [("CLP*TH-0003*", "CLP*TH-0009*")]),
    "CLP status": ("line_bundling_denial", [("CLP*TH-0003*1*", "CLP*TH-0003*4*")]),
    "patient responsibility": ("line_bundling_denial", [("*90.00*30.00*", "*90.00*31.00*")]),
    "line procedure code": ("line_bundling_denial", [("SVC*HC:ZZ030*", "SVC*HC:ZZ031*")]),
    "line charge": ("line_bundling_denial", [("SVC*HC:ZZ030*35.00*", "SVC*HC:ZZ030*36.00*")]),
    "line paid": ("line_bundling_denial", [("*200.00*90.00**1~", "*200.00*89.00**1~")]),
    "line units": ("line_bundling_denial", [("*35.00*0.00**1~", "*35.00*0.00**2~")]),
    "line service date": ("paid_zero_deductible", [("DTM*472*20260603~", "DTM*472*20260604~")]),
    "line group": ("line_bundling_denial", [("CAS*CO*97*", "CAS*OA*97*")]),
    "line CARC": ("line_bundling_denial", [("CAS*CO*97*", "CAS*CO*96*")]),
    "line adjustment amounts": ("line_bundling_denial", [("CAS*PR*3*20.00**2*10.00~", "CAS*PR*3*19.00**2*11.00~")]),
    "line RARC": ("line_bundling_denial", [("LQ*HE*M15~", "LQ*HE*N20~")]),
    "claim group": ("claim_denial", [("CAS*CO*A1*", "CAS*PI*A1*")]),
    "claim CARC": ("claim_denial", [("CAS*CO*A1*", "CAS*CO*16*")]),
    "claim adjustment amounts": ("claim_denial", [("CAS*CO*A1*150.00~", "CAS*CO*A1*100.00**A1*50.00~")]),
    "claim RARC": ("claim_denial", [("MOA***MA04~", "MOA***N479~")]),
}

EDITS_837P = {
    "claim ID": ("prior_auth", [("CLM*TH-0901*", "CLM*TH-0909*")]),
    "line procedure code": ("prior_auth", [("SV1*HC:ZZ020*", "SV1*HC:ZZ021*")]),
    "line charges": ("modifiers_two_dx", [("ZZ004:GT*170.00*", "ZZ004:GT*171.00*"),
                                          ("T1014:GT:U1*15.00*", "T1014:GT:U1*14.00*")]),
    "line units": ("prior_auth", [("*UN*1***", "*UN*2***")]),
    "line service date": ("prior_auth", [("DTP*472*D8*20260302~", "DTP*472*D8*20260303~")]),
}  # fmt: skip

# Changes the oracle refuses outright, because it balances these amounts itself (FACT: x12sdk 3.2.0 model validators).
REFUSED_835 = {
    "total charge": ("line_bundling_denial", [("*1*235.00*", "*1*236.00*")]),
    "paid": ("line_bundling_denial", [("*235.00*90.00*", "*235.00*91.00*")]),
    "one adjustment amount": ("line_bundling_denial", [("CAS*CO*97*35.00~", "CAS*CO*97*34.00~")]),
}
REFUSED_837P = {
    "total charge": ("prior_auth", [("CLM*TH-0901*85.00*", "CLM*TH-0901*86.00*")]),
    "one line charge": ("prior_auth", [("SV1*HC:ZZ020*85.00*", "SV1*HC:ZZ020*86.00*")]),
}


def _edited(folder: str, suffix: str, name: str, edits: list[tuple[str, str]]) -> str:
    text = (FIXTURES / folder / f"{name}.{suffix}").read_text()
    for old, new in edits:
        assert text.count(old) == 1, f"test setup: {old!r} must occur exactly once"
        text = text.replace(old, new)
    return text


@pytest.mark.parametrize("value", sorted(EDITS_835))
def test_a_changed_835_value_is_a_disagreement(value: str) -> None:
    """Each §5 value in turn: change it in the file only, and the oracle's reading no longer equals ours."""
    name, edits = EDITS_835[value]
    remit, _, _ = CASES_835[name]()
    text = _edited("835", "835", name, edits)
    assert _any_adjustment_order(oracle_835_key_values(text)) != _any_adjustment_order(canonical_835_key_values(remit))


@pytest.mark.parametrize("value", sorted(EDITS_837P))
def test_a_changed_837p_value_is_a_disagreement(value: str) -> None:
    name, edits = EDITS_837P[value]
    claim, _, _ = case_837p(name)
    assert oracle_837p_key_values(_edited("837p", "edi", name, edits)) != canonical_837p_key_values(claim)


@pytest.mark.parametrize("value", sorted(REFUSED_835))
def test_the_oracle_refuses_an_835_whose_claim_does_not_balance(value: str) -> None:
    """So "parses without error" already says CLP03 − CLP04 = Σ CAS for every fixture, by the oracle's own sum."""
    with pytest.raises(ValidationError, match="Unable to balance charge amount"):
        _oracle(_edited("835", "835", *REFUSED_835[value]))


@pytest.mark.parametrize("value", sorted(REFUSED_837P))
def test_the_oracle_refuses_an_837p_whose_lines_do_not_add_up_to_the_claim_total(value: str) -> None:
    with pytest.raises(ValidationError, match="Claim Amount .* != Service Line Total"):
        _oracle(_edited("837p", "edi", *REFUSED_837P[value]))
