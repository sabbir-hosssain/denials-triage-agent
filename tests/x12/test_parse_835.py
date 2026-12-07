"""835 parser (docs/X12_SUBSET.md §4): one remittance file → canonical `Remit`, balanced on every parse.

The fixtures are the four canonical cases and hand-written golden files of the renderer's tests
(tests/x12/test_render_835.py, tests/fixtures/x12/835/). The round trip is canonical → 835 → canonical; party names
and addresses are in the file but not in what the parser returns (§4). Files the parser must refuse are made by
editing the body of a rendered file and re-wrapping it in a valid envelope, so only the edit is wrong.
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from test_render_835 import (  # the renderer's canonical cases: one set of 835 fixtures for both directions
    CASES,
    claim_denial_case,
    line_bundling_case,
    paid_case,
    zero_paid_case,
)

from triage.schema import Adjustment, Claim, ClaimAdjudication, Party, Remit
from triage.x12 import envelope as env
from triage.x12 import parse_835 as p835
from triage.x12 import render_835 as r835

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "x12"
D = Decimal
Body = list[list[str]]


# ---------------------------------------------------------------- helpers


def _lookups(remit: Remit, claim: Claim) -> dict:
    """What the file doesn't carry: the patient's ID (by member ID) and the payee's party ID (by provider ID)."""
    return {
        "patient_ids": {claim.coverage.member_id: claim.patient.id},
        "payee_ids": {remit.payee.npi_like: remit.payee.id},
    }


def _parse_case(case) -> Remit:
    remit, claim, kw = case()
    return p835.parse_835(r835.render_835(remit, claim, **kw), **_lookups(remit, claim))


def _without_names_and_addresses(remit: Remit) -> Remit:
    """§4: the round trip holds except for party names and addresses."""

    def strip(party: Party) -> Party:
        return party.model_copy(update={"name": "", "address": None})

    return remit.model_copy(update={"payer": strip(remit.payer), "payee": strip(remit.payee)})


def _edit(model, **changes):
    return model.model_copy(update=changes)


def _with_adjudication(remit: Remit, **changes) -> Remit:
    return _edit(remit, claims=(_edit(remit.claims[0], **changes),))


def _with_line(remit: Remit, index: int, **changes) -> Remit:
    lines = list(remit.claims[0].lines)
    lines[index] = _edit(lines[index], **changes)
    return _with_adjudication(remit, lines=tuple(lines))


def _adj(group: str, carc: str, amount: str) -> Adjustment:
    return Adjustment(group=group, carc=carc, amount=D(amount))


def _tampered(case, change: Callable[[Body], None]) -> tuple[str, dict]:
    """The case's file with its body edited and a fresh, valid envelope around it; and the case's lookups."""
    remit, claim, kw = case()
    envelope, body = env.parse(r835.render_835(remit, claim, **kw))
    segments = [list(s) for s in body]
    change(segments)
    return env.render(envelope, [tuple(s) for s in segments]), _lookups(remit, claim)


def _at(body: Body, *prefix: str) -> int:
    """Index of the only segment that starts with these elements."""
    hits = [i for i, s in enumerate(body) if s[: len(prefix)] == list(prefix)]
    assert len(hits) == 1, f"test setup: expected one segment starting {prefix}, found {len(hits)}"
    return hits[0]


def _set(index: int, value: str, *prefix: str) -> Callable[[Body], None]:
    """Replace one element of the only segment that starts with `prefix`."""

    def change(body: Body) -> None:
        body[_at(body, *prefix)][index] = value

    return change


def _drop(*prefix: str) -> Callable[[Body], None]:
    return lambda body: body.pop(_at(body, *prefix)) and None


def _insert_after(new: list[str], *prefix: str) -> Callable[[Body], None]:
    return lambda body: body.insert(_at(body, *prefix) + 1, new)


def _replace(new: list[list[str]], *prefix: str) -> Callable[[Body], None]:
    def change(body: Body) -> None:
        i = _at(body, *prefix)
        body[i : i + 1] = new

    return change


