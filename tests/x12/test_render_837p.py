"""837P renderer (docs/X12_SUBSET.md §2): canonical Claim → one professional claim file.

The golden files in tests/fixtures/x12/837p/ were written by hand from the §2 table, before the renderer existed;
each `<name>.json` holds the invented canonical input (claim, payer, scenario ID, omit_fields) for `<name>.edi`.
The oracle-marked tests at the end parse our files with the pinned x12sdk and compare the §5 key values
(E1.6 extends them to generated files).
"""

import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from triage import codes
from triage.schema import Claim, Party
from triage.x12 import envelope as env
from triage.x12 import render_837p as r837

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "x12" / "837p"
NAMES = ("modifiers_two_dx", "prior_auth", "rejection_no_rendering_provider")
OMITTABLE = ("rendering_provider", "billing_provider.npi_like", "patient.birth_date")  # gate-1b (#50)
D = Decimal


def case(name: str) -> tuple[Claim, Party, dict]:
    """The canonical input of one golden file. The file is created at 09:00 on the day the claim is submitted."""
    spec = json.loads((GOLDEN_DIR / f"{name}.json").read_text())
    claim = Claim.model_validate(spec["claim"])
    kw = {
        "scenario_number": env.scenario_number(spec["scenario_id"]),
        "created": datetime.combine(claim.submitted_on, datetime.min.time()).replace(hour=9),
        "omit_fields": tuple(spec["omit_fields"]),
    }
    return claim, Party.model_validate(spec["payer"]), kw


def _golden(name: str) -> str:
    return (GOLDEN_DIR / f"{name}.edi").read_text().removesuffix("\n")


def _render(name: str, **changes) -> str:
    claim, payer, kw = case(name)
    return r837.render_837p(claim, payer, **{**kw, **changes})


def _render_claim(claim: Claim, name: str = "prior_auth", **changes) -> str:
    _, payer, kw = case(name)
    return r837.render_837p(claim, payer, **{**kw, **changes})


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


def _nm1(text: str, entity: str) -> list[str]:
    found = [s for s in _all(text, "NM1") if s[1] == entity]
    assert len(found) == 1, f"expected exactly one NM1*{entity}, found {len(found)}"
    return found[0]


def _edit(model, **changes):
    """Copy a frozen record with new values and no validation, to build claims the schema would refuse."""
    return model.model_copy(update=changes)


# ---------------------------------------------------------------- golden files


def test_the_three_golden_files_cover_the_cases_the_story_names() -> None:
    prior_auth, _, _ = case("prior_auth")
    assert prior_auth.prior_auth_ref
    modifiers, _, _ = case("modifiers_two_dx")
    assert len(modifiers.diagnoses) == 2 and any(line.modifiers for line in modifiers.lines)
    _, _, rejection = case("rejection_no_rendering_provider")
    assert rejection["omit_fields"] and set(rejection["omit_fields"]) <= set(OMITTABLE)
    assert {case(name)[1].id for name in NAMES} == {"SH-PLAN-A", "SH-PLAN-B", "SH-PLAN-C"}


@pytest.mark.parametrize("name", NAMES)
def test_render_matches_the_golden_file(name: str) -> None:
    assert _render(name) == _golden(name)


@pytest.mark.parametrize("name", NAMES)
def test_render_is_byte_identical_across_runs(name: str) -> None:
    assert _render(name) == _render(name)


@pytest.mark.parametrize("name", NAMES)
def test_file_is_a_valid_envelope_for_an_837_to_the_payer(name: str) -> None:
    _, payer, kw = case(name)
    envelope, body = env.parse(_render(name))
    assert envelope.transaction_set == "837"
    assert envelope.sender_id == "TELEHEALTHSH"
    assert envelope.receiver_id == {"SH-PLAN-A": "SHPLANA", "SH-PLAN-B": "SHPLANB", "SH-PLAN-C": "SHPLANC"}[payer.id]
    assert envelope.scenario_number == kw["scenario_number"]
    assert envelope.created == kw["created"]
    assert body[0][0] == "BHT"


