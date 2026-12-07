"""Interchange envelope: ISA/GS/ST … SE/GE/IEA around one transaction body (docs/X12_SUBSET.md §1).

One interchange = one functional group = one transaction set. The body is opaque here: a sequence of segments,
each a sequence of element strings whose first item is the segment ID. Transaction renderers (837P, 277CA, 835)
build the body and call `render`; the 835 parser calls `parse` and reads the body it returns.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ELEMENT_SEP = "*"
COMPONENT_SEP = ":"
REPETITION_SEP = "^"
SEGMENT_TERM = "~"

INTERCHANGE_VERSION = "00501"
USAGE_INDICATOR = "T"  # ISA15: test data, always (CLAUDE.md invariant 7). Not configurable on purpose.

TransactionSet = Literal["837", "277", "835"]
TradingPartnerId = Literal["TELEHEALTHSH", "SHPLANA", "SHPLANB", "SHPLANC"]  # fictional, §1

FUNCTIONAL_IDS: dict[str, str] = {"837": "HC", "277": "HN", "835": "HP"}
VERSIONS: dict[str, str] = {"837": "005010X222A1", "277": "005010X214", "835": "005010X221A1"}

ISA_WIDTHS = (2, 10, 2, 10, 2, 15, 2, 15, 6, 4, 1, 5, 9, 1, 1, 1)
ISA_LENGTH = len("ISA") + sum(ISA_WIDTHS) + len(ISA_WIDTHS) + len(SEGMENT_TERM)  # 106
ENVELOPE_IDS = frozenset({"ISA", "GS", "ST", "SE", "GE", "IEA"})

Segment = tuple[str, ...]

_SCENARIO_ID = re.compile(r"S-([0-9]{3})")
_SEGMENT_ID = re.compile(r"[A-Z][A-Z0-9]{1,2}")
_FORBIDDEN_IN_ELEMENT = (ELEMENT_SEP, SEGMENT_TERM, REPETITION_SEP, "\n", "\r")


class EnvelopeError(ValueError):
    """The text or the body is not a well-formed §1 envelope."""


class Envelope(BaseModel):
    """Everything that varies between envelopes. Control numbers are derived from `scenario_number`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    transaction_set: TransactionSet
    sender_id: TradingPartnerId
    receiver_id: TradingPartnerId
    created: datetime  # the scenario's fixed date and time, to the minute; never the wall clock
    scenario_number: Annotated[int, Field(ge=1, le=999)]

    @field_validator("created")
    @classmethod
    def _whole_minute(cls, v: datetime) -> datetime:
        if v.second or v.microsecond or v.tzinfo is not None:
            raise ValueError("created must be a naive datetime on a whole minute (ISA10/GS05 carry HHMM only)")
        return v

    @property
    def interchange_control_number(self) -> str:  # ISA13 = IEA02
        return f"{self.scenario_number:09d}"

    @property
    def group_control_number(self) -> str:  # GS06 = GE02
        return str(self.scenario_number)

    @property
    def set_control_number(self) -> str:  # ST02 = SE02
        return f"{self.scenario_number:04d}"

    @property
    def version(self) -> str:  # GS08 = ST03
        return VERSIONS[self.transaction_set]


def scenario_number(scenario_id: str) -> int:
    """'S-012' → 12 (the shape fixed by data/labels.schema.json)."""
    match = _SCENARIO_ID.fullmatch(scenario_id)
    if match is None or int(match.group(1)) == 0:
        raise EnvelopeError(f"scenario_id must look like S-001 … S-999: {scenario_id!r}")
    return int(match.group(1))


# ---------------------------------------------------------------- render


def render_segment(segment: Sequence[str]) -> str:
    """One segment with its terminator. Elements may hold the component separator, never another delimiter."""
    if not segment or _SEGMENT_ID.fullmatch(segment[0]) is None:
        raise EnvelopeError(f"segment needs an ID of 2–3 upper-case characters: {tuple(segment)!r}")
    for element in segment:
        if any(ch in element for ch in _FORBIDDEN_IN_ELEMENT):
            raise EnvelopeError(f"delimiter or line break inside an element of {segment[0]}: {element!r}")
    return ELEMENT_SEP.join(segment) + SEGMENT_TERM


