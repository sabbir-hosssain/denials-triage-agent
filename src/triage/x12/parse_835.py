"""835 remittance parser: one X12 file → canonical `Remit` (docs/X12_SUBSET.md §4). Inverse of `render_835`.

It reads only our own subset: every segment must be one §4 lists, in the place and shape §4 gives it; anything
else is refused with an error that names the segment. The parser copies amounts and computes none. Before it
returns, the balancing rules are checked on the segments themselves (the renderer's `assert_balanced`) and the
schema validators run on the objects built.

Dropped on purpose (§4): party names and addresses, and the patient's name, which never leaves this module, not
even in an error message (invariant 4). Checked and dropped because the canonical objects have no field for them:
the production date, the payer contact, CLP08, CLP09 and the claim's first service date.

Three things a `Remit` needs are not in the file (decisions/17.md):
- the patient's ID: NM1 carries the name and the member ID only, so the caller passes `patient_ids`
  (member ID → patient ID);
- the payee's party ID: N1*PE carries the provider ID only, so the caller passes `payee_ids`
  (npi_like → party ID);
- `paid` or `partially_paid`: both are CLP02 `1`, so a claim with a denial adjustment is `partially_paid`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, get_args

from pydantic import ValidationError

from triage.schema import NON_DENIAL_ADJUSTMENTS, GroupCode, Remit
from triage.x12 import envelope as env
from triage.x12 import render_835 as r835

SUBSET = "the 835 subset (docs/X12_SUBSET.md §4)"
SUBSET_IDS = frozenset(
    {"BPR", "TRN", "DTM", "N1", "N3", "N4", "PER", "REF", "LX", "CLP", "CAS", "NM1", "MOA", "SVC", "AMT", "LQ"}
)
PAYER_IDS: dict[str, str] = {sender: party for party, sender in r835.SENDER_IDS.items()}  # §1 sender → Party.id
PLAN_TYPES: dict[str, str] = {code: plan for plan, code in r835.FILING_INDICATORS.items()}  # CLP06 → plan_type
GROUPS: tuple[str, ...] = get_args(GroupCode)
STATUS_PROCESSED, STATUS_DENIED, STATUS_REVERSED = "1", "4", "22"  # CLP02 (§4)
FREQUENCY_CODES = ("1", "7")  # CLP09: the values of Claim.frequency_code
DROPPED_NAME = ""  # Party.name is required by the schema; the parser never returns a name (§4)

_MONEY = re.compile(r"[0-9]+\.[0-9]{2}")
_UNITS = re.compile(r"[0-9]+(\.[0-9]+)?")
_DATE = re.compile(r"[0-9]{8}")
_TRN03 = re.compile(r"1(9[0-9]{8})")  # `1` + the payer's tax_id_like
_PHONE = re.compile(r"[0-9]{10}")


class Parse835Error(ValueError):
    """The file is not a §4 835: a segment outside the subset, or one in the wrong place or shape."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise Parse835Error(message)


def _ref(segment: Sequence[str], index: int) -> str:
    return f"{segment[0]}{index:02d}"  # "CLP02"


def _expect(segment: Sequence[str], index: int, *allowed: str) -> str:
    """The element must be one of `allowed`. Never used on a name element, so the value is safe to quote."""
    value = segment[index]
    wanted = repr(allowed[0]) if len(allowed) == 1 else f"one of {allowed}"
    _require(value in allowed, f"{_ref(segment, index)} must be {wanted}, found {value!r}")
    return value


def _text(segment: Sequence[str], index: int) -> str:
    _require(segment[index] != "", f"{_ref(segment, index)} must not be empty")
    return segment[index]


def _empty(segment: Sequence[str], index: int) -> None:
    _require(segment[index] == "", f"{_ref(segment, index)} must be empty in {SUBSET}")


def _money(segment: Sequence[str], index: int) -> Decimal:
    value = segment[index]
    _require(_MONEY.fullmatch(value) is not None,
             f"{_ref(segment, index)} must be an amount with two decimal places, found {value!r}")  # fmt: skip
    return Decimal(value)


def _day(segment: Sequence[str], index: int) -> date:
    value = segment[index]
    _require(_DATE.fullmatch(value) is not None, f"{_ref(segment, index)} must be CCYYMMDD, found {value!r}")
    try:
        return datetime.strptime(value, "%Y%m%d").date()
    except ValueError:
        raise Parse835Error(f"{_ref(segment, index)} is not a calendar date: {value!r}") from None


