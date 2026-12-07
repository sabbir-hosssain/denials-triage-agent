"""277CA claim acknowledgment renderer: canonical `Acknowledgment` → one X12 file (docs/X12_SUBSET.md §3).

One file acknowledges one claim. No oracle covers 277CA (decisions/M0.md) and nothing parses it, so the canonical
`Acknowledgment` is also written next to the file as `277ca.json` (`write_277ca_json`). The original `Claim` and
the payer `Party` are needed next to the `Acknowledgment` for what it doesn't carry: party names and IDs, the
member ID and the service dates. Every amount is copied from the acknowledgment; nothing is computed here.

Layout choices §3 leaves open are INFERENCE and listed in decisions/16.md for the Gate 2 spot-check.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from triage import codes
from triage.schema import Acknowledgment, Claim, Party
from triage.x12 import envelope as env

RECEIVER_ID = "TELEHEALTHSH"  # the submitter of the 837P; receives the 277CA
SENDER_IDS: dict[str, str] = {"SH-PLAN-A": "SHPLANA", "SH-PLAN-B": "SHPLANB", "SH-PLAN-C": "SHPLANC"}  # Party.id → §1

ACCEPTED_STATUS = ("A2", "20")  # §3: accepted = category A2, code 20
RECEIPT_STATUS = ("A1", "19")  # §3: receipt of the batch, on the information receiver
ACTION_ACCEPTED = "WQ"  # STC03 (INFERENCE, §6)
ACTION_REJECTED = "U"  # STC03 (INFERENCE, §6)
JSON_NAME = "277ca.json"


class Render277caError(ValueError):
    """The acknowledgment can't be written as a §3 277CA."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise Render277caError(message)


def _money(amount: Decimal) -> str:
    return f"{amount:.2f}"


def _date(day: date) -> str:
    return day.strftime("%Y%m%d")


def _nm1(entity: str, kind: str, last: str, first: str, qualifier: str, identifier: str | None) -> env.Segment:
    """NM1 with its ID in NM108/NM109. A missing ID drops the qualifier too, and the empty elements before it."""
    name = ("NM1", entity, kind, last, first)
    if identifier is None or not identifier.strip():
        return name if first else name[:-1]
    return (*name, "", "", "", qualifier, identifier)


def _patient(claim: Claim) -> env.Segment:
    """'First Last' → last, first: the last word is the family name (INFERENCE; the universe has no split names)."""
    first, _, last = claim.patient.name.rpartition(" ")
    return _nm1("QC", "1", last, first, "MI", claim.coverage.member_id)


def _stc(status: tuple[str, str], day: date, action: str, amount: Decimal) -> env.Segment:
    return ("STC", env.COMPONENT_SEP.join(status), _date(day), action, _money(amount))


def _claim_status(ack: Acknowledgment, claim: Claim, processed: date) -> list[env.Segment]:
    action = ACTION_ACCEPTED if ack.accepted else ACTION_REJECTED
    service_dates = [line.service_date for line in claim.lines]
    segments: list[env.Segment] = [
        ("TRN", "2", ack.claim_id),
        _stc((ack.status_category, ack.status_code), processed, action, ack.total_charge),
    ]
    if ack.payer_claim_ref is not None:
        segments.append(("REF", "1K", ack.payer_claim_ref))
    segments.append(("DTP", "472", "RD8", f"{_date(min(service_dates))}-{_date(max(service_dates))}"))
    return segments


def _body(ack: Acknowledgment, claim: Claim, payer: Party, created: datetime) -> list[env.Segment]:
    processed = created.date()
    batch_trace = claim.claim_id  # the 837P's BHT03 (§2): one claim per batch
    provider = claim.billing_provider
    return [
        ("BHT", "0085", "08", ack.claim_id, _date(processed), created.strftime("%H%M"), "TH"),
        ("HL", "1", "", "20", "1"),
        _nm1("PR", "2", payer.name, "", "PI", payer.id),
        ("TRN", "1", batch_trace),
        ("DTP", "050", "D8", _date(claim.submitted_on)),
        ("DTP", "009", "D8", _date(processed)),
        ("HL", "2", "1", "21", "1"),
        _nm1("41", "2", RECEIVER_ID, "", "46", RECEIVER_ID),
        ("TRN", "2", batch_trace),
        _stc(RECEIPT_STATUS, processed, ACTION_ACCEPTED, ack.total_charge),
        ("HL", "3", "2", "19", "1"),
        _nm1("85", "2", provider.name, "", "XX", provider.npi_like),
        ("HL", "4", "3", "PT"),
        _patient(claim),
        *_claim_status(ack, claim, processed),
    ]


def _check_status(ack: Acknowledgment) -> None:
    status = (ack.status_category, ack.status_code)
    _require(not codes.missing("claim_status_category", [ack.status_category]),
             f"status category {ack.status_category!r} is not in data/codes/claim_status.yaml")  # fmt: skip
    _require(not codes.missing("claim_status", [ack.status_code]),
             f"status code {ack.status_code!r} is not in data/codes/claim_status.yaml")  # fmt: skip
    _require(ack.accepted == (ack.payer_claim_ref is not None), "payer_claim_ref goes with an accepted claim only")
    if ack.accepted:
        _require(status == ACCEPTED_STATUS, f"an accepted claim is {ACCEPTED_STATUS}, found {status}")
    else:
        _require(ack.status_category in codes.rejection_categories(),
                 f"{ack.status_category!r} is not a rejection category")  # fmt: skip


def _check_inputs(ack: Acknowledgment, claim: Claim, payer: Party, created: datetime) -> None:
    _check_status(ack)
    _require(ack.claim_id == claim.claim_id, f"acknowledgment {ack.claim_id!r} is not for claim {claim.claim_id!r}")
    _require(ack.total_charge == claim.total_charge, "the acknowledgment's total_charge is not the claim's")
    _require(payer.role == "payer" and payer.id in SENDER_IDS, f"{payer.id!r} is not one of {sorted(SENDER_IDS)}")
    _require(payer.id == claim.coverage.payer_id, f"claim {claim.claim_id!r} was not sent to {payer.id!r}")
    _require(bool(claim.lines), "the claim needs a service line for DTP*472")
    _require(created.date() >= claim.submitted_on, "the acknowledgment can't be dated before the claim was submitted")


def render_277ca(ack: Acknowledgment, claim: Claim, payer: Party, *, scenario_number: int, created: datetime) -> str:
    """The whole 277CA file for one claim. `created` is the scenario's fixed date and time for this file."""
    _check_inputs(ack, claim, payer, created)
    envelope = env.Envelope(
        transaction_set="277",
        sender_id=SENDER_IDS[payer.id],
        receiver_id=RECEIVER_ID,
        created=created,
        scenario_number=scenario_number,
    )
    return env.render(envelope, _body(ack, claim, payer, created))


def write_277ca_json(ack: Acknowledgment, directory: Path) -> Path:
    """Write the canonical acknowledgment as `277ca.json` in `directory` (§3) and return the path."""
    path = directory / JSON_NAME
    path.write_text(json.dumps(ack.model_dump(mode="json"), indent=2) + "\n")
    return path
