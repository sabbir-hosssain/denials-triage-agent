"""837P professional claim renderer: canonical `Claim` → one X12 file (docs/X12_SUBSET.md §2).

One file carries one claim; the patient is always the subscriber, so there is no 2000C loop. The payer `Party` is
needed next to the `Claim` for its name (`Claim.coverage` has only the payer's ID). Every amount is copied from the
claim; nothing is computed here.

Front-end rejection scenarios leave fields off the claim (`omit_fields`). Every 837P stays structurally valid X12
(decisions/gate-1b.md, #50), so only the three situational fields in `OMITTABLE_FIELDS` can be left out; a claim
that lacks anything else is refused, not rendered. This module only renders; nothing here parses an 837P.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from triage import codes
from triage.schema import Claim, Party, ServiceLine
from triage.x12 import envelope as env
from triage.x12 import render_835

SENDER_ID = "TELEHEALTHSH"  # the submitter: envelope sender and NM1*41
RECEIVER_IDS = render_835.SENDER_IDS  # Party.id → §1 envelope ID; the payer that sends the 835 receives the 837P
FILING_INDICATORS = render_835.FILING_INDICATORS  # SBR09 = the 835's CLP06: one plan, one code (gate-1b, #53)

# gate-1b (#50): the only omissions that leave a file the oracle still parses. Same list as data/labels.schema.json.
OMITTABLE_FIELDS = ("rendering_provider", "billing_provider.npi_like", "patient.birth_date")

SUBMITTER_CONTACT_NAME = "BILLING OFFICE"
SUBMITTER_CONTACT_NUMBER = "5555550100"  # fictional: 555-01xx is reserved for fiction
PLACE_OF_SERVICE = "02"  # CLM05-1: telehealth (INFERENCE, §2)
DIAGNOSIS_QUALIFIERS = ("ABK", "ABF")  # HI: principal diagnosis, then every other one
TITLES = ("Dr.",)  # dropped from a person's name before it is split into last and first
MAX_DIAGNOSES = 12  # one HI
MAX_MODIFIERS = 4  # SV101-3 … SV101-6
MAX_POINTERS = 4  # SV107-1 … SV107-4

ZERO = Decimal("0.00")


class Render837pError(ValueError):
    """The claim can't be written as a §2 837P."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise Render837pError(message)


def _money(amount: Decimal) -> str:
    return f"{amount:.2f}"


def _units(units: Decimal) -> str:
    return f"{units.normalize():f}"  # 1.0 → "1", 1.50 → "1.5"


def _date(day: date) -> str:
    return day.strftime("%Y%m%d")


# ---------------------------------------------------------------- omissions


def _omit(claim: Claim, omit_fields: Sequence[str]) -> Claim:
    """The claim as it goes out: the named fields set to None. `model_copy` skips validation on purpose, because the
    schema itself wouldn't allow a billing provider without `npi_like`."""
    unknown = [field for field in omit_fields if field not in OMITTABLE_FIELDS]
    _require(not unknown, f"can't omit {unknown}: only {list(OMITTABLE_FIELDS)} may be left off an 837P (gate-1b)")
    if "rendering_provider" in omit_fields:
        claim = claim.model_copy(update={"rendering_provider": None})
    if "billing_provider.npi_like" in omit_fields:
        claim = claim.model_copy(update={"billing_provider": claim.billing_provider.model_copy(update={"npi_like": None})})
    if "patient.birth_date" in omit_fields:
        claim = claim.model_copy(update={"patient": claim.patient.model_copy(update={"birth_date": None})})
    return claim


# ---------------------------------------------------------------- segments


def _nm1(entity: str, kind: str, last: str, first: str, qualifier: str, identifier: str | None) -> env.Segment:
    """NM1 with its ID in NM108/NM109. A missing ID drops the qualifier too, and the empty elements before it."""
    name = ("NM1", entity, kind, last, first)
    if identifier is None:
        return name if first else name[:-1]
    return (*name, "", "", "", qualifier, identifier)