# ---------------------------------------------------------------- round trip (X12_SUBSET §4)


@pytest.mark.parametrize("name", sorted(CASES))
def test_round_trip_canonical_to_835_to_canonical(name: str) -> None:
    remit, _, _ = CASES[name]()
    parsed = _parse_case(CASES[name])
    assert _without_names_and_addresses(parsed) == _without_names_and_addresses(remit)


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_hand_written_golden_file_parses_to_the_canonical_remit(name: str) -> None:
    remit, claim, _ = CASES[name]()
    text = (FIXTURES / "835" / f"{name}.835").read_text()  # with its trailing newline, which §1 allows
    parsed = p835.parse_835(text, **_lookups(remit, claim))
    assert _without_names_and_addresses(parsed) == _without_names_and_addresses(remit)


@pytest.mark.parametrize("name", sorted(CASES))
def test_rendering_the_parsed_remit_gives_the_same_file(name: str) -> None:
    """835 → canonical → 835: nothing the renderer needs from the remit is lost (the names come from the parties)."""
    remit, claim, kw = CASES[name]()
    text = r835.render_835(remit, claim, **kw)
    parsed = p835.parse_835(text, **_lookups(remit, claim))
    with_names = _edit(parsed, payer=remit.payer, payee=remit.payee)
    assert r835.render_835(with_names, claim, **kw) == text


@pytest.mark.parametrize("name", sorted(CASES))
def test_parse_returns_validated_canonical_objects(name: str) -> None:
    parsed = _parse_case(CASES[name])
    assert isinstance(parsed, Remit)
    assert all(isinstance(c, ClaimAdjudication) for c in parsed.claims)
    assert Remit.model_validate(parsed.model_dump()) == parsed  # every schema validator accepts it


@pytest.mark.parametrize("name", sorted(CASES))
def test_names_and_addresses_are_in_the_file_but_not_in_the_parsed_remit(name: str) -> None:
    remit, claim, kw = CASES[name]()
    text = r835.render_835(remit, claim, **kw)
    first, _, last = claim.patient.name.rpartition(" ")
    address = remit.payer.address
    in_file = [remit.payer.name, remit.payee.name, first, last, address.line1, address.city]
    assert all(value in text for value in in_file)

    parsed = p835.parse_835(text, **_lookups(remit, claim))
    dumped = parsed.model_dump_json()
    assert not any(value in dumped for value in in_file)
    assert parsed.payer.address is None and parsed.payee.address is None


def test_round_trip_keeps_every_claim_and_line_rarc_in_order() -> None:
    remit, claim, kw = claim_denial_case()
    remit = _with_adjudication(remit, claim_rarcs=("MA04", "N479", "N4"))
    parsed = p835.parse_835(r835.render_835(remit, claim, **kw), **_lookups(remit, claim))
    assert parsed.claims[0].claim_rarcs == ("MA04", "N479", "N4")

    remit, claim, kw = line_bundling_case()
    remit = _with_line(remit, 1, rarcs=("M15", "N20"))
    parsed = p835.parse_835(r835.render_835(remit, claim, **kw), **_lookups(remit, claim))
    assert [ln.rarcs for ln in parsed.claims[0].lines] == [(), ("M15", "N20")]


def test_round_trip_keeps_modifiers_and_fractional_units() -> None:
    remit, claim, kw = paid_case()
    remit = _with_line(remit, 0, modifiers=("GT", "U1"), units=D("1.5"))
    parsed = p835.parse_835(r835.render_835(remit, claim, **kw), **_lookups(remit, claim))
    assert _without_names_and_addresses(parsed) == _without_names_and_addresses(remit)
    assert parsed.claims[0].lines[0].modifiers == ("GT", "U1")
    assert parsed.claims[0].lines[0].units == D("1.5")


@pytest.mark.parametrize("plan_type", ["commercial", "medicaid_mco", "ma_like"])
def test_plan_type_comes_back_from_the_filing_indicator(plan_type: str) -> None:
    remit, claim, kw = paid_case()
    remit = _with_adjudication(remit, plan_type=plan_type)
    parsed = p835.parse_835(r835.render_835(remit, claim, **kw), **_lookups(remit, claim))
    assert parsed.claims[0].plan_type == plan_type