@pytest.mark.parametrize("name", NAMES)
def test_isa15_is_test_and_the_version_is_the_837p_one(name: str) -> None:
    segments = [seg.split("*") for seg in _render(name).split("~")]
    assert segments[0][15] == "T"
    assert segments[1][1] == "HC" and segments[1][8] == "005010X222A1"
    assert segments[2] == ["ST", "837", segments[2][2], "005010X222A1"]


# ---------------------------------------------------------------- header, submitter, receiver


def test_bht_carries_the_claim_id_and_the_submission_date_and_time() -> None:
    assert _one(_render("prior_auth"), "BHT") == ["BHT", "0019", "00", "TH-0901", "20260305", "0900", "CH"]


def test_submitter_and_receiver_loops_open_the_file() -> None:
    body = _body(_render("modifiers_two_dx"))
    assert body[1:5] == [
        ["NM1", "41", "2", "TELEHEALTHSH", "", "", "", "", "46", "TELEHEALTHSH"],
        ["PER", "IC", "BILLING OFFICE", "TE", body[2][4]],
        ["NM1", "40", "2", "SH Plan B", "", "", "", "", "46", "SH-PLAN-B"],
        ["HL", "1", "", "20", "1"],
    ]


def test_submitter_contact_number_is_fictional() -> None:
    number = _one(_render("prior_auth"), "PER")[4]
    assert len(number) == 10 and number.isdigit()
    assert number[3:8] == "55501"  # 555-01xx: the range reserved for fiction


# ---------------------------------------------------------------- billing provider, subscriber, payer


def test_billing_provider_loop() -> None:
    body = _body(_render("prior_auth"))
    start = body.index(["HL", "1", "", "20", "1"])
    assert body[start + 1 : start + 5] == [
        ["NM1", "85", "2", "TeleHealthSH", "", "", "", "", "XX", "1000000001"],
        ["N3", "100 Sample Row"],
        ["N4", "Fairview", "OH", "44000"],
        ["REF", "EI", "900000001"],
    ]


def test_subscriber_loop_is_the_patient_with_the_member_id() -> None:
    body = _body(_render("modifiers_two_dx"))
    start = body.index(["HL", "2", "1", "22", "0"])
    assert body[start + 1 : start + 7] == [
        ["SBR", "P", "18", "", "", "", "", "", "", "MC"],
        ["NM1", "IL", "1", "Testwood-Demo", "Blake", "", "", "", "MI", "B20009002"],
        ["N3", "30 Test Lane"],
        ["N4", "Marlow", "TX", "75001"],
        ["DMG", "D8", "19900227", "M"],
        ["NM1", "PR", "2", "SH Plan B", "", "", "", "", "PI", "SH-PLAN-B"],
    ]


def test_there_is_no_separate_patient_loop() -> None:
    """§2: the patient is always the subscriber, so HL*2 has no children and there is no third HL."""
    for name in NAMES:
        assert _all(_render(name), "HL") == [["HL", "1", "", "20", "1"], ["HL", "2", "1", "22", "0"]]


@pytest.mark.parametrize(
    "name,indicator",
    [("prior_auth", "12"), ("modifiers_two_dx", "MC"), ("rejection_no_rendering_provider", "16")],
)
def test_sbr09_filing_indicator_follows_the_plan_type(name: str, indicator: str) -> None:
    assert _one(_render(name), "SBR")[9] == indicator


def test_sbr09_is_never_ci_and_equals_the_835_clp06_code() -> None:
    """gate-1b (#53): one plan, one code across both files; `12` for the commercial PPO plan."""
    from triage.x12 import render_835 as r835

    assert "CI" not in r837.FILING_INDICATORS.values()
    assert r837.FILING_INDICATORS == r835.FILING_INDICATORS


def test_sbr01_is_s_for_secondary_coverage() -> None:
    claim, _, _ = case("prior_auth")
    secondary = _edit(claim, coverage=_edit(claim.coverage, is_primary=False))
    assert _one(_render_claim(secondary), "SBR")[1] == "S"
    assert _one(_render("prior_auth"), "SBR")[1] == "P"


# ---------------------------------------------------------------- claim, prior auth, diagnoses, rendering provider


def test_clm_carries_the_total_charge_and_telehealth_place_of_service() -> None:
    assert _one(_render("modifiers_two_dx"), "CLM") == [
        "CLM", "TH-0902", "185.00", "", "", "02:B:1", "Y", "A", "Y", "Y",
    ]  # fmt: skip