def _isa(envelope: Envelope) -> Segment:
    return (
        "ISA",
        "00", " " * 10,
        "00", " " * 10,
        "ZZ", envelope.sender_id.ljust(15),
        "ZZ", envelope.receiver_id.ljust(15),
        envelope.created.strftime("%y%m%d"), envelope.created.strftime("%H%M"),
        REPETITION_SEP,
        INTERCHANGE_VERSION,
        envelope.interchange_control_number,
        "0",
        USAGE_INDICATOR,
        COMPONENT_SEP,
    )  # fmt: skip


def _gs(envelope: Envelope) -> Segment:
    return (
        "GS",
        FUNCTIONAL_IDS[envelope.transaction_set],
        envelope.sender_id,
        envelope.receiver_id,
        envelope.created.strftime("%Y%m%d"),
        envelope.created.strftime("%H%M"),
        envelope.group_control_number,
        "X",
        envelope.version,
    )


def render(envelope: Envelope, body: Sequence[Sequence[str]]) -> str:
    """The whole file: no line breaks, no trailing newline, byte-identical for the same inputs."""
    for segment in body:
        if segment and segment[0] in ENVELOPE_IDS:
            raise EnvelopeError(f"the body must not contain envelope segments: {segment[0]}")
    st = ("ST", envelope.transaction_set, envelope.set_control_number, envelope.version)
    se = ("SE", str(len(body) + 2), envelope.set_control_number)
    ge = ("GE", "1", envelope.group_control_number)
    iea = ("IEA", "1", envelope.interchange_control_number)
    # The ISA is built from validated fields; its only "delimiter" elements are ISA11 and ISA16 themselves.
    isa = ELEMENT_SEP.join(_isa(envelope)) + SEGMENT_TERM
    return isa + "".join(render_segment(s) for s in (_gs(envelope), st, *body, se, ge, iea))


# ---------------------------------------------------------------- parse


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise EnvelopeError(message)


def _split(text: str) -> list[Segment]:
    text = text.removesuffix("\n")  # §1: one trailing newline after the final terminator is allowed
    _require("\n" not in text and "\r" not in text, "line breaks are not allowed inside a file")
    _require(text.startswith("ISA" + ELEMENT_SEP) and len(text) >= ISA_LENGTH, "file must start with a full ISA")
    _require(text[ISA_LENGTH - 1] == SEGMENT_TERM, f"ISA must be {ISA_LENGTH} characters, ending in the terminator")
    _require(text.endswith(SEGMENT_TERM), "file must end with the segment terminator")
    return [tuple(raw.split(ELEMENT_SEP)) for raw in text[: -len(SEGMENT_TERM)].split(SEGMENT_TERM)]


def _check_isa(isa: Segment) -> None:
    _require(len(isa) == 17, f"ISA must have 16 elements, found {len(isa) - 1}")
    widths = tuple(len(e) for e in isa[1:])
    _require(widths == ISA_WIDTHS, f"ISA is fixed-width: expected element widths {ISA_WIDTHS}, found {widths}")
    _require(isa[1] == isa[3] == "00", "ISA01/ISA03 must be 00")
    _require(isa[2] == isa[4] == " " * 10, "ISA02/ISA04 must be 10 blanks")
    _require(isa[5] == isa[7] == "ZZ", "ISA05/ISA07 must be ZZ")
    _require(isa[11] == REPETITION_SEP, f"ISA11 must be {REPETITION_SEP}")
    _require(isa[12] == INTERCHANGE_VERSION, f"ISA12 must be {INTERCHANGE_VERSION}")
    _require(isa[13].isascii() and isa[13].isdigit(), "ISA13 must be 9 digits")
    _require(isa[14] == "0", "ISA14 must be 0")
    _require(isa[15] == USAGE_INDICATOR, f"ISA15 must be {USAGE_INDICATOR}, found {isa[15]!r}")
    _require(isa[16] == COMPONENT_SEP, f"ISA16 must be {COMPONENT_SEP}")