def test_six_adjustments_in_one_cas_come_back_as_six() -> None:
    remit, claim, kw = claim_denial_case()
    six = tuple(_adj("CO", "A1", "25.00") for _ in range(6))
    remit = _with_adjudication(remit, claim_adjustments=six)
    parsed = p835.parse_835(r835.render_835(remit, claim, **kw), **_lookups(remit, claim))
    assert parsed.claims[0].claim_adjustments == six


def test_adjustments_come_back_in_file_order_grouped_as_the_cas_segments_are() -> None:
    """decisions/15.md: the renderer writes one CAS per group, so adjustments of one group that weren't adjacent
    come back adjacent. Nothing is lost; only remits whose adjustments are already grouped round-trip exactly."""
    remit, claim, kw = paid_case()
    mixed = (_adj("PR", "3", "20.00"), _adj("CO", "45", "62.00"), _adj("PR", "2", "6.80"))
    remit = _with_line(remit, 0, adjustments=mixed)
    parsed = p835.parse_835(r835.render_835(remit, claim, **kw), **_lookups(remit, claim))
    assert parsed.claims[0].lines[0].adjustments == (mixed[0], mixed[2], mixed[1])


def test_a_replacement_claims_remit_parses_like_an_original() -> None:
    """CLP09 (frequency code) is checked and dropped: `ClaimAdjudication` has no field for it."""
    remit, claim, kw = paid_case()
    text = r835.render_835(remit, _edit(claim, frequency_code="7"), **kw)
    parsed = p835.parse_835(text, **_lookups(remit, claim))
    assert _without_names_and_addresses(parsed) == _without_names_and_addresses(remit)


# ---------------------------------------------------------------- what the file doesn't carry


@pytest.mark.parametrize(
    "case,status",
    [(paid_case, "paid"), (zero_paid_case, "paid"), (line_bundling_case, "partially_paid"),
     (claim_denial_case, "denied")],
)  # fmt: skip
def test_status_is_read_from_clp02_and_the_adjustments(case, status: str) -> None:
    """CLP02 `1` covers `paid` and `partially_paid` (§4); a denial adjustment on the claim tells them apart."""
    assert _parse_case(case).claims[0].status == status


def test_patient_id_comes_from_the_member_id_lookup_never_from_the_name() -> None:
    remit, claim, kw = paid_case()
    text = r835.render_835(remit, claim, **kw)
    lookups = _lookups(remit, claim) | {"patient_ids": {"A100000001": "PT-777"}}
    assert p835.parse_835(text, **lookups).claims[0].patient_id == "PT-777"
    assert p835.parse_835(text, **lookups).claims[0].member_id == "A100000001"


def test_a_member_id_missing_from_the_lookup_is_refused() -> None:
    remit, claim, kw = paid_case()
    text = r835.render_835(remit, claim, **kw)
    with pytest.raises(p835.Parse835Error, match="A100000001"):
        p835.parse_835(text, **_lookups(remit, claim) | {"patient_ids": {}})


def test_a_payee_missing_from_the_lookup_is_refused() -> None:
    remit, claim, kw = paid_case()
    text = r835.render_835(remit, claim, **kw)
    with pytest.raises(p835.Parse835Error, match="1000000001"):
        p835.parse_835(text, **_lookups(remit, claim) | {"payee_ids": {}})


@pytest.mark.parametrize("case,payer_id", [(paid_case, "SH-PLAN-A"), (claim_denial_case, "SH-PLAN-B")])
def test_payer_and_payee_identifiers_come_from_the_file(case, payer_id: str) -> None:
    parsed = _parse_case(case)
    assert (parsed.payer.id, parsed.payer.role) == (payer_id, "payer")
    assert parsed.payer.tax_id_like == {"SH-PLAN-A": "900000011", "SH-PLAN-B": "900000012"}[payer_id]
    assert (parsed.payee.id, parsed.payee.role) == ("BP-001", "billing_provider")
    assert (parsed.payee.npi_like, parsed.payee.tax_id_like) == ("1000000001", "900000001")


