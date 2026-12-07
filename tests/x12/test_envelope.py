"""Envelope writer and reader (docs/X12_SUBSET.md §1): ISA/GS/ST…SE/GE/IEA around an opaque transaction body."""

from datetime import datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from triage.x12 import envelope as env

WHEN = datetime(2026, 3, 2, 9, 5)
BODY = (("BHT", "0019", "00", "TH-0001", "20260302", "0905", "CH"), ("HL", "1", "", "20", "1"))
ISA_WIDTHS = (2, 10, 2, 10, 2, 15, 2, 15, 6, 4, 1, 5, 9, 1, 1, 1)
SETS = {"837": ("HC", "005010X222A1"), "277": ("HN", "005010X214"), "835": ("HP", "005010X221A1")}


def _envelope(**kw) -> env.Envelope:
    base = {"transaction_set": "837", "sender_id": "TELEHEALTHSH", "receiver_id": "SHPLANA", "created": WHEN,
            "scenario_number": 12}
    return env.Envelope(**{**base, **kw})


def _segments(text: str) -> list[list[str]]:
    """Independent tokenizer for the tests: split on the §1 delimiters without using the code under test."""
    return [seg.split("*") for seg in text.removesuffix("~").split("~")]


def _by_id(text: str) -> dict[str, list[str]]:
    return {seg[0]: seg for seg in _segments(text) if seg[0] in ("ISA", "GS", "ST", "SE", "GE", "IEA")}