def _person(name: str) -> tuple[str, str]:
    """'[Dr.] First Last' → (last, first): the last word is the family name (INFERENCE; no split names upstream)."""
    for title in TITLES:
        name = name.removeprefix(title + " ")
    first, _, last = name.rpartition(" ")
    return last, first


def _address(party: Party) -> list[env.Segment]:
    address = party.address
    assert address is not None  # checked in _check_parties
    return [("N3", address.line1), ("N4", address.city, address.state, address.zip)]


def _billing_provider(provider: Party) -> list[env.Segment]:
    return [
        _nm1("85", "2", provider.name, "", "XX", provider.npi_like),
        *_address(provider),
        ("REF", "EI", provider.tax_id_like or ""),
    ]


def _dmg(patient: Party) -> env.Segment:
    """Without a birth date DMG01/DMG02 are both empty (a qualifier with no date would be malformed); DMG03 stays."""
    if patient.birth_date is None:
        return ("DMG", "", "", patient.sex or "")
    return ("DMG", "D8", _date(patient.birth_date), patient.sex or "")


def _subscriber(claim: Claim, payer: Party) -> list[env.Segment]:
    last, first = _person(claim.patient.name)
    coverage = claim.coverage
    return [
        ("HL", "2", "1", "22", "0"),
        ("SBR", "P" if coverage.is_primary else "S", "18", *[""] * 6, FILING_INDICATORS[coverage.plan_type]),
        _nm1("IL", "1", last, first, "MI", coverage.member_id),
        *_address(claim.patient),
        _dmg(claim.patient),
        _nm1("PR", "2", payer.name, "", "PI", payer.id),
    ]


def _hi(diagnoses: Sequence[str]) -> env.Segment:
    qualifiers = (DIAGNOSIS_QUALIFIERS[0], *[DIAGNOSIS_QUALIFIERS[1]] * (len(diagnoses) - 1))
    return ("HI", *(f"{q}{env.COMPONENT_SEP}{dx.replace('.', '')}" for q, dx in zip(qualifiers, diagnoses, strict=True)))


def _claim(claim: Claim) -> list[env.Segment]:
    location = env.COMPONENT_SEP.join((PLACE_OF_SERVICE, "B", claim.frequency_code))
    segments: list[env.Segment] = [
        ("CLM", claim.claim_id, _money(claim.total_charge), "", "", location, "Y", "A", "Y", "Y")
    ]
    if claim.prior_auth_ref:
        segments.append(("REF", "G1", claim.prior_auth_ref))
    segments.append(_hi(claim.diagnoses))
    if claim.rendering_provider is not None:
        last, first = _person(claim.rendering_provider.name)
        segments.append(_nm1("82", "1", last, first, "XX", claim.rendering_provider.npi_like))
    return segments


def _line(line: ServiceLine) -> list[env.Segment]:
    procedure = env.COMPONENT_SEP.join(("HC", line.procedure_code, *line.modifiers))
    pointers = env.COMPONENT_SEP.join(str(p) for p in line.diagnosis_pointers)
    return [
        ("LX", str(line.line_no)),
        ("SV1", procedure, _money(line.charge), "UN", _units(line.units), "", "", pointers),
        ("DTP", "472", "D8", _date(line.service_date)),
    ]


def _body(claim: Claim, payer: Party, created: datetime) -> list[env.Segment]:
    segments: list[env.Segment] = [
        ("BHT", "0019", "00", claim.claim_id, _date(claim.submitted_on), created.strftime("%H%M"), "CH"),
        _nm1("41", "2", SENDER_ID, "", "46", SENDER_ID),
        ("PER", "IC", SUBMITTER_CONTACT_NAME, "TE", SUBMITTER_CONTACT_NUMBER),
        _nm1("40", "2", payer.name, "", "46", payer.id),
        ("HL", "1", "", "20", "1"),
        *_billing_provider(claim.billing_provider),
        *_subscriber(claim, payer),
        *_claim(claim),
    ]
    for line in claim.lines:
        segments += _line(line)
    return segments