# ---------------------------------------------------------------- reading segments in order


class _Reader:
    """A cursor over the body. `take` returns the next segment only if it is the one §4 puts there."""

    def __init__(self, body: Sequence[env.Segment]) -> None:
        self._body = body
        self._at = 0

    def _found(self) -> str:
        if self._at == len(self._body):
            return "the end of the transaction set"
        return f"{self._body[self._at][0]} (body segment {self._at + 1})"

    def next_is(self, segment_id: str) -> bool:
        return self._at < len(self._body) and self._body[self._at][0] == segment_id

    def take(self, segment_id: str, where: str, *, elements: int | None = None) -> env.Segment:
        _require(self.next_is(segment_id), f"expected {segment_id} in {where}, found {self._found()}")
        segment = self._body[self._at]
        count = len(segment) - 1
        _require(elements is None or count == elements,
                 f"{segment_id} in {where} must have {elements} elements, found {count}")  # fmt: skip
        self._at += 1
        return segment

    def finish(self) -> None:
        if self._at == len(self._body):
            return
        if self._body[self._at][0] in ("LX", "CLP"):
            raise Parse835Error(f"one remit carries one claim (§1); found a second {self._found()}")
        raise Parse835Error(f"{self._found()} is not allowed after the last segment of loop 2110 or 2100")


def _check_subset(body: Sequence[env.Segment]) -> None:
    for number, segment in enumerate(body, start=1):
        _require(segment[0] in SUBSET_IDS, f"segment {segment[0]!r} (body segment {number}) is outside {SUBSET}")


# ---------------------------------------------------------------- header, payer, payee


def _header(reader: _Reader) -> dict[str, Any]:
    bpr = reader.take("BPR", "the header", elements=16)
    methods = r835.PAYMENT_METHODS
    _require(bpr[4] in methods, f"BPR04 must be one of {methods} (no ACH in Build 3), found {bpr[4]!r}")
    _expect(bpr, 1, "H" if bpr[4] == "NON" else "I")
    _expect(bpr, 3, "C")
    _require(all(element == "" for element in bpr[5:16]), "BPR05–BPR15 must be empty: no bank identifiers (§4)")
    trn = reader.take("TRN", "the header", elements=3)
    _expect(trn, 1, "1")
    tax_id = _TRN03.fullmatch(trn[3])
    _require(tax_id is not None, f"TRN03 must be 1 followed by the payer's tax ID, found {trn[3]!r}")
    assert tax_id is not None
    dtm = reader.take("DTM", "the header", elements=2)
    _expect(dtm, 1, "405")
    _day(dtm, 2)  # production date: checked, not kept
    return {
        "payment_amount": _money(bpr, 2),
        "payment_method": bpr[4],
        "payment_date": _day(bpr, 16),
        "trace_number": _text(trn, 2),
        "payer_tax_id": tax_id.group(1),
    }


def _payer(reader: _Reader) -> None:
    """Loop 1000A: name, address and contact are checked for shape and dropped (§4)."""
    where = "loop 1000A (payer)"
    n1 = reader.take("N1", where)
    _expect(n1, 1, "PR")
    _require(len(n1) == 3 and n1[2] != "", f"N1*PR in {where} must carry the payer name and nothing else")
    _text(reader.take("N3", where, elements=1), 1)
    n4 = reader.take("N4", where, elements=3)
    for index in (1, 2, 3):
        _text(n4, index)
    per = reader.take("PER", where, elements=4)
    for index, value in ((1, "BL"), (2, "CLAIMS"), (3, "TE")):
        _expect(per, index, value)
    _require(_PHONE.fullmatch(per[4]) is not None, f"PER04 must be a 10-digit number, found {per[4]!r}")


def _payee(reader: _Reader, payee_ids: Mapping[str, str]) -> dict[str, Any]:
    where = "loop 1000B (payee)"
    n1 = reader.take("N1", where)
    _expect(n1, 1, "PE")
    _require(len(n1) == 5 and n1[2] != "", f"N1*PE in {where} must carry the payee name and one identifier")
    _expect(n1, 3, "XX")
    npi_like = _text(n1, 4)
    ref = reader.take("REF", where, elements=2)
    _expect(ref, 1, "TJ")
    _require(npi_like in payee_ids, f"payee {npi_like!r} (N104) is not in payee_ids, so its party ID is unknown")
    return {"id": payee_ids[npi_like], "name": DROPPED_NAME, "role": "billing_provider", "npi_like": npi_like,
            "tax_id_like": _text(ref, 2)}  # fmt: skip