def _replace(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, f"test setup: {old!r} must occur exactly once"
    return text.replace(old, new)


# ---------------------------------------------------------------- render


def test_whole_file_for_a_small_body_matches_section_1() -> None:
    assert env.render(_envelope(), BODY) == (
        "ISA*00*          *00*          *ZZ*TELEHEALTHSH   *ZZ*SHPLANA        *260302*0905*^*00501*000000012*0*T*:~"
        "GS*HC*TELEHEALTHSH*SHPLANA*20260302*0905*12*X*005010X222A1~"
        "ST*837*0012*005010X222A1~"
        "BHT*0019*00*TH-0001*20260302*0905*CH~"
        "HL*1**20*1~"
        "SE*4*0012~"
        "GE*1*12~"
        "IEA*1*000000012~"
    )


def test_isa_is_fixed_width_with_16_elements() -> None:
    text = env.render(_envelope(), BODY)
    isa = text[:106]
    assert isa.endswith("~") and isa.count("~") == 1
    elements = isa[:-1].split("*")
    assert elements[0] == "ISA"
    assert tuple(len(e) for e in elements[1:]) == ISA_WIDTHS


@pytest.mark.parametrize("sender,receiver", [("TELEHEALTHSH", "SHPLANB"), ("SHPLANC", "TELEHEALTHSH")])
def test_isa_width_does_not_depend_on_the_ids(sender: str, receiver: str) -> None:
    text = env.render(_envelope(sender_id=sender, receiver_id=receiver), BODY)
    assert text[105] == "~"
    assert text[106:108] == "GS"


def test_isa_constant_elements() -> None:
    isa = _by_id(env.render(_envelope(), BODY))["ISA"]
    assert (isa[1], isa[3], isa[5], isa[7]) == ("00", "00", "ZZ", "ZZ")
    assert isa[2] == isa[4] == " " * 10
    assert (isa[11], isa[12], isa[14], isa[16]) == ("^", "00501", "0", ":")


@pytest.mark.parametrize("set_id", sorted(SETS))
@pytest.mark.parametrize("scenario_number", [1, 40, 999])
def test_isa15_is_always_t(set_id: str, scenario_number: int) -> None:
    isa = _by_id(env.render(_envelope(transaction_set=set_id, scenario_number=scenario_number), BODY))["ISA"]
    assert isa[15] == "T"


def test_envelope_has_no_usage_indicator_switch() -> None:
    with pytest.raises(ValidationError):
        _envelope(usage_indicator="P")


@pytest.mark.parametrize("set_id", sorted(SETS))
def test_functional_id_and_version_per_set(set_id: str) -> None:
    seg = _by_id(env.render(_envelope(transaction_set=set_id), BODY))
    functional_id, version = SETS[set_id]
    assert seg["GS"][1] == functional_id
    assert seg["GS"][7] == "X"
    assert seg["GS"][8] == version
    assert seg["ST"][1] == set_id
    assert seg["ST"][3] == version


def test_dates_come_from_the_fixed_scenario_date() -> None:
    seg = _by_id(env.render(_envelope(), BODY))
    assert (seg["ISA"][9], seg["ISA"][10]) == ("260302", "0905")
    assert (seg["GS"][4], seg["GS"][5]) == ("20260302", "0905")


@given(scenario_number=st.integers(min_value=1, max_value=999))
def test_control_numbers_match_and_have_the_right_shape(scenario_number: int) -> None:
    seg = _by_id(env.render(_envelope(scenario_number=scenario_number), BODY))
    assert seg["ISA"][13] == seg["IEA"][2]
    assert seg["GS"][6] == seg["GE"][2]
    assert seg["ST"][2] == seg["SE"][2]
    assert len(seg["ISA"][13]) == 9 and seg["ISA"][13].isdigit()
    assert len(seg["ST"][2]) == 4 and seg["ST"][2].isdigit()
    assert seg["GS"][6].isdigit()
    assert int(seg["ISA"][13]) == int(seg["GS"][6]) == int(seg["ST"][2]) == scenario_number


def test_different_scenarios_get_different_control_numbers() -> None:
    numbers = {_by_id(env.render(_envelope(scenario_number=n), BODY))["ISA"][13] for n in range(1, 1000)}
    assert len(numbers) == 999


def test_render_is_byte_identical_across_runs() -> None:
    assert env.render(_envelope(), BODY) == env.render(_envelope(), BODY)


@given(n_body=st.integers(min_value=0, max_value=60))
def test_se01_counts_segments_from_st_to_se_inclusive(n_body: int) -> None:
    body = tuple(("LX", str(i + 1)) for i in range(n_body))
    segments = _segments(env.render(_envelope(), body))
    ids = [s[0] for s in segments]
    assert int(segments[ids.index("SE")][1]) == ids.index("SE") - ids.index("ST") + 1 == n_body + 2


def test_one_interchange_one_group_one_set() -> None:
    text = env.render(_envelope(), BODY)
    ids = [s[0] for s in _segments(text)]
    assert ids[:3] == ["ISA", "GS", "ST"]
    assert ids[-3:] == ["SE", "GE", "IEA"]
    assert [ids.count(i) for i in ("ISA", "GS", "ST", "SE", "GE", "IEA")] == [1] * 6
    seg = _by_id(text)
    assert seg["GE"][1] == "1"
    assert seg["IEA"][1] == "1"


def test_no_line_breaks_and_final_terminator() -> None:
    text = env.render(_envelope(), BODY)
    assert "\n" not in text and "\r" not in text
    assert text.endswith("IEA*1*000000012~")


@pytest.mark.parametrize("bad", ["A*B", "A~B", "A^B", "A\nB", "A\rB"])
def test_render_rejects_delimiters_inside_body_elements(bad: str) -> None:
    with pytest.raises(env.EnvelopeError):
        env.render(_envelope(), (("REF", "G1", bad),))


@pytest.mark.parametrize("segment_id", ["ISA", "GS", "ST", "SE", "GE", "IEA"])
def test_render_rejects_envelope_segments_in_the_body(segment_id: str) -> None:
    with pytest.raises(env.EnvelopeError):
        env.render(_envelope(), ((segment_id, "1"),))


@pytest.mark.parametrize("segment", [(), ("",), ("lx", "1"), ("L X", "1")])
def test_render_rejects_malformed_body_segments(segment: tuple[str, ...]) -> None:
    with pytest.raises(env.EnvelopeError):
        env.render(_envelope(), (segment,))


def test_component_separator_is_allowed_in_body_elements() -> None:
    text = env.render(_envelope(), (("SV1", "HC:ZZ003:95", "150.00", "UN", "1"),))
    assert "SV1*HC:ZZ003:95*150.00*UN*1~" in text


# ---------------------------------------------------------------- envelope validation


@pytest.mark.parametrize("scenario_number", [0, -1, 1000])
def test_scenario_number_must_fit_the_scenario_id_range(scenario_number: int) -> None:
    with pytest.raises(ValidationError):
        _envelope(scenario_number=scenario_number)


@pytest.mark.parametrize("bad_id", ["", "ACMEHEALTH", "telehealthsh", "SHPLANA ", "SHPLAND"])
def test_only_the_fictional_trading_partners_are_accepted(bad_id: str) -> None:
    with pytest.raises(ValidationError):
        _envelope(sender_id=bad_id)
    with pytest.raises(ValidationError):
        _envelope(receiver_id=bad_id)


def test_unknown_transaction_set_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _envelope(transaction_set="270")


def test_created_must_be_a_whole_minute() -> None:
    with pytest.raises(ValidationError):
        _envelope(created=datetime(2026, 3, 2, 9, 5, 30))


@pytest.mark.parametrize("scenario_id,number", [("S-001", 1), ("S-040", 40), ("S-999", 999)])
def test_scenario_number_from_scenario_id(scenario_id: str, number: int) -> None:
    assert env.scenario_number(scenario_id) == number


@pytest.mark.parametrize("scenario_id", ["S-000", "S-1", "S-0001", "s-001", "001", "S-01A"])
def test_scenario_number_rejects_other_shapes(scenario_id: str) -> None:
    with pytest.raises(env.EnvelopeError):
        env.scenario_number(scenario_id)


# ---------------------------------------------------------------- parse


@given(
    set_id=st.sampled_from(sorted(SETS)),
    scenario_number=st.integers(min_value=1, max_value=999),
    n_body=st.integers(min_value=0, max_value=20),
)
def test_round_trip(set_id: str, scenario_number: int, n_body: int) -> None:
    envelope = _envelope(transaction_set=set_id, scenario_number=scenario_number)
    body = tuple(("LX", str(i + 1), "", "A:B") for i in range(n_body))
    assert env.parse(env.render(envelope, body)) == (envelope, body)


def test_round_trip_in_the_payer_to_provider_direction() -> None:
    envelope = _envelope(transaction_set="835", sender_id="SHPLANB", receiver_id="TELEHEALTHSH")
    assert env.parse(env.render(envelope, BODY)) == (envelope, BODY)


def test_parse_allows_one_trailing_newline() -> None:
    text = env.render(_envelope(), BODY)
    assert env.parse(text + "\n") == env.parse(text)


@pytest.mark.parametrize("suffix", ["\n\n", "\r\n", " ", "X"])
def test_parse_rejects_anything_else_after_the_final_terminator(suffix: str) -> None:
    with pytest.raises(env.EnvelopeError):
        env.parse(env.render(_envelope(), BODY) + suffix)


def test_parse_rejects_line_breaks_between_segments() -> None:
    with pytest.raises(env.EnvelopeError):
        env.parse(env.render(_envelope(), BODY).replace("~", "~\n"))


@pytest.mark.parametrize("text", ["", "ISA", "ST*837*0012~SE*2*0012~", "GS*HC~"])
def test_parse_rejects_text_that_does_not_start_with_a_full_isa(text: str) -> None:
    with pytest.raises(env.EnvelopeError):
        env.parse(text)


def test_parse_rejects_isa15_p() -> None:
    text = _replace(env.render(_envelope(), BODY), "*0*T*:~", "*0*P*:~")
    with pytest.raises(env.EnvelopeError, match="ISA15"):
        env.parse(text)


@pytest.mark.parametrize(
    "old,new",
    [
        ("*TELEHEALTHSH   *", "*TELEHEALTHSH*"),  # ISA06 not padded
        ("*00*          *00*          *", "*00**00**"),  # ISA02/04 not blank-padded
        ("*000000012*0*T", "*12*0*T"),  # ISA13 not 9 digits
        ("*^*00501*", "*U*00501*"),  # wrong repetition separator
        ("*^*00501*", "*^*00401*"),  # wrong interchange version
        ("*T*:~", "*T*>~"),  # wrong component separator
        ("*ZZ*TELEHEALTHSH", "*30*TELEHEALTHSH"),  # wrong ID qualifier
    ],
)
def test_parse_rejects_a_malformed_isa(old: str, new: str) -> None:
    text = _replace(env.render(_envelope(), BODY), old, new)
    with pytest.raises(env.EnvelopeError):
        env.parse(text)


@pytest.mark.parametrize(
    "old,new",
    [
        ("IEA*1*000000012~", "IEA*1*000000013~"),  # IEA02 != ISA13
        ("GE*1*12~", "GE*1*13~"),  # GE02 != GS06
        ("SE*4*0012~", "SE*4*0013~"),  # SE02 != ST02
        ("ST*837*0012*", "ST*837*0013*"),  # ST02 != SE02
        ("*0905*12*X*", "*0905*13*X*"),  # GS06 != GE02
        ("*00501*000000012*", "*00501*000000013*"),  # ISA13 != IEA02
    ],
)
def test_parse_rejects_control_numbers_that_do_not_match(old: str, new: str) -> None:
    text = _replace(env.render(_envelope(), BODY), old, new)
    with pytest.raises(env.EnvelopeError):
        env.parse(text)


@pytest.mark.parametrize("count", ["3", "5", "0", "", "four"])
def test_parse_rejects_a_wrong_se01(count: str) -> None:
    text = _replace(env.render(_envelope(), BODY), "SE*4*0012~", f"SE*{count}*0012~")
    with pytest.raises(env.EnvelopeError, match="SE01"):
        env.parse(text)


def test_parse_rejects_a_dropped_body_segment() -> None:
    text = _replace(env.render(_envelope(), BODY), "HL*1**20*1~", "")
    with pytest.raises(env.EnvelopeError, match="SE01"):
        env.parse(text)


@pytest.mark.parametrize(
    "old,new",
    [
        ("GE*1*12~", "GE*2*12~"),  # more than one set claimed
        ("IEA*1*", "IEA*2*"),  # more than one group claimed
        ("GS*HC*", "GS*HP*"),  # functional ID does not fit ST01
        ("*X*005010X222A1~ST", "*X*005010X221A1~ST"),  # GS08 does not fit the set
        ("ST*837*0012*005010X222A1~", "ST*837*0012*005010X221A1~"),  # ST03 != GS08
        ("ST*837*", "ST*270*"),  # set outside the subset
        ("*12*X*", "*12*T*"),  # GS07
        ("GS*HC*TELEHEALTHSH*SHPLANA*", "GS*HC*TELEHEALTHSH*SHPLANB*"),  # GS03 != ISA08
        ("*20260302*0905*12*", "*20260303*0905*12*"),  # GS04 != ISA09
        ("*20260302*0905*12*", "*20260302*0906*12*"),  # GS05 != ISA10
    ],
)
def test_parse_rejects_inconsistent_group_and_set_headers(old: str, new: str) -> None:
    text = _replace(env.render(_envelope(), BODY), old, new)
    with pytest.raises(env.EnvelopeError):
        env.parse(text)


@pytest.mark.parametrize("missing", ["GS*", "ST*", "SE*", "GE*", "IEA*"])
def test_parse_rejects_a_missing_envelope_segment(missing: str) -> None:
    text = env.render(_envelope(), BODY)
    start = text.index("~" + missing) + 1
    end = text.index("~", start) + 1
    with pytest.raises(env.EnvelopeError):
        env.parse(text[:start] + text[end:])


def test_parse_rejects_a_second_transaction_set() -> None:
    text = env.render(_envelope(), BODY)
    one_set = text[text.index("ST*") : text.index("GE*")]
    with pytest.raises(env.EnvelopeError):
        env.parse(_replace(text, one_set, one_set + one_set))


def test_parse_rejects_control_numbers_that_agree_pairwise_but_not_with_one_scenario() -> None:
    text = env.render(_envelope(), BODY).replace("*0012", "*0013")
    assert _by_id(text)["ST"][2] == _by_id(text)["SE"][2] == "0013"
    with pytest.raises(env.EnvelopeError):
        env.parse(text)


def test_parse_rejects_a_missing_final_terminator() -> None:
    with pytest.raises(env.EnvelopeError):
        env.parse(env.render(_envelope(), BODY).removesuffix("~"))
