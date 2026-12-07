"""835 renderer (docs/X12_SUBSET.md §4): canonical Remit → one remittance file, balanced on every render.

The canonical objects below are invented for these tests. The golden files in tests/fixtures/x12/835/ were written
by hand from the §4 table, before the renderer existed. The oracle-marked test at the end parses those golden
files with the pinned x12sdk and compares the §5 key values (E1.6 extends it to generated files).
"""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from triage.schema import (
    Address,
    Adjustment,
    Claim,
    ClaimAdjudication,
    Coverage,
    LineAdjudication,
    Party,
    Remit,
    ServiceLine,
)
from triage.x12 import envelope as env
from triage.x12 import render_835 as r835

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "x12" / "835"
D = Decimal

# ---------------------------------------------------------------- canonical fixtures (synthetic)

PAYEE = Party(id="BP-001", name="TeleHealthSH", role="billing_provider", npi_like="1000000001",
              tax_id_like="900000001", address=Address(line1="100 Sample Row", city="Fairview", state="OH", zip="44000"))  # fmt: skip
PLAN_A = Party(id="SH-PLAN-A", name="SH Plan A", role="payer", tax_id_like="900000011",
               address=Address(line1="1 Payer Plaza", city="Fairview", state="OH", zip="44000"))  # fmt: skip
PLAN_B = Party(id="SH-PLAN-B", name="SH Plan B", role="payer", tax_id_like="900000012",
               address=Address(line1="2 Payer Plaza", city="Marlow", state="TX", zip="75000"))  # fmt: skip


def _patient(patient_id: str, name: str) -> Party:
    return Party(id=patient_id, name=name, role="patient", birth_date=date(1984, 3, 12), sex="F")


def _claim(claim_id: str, patient: Party, payer: Party, member_id: str, plan_type: str,
           lines: list[tuple[str, tuple[str, ...], str]], service_date: date, **kw) -> Claim:  # fmt: skip
    service_lines = tuple(
        ServiceLine(line_no=i, procedure_code=code, modifiers=mods, units=D("1"), charge=D(charge),
                    service_date=service_date)
        for i, (code, mods, charge) in enumerate(lines, start=1)
    )
    return Claim(
        claim_id=claim_id,
        billing_provider=PAYEE,
        patient=patient,
        coverage=Coverage(payer_id=payer.id, member_id=member_id, plan_type=plan_type,
                          effective_from=date(2025, 1, 1)),
        diagnoses=("I10",),
        lines=service_lines,
        total_charge=sum((ln.charge for ln in service_lines), D("0.00")),
        submitted_on=service_date,
        **kw,
    )


def _adj(group: str, carc: str, amount: str) -> Adjustment:
    return Adjustment(group=group, carc=carc, amount=D(amount))


def paid_case() -> tuple[Remit, Claim, dict]:
    """Paid, SH Plan A (commercial), check: CO-45 on both lines, PR copay and coinsurance."""
    service = date(2026, 3, 2)
    claim = _claim("TH-0001", _patient("PT-001", "Odalys Brenwick"), PLAN_A, "A100000001", "commercial",
                   [("ZZ003", ("GT",), "150.00"), ("G2211", (), "40.00")], service)  # fmt: skip
    lines = (
        LineAdjudication(line_no=1, procedure_code="ZZ003", modifiers=("GT",), units=D("1"), service_date=service,
                         charge=D("150.00"), allowed=D("88.00"), paid=D("61.20"),
                         adjustments=(_adj("CO", "45", "62.00"), _adj("PR", "3", "20.00"), _adj("PR", "2", "6.80"))),
        LineAdjudication(line_no=2, procedure_code="G2211", units=D("1"), service_date=service,
                         charge=D("40.00"), allowed=D("24.00"), paid=D("21.60"),
                         adjustments=(_adj("CO", "45", "16.00"), _adj("PR", "2", "2.40"))),
    )  # fmt: skip
    adjudication = ClaimAdjudication(
        claim_id="TH-0001", payer_claim_ref="PA-0001", patient_id="PT-001", member_id="A100000001",
        plan_type="commercial", status="paid", charge=D("190.00"), paid=D("82.80"),
        patient_responsibility=D("29.20"), lines=lines,
    )  # fmt: skip
    remit = Remit(payer=PLAN_A, payee=PAYEE, payment_amount=D("82.80"), payment_method="CHK",
                  payment_date=date(2026, 3, 10), trace_number="CHK0000001", claims=(adjudication,))  # fmt: skip
    return remit, claim, {"scenario_number": 1, "created": datetime(2026, 3, 10, 9, 0)}