# ---------------------------------------------------------------- claim and lines


def _cas_block(reader: _Reader, where: str) -> list[dict[str, Any]]:
    """Every CAS at this point of the loop: one per group, reason/amount pairs with an empty quantity between."""
    adjustments: list[dict[str, Any]] = []
    groups: list[str] = []
    while reader.next_is("CAS"):
        cas = reader.take("CAS", where)
        _require(len(cas) >= 4, f"CAS in {where} needs a group, a reason and an amount")
        group = _expect(cas, 1, *GROUPS)
        _require(group not in groups, f"one CAS per group (§4): a second CAS*{group} in {where}")
        groups.append(group)
        _require(len(cas) % 3 != 2, f"CAS*{group} in {where} ends with a quantity, which is outside {SUBSET}")
        _require(len(cas) % 3 == 1, f"CAS*{group} in {where} must be reason/amount pairs; it ends with a lone reason")
        pairs = (len(cas) - 1) // 3
        _require(pairs <= r835.MAX_CAS_PAIRS, f"CAS*{group} in {where} has {pairs} pairs; one CAS holds at most 6")
        for pair in range(pairs):
            reason = 2 + 3 * pair
            if pair:
                _require(cas[reason - 1] == "", f"{_ref(cas, reason - 1)}: a CAS quantity is outside {SUBSET}")
            adjustments.append({"group": group, "carc": _text(cas, reason), "amount": _money(cas, reason + 1)})
    return adjustments


def _patient_member_id(reader: _Reader) -> str:
    """NM1*QC: only the member ID is read. No message here quotes NM103–NM105 (the patient's name)."""
    where = "loop 2100"
    nm1 = reader.take("NM1", where, elements=9)
    _expect(nm1, 1, "QC")
    _expect(nm1, 2, "1")
    _require(nm1[3] != "" and nm1[4] != "", "NM103 and NM104 must not be empty")
    _require(nm1[5] == nm1[6] == nm1[7] == "", f"NM105–NM107 must be empty in {SUBSET}")
    _expect(nm1, 8, "MI")
    return _text(nm1, 9)


def _claim_rarcs(reader: _Reader) -> list[str]:
    if not reader.next_is("MOA"):
        return []
    moa = reader.take("MOA", "loop 2100")
    _require(4 <= len(moa) <= 3 + r835.MAX_MOA_RARCS, f"MOA must carry 1 to 5 remark codes in MOA03–MOA07 ({SUBSET})")
    _require(moa[1] == moa[2] == "", f"MOA01 and MOA02 must be empty in {SUBSET}")
    return [_text(moa, index) for index in range(3, len(moa))]


def _line(reader: _Reader, line_no: int) -> dict[str, Any]:
    where = f"loop 2110 (line {line_no})"
    svc = reader.take("SVC", where, elements=5)
    qualifier, *codes = svc[1].split(env.COMPONENT_SEP)
    _require(qualifier == "HC" and len(codes) >= 1 and all(codes),
             f"SVC01 must be HC:<code>[:<modifier>…], found {svc[1]!r}")  # fmt: skip
    _empty(svc, 4)
    _require(_UNITS.fullmatch(svc[5]) is not None, f"SVC05 must be a number of units, found {svc[5]!r}")
    dtm = reader.take("DTM", where, elements=2)
    _expect(dtm, 1, "472")
    adjustments = _cas_block(reader, where)
    amt = reader.take("AMT", where, elements=2)
    _expect(amt, 1, "B6")
    rarcs: list[str] = []
    while reader.next_is("LQ"):
        lq = reader.take("LQ", where, elements=2)
        _expect(lq, 1, "HE")
        rarcs.append(_text(lq, 2))
    return {
        "line_no": line_no,
        "procedure_code": codes[0],
        "modifiers": codes[1:],
        "units": Decimal(svc[5]),
        "service_date": _day(dtm, 2),
        "charge": _money(svc, 2),
        "allowed": _money(amt, 2),
        "paid": _money(svc, 3),
        "adjustments": adjustments,
        "rarcs": rarcs,
    }