def test_clm_frequency_code_comes_from_the_claim() -> None:
    claim, _, _ = case("prior_auth")
    assert _one(_render_claim(_edit(claim, frequency_code="7")), "CLM")[5] == "02:B:7"


def test_prior_auth_ref_is_written_only_when_present() -> None:
    body = _body(_render("prior_auth"))
    clm = next(i for i, s in enumerate(body) if s[0] == "CLM")
    assert body[clm + 1] == ["REF", "G1", "PA-2026-0001"]
    for name in ("modifiers_two_dx", "rejection_no_rendering_provider"):
        assert [s for s in _all(_render(name), "REF") if s[1] == "G1"] == []


def test_hi_lists_the_diagnoses_in_order_without_the_dot() -> None:
    assert _one(_render("modifiers_two_dx"), "HI") == ["HI", "ABK:F411", "ABF:Z7141"]
    assert _one(_render("prior_auth"), "HI") == ["HI", "ABK:I10"]


def test_rendering_provider_follows_the_diagnoses_and_drops_the_title() -> None:
    body = _body(_render("prior_auth"))
    hi = next(i for i, s in enumerate(body) if s[0] == "HI")
    assert body[hi + 1] == ["NM1", "82", "1", "Clinician", "Sample", "", "", "", "XX", "1000000002"]
    assert "Dr." not in _render("prior_auth")


def test_a_claim_without_a_rendering_provider_has_no_nm1_82() -> None:
    claim, _, _ = case("prior_auth")
    text = _render_claim(_edit(claim, rendering_provider=None))
    assert [s for s in _all(text, "NM1") if s[1] == "82"] == []


# ---------------------------------------------------------------- service lines


def test_service_line_segments_in_order() -> None:
    body = _body(_render("modifiers_two_dx"))
    first = next(i for i, s in enumerate(body) if s[0] == "LX")
    assert body[first:] == [
        ["LX", "1"],
        ["SV1", "HC:ZZ004:GT", "170.00", "UN", "1", "", "", "1:2"],
        ["DTP", "472", "D8", "20260410"],
        ["LX", "2"],
        ["SV1", "HC:T1014:GT:U1", "15.00", "UN", "15", "", "", "1"],
        ["DTP", "472", "D8", "20260410"],
    ]


def test_fractional_units_keep_their_fraction_and_whole_units_have_none() -> None:
    claim, _, _ = case("prior_auth")
    half = _edit(claim, lines=(_edit(claim.lines[0], units=D("1.50")),))
    assert _one(_render_claim(half), "SV1")[4] == "1.5"
    assert _one(_render("prior_auth"), "SV1")[4] == "1"


@pytest.mark.parametrize("name", NAMES)
def test_line_charges_in_the_file_add_up_to_the_clm_total(name: str) -> None:
    """Read from the file alone. The renderer copies amounts; this checks it copied a consistent set."""
    text = _render(name)
    assert sum((D(sv1[2]) for sv1 in _all(text, "SV1")), D("0.00")) == D(_one(text, "CLM")[2])


@pytest.mark.parametrize("name", NAMES)
def test_every_amount_has_two_decimal_places(name: str) -> None:
    text = _render(name)
    for amount in [_one(text, "CLM")[2], *(sv1[2] for sv1 in _all(text, "SV1"))]:
        assert re.fullmatch(r"[0-9]+\.[0-9]{2}", amount), amount


# ---------------------------------------------------------------- front-end rejections (omit_fields; gate-1b)


def test_the_omittable_fields_are_exactly_the_three_the_ruling_allows() -> None:
    assert set(r837.OMITTABLE_FIELDS) == set(OMITTABLE)


def test_omitting_the_rendering_provider_removes_only_its_segment() -> None:
    complete = _body(_render("rejection_no_rendering_provider", omit_fields=()))
    omitted = _body(_render("rejection_no_rendering_provider"))
    assert [s for s in complete if s not in omitted] == [
        ["NM1", "82", "1", "Clinician", "Sample", "", "", "", "XX", "1000000002"]
    ]
    assert len(omitted) == len(complete) - 1