def zero_paid_case() -> tuple[Remit, Claim, dict]:
    """Processed, nothing paid, not a denial (gate-1b): the whole allowed amount goes to the deductible."""
    service = date(2026, 6, 3)
    claim = _claim("TH-0004", _patient("PT-003", "Maren Holloway"), PLAN_A, "A100000003", "commercial",
                   [("ZZ003", ("GT",), "150.00")], service)  # fmt: skip
    line = LineAdjudication(line_no=1, procedure_code="ZZ003", modifiers=("GT",), units=D("1"), service_date=service,
                            charge=D("150.00"), allowed=D("88.00"), paid=D("0.00"),
                            adjustments=(_adj("CO", "45", "62.00"), _adj("PR", "1", "88.00")))  # fmt: skip
    adjudication = ClaimAdjudication(
        claim_id="TH-0004", payer_claim_ref="PA-0004", patient_id="PT-003", member_id="A100000003",
        plan_type="commercial", status="paid", charge=D("150.00"), paid=D("0.00"),
        patient_responsibility=D("88.00"), lines=(line,),
    )  # fmt: skip
    remit = Remit(payer=PLAN_A, payee=PAYEE, payment_amount=D("0.00"), payment_method="NON",
                  payment_date=date(2026, 6, 16), trace_number="NON0000004", claims=(adjudication,))  # fmt: skip
    return remit, claim, {"scenario_number": 4, "created": datetime(2026, 6, 16, 8, 45)}


def claim_denial_case() -> tuple[Remit, Claim, dict]:
    """Claim-level denial, SH Plan B (Medicaid MCO), nothing paid: one claim CAS, a claim RARC, no lines."""
    service = date(2026, 4, 1)
    claim = _claim("TH-0002", _patient("PT-009", "Linnea Ashgrove"), PLAN_B, "B20000001", "medicaid_mco",
                   [("ZZ003", ("GT",), "150.00")], service)  # fmt: skip
    adjudication = ClaimAdjudication(
        claim_id="TH-0002", payer_claim_ref="PB-0002", patient_id="PT-009", member_id="B20000001",
        plan_type="medicaid_mco", status="denied", charge=D("150.00"), paid=D("0.00"),
        patient_responsibility=D("0.00"), claim_adjustments=(_adj("CO", "A1", "150.00"),), claim_rarcs=("MA04",),
    )  # fmt: skip
    remit = Remit(payer=PLAN_B, payee=PAYEE, payment_amount=D("0.00"), payment_method="NON",
                  payment_date=date(2026, 4, 14), trace_number="NON0000002", claims=(adjudication,))  # fmt: skip
    return remit, claim, {"scenario_number": 2, "created": datetime(2026, 4, 14, 10, 30)}