def _check_shape(segments: list[Segment]) -> None:
    ids = [s[0] for s in segments]
    _require(len(ids) >= 6, "an envelope needs ISA, GS, ST, SE, GE and IEA")
    _require(ids[:3] == ["ISA", "GS", "ST"], f"file must open with ISA, GS, ST; found {ids[:3]}")
    _require(ids[-3:] == ["SE", "GE", "IEA"], f"file must close with SE, GE, IEA; found {ids[-3:]}")
    stray = sorted(set(ids[3:-3]) & ENVELOPE_IDS)
    _require(not stray, f"one interchange, one group, one set: extra envelope segments {stray}")
    for name, segment, count in (("GS", segments[1], 8), ("ST", segments[2], 3), ("SE", segments[-3], 2),
                                 ("GE", segments[-2], 2), ("IEA", segments[-1], 2)):  # fmt: skip
        _require(len(segment) == count + 1, f"{name} must have {count} elements, found {len(segment) - 1}")


def _check_group_and_set(isa: Segment, gs: Segment, st: Segment) -> None:
    set_id = st[1]
    _require(set_id in VERSIONS, f"ST01 {set_id!r} is outside the subset")
    _require(gs[1] == FUNCTIONAL_IDS[set_id], f"GS01 {gs[1]!r} does not fit ST01 {set_id}")
    _require(gs[2] == isa[6].rstrip(" "), "GS02 must equal ISA06")
    _require(gs[3] == isa[8].rstrip(" "), "GS03 must equal ISA08")
    _require(gs[4][2:] == isa[9] and len(gs[4]) == 8, "GS04 must be CCYYMMDD and agree with ISA09")
    _require(gs[5] == isa[10], "GS05 must equal ISA10")
    _require(gs[7] == "X", "GS07 must be X")
    _require(gs[8] == VERSIONS[set_id], f"GS08 must be {VERSIONS[set_id]} for set {set_id}")
    _require(st[3] == gs[8], "ST03 must equal GS08")


def _check_trailers(segments: list[Segment]) -> None:
    isa, gs, st = segments[:3]
    se, ge, iea = segments[-3:]
    expected = len(segments) - 4  # ST to SE inclusive: everything except ISA, GS, GE, IEA
    _require(se[1] == str(expected), f"SE01 must be {expected} (segments from ST to SE inclusive), found {se[1]!r}")
    _require(se[2] == st[2], f"SE02 {se[2]!r} must equal ST02 {st[2]!r}")
    _require(ge[1] == "1", "GE01 must be 1 (one transaction set)")
    _require(ge[2] == gs[6], f"GE02 {ge[2]!r} must equal GS06 {gs[6]!r}")
    _require(iea[1] == "1", "IEA01 must be 1 (one functional group)")
    _require(iea[2] == isa[13], f"IEA02 {iea[2]!r} must equal ISA13 {isa[13]!r}")


def parse(text: str) -> tuple[Envelope, tuple[Segment, ...]]:
    """Check every §1 rule and return the envelope and the body segments. Inverse of `render`."""
    segments = _split(text)
    _check_isa(segments[0])
    _check_shape(segments)
    isa, gs, st = segments[:3]
    _check_group_and_set(isa, gs, st)
    _check_trailers(segments)
    try:
        envelope = Envelope(
            transaction_set=st[1],
            sender_id=gs[2],
            receiver_id=gs[3],
            created=datetime.strptime(gs[4] + gs[5], "%Y%m%d%H%M"),
            scenario_number=int(isa[13]),
        )
    except ValueError as exc:  # includes pydantic's ValidationError
        raise EnvelopeError(f"envelope values are outside the subset: {exc}") from exc
    numbers = (isa[13], gs[6], st[2])
    derived = (envelope.interchange_control_number, envelope.group_control_number, envelope.set_control_number)
    _require(numbers == derived, f"control numbers {numbers} are not the ones derived for one scenario {derived}")
    return envelope, tuple(segments[3:-3])