def test_omitting_the_billing_npi_ends_nm1_85_after_the_name() -> None:
    text = _render("prior_auth", omit_fields=("billing_provider.npi_like",))
    assert _nm1(text, "85") == ["NM1", "85", "2", "TeleHealthSH"]
    assert "1000000001" not in text
    assert _nm1(text, "82")[-2:] == ["XX", "1000000002"]  # the rendering provider keeps its own ID


def test_omitting_the_birth_date_keeps_dmg_with_the_sex_only() -> None:
    text = _render("prior_auth", omit_fields=("patient.birth_date",))
    assert _one(text, "DMG") == ["DMG", "", "", "F"]
    assert "19840312" not in text


@pytest.mark.parametrize("field", OMITTABLE)
def test_an_omission_changes_nothing_else_and_keeps_the_envelope_valid(field: str) -> None:
    complete = _body(_render("prior_auth"))
    text = _render("prior_auth", omit_fields=(field,))
    omitted = _body(text)
    env.parse(text)  # SE01 is recounted, control numbers still agree
    changed = [s for s in complete if s not in omitted]
    assert len(changed) == 1
    assert [s[0] for s in omitted if s not in complete] in ([], [changed[0][0]])


def test_several_fields_can_be_omitted_at_once() -> None:
    text = _render("prior_auth", omit_fields=OMITTABLE)
    assert [s for s in _all(text, "NM1") if s[1] == "82"] == []
    assert _nm1(text, "85") == ["NM1", "85", "2", "TeleHealthSH"]
    assert _one(text, "DMG") == ["DMG", "", "", "F"]


@pytest.mark.parametrize(
    "field", ["member_id", "diagnoses", "billing_provider.tax_id_like", "lines", "patient.name", "claim_id"]
)
def test_a_field_whose_absence_breaks_the_file_cannot_be_omitted(field: str) -> None:
    """gate-1b (#50): every 837P stays structurally valid X12, rejection claims included."""
    with pytest.raises(r837.Render837pError, match="omit"):
        _render("prior_auth", omit_fields=(field,))


@pytest.mark.parametrize("field", OMITTABLE)
def test_a_value_already_absent_from_the_claim_renders_like_an_omitted_one(field: str) -> None:
    """The simulator sees a claim with the field removed; the renderer writes that claim the same way."""
    claim, _, _ = case("prior_auth")
    stripped = {
        "rendering_provider": _edit(claim, rendering_provider=None),
        "billing_provider.npi_like": _edit(claim, billing_provider=_edit(claim.billing_provider, npi_like=None)),
        "patient.birth_date": _edit(claim, patient=_edit(claim.patient, birth_date=None)),
    }[field]
    assert _render_claim(stripped) == _render("prior_auth", omit_fields=(field,))


# ---------------------------------------------------------------- codes and identifiers (invariant 8)


def _procedure_codes(text: str) -> list[str]:
    return [sv1[1].split(":")[1] for sv1 in _all(text, "SV1")]


@pytest.mark.parametrize("name", NAMES)
def test_only_hcpcs_level_ii_and_fictional_zz_codes_appear(name: str) -> None:
    text = _render(name)
    for sv1 in _all(text, "SV1"):
        assert sv1[1].split(":")[0] == "HC"
    found = _procedure_codes(text)
    assert found and not codes.missing("procedure", found)
    for code in found:
        assert not re.fullmatch(r"[0-9]{5}|[0-9]{4}[A-Z]", code), f"CPT-shaped code {code}"
        assert re.fullmatch(r"[A-V][0-9]{4}|ZZ[0-9]{3}", code)


@pytest.mark.parametrize("name", NAMES)
def test_golden_file_itself_carries_no_cpt_shaped_code_or_numeric_modifier(name: str) -> None:
    for sv1 in _all(_golden(name), "SV1"):
        _, code, *modifiers = sv1[1].split(":")
        assert not code[0].isdigit(), f"CPT-shaped code {code}"
        assert not any(m.isdigit() for m in modifiers), f"CPT-style numeric modifier in {sv1[1]}"


@pytest.mark.parametrize("code", ["A0428", "ZZ999"])
def test_a_procedure_code_outside_data_codes_is_refused(code: str) -> None:
    """Both have a shape the schema accepts; neither is in data/codes/."""
    claim, _, _ = case("prior_auth")
    assert codes.missing("procedure", [code])
    with pytest.raises(r837.Render837pError, match=code):
        _render_claim(_edit(claim, lines=(_edit(claim.lines[0], procedure_code=code),)))