def line_bundling_case() -> tuple[Remit, Claim, dict]:
    """Line-level bundling denial, SH Plan A, check: line 1 paid, line 2 denied CO-97 with a line RARC."""
    service = date(2026, 5, 6)
    claim = _claim("TH-0003", _patient("PT-002", "Tavish Lorrimer"), PLAN_A, "A100000002", "commercial",
                   [("ZZ001", ("GT",), "200.00"), ("ZZ030", (), "35.00")], service)  # fmt: skip
    lines = (
        LineAdjudication(line_no=1, procedure_code="ZZ001", modifiers=("GT",), units=D("1"), service_date=service,
                         charge=D("200.00"), allowed=D("120.00"), paid=D("90.00"),
                         adjustments=(_adj("CO", "45", "80.00"), _adj("PR", "3", "20.00"), _adj("PR", "2", "10.00"))),
        LineAdjudication(line_no=2, procedure_code="ZZ030", units=D("1"), service_date=service,
                         charge=D("35.00"), allowed=D("0.00"), paid=D("0.00"),
                         adjustments=(_adj("CO", "97", "35.00"),), rarcs=("M15",)),
    )  # fmt: skip
    adjudication = ClaimAdjudication(
        claim_id="TH-0003", payer_claim_ref="PA-0003", patient_id="PT-002", member_id="A100000002",
        plan_type="commercial", status="partially_paid", charge=D("235.00"), paid=D("90.00"),
        patient_responsibility=D("30.00"), lines=lines,
    )  # fmt: skip
    remit = Remit(payer=PLAN_A, payee=PAYEE, payment_amount=D("90.00"), payment_method="CHK",
                  payment_date=date(2026, 5, 19), trace_number="CHK0000003", claims=(adjudication,))  # fmt: skip
    return remit, claim, {"scenario_number": 3, "created": datetime(2026, 5, 19, 14, 15)}


CASES = {
    "paid_co45_pr": paid_case,
    "claim_denial": claim_denial_case,
    "line_bundling_denial": line_bundling_case,
    "paid_zero_deductible": zero_paid_case,
}


def _render(case) -> str:
    remit, claim, kw = case()
    return r835.render_835(remit, claim, **kw)


def _body(text: str) -> list[list[str]]:
    """Independent tokenizer: the segments between ST and SE, split on the §1 delimiters."""
    segments = [seg.split("*") for seg in text.removesuffix("~").split("~")]
    ids = [s[0] for s in segments]
    return segments[ids.index("ST") + 1 : ids.index("SE")]


def _all(text: str, segment_id: str) -> list[list[str]]:
    return [s for s in _body(text) if s[0] == segment_id]


def _one(text: str, segment_id: str) -> list[str]:
    found = _all(text, segment_id)
    assert len(found) == 1, f"expected exactly one {segment_id}, found {len(found)}"
    return found[0]


def _edit(model, **changes):
    """Copy a frozen record with new values and no validation, to build remits the schema would refuse."""
    return model.model_copy(update=changes)


# ---------------------------------------------------------------- golden files


@pytest.mark.parametrize("name", sorted(CASES))
def test_render_matches_the_golden_file(name: str) -> None:
    golden = (GOLDEN_DIR / f"{name}.835").read_text().removesuffix("\n")
    assert _render(CASES[name]) == golden


@pytest.mark.parametrize("name", sorted(CASES))
def test_render_is_byte_identical_across_runs(name: str) -> None:
    assert _render(CASES[name]) == _render(CASES[name])


@pytest.mark.parametrize("name", sorted(CASES))
def test_file_is_a_valid_envelope_for_an_835_from_the_payer(name: str) -> None:
    remit, claim, kw = CASES[name]()
    envelope, body = env.parse(r835.render_835(remit, claim, **kw))
    assert envelope.transaction_set == "835"
    assert envelope.sender_id == {"SH-PLAN-A": "SHPLANA", "SH-PLAN-B": "SHPLANB"}[remit.payer.id]
    assert envelope.receiver_id == "TELEHEALTHSH"
    assert envelope.scenario_number == kw["scenario_number"]
    assert envelope.created == kw["created"]
    assert body[0][0] == "BPR"


# ---------------------------------------------------------------- header, payer, payee


def test_bpr_for_a_payment_carries_amount_method_and_date() -> None:
    assert _one(_render(paid_case), "BPR")[1:5] == ["I", "82.80", "C", "CHK"]
    bpr = _one(_render(line_bundling_case), "BPR")
    assert bpr[1:5] == ["I", "90.00", "C", "CHK"]
    assert len(bpr) == 17 and bpr[16] == "20260519"  # BPR16 is the payment date
    assert bpr[5:16] == [""] * 11  # no bank identifiers (gate-1b)


def test_zero_payment_bpr_uses_non() -> None:
    bpr = _one(_render(claim_denial_case), "BPR")
    assert bpr[1:5] == ["H", "0.00", "C", "NON"]
    assert bpr[16] == "20260414"