def test_header_values() -> None:
    parsed = _parse_case(line_bundling_case)
    assert (parsed.payment_amount, parsed.payment_method) == (D("90.00"), "CHK")
    assert (parsed.payment_date, parsed.trace_number) == (date(2026, 5, 19), "CHK0000003")
    parsed = _parse_case(claim_denial_case)
    assert (parsed.payment_amount, parsed.payment_method) == (D("0.00"), "NON")


# ---------------------------------------------------------------- segments outside the subset


@pytest.mark.parametrize(
    "segment",
    [
        ["PLB", "1000000001", "20261231", "WO", "10.00"],  # provider-level adjustment: "No PLB segments" (§4)
        ["TS3", "1000000001", "02", "20261231", "1", "150.00"],
        ["RDM", "BM", "CLAIMS"],
        ["ZZZ", "1"],
    ],
)
@pytest.mark.parametrize("after", [("LX",), ("DTM", "405"), ("AMT", "B6")])
def test_a_segment_outside_the_subset_is_refused_by_name(segment: list[str], after: tuple[str, ...]) -> None:
    text, lookups = _tampered(zero_paid_case, _insert_after(segment, *after))
    with pytest.raises(p835.Parse835Error, match=rf"{segment[0]}.*outside the 835 subset"):
        p835.parse_835(text, **lookups)


def test_a_file_that_is_not_an_835_is_refused() -> None:
    text = (FIXTURES / "837p" / "prior_auth.edi").read_text()
    with pytest.raises(p835.Parse835Error, match="835"):
        p835.parse_835(text, patient_ids={}, payee_ids={})


def test_a_broken_envelope_is_refused_by_the_envelope_parser() -> None:
    remit, claim, kw = paid_case()
    production = r835.render_835(remit, claim, **kw).replace("*0*T*:~", "*0*P*:~")  # ISA15 must be T (invariant 7)
    with pytest.raises(env.EnvelopeError, match="ISA15"):
        p835.parse_835(production, **_lookups(remit, claim))


def test_an_835_addressed_to_someone_else_is_refused() -> None:
    remit, claim, kw = paid_case()
    _, body = env.parse(r835.render_835(remit, claim, **kw))
    backwards = env.Envelope(transaction_set="835", sender_id="TELEHEALTHSH", receiver_id="SHPLANA",
                             created=kw["created"], scenario_number=kw["scenario_number"])  # fmt: skip
    with pytest.raises(p835.Parse835Error):
        p835.parse_835(env.render(backwards, body), **_lookups(remit, claim))


# ---------------------------------------------------------------- subset segments in the wrong place or shape

STRUCTURE = {
    "no BPR": (zero_paid_case, _drop("BPR"), "BPR"),
    "no TRN": (zero_paid_case, _drop("TRN"), "TRN"),
    "no payer address": (zero_paid_case, _drop("N3"), "N3"),
    "no payee tax ID": (zero_paid_case, _drop("REF"), "REF"),
    "no LX": (zero_paid_case, _drop("LX"), "LX"),
    "no patient": (zero_paid_case, _drop("NM1"), "NM1"),
    "no claim date": (zero_paid_case, _drop("DTM", "232"), "DTM"),
    "no service date": (zero_paid_case, _drop("DTM", "472"), "DTM"),
    "no allowed amount": (zero_paid_case, _drop("AMT"), "AMT"),
    "CAS after AMT": (zero_paid_case, _insert_after(["CAS", "OA", "23", "0.00"], "AMT"), "CAS"),
    "MOA after the claim date": (claim_denial_case, _insert_after(["MOA", "", "", "N479"], "DTM", "232"), "MOA"),
    "a second claim": (claim_denial_case,
                       lambda body: body.extend([s[:] for s in body[_at(body, "CLP"):]]), "one claim"),
    "a second LX": (claim_denial_case, lambda body: body.append(["LX", "2"]), "one claim"),
    "payee before payer": (zero_paid_case,
                           lambda body: body.insert(_at(body, "N1", "PR"), body.pop(_at(body, "N1", "PE"))), "N1"),
}