def test_a_cpt_shaped_code_is_refused() -> None:
    claim, _, _ = case("prior_auth")
    five_digits = "0" * 5  # not a real code: only the five-digit shape matters
    with pytest.raises(r837.Render837pError):
        _render_claim(_edit(claim, lines=(_edit(claim.lines[0], procedure_code=five_digits),)))


def test_a_diagnosis_outside_data_codes_is_refused() -> None:
    claim, _, _ = case("prior_auth")
    assert codes.missing("icd10cm", ["A00.0"])
    with pytest.raises(r837.Render837pError, match="A00.0"):
        _render_claim(_edit(claim, diagnoses=("A00.0",)))


@pytest.mark.parametrize("name", NAMES)
def test_identifiers_in_the_file_are_fictional(name: str) -> None:
    text = _render(name)
    for nm1 in _all(text, "NM1"):
        if len(nm1) > 9 and nm1[8] == "XX":
            Party(id="X", name="X", role="billing_provider", npi_like=nm1[9])  # must FAIL the NPI check digit
    tax_id = next(s for s in _all(text, "REF") if s[1] == "EI")[2]
    assert re.fullmatch(r"9[0-9]{8}", tax_id)  # 9xx prefix: never a real tax ID
    assert _nm1(text, "41")[3] == "TELEHEALTHSH"
    assert _nm1(text, "PR")[9] in ("SH-PLAN-A", "SH-PLAN-B", "SH-PLAN-C")
    assert _nm1(text, "40")[9] == _nm1(text, "PR")[9]


# ---------------------------------------------------------------- inputs the renderer refuses


def test_only_the_three_fictional_payers_can_receive_a_claim() -> None:
    claim, payer, kw = case("prior_auth")
    other = _edit(payer, id="SH-PLAN-D")
    with pytest.raises(r837.Render837pError):
        r837.render_837p(_edit(claim, coverage=_edit(claim.coverage, payer_id="SH-PLAN-D")), other, **kw)


def test_the_payer_must_be_the_one_on_the_claims_coverage() -> None:
    claim, _, kw = case("prior_auth")
    _, plan_b, _ = case("modifiers_two_dx")
    with pytest.raises(r837.Render837pError):
        r837.render_837p(claim, plan_b, **kw)


def test_the_file_is_created_on_the_day_the_claim_is_submitted() -> None:
    with pytest.raises(r837.Render837pError, match="submitted_on"):
        _render("prior_auth", created=datetime(2026, 3, 6, 9, 0))


@pytest.mark.parametrize("party", ["billing_provider", "patient"])
def test_billing_provider_and_patient_need_an_address(party: str) -> None:
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError, match="address"):
        _render_claim(_edit(claim, **{party: _edit(getattr(claim, party), address=None)}))


def test_the_billing_provider_needs_a_tax_id() -> None:
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError, match="tax_id_like"):
        _render_claim(_edit(claim, billing_provider=_edit(claim.billing_provider, tax_id_like=None)))


@pytest.mark.parametrize("member_id", ["", "  "])
def test_a_missing_member_id_is_refused_not_rendered(member_id: str) -> None:
    """gate-1b: member-ID rejections come from a present-but-invalid value, never from an absent one."""
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError, match="member_id"):
        _render_claim(_edit(claim, coverage=_edit(claim.coverage, member_id=member_id)))


def test_a_malformed_member_id_is_still_rendered_as_given() -> None:
    claim, _, _ = case("prior_auth")
    text = _render_claim(_edit(claim, coverage=_edit(claim.coverage, member_id="BAD-ID")))
    assert _nm1(text, "IL")[-2:] == ["MI", "BAD-ID"]


def test_the_patient_needs_a_sex_for_dmg() -> None:
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError, match="sex"):
        _render_claim(_edit(claim, patient=_edit(claim.patient, sex=None)))


def test_a_claim_needs_a_diagnosis_and_a_line() -> None:
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError):
        _render_claim(_edit(claim, diagnoses=()))
    with pytest.raises(r837.Render837pError):
        _render_claim(_edit(claim, lines=()))