def test_a_processed_claim_that_pays_nothing_is_status_1_with_a_non_bpr() -> None:
    """gate-1b: status `paid` with 0.00 paid is CLP02 `1`, not a denial; the remit still uses NON."""
    text = _render(zero_paid_case)
    assert _one(text, "BPR")[1:5] == ["H", "0.00", "C", "NON"]
    assert _one(text, "CLP") == ["CLP", "TH-0004", "1", "150.00", "0.00", "88.00", "12", "PA-0004", "02", "1"]
    assert _all(text, "CAS") == [["CAS", "CO", "45", "62.00"], ["CAS", "PR", "1", "88.00"]]


def test_ach_is_not_a_payment_method_the_renderer_writes() -> None:
    """gate-1b: no ACH remits. The schema refuses it; a remit built around the schema is refused here too."""
    remit, claim, kw = paid_case()
    with pytest.raises(r835.Render835Error, match="ACH"):
        r835.render_835(_edit(remit, payment_method="ACH"), claim, **kw)


def test_trn_and_production_date() -> None:
    text = _render(paid_case)
    assert _one(text, "TRN") == ["TRN", "1", "CHK0000001", "1900000011"]
    assert _all(text, "DTM")[0] == ["DTM", "405", "20260310"]


def test_payer_and_payee_loops() -> None:
    body = _body(_render(paid_case))
    ids = [s[0] for s in body]
    start = ids.index("N1")
    assert body[start : start + 6] == [
        ["N1", "PR", "SH Plan A"],
        ["N3", "1 Payer Plaza"],
        ["N4", "Fairview", "OH", "44000"],
        ["PER", "BL", "CLAIMS", "TE", body[start + 3][4]],
        ["N1", "PE", "TeleHealthSH", "XX", "1000000001"],
        ["REF", "TJ", "900000001"],
    ]
    assert body[start + 6] == ["LX", "1"]


def test_payer_contact_number_is_fictional() -> None:
    number = _one(_render(paid_case), "PER")[4]
    assert len(number) == 10 and number.isdigit()
    assert number[3:8] == "55501"  # 555-01xx: the range reserved for fiction


# ---------------------------------------------------------------- claim loop


@pytest.mark.parametrize(
    "case,expected",
    [
        (paid_case, ["CLP", "TH-0001", "1", "190.00", "82.80", "29.20", "12", "PA-0001", "02", "1"]),
        (claim_denial_case, ["CLP", "TH-0002", "4", "150.00", "0.00", "0.00", "MC", "PB-0002", "02", "1"]),
        (line_bundling_case, ["CLP", "TH-0003", "1", "235.00", "90.00", "30.00", "12", "PA-0003", "02", "1"]),
    ],
)
def test_clp(case, expected: list[str]) -> None:
    assert _one(_render(case), "CLP") == expected


def test_clp_frequency_code_comes_from_the_claim() -> None:
    remit, claim, kw = paid_case()
    replacement = _edit(claim, frequency_code="7")
    assert _one(r835.render_835(remit, replacement, **kw), "CLP")[9] == "7"


def test_clp06_is_never_ci() -> None:
    """gate-1b: `CI` is not a CLP06 value; the commercial plan uses the PPO code in both files."""
    assert "CI" not in r835.FILING_INDICATORS.values()
    for case in (paid_case, line_bundling_case, zero_paid_case):
        assert _one(_render(case), "CLP")[6] == "12"


def test_ma_like_plans_use_filing_indicator_16() -> None:
    remit, claim, kw = paid_case()
    adjudication = _edit(remit.claims[0], plan_type="ma_like")
    assert _one(r835.render_835(_edit(remit, claims=(adjudication,)), claim, **kw), "CLP")[6] == "16"


def test_patient_name_and_member_id() -> None:
    assert _one(_render(paid_case), "NM1") == ["NM1", "QC", "1", "Brenwick", "Odalys", "", "", "", "MI", "A100000001"]


