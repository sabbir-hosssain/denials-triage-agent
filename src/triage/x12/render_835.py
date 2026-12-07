"""835 remittance renderer: canonical `Remit` → one X12 file (docs/X12_SUBSET.md §4).

One file carries one remit for one claim. The renderer copies every amount from the canonical objects and computes
none; before it returns, it checks that the segments it is about to write balance (§4, SPEC §3). The original
`Claim` is needed next to the `Remit` for three things the adjudication doesn't carry: the patient's name (NM1),
the frequency code (CLP09) and the first service date (DTM*232). PLB segments and reversals are out of scope.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from triage.schema import Adjustment, Claim, ClaimAdjudication, LineAdjudication, Party, Remit
from triage.x12 import envelope as env

RECEIVER_ID = "TELEHEALTHSH"
SENDER_IDS: dict[str, str] = {"SH-PLAN-A": "SHPLANA", "SH-PLAN-B": "SHPLANB", "SH-PLAN-C": "SHPLANC"}  # Party.id → §1

# CLP02 (INFERENCE, §4). `paid` includes a processed claim that pays 0.00 (gate-1b). `reversed` (22) is out of scope.
STATUS_CODES: dict[str, str] = {"paid": "1", "partially_paid": "1", "denied": "4"}
# CLP06 = the SBR09 code for the plan (§2, §4; gate-1b: `12` for SH Plan A, a PPO product; `CI` isn't valid here).
FILING_INDICATORS: dict[str, str] = {"commercial": "12", "medicaid_mco": "MC", "ma_like": "16"}
PAYMENT_METHODS = ("CHK", "NON")  # BPR04. No ACH in Build 3 (gate-1b): it would need bank identifiers in BPR05–BPR15
FACILITY_TYPE = "02"  # CLP08: telehealth place of service (INFERENCE, §2)
PAYER_CONTACT_NUMBER = "5555550100"  # fictional: 555-01xx is reserved for fiction
MAX_CAS_PAIRS = 6  # reason/amount pairs in one CAS
MAX_MOA_RARCS = 5  # MOA03–MOA07

ZERO = Decimal("0.00")


class Render835Error(ValueError):
    """The remit can't be written as a §4 835."""