def test_more_than_twelve_diagnoses_do_not_fit_one_hi() -> None:
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError, match="12"):
        _render_claim(_edit(claim, diagnoses=("I10",) * 13))


def test_more_than_four_modifiers_or_pointers_do_not_fit_sv1() -> None:
    claim, _, _ = case("modifiers_two_dx")
    line = claim.lines[0]
    with pytest.raises(r837.Render837pError, match="modifiers"):
        _render_claim(_edit(claim, lines=(_edit(line, modifiers=("GT", "U1", "U2", "U3", "U4")), claim.lines[1])),
                      "modifiers_two_dx")  # fmt: skip
    with pytest.raises(r837.Render837pError, match="pointers"):
        _render_claim(_edit(claim, lines=(_edit(line, diagnosis_pointers=(1, 2, 1, 2, 1)), claim.lines[1])),
                      "modifiers_two_dx")  # fmt: skip


def test_a_pointer_to_a_diagnosis_that_is_not_on_the_claim_is_refused() -> None:
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError, match="pointer"):
        _render_claim(_edit(claim, lines=(_edit(claim.lines[0], diagnosis_pointers=(2,)),)))


def test_a_total_that_is_not_the_sum_of_the_lines_is_refused() -> None:
    """The renderer computes no amount, but it won't write a CLM02 the SV1 charges contradict."""
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError, match="total_charge"):
        _render_claim(_edit(claim, total_charge=D("86.00")))


def test_line_numbers_must_run_from_one() -> None:
    claim, _, _ = case("prior_auth")
    with pytest.raises(r837.Render837pError, match="line_no"):
        _render_claim(_edit(claim, lines=(_edit(claim.lines[0], line_no=2),)))


# ---------------------------------------------------------------- oracle (X12_SUBSET §5; E1.6 extends this)


def _oracle_parse(text: str) -> dict:
    from x12sdk.io import X12ModelReader

    with X12ModelReader(text, allow_paths=False) as reader:
        models = list(reader.models())
    assert len(models) == 1
    return models[0].model_dump(exclude_none=True)


def _oracle_date(value) -> date:
    return value if isinstance(value, date) else datetime.strptime(str(value), "%Y%m%d").date()


def _assert_oracle_agrees(text: str, claim: Claim) -> dict:
    """§5 for an 837P: claim ID, total charge, and per line the procedure code, charge, units and service date."""
    parsed = _oracle_parse(text)
    (loop_2000a,) = parsed["loop_2000a"]
    (loop_2000b,) = loop_2000a["loop_2000b"]
    (loop_2300,) = loop_2000b["loop_2300"]
    clm = loop_2300["clm_segment"]
    assert clm["patient_control_number"] == claim.claim_id
    assert D(clm["total_claim_charge_amount"]) == claim.total_charge
    oracle_lines = loop_2300["loop_2400"]
    assert len(oracle_lines) == len(claim.lines)
    for oracle_line, line in zip(oracle_lines, claim.lines, strict=True):
        sv1 = oracle_line["sv1_segment"]
        assert sv1["product_service_id_qualifier"].split(":")[1] == line.procedure_code
        assert D(sv1["line_item_charge_amount"]) == line.charge
        assert D(sv1["service_unit_count"]) == line.units
        (dtp,) = oracle_line["dtp_segment"]
        assert _oracle_date(dtp["date_time_period"]) == line.service_date
    return loop_2300


@pytest.mark.oracle
@pytest.mark.parametrize("name", NAMES)
def test_oracle_reads_the_golden_file_and_agrees_on_the_key_values(name: str) -> None:
    claim, _, kw = case(name)
    loop_2300 = _assert_oracle_agrees(_golden(name), claim)
    assert ("loop_2310b" in loop_2300) == ("rendering_provider" not in kw["omit_fields"])


@pytest.mark.oracle
@pytest.mark.parametrize("omit", [(field,) for field in OMITTABLE] + [OMITTABLE])
def test_oracle_still_reads_a_claim_with_any_omittable_field_left_out(omit: tuple[str, ...]) -> None:
    """gate-1b (#50): the three omissions are the ones the oracle still parses. Checked on rendered files."""
    claim, _, _ = case("modifiers_two_dx")
    _assert_oracle_agrees(_render("modifiers_two_dx", omit_fields=omit), claim)