def test_patient_name_appears_only_in_nm1() -> None:
    body = _body(_render(paid_case))
    elsewhere = [s for s in body if s[0] != "NM1" and any("Brenwick" in e or "Odalys" in e for e in s)]
    assert elsewhere == []


def test_claim_level_cas_and_moa_for_a_denial() -> None:
    body = _body(_render(claim_denial_case))
    ids = [s[0] for s in body]
    clp = ids.index("CLP")
    assert body[clp + 1 :] == [
        ["CAS", "CO", "A1", "150.00"],
        ["NM1", "QC", "1", "Ashgrove", "Linnea", "", "", "", "MI", "B20000001"],
        ["MOA", "", "", "MA04"],
        ["DTM", "232", "20260401"],
    ]


def test_moa_lists_every_claim_rarc_in_order() -> None:
    remit, claim, kw = claim_denial_case()
    adjudication = _edit(remit.claims[0], claim_rarcs=("MA04", "N479"))
    text = r835.render_835(_edit(remit, claims=(adjudication,)), claim, **kw)
    assert _one(text, "MOA") == ["MOA", "", "", "MA04", "N479"]


def test_no_moa_without_claim_rarcs() -> None:
    assert _all(_render(paid_case), "MOA") == []
    assert _all(_render(line_bundling_case), "MOA") == []


def test_dtm_232_is_the_first_service_date_of_the_claim() -> None:
    remit, claim, kw = claim_denial_case()
    later = _edit(claim.lines[0], line_no=2, service_date=date(2026, 4, 3))
    two_dates = _edit(claim, lines=(later, claim.lines[0]))
    dtm = [s for s in _all(r835.render_835(remit, two_dates, **kw), "DTM") if s[1] == "232"]
    assert dtm == [["DTM", "232", "20260401"]]


# ---------------------------------------------------------------- service lines


def test_service_line_segments_in_order() -> None:
    body = _body(_render(line_bundling_case))
    first = next(i for i, s in enumerate(body) if s[0] == "SVC")
    assert body[first:] == [
        ["SVC", "HC:ZZ001:GT", "200.00", "90.00", "", "1"],
        ["DTM", "472", "20260506"],
        ["CAS", "CO", "45", "80.00"],
        ["CAS", "PR", "3", "20.00", "", "2", "10.00"],
        ["AMT", "B6", "120.00"],
        ["SVC", "HC:ZZ030", "35.00", "0.00", "", "1"],
        ["DTM", "472", "20260506"],
        ["CAS", "CO", "97", "35.00"],
        ["AMT", "B6", "0.00"],
        ["LQ", "HE", "M15"],
    ]


def test_one_lq_per_line_rarc() -> None:
    remit, claim, kw = line_bundling_case()
    adjudication = remit.claims[0]
    line2 = _edit(adjudication.lines[1], rarcs=("M15", "N20"))
    adjudication = _edit(adjudication, lines=(adjudication.lines[0], line2))
    text = r835.render_835(_edit(remit, claims=(adjudication,)), claim, **kw)
    assert _all(text, "LQ") == [["LQ", "HE", "M15"], ["LQ", "HE", "N20"]]


def test_svc_keeps_every_modifier_and_fractional_units() -> None:
    remit, claim, kw = paid_case()
    adjudication = remit.claims[0]
    line1 = _edit(adjudication.lines[0], modifiers=("GT", "U1"), units=D("1.5"))
    adjudication = _edit(adjudication, lines=(line1, adjudication.lines[1]))
    text = r835.render_835(_edit(remit, claims=(adjudication,)), claim, **kw)
    assert _all(text, "SVC")[0] == ["SVC", "HC:ZZ003:GT:U1", "150.00", "61.20", "", "1.5"]


@pytest.mark.parametrize("case", [paid_case, claim_denial_case, line_bundling_case, zero_paid_case])
def test_one_cas_per_group_at_each_level(case) -> None:
    groups: list[str] = []
    for segment in _body(_render(case)):
        if segment[0] in ("CLP", "SVC"):
            groups = []
        elif segment[0] == "CAS":
            assert segment[1] not in groups, f"group {segment[1]} has two CAS segments in one loop"
            groups.append(segment[1])