@pytest.mark.parametrize("name", sorted(STRUCTURE))
def test_a_missing_or_misplaced_segment_is_refused_by_name(name: str) -> None:
    case, change, message = STRUCTURE[name]
    text, lookups = _tampered(case, change)
    with pytest.raises(p835.Parse835Error, match=message):
        p835.parse_835(text, **lookups)


VALUES = {
    "ACH payment": (paid_case, _set(4, "ACH", "BPR"), "ACH"),
    "BPR01 does not fit the method": (paid_case, _set(1, "H", "BPR"), "BPR01"),
    "bank identifier present": (paid_case, _set(9, "0123456789", "BPR"), "BPR"),
    "debit": (paid_case, _set(3, "D", "BPR"), "BPR03"),
    "payment date is no date": (paid_case, _set(16, "20261340", "BPR"), "BPR16"),
    "TRN01": (paid_case, _set(1, "3", "TRN"), "TRN01"),
    "TRN03 is not 1 + tax ID": (paid_case, _set(3, "900000011", "TRN"), "TRN03"),
    "production date qualifier": (paid_case, _set(1, "050", "DTM", "405"), "DTM01"),
    "N1 for another party": (paid_case, _set(1, "PT", "N1", "PE"), "N101"),
    "payee ID qualifier": (paid_case, _set(3, "FI", "N1", "PE"), "N103"),
    "payer contact": (paid_case, _set(1, "CX", "PER"), "PER01"),
    "REF qualifier": (paid_case, _set(1, "EV", "REF"), "REF01"),
    "LX number": (paid_case, _set(1, "2", "LX"), "LX01"),
    "reversal": (claim_denial_case, _set(2, "22", "CLP"), "reversed"),
    "unknown claim status": (claim_denial_case, _set(2, "2", "CLP"), "CLP02"),
    "CI filing indicator": (paid_case, _set(6, "CI", "CLP"), "CLP06"),
    "facility type": (paid_case, _set(8, "11", "CLP"), "CLP08"),
    "frequency code": (paid_case, _set(9, "8", "CLP"), "CLP09"),
    "charge without cents": (claim_denial_case, _set(3, "150", "CLP"), "CLP03"),
    "charge as an exponent": (claim_denial_case, _set(3, "1.5E+2", "CLP"), "CLP03"),
    "negative payment": (claim_denial_case, _set(4, "-0.00", "CLP"), "CLP04"),
    "unknown CAS group": (claim_denial_case, _set(1, "CR", "CAS"), "CAS01"),
    "CAS amount is not money": (claim_denial_case, _set(3, "150.0", "CAS"), "CAS"),
    "CAS with a quantity": (claim_denial_case, lambda body: body[_at(body, "CAS")].append("1"), "quantity"),
    "CAS with a quantity between pairs": (line_bundling_case, _set(4, "1", "CAS", "PR"), "quantity"),
    "CAS with a reason and no amount": (claim_denial_case, lambda body: body[_at(body, "CAS")].extend(["", "45"]),
                                        "CAS"),
    "seven pairs in one CAS": (claim_denial_case,
                               _replace([["CAS", "CO", *["A1", "20.00", ""] * 6, "A1", "30.00"]], "CAS"), "6"),
    "two CAS for one group": (claim_denial_case,
                              _replace([["CAS", "CO", "A1", "100.00"], ["CAS", "CO", "A1", "50.00"]], "CAS"),
                              "one CAS per group"),
    "MOA01 filled": (claim_denial_case, _set(1, "0.80", "MOA"), "MOA"),
    "MOA with an empty remark": (claim_denial_case, lambda body: body[_at(body, "MOA")].extend(["", "N479"]), "MOA"),
    "claim date qualifier": (claim_denial_case, _set(1, "233", "DTM", "232"), "DTM01"),
    "SVC qualifier": (zero_paid_case, _set(1, "NU:ZZ003:GT", "SVC"), "SVC01"),
    "SVC without a code": (zero_paid_case, _set(1, "HC", "SVC"), "SVC01"),
    "SVC04 filled": (zero_paid_case, _set(4, "0450", "SVC"), "SVC04"),
    "units are not a number": (zero_paid_case, _set(5, "one", "SVC"), "SVC05"),
    "service date is no date": (zero_paid_case, _set(2, "2026-06-03", "DTM", "472"), "DTM02"),
    "AMT qualifier": (zero_paid_case, _set(1, "AU", "AMT"), "AMT01"),
    "LQ qualifier": (line_bundling_case, _set(1, "RX", "LQ"), "LQ01"),
    "a CLP with too few elements": (claim_denial_case, lambda body: body[_at(body, "CLP")].pop(), "CLP"),
    "an N4 with too many elements": (paid_case, lambda body: body[_at(body, "N4")].append("US"), "N4"),
}