class RemitBalanceError(Render835Error):
    """The amounts about to be written don't balance (§4, SPEC §3)."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise Render835Error(message)


def _money(amount: Decimal) -> str:
    return f"{amount:.2f}"


def _units(units: Decimal) -> str:
    return f"{units.normalize():f}"  # 1.0 → "1", 1.50 → "1.5"


def _date(day: date) -> str:
    return day.strftime("%Y%m%d")


# ---------------------------------------------------------------- segments


def _bpr(remit: Remit) -> env.Segment:
    """BPR01 `H` and `0.00` with NON; `I` otherwise. BPR05–BPR15 (bank details) are left empty; BPR16 is the date."""
    handling = "H" if remit.payment_method == "NON" else "I"
    return ("BPR", handling, _money(remit.payment_amount), "C", remit.payment_method, *[""] * 11,
            _date(remit.payment_date))  # fmt: skip


def _payer(payer: Party) -> list[env.Segment]:
    address = payer.address
    assert address is not None  # checked in _check_inputs
    return [
        ("N1", "PR", payer.name),
        ("N3", address.line1),
        ("N4", address.city, address.state, address.zip),
        ("PER", "BL", "CLAIMS", "TE", PAYER_CONTACT_NUMBER),
    ]


def _payee(payee: Party) -> list[env.Segment]:
    return [("N1", "PE", payee.name, "XX", payee.npi_like or ""), ("REF", "TJ", payee.tax_id_like or "")]


def _cas(adjustments: Sequence[Adjustment]) -> list[env.Segment]:
    """One CAS per group, groups in order of first appearance. A triplet is reason, amount, quantity; we send no
    quantity, so every pair but the last is followed by an empty element."""
    by_group: dict[str, list[Adjustment]] = {}
    for adjustment in adjustments:
        by_group.setdefault(adjustment.group, []).append(adjustment)
    segments: list[env.Segment] = []
    for group, members in by_group.items():
        _require(len(members) <= MAX_CAS_PAIRS, f"group {group} has {len(members)} adjustments; one CAS holds 6")
        elements: list[str] = []
        for adjustment in members:
            elements += [adjustment.carc, _money(adjustment.amount), ""]
        segments.append(("CAS", group, *elements[:-1]))
    return segments


def _patient_name(patient: Party) -> env.Segment:
    """'First Last' → last, first: the last word is the family name (INFERENCE; the universe has no split names)."""
    first, _, last = patient.name.rpartition(" ")
    return ("NM1", "QC", "1", last, first, "", "", "")


def _line(line: LineAdjudication) -> list[env.Segment]:
    procedure = env.COMPONENT_SEP.join(("HC", line.procedure_code, *line.modifiers))
    return [
        ("SVC", procedure, _money(line.charge), _money(line.paid), "", _units(line.units)),
        ("DTM", "472", _date(line.service_date)),
        *_cas(line.adjustments),
        ("AMT", "B6", _money(line.allowed)),
        *(("LQ", "HE", rarc) for rarc in line.rarcs),
    ]


def _claim(adjudication: ClaimAdjudication, claim: Claim) -> list[env.Segment]:
    segments: list[env.Segment] = [
        (
            "CLP",
            adjudication.claim_id,
            STATUS_CODES[adjudication.status],
            _money(adjudication.charge),
            _money(adjudication.paid),
            _money(adjudication.patient_responsibility),
            FILING_INDICATORS[adjudication.plan_type],
            adjudication.payer_claim_ref,
            FACILITY_TYPE,
            claim.frequency_code,
        ),
        *_cas(adjudication.claim_adjustments),
        (*_patient_name(claim.patient), "MI", adjudication.member_id),
    ]
    if adjudication.claim_rarcs:
        segments.append(("MOA", "", "", *adjudication.claim_rarcs))
    segments.append(("DTM", "232", _date(min(ln.service_date for ln in claim.lines))))
    for line in adjudication.lines:
        segments += _line(line)
    return segments


def _body(remit: Remit, claim: Claim, created: datetime) -> list[env.Segment]:
    (adjudication,) = remit.claims
    return [
        _bpr(remit),
        ("TRN", "1", remit.trace_number, "1" + (remit.payer.tax_id_like or "")),
        ("DTM", "405", _date(created.date())),
        *_payer(remit.payer),
        *_payee(remit.payee),
        ("LX", "1"),
        *_claim(adjudication, claim),
    ]


# ---------------------------------------------------------------- balancing


def _cas_amounts(cas: Sequence[str]) -> list[Decimal]:
    return [Decimal(amount) for amount in cas[3::3]]


def _balance(condition: bool, message: str) -> None:
    if not condition:
        raise RemitBalanceError(message)


def assert_balanced(body: Sequence[Sequence[str]]) -> None:
    """§4 balancing, read from the segments themselves: for each SVC, charge − paid = Σ its CAS; for each CLP,
    CLP03 − CLP04 = Σ claim CAS + Σ line CAS and CLP05 = Σ PR amounts; BPR02 = Σ CLP04."""
    bpr_total: Decimal | None = None
    paid_total = ZERO
    clp: Sequence[str] | None = None
    svc: Sequence[str] | None = None
    claim_adjusted = patient_share = line_adjusted = ZERO

    def close_line() -> None:
        if svc is not None:
            unpaid = Decimal(svc[2]) - Decimal(svc[3])
            _balance(unpaid == line_adjusted, f"line {svc[1]}: charge − paid = {unpaid}, adjustments {line_adjusted}")

    def close_claim() -> None:
        close_line()
        if clp is not None:
            unpaid = Decimal(clp[3]) - Decimal(clp[4])
            _balance(unpaid == claim_adjusted, f"claim {clp[1]}: charge − paid = {unpaid}, CAS {claim_adjusted}")
            _balance(Decimal(clp[5]) == patient_share, f"claim {clp[1]}: CLP05 {clp[5]}, PR total {patient_share}")

    for segment in body:
        if segment[0] == "BPR":
            bpr_total = Decimal(segment[2])
        elif segment[0] == "CLP":
            close_claim()
            clp, svc = segment, None
            claim_adjusted = patient_share = line_adjusted = ZERO
            paid_total += Decimal(segment[4])
        elif segment[0] == "SVC":
            close_line()
            svc, line_adjusted = segment, ZERO
        elif segment[0] == "CAS":
            amount = sum(_cas_amounts(segment), ZERO)
            claim_adjusted += amount
            line_adjusted += amount
            patient_share += amount if segment[1] == "PR" else ZERO
    close_claim()
    _balance(bpr_total is not None and clp is not None, "a remit needs a BPR and a CLP")
    _balance(bpr_total == paid_total, f"BPR02 {bpr_total} is not the sum of claim payments {paid_total}")


# ---------------------------------------------------------------- render


def _check_inputs(remit: Remit, claim: Claim) -> None:
    _require(len(remit.claims) == 1, f"one remit carries one claim (§1); found {len(remit.claims)}")
    adjudication = remit.claims[0]
    _require(remit.payer.id in SENDER_IDS, f"payer {remit.payer.id!r} is not one of {sorted(SENDER_IDS)}")
    _require(remit.payer.address is not None, "the payer needs an address for N3/N4")
    _require(remit.payer.tax_id_like is not None, "the payer needs tax_id_like for TRN03")
    _require(remit.payee.npi_like is not None, "the payee needs npi_like for N1*PE")
    _require(remit.payee.tax_id_like is not None, "the payee needs tax_id_like for REF*TJ")
    _require(adjudication.status in STATUS_CODES, f"status {adjudication.status!r} is out of scope (no reversed claims)")
    _require(remit.payment_method in PAYMENT_METHODS,
             f"payment method {remit.payment_method!r} is not one of {PAYMENT_METHODS} (no ACH in Build 3)")  # fmt: skip
    _require((remit.payment_amount == ZERO) == (remit.payment_method == "NON"),
             "payment_method is NON exactly when nothing is paid")  # fmt: skip
    same_claim = (adjudication.claim_id, adjudication.patient_id, adjudication.member_id) == (
        claim.claim_id, claim.patient.id, claim.coverage.member_id)  # fmt: skip
    _require(same_claim, f"claim {claim.claim_id!r} is not the claim adjudicated ({adjudication.claim_id!r})")
    _require(len(adjudication.claim_rarcs) <= MAX_MOA_RARCS, "MOA holds at most 5 claim RARCs")


def render_835(remit: Remit, claim: Claim, *, scenario_number: int, created: datetime) -> str:
    """The whole 835 file for one remit of one claim. `created` is the scenario's fixed date and time."""
    _check_inputs(remit, claim)
    body = _body(remit, claim, created)
    assert_balanced(body)
    envelope = env.Envelope(
        transaction_set="835",
        sender_id=SENDER_IDS[remit.payer.id],
        receiver_id=RECEIVER_ID,
        created=created,
        scenario_number=scenario_number,
    )
    return env.render(envelope, body)