def _status(code: str, adjustments: Sequence[Mapping[str, Any]]) -> str:
    """CLP02 → status. `1` is `paid` and `partially_paid` alike (§4): a claim with any adjustment that is not
    cost share or contractual (schema.NON_DENIAL_ADJUSTMENTS) had something denied, so it is `partially_paid`."""
    _require(code != STATUS_REVERSED, "CLP02 22: reversed claims are out of scope for Build 3")
    _require(code in (STATUS_PROCESSED, STATUS_DENIED), f"CLP02 must be '1' or '4', found {code!r}")
    if code == STATUS_DENIED:
        return "denied"
    denial = any((a["group"], a["carc"]) not in NON_DENIAL_ADJUSTMENTS for a in adjustments)
    return "partially_paid" if denial else "paid"


def _claim(reader: _Reader, patient_ids: Mapping[str, str]) -> dict[str, Any]:
    where = "loop 2100"
    clp = reader.take("CLP", where, elements=9)
    _require(clp[6] in PLAN_TYPES, f"CLP06 must be one of {sorted(PLAN_TYPES)}, found {clp[6]!r}")
    _expect(clp, 8, r835.FACILITY_TYPE)
    _expect(clp, 9, *FREQUENCY_CODES)  # checked, not kept
    claim_adjustments = _cas_block(reader, where)
    member_id = _patient_member_id(reader)
    claim_rarcs = _claim_rarcs(reader)
    dtm = reader.take("DTM", where, elements=2)
    _expect(dtm, 1, "232")
    _day(dtm, 2)  # first service date: checked, not kept
    lines: list[dict[str, Any]] = []
    while reader.next_is("SVC"):
        lines.append(_line(reader, len(lines) + 1))
    reader.finish()
    _require(member_id in patient_ids, f"member ID {member_id!r} (NM109) is not in patient_ids, so the patient "
                                       f"ID is unknown")  # fmt: skip
    every_adjustment = claim_adjustments + [a for line in lines for a in line["adjustments"]]
    return {
        "claim_id": _text(clp, 1),
        "payer_claim_ref": _text(clp, 7),
        "patient_id": patient_ids[member_id],
        "member_id": member_id,
        "plan_type": PLAN_TYPES[clp[6]],
        "status": _status(clp[2], every_adjustment),
        "charge": _money(clp, 3),
        "paid": _money(clp, 4),
        "patient_responsibility": _money(clp, 5),
        "claim_adjustments": claim_adjustments,
        "claim_rarcs": claim_rarcs,
        "lines": lines,
    }


# ---------------------------------------------------------------- parse


def _check_envelope(envelope: env.Envelope) -> None:
    _require(envelope.transaction_set == "835", f"not an 835: the transaction set is {envelope.transaction_set}")
    _require(envelope.sender_id in PAYER_IDS, f"an 835 comes from a payer; the sender is {envelope.sender_id!r}")
    _require(envelope.receiver_id == r835.RECEIVER_ID, f"an 835 goes to {r835.RECEIVER_ID}; the receiver is "
                                                       f"{envelope.receiver_id!r}")  # fmt: skip


def parse_835(text: str, *, patient_ids: Mapping[str, str], payee_ids: Mapping[str, str]) -> Remit:
    """The canonical `Remit` of one 835 file, without party names and addresses (§4).

    `patient_ids` maps a member ID to the patient's ID and `payee_ids` maps the payee's `npi_like` to its party
    ID: neither ID is in the file. Raises `EnvelopeError` for a bad envelope, `Parse835Error` for anything
    outside the subset and `RemitBalanceError` for a file that doesn't balance.
    """
    envelope, body = env.parse(text)
    _check_envelope(envelope)
    _check_subset(body)
    reader = _Reader(body)
    header = _header(reader)
    _payer(reader)
    payee = _payee(reader, payee_ids)
    _expect(reader.take("LX", "loop 2000", elements=1), 1, "1")
    claim = _claim(reader, patient_ids)
    r835.assert_balanced(body)
    payer = {"id": PAYER_IDS[envelope.sender_id], "name": DROPPED_NAME, "role": "payer",
             "tax_id_like": header.pop("payer_tax_id")}  # fmt: skip
    try:
        return Remit.model_validate({**header, "payer": payer, "payee": payee, "claims": [claim]})
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise Parse835Error(f"the file is not a valid canonical remit: {problems}") from None