@pytest.mark.parametrize("name", sorted(VALUES))
def test_a_value_outside_the_subset_is_refused_with_its_element(name: str) -> None:
    case, change, message = VALUES[name]
    text, lookups = _tampered(case, change)
    with pytest.raises(p835.Parse835Error, match=message):
        p835.parse_835(text, **lookups)


@pytest.mark.parametrize(
    "change",
    [
        _set(1, "HC:XX003:GT", "SVC"),  # not a procedure-code shape the schema allows
        _set(2, "ABCD", "CAS", "PR"),  # not a CARC shape
        _insert_after(["LQ", "HE", "X1"], "AMT"),  # not a RARC shape
    ],
)
def test_a_file_that_is_not_a_valid_canonical_remit_is_refused(change) -> None:
    text, lookups = _tampered(zero_paid_case, change)
    with pytest.raises(p835.Parse835Error):
        p835.parse_835(text, **lookups)


def test_a_denied_claim_with_a_payment_is_refused() -> None:
    text, lookups = _tampered(paid_case, _set(2, "4", "CLP"))
    with pytest.raises(p835.Parse835Error):
        p835.parse_835(text, **lookups)


@pytest.mark.parametrize(
    "change",
    [
        _set(1, "IL", "NM1"),
        _set(8, "II", "NM1"),
        _set(5, "Q", "NM1"),
        lambda body: body[_at(body, "NM1")].append("extra"),
    ],
)
def test_errors_about_the_patient_segment_never_quote_the_name(change) -> None:
    """Invariant 4: an error message can reach a log or a tool result, so it must not carry the patient's name."""
    text, lookups = _tampered(paid_case, change)
    with pytest.raises(p835.Parse835Error, match="NM1") as raised:
        p835.parse_835(text, **lookups)
    assert "Brenwick" not in str(raised.value) and "Odalys" not in str(raised.value)


# ---------------------------------------------------------------- balancing (asserted on every parse, §4)

UNBALANCED = {
    "line: charge − paid ≠ Σ CAS": _set(3, "80.01", "CAS", "CO", "45"),
    "line: paid": _set(3, "90.01", "SVC", "HC:ZZ001:GT"),
    "claim: CLP03 − CLP04 ≠ Σ CAS": _set(3, "236.00", "CLP"),
    "claim: CLP05 ≠ Σ PR": _set(5, "30.01", "CLP"),
    "remit: BPR02 ≠ Σ CLP04": _set(2, "90.01", "BPR"),
}


@pytest.mark.parametrize("name", sorted(UNBALANCED))
def test_a_file_that_does_not_balance_is_refused(name: str) -> None:
    text, lookups = _tampered(line_bundling_case, UNBALANCED[name])
    with pytest.raises(r835.RemitBalanceError):
        p835.parse_835(text, **lookups)


def test_an_unbalanced_claim_level_adjustment_is_refused() -> None:
    text, lookups = _tampered(claim_denial_case, _set(3, "149.99", "CAS"))
    with pytest.raises(r835.RemitBalanceError):
        p835.parse_835(text, **lookups)