def test_adjustments_of_one_group_share_a_cas_even_when_not_adjacent() -> None:
    remit, claim, kw = paid_case()
    adjudication = remit.claims[0]
    mixed = (_adj("PR", "3", "20.00"), _adj("CO", "45", "62.00"), _adj("PR", "2", "6.80"))
    adjudication = _edit(adjudication, lines=(_edit(adjudication.lines[0], adjustments=mixed), adjudication.lines[1]))
    body = _body(r835.render_835(_edit(remit, claims=(adjudication,)), claim, **kw))
    first_svc = next(i for i, s in enumerate(body) if s[0] == "SVC")
    assert body[first_svc + 2 : first_svc + 4] == [
        ["CAS", "PR", "3", "20.00", "", "2", "6.80"],
        ["CAS", "CO", "45", "62.00"],
    ]


def _claim_denial_with_split_adjustment(parts: int) -> tuple[Remit, Claim, dict]:
    """The 150.00 claim-level denial split into `parts` equal CO adjustments (150 divides by 1, 2, 3, 5, 6, 10)."""
    remit, claim, kw = claim_denial_case()
    each = (D("150.00") / parts).quantize(D("0.01"))
    adjudication = _edit(remit.claims[0], claim_adjustments=tuple(_adj("CO", "A1", str(each)) for _ in range(parts)))
    return _edit(remit, claims=(adjudication,)), claim, kw


def test_six_adjustments_fit_one_cas() -> None:
    remit, claim, kw = _claim_denial_with_split_adjustment(6)
    cas = _one(r835.render_835(remit, claim, **kw), "CAS")
    assert cas == ["CAS", "CO"] + ["A1", "25.00", ""] * 5 + ["A1", "25.00"]


def test_a_seventh_adjustment_in_one_group_is_refused() -> None:
    remit, claim, kw = _claim_denial_with_split_adjustment(10)
    with pytest.raises(r835.Render835Error, match="6"):
        r835.render_835(remit, claim, **kw)


# ---------------------------------------------------------------- balancing (SPEC §3, X12_SUBSET §4)


def _money(value: str) -> Decimal:
    return Decimal(value)


@pytest.mark.parametrize("name", sorted(CASES))
def test_rendered_files_balance(name: str) -> None:
    """Recomputed here from the file alone, without the renderer's own check."""
    body = _body(_render(CASES[name]))
    bpr = next(s for s in body if s[0] == "BPR")
    clp = next(s for s in body if s[0] == "CLP")
    claim_total, pr_total, line, line_total = D("0"), D("0"), None, D("0")
    for segment in body[body.index(clp) + 1 :] + [["SVC-END"]]:
        if segment[0] in ("SVC", "SVC-END"):
            if line is not None:
                assert _money(line[2]) - _money(line[3]) == line_total
            line, line_total = (segment, D("0")) if segment[0] == "SVC" else (None, D("0"))
        elif segment[0] == "CAS":
            amounts = [_money(a) for a in segment[3::3]]
            claim_total += sum(amounts)
            line_total += sum(amounts)
            pr_total += sum(amounts) if segment[1] == "PR" else D("0")
    assert _money(clp[3]) - _money(clp[4]) == claim_total
    assert _money(clp[5]) == pr_total
    assert _money(bpr[2]) == _money(clp[4])


def test_render_refuses_a_line_that_does_not_balance() -> None:
    remit, claim, kw = paid_case()
    adjudication = remit.claims[0]
    line1 = _edit(adjudication.lines[0], paid=D("61.21"))
    unbalanced = _edit(remit, claims=(_edit(adjudication, lines=(line1, adjudication.lines[1])),))
    with pytest.raises(r835.RemitBalanceError):
        r835.render_835(unbalanced, claim, **kw)


def test_render_refuses_a_claim_that_does_not_balance() -> None:
    remit, claim, kw = claim_denial_case()
    unbalanced = _edit(remit, claims=(_edit(remit.claims[0], charge=D("151.00")),))
    with pytest.raises(r835.RemitBalanceError):
        r835.render_835(unbalanced, claim, **kw)