# ---------------------------------------------------------------- checks


def _check_parties(claim: Claim, payer: Party, created: datetime) -> None:
    _require(payer.role == "payer" and payer.id in RECEIVER_IDS, f"{payer.id!r} is not one of {sorted(RECEIVER_IDS)}")
    _require(payer.id == claim.coverage.payer_id, f"claim {claim.claim_id!r} is not covered by {payer.id!r}")
    _require(created.date() == claim.submitted_on,
             f"the file is created on submitted_on ({claim.submitted_on}), not {created.date()}")  # fmt: skip
    _require(claim.billing_provider.address is not None, "the billing provider needs an address for N3/N4")
    _require(claim.billing_provider.tax_id_like is not None, "the billing provider needs tax_id_like for REF*EI")
    _require(claim.patient.address is not None, "the patient needs an address for N3/N4")
    _require(claim.patient.sex is not None, "the patient needs a sex for DMG03")
    _require(bool(claim.coverage.member_id.strip()),
             "member_id is required: a member-ID rejection comes from a malformed value, not a missing one")  # fmt: skip


def _check_codes(claim: Claim) -> None:
    """Invariant 8: codes only from data/codes/ — HCPCS Level II or fictional ZZ procedures, never CPT."""
    _require(1 <= len(claim.diagnoses) <= MAX_DIAGNOSES, f"one HI holds 1 to {MAX_DIAGNOSES} diagnoses")
    unknown = codes.missing("icd10cm", claim.diagnoses)
    _require(not unknown, f"diagnoses not in data/codes/icd10cm.yaml: {list(unknown)}")
    unknown = codes.missing("procedure", [line.procedure_code for line in claim.lines])
    _require(not unknown, f"procedure codes not in data/codes/ (HCPCS Level II or ZZ only): {list(unknown)}")


def _check_lines(claim: Claim) -> None:
    _require(bool(claim.lines), "a claim needs at least one service line")
    _require([line.line_no for line in claim.lines] == list(range(1, len(claim.lines) + 1)), "line_no must run 1..n")
    for line in claim.lines:
        _require(len(line.modifiers) <= MAX_MODIFIERS, f"line {line.line_no}: SV1 holds {MAX_MODIFIERS} modifiers")
        _require(1 <= len(line.diagnosis_pointers) <= MAX_POINTERS,
                 f"line {line.line_no}: SV1 holds 1 to {MAX_POINTERS} diagnosis pointers")  # fmt: skip
        _require(all(1 <= p <= len(claim.diagnoses) for p in line.diagnosis_pointers),
                 f"line {line.line_no}: a diagnosis pointer names a diagnosis the claim doesn't have")  # fmt: skip
    _require(claim.total_charge == sum((line.charge for line in claim.lines), ZERO),
             "total_charge is not the sum of the line charges")  # fmt: skip


# ---------------------------------------------------------------- render


def render_837p(
    claim: Claim, payer: Party, *, scenario_number: int, created: datetime, omit_fields: Sequence[str] = ()
) -> str:
    """The whole 837P file for one claim. `created` is the scenario's fixed date and time for this file, on the day
    the claim is submitted. `omit_fields` is the scenario's list of fields to leave off (front-end rejections)."""
    claim = _omit(claim, omit_fields)
    _check_parties(claim, payer, created)
    _check_lines(claim)
    _check_codes(claim)
    envelope = env.Envelope(
        transaction_set="837",
        sender_id=SENDER_ID,
        receiver_id=RECEIVER_IDS[payer.id],
        created=created,
        scenario_number=scenario_number,
    )
    return env.render(envelope, _body(claim, payer, created))