def test_render_refuses_patient_responsibility_that_is_not_the_pr_total() -> None:
    remit, claim, kw = paid_case()
    unbalanced = _edit(remit, claims=(_edit(remit.claims[0], patient_responsibility=D("29.00")),))
    with pytest.raises(r835.RemitBalanceError):
        r835.render_835(unbalanced, claim, **kw)


def test_render_refuses_a_remit_total_that_is_not_the_sum_of_claim_payments() -> None:
    remit, claim, kw = paid_case()
    with pytest.raises(r835.RemitBalanceError):
        r835.render_835(_edit(remit, payment_amount=D("82.81")), claim, **kw)


@pytest.mark.parametrize(
    "old,new",
    [
        (["CAS", "CO", "45", "80.00"], ["CAS", "CO", "45", "80.01"]),  # line: charge − paid ≠ Σ CAS
        (["BPR", "I", "90.00"], ["BPR", "I", "90.01"]),  # BPR02 ≠ Σ CLP04
        (["CLP", "TH-0003", "1", "235.00", "90.00", "30.00"], ["CLP", "TH-0003", "1", "235.00", "90.00", "30.01"]),
    ],
)
def test_assert_balanced_checks_the_segments_themselves(old: list[str], new: list[str]) -> None:
    body = [tuple(s) for s in _body(_render(line_bundling_case))]
    r835.assert_balanced(body)  # the untouched body balances
    hit = [i for i, s in enumerate(body) if list(s[: len(old)]) == old]
    assert len(hit) == 1, "test setup: the segment to tamper with must occur exactly once"
    body[hit[0]] = tuple(new) + body[hit[0]][len(new) :]
    with pytest.raises(r835.RemitBalanceError):
        r835.assert_balanced(body)


# ---------------------------------------------------------------- inputs the renderer refuses


def test_zero_payment_must_use_non_and_a_payment_must_not() -> None:
    remit, claim, kw = claim_denial_case()
    with pytest.raises(r835.Render835Error):
        r835.render_835(_edit(remit, payment_method="CHK"), claim, **kw)
    remit, claim, kw = paid_case()
    with pytest.raises(r835.Render835Error):
        r835.render_835(_edit(remit, payment_method="NON"), claim, **kw)


def test_reversals_are_out_of_scope() -> None:
    remit, claim, kw = claim_denial_case()
    reversed_remit = _edit(remit, claims=(_edit(remit.claims[0], status="reversed"),))
    with pytest.raises(r835.Render835Error, match="reversed"):
        r835.render_835(reversed_remit, claim, **kw)


def test_one_remit_carries_exactly_one_claim() -> None:
    remit, claim, kw = claim_denial_case()
    with pytest.raises(r835.Render835Error):
        r835.render_835(_edit(remit, claims=remit.claims * 2), claim, **kw)
    with pytest.raises(r835.Render835Error):
        r835.render_835(_edit(remit, claims=()), claim, **kw)


def test_the_claim_must_be_the_one_adjudicated() -> None:
    remit, _, kw = paid_case()
    _, other_claim, _ = line_bundling_case()
    with pytest.raises(r835.Render835Error):
        r835.render_835(remit, other_claim, **kw)


@pytest.mark.parametrize("missing", ["address", "tax_id_like"])
def test_the_payer_needs_an_address_and_a_tax_id(missing: str) -> None:
    remit, claim, kw = paid_case()
    with pytest.raises(r835.Render835Error, match=missing):
        r835.render_835(_edit(remit, payer=_edit(remit.payer, **{missing: None})), claim, **kw)


def test_the_payee_needs_a_tax_id() -> None:
    remit, claim, kw = paid_case()
    with pytest.raises(r835.Render835Error, match="tax_id_like"):
        r835.render_835(_edit(remit, payee=_edit(remit.payee, tax_id_like=None)), claim, **kw)


def test_only_the_three_fictional_payers_can_send_a_remit() -> None:
    remit, claim, kw = paid_case()
    with pytest.raises(r835.Render835Error):
        r835.render_835(_edit(remit, payer=_edit(remit.payer, id="SH-PLAN-D")), claim, **kw)


def test_more_than_five_claim_rarcs_are_refused() -> None:
    remit, claim, kw = claim_denial_case()
    adjudication = _edit(remit.claims[0], claim_rarcs=("MA04", "N479", "N4", "N130", "N30", "N54"))
    with pytest.raises(r835.Render835Error):
        r835.render_835(_edit(remit, claims=(adjudication,)), claim, **kw)


# ---------------------------------------------------------------- oracle (X12_SUBSET §5; E1.6 extends this)


def _oracle_parse(text: str) -> dict:
    from x12sdk.io import X12ModelReader

    with X12ModelReader(text, allow_paths=False) as reader:
        models = list(reader.models())
    assert len(models) == 1
    return models[0].model_dump(exclude_none=True)


def _oracle_adjustments(cas_segments: list[dict]) -> list[tuple[str, str, Decimal]]:
    found = []
    for cas in cas_segments:
        for i in range(1, 7):
            if f"adjustment_reason_code_{i}" in cas:
                group = getattr(cas["adjustment_group_code"], "value", cas["adjustment_group_code"])
                found.append((group, cas[f"adjustment_reason_code_{i}"], D(cas[f"monetary_amount_{i}"])))
    return found


def _oracle_date(value) -> date:
    return value if isinstance(value, date) else datetime.strptime(str(value), "%Y%m%d").date()


def _canonical_adjustments(adjustments: tuple[Adjustment, ...]) -> list[tuple[str, str, Decimal]]:
    return sorted((a.group, a.carc, a.amount) for a in adjustments)


@pytest.mark.oracle
@pytest.mark.parametrize("name", sorted(CASES))
def test_oracle_reads_the_golden_file_and_agrees_on_the_key_values(name: str) -> None:
    remit, _, _ = CASES[name]()
    adjudication = remit.claims[0]
    parsed = _oracle_parse((GOLDEN_DIR / f"{name}.835").read_text().removesuffix("\n"))

    assert D(parsed["header"]["bpr_segment"]["total_actual_provider_payment_amount"]) == remit.payment_amount
    (loop_2000,) = parsed["loop_2000"]
    (loop_2100,) = loop_2000["loop_2100"]
    clp = loop_2100["clp_segment"]
    assert clp["patient_control_number"] == adjudication.claim_id
    assert getattr(clp["claim_status_code"], "value", clp["claim_status_code"]) == {"paid": "1", "partially_paid": "1",
                                                                                 "denied": "4"}[adjudication.status]  # fmt: skip
    assert D(clp["total_claim_charge_amount"]) == adjudication.charge
    assert D(clp["claim_payment_amount"]) == adjudication.paid
    assert D(clp["patient_responsibility_amount"]) == adjudication.patient_responsibility
    assert sorted(_oracle_adjustments(loop_2100.get("cas_segment", []))) == _canonical_adjustments(
        adjudication.claim_adjustments
    )
    moa = loop_2100.get("moa_segment", {})
    claim_rarcs = tuple(moa[f"claim_payment_remark_code_{i}"] for i in range(1, 6) if f"claim_payment_remark_code_{i}" in moa)  # fmt: skip
    assert claim_rarcs == adjudication.claim_rarcs

    oracle_lines = loop_2100.get("loop_2110", [])
    assert len(oracle_lines) == len(adjudication.lines)
    for oracle_line, line in zip(oracle_lines, adjudication.lines, strict=True):
        svc = oracle_line["svc_segment"]
        assert svc["composite_medical_procedure_identifier_1"].split(":")[1] == line.procedure_code
        assert D(svc["line_item_charge_amount"]) == line.charge
        assert D(svc["units_of_service_paid_count"]) == line.units
        (dtm,) = oracle_line["dtm_segment"]
        assert _oracle_date(dtm["production_date"]) == line.service_date
        assert sorted(_oracle_adjustments(oracle_line.get("cas_segment", []))) == _canonical_adjustments(
            line.adjustments
        )
        assert tuple(lq["form_identifier"] for lq in oracle_line.get("lq_segment", [])) == line.rarcs
