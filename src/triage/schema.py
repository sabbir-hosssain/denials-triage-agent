"""Canonical data model: the frozen cross-lane contract (docs/SPEC.md §3, §6–§9). Protected after Gate 1.

Every lane imports its shapes from here and never redefines them. Money is Decimal with exactly two places.
Records are frozen, reject unknown keys and are marked synthetic. Deviations from the 02_SPEC sketch are listed in
decisions/M0.md ("schema" rows) for the architect.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

# ---------------------------------------------------------------- primitives


def _two_places(v: Decimal) -> Decimal:
    if v != v.quantize(Decimal("0.01")):
        raise ValueError(f"money must have at most two decimal places: {v}")
    return v.quantize(Decimal("0.01"))


Money = Annotated[Decimal, AfterValidator(_two_places)]
ZERO = Decimal("0.00")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _npi_like(v: str) -> str:
    """Fictional 10-digit provider ID. It must FAIL the NPI check digit (Luhn over '80840' + 10 digits), so it can
    never be a valid real NPI (INFERENCE: check-digit rule from general knowledge of the CMS NPI standard)."""
    if not re.fullmatch(r"\d{10}", v):
        raise ValueError("npi_like must be 10 digits")
    if _luhn_ok("80840" + v):
        raise ValueError("npi_like passes the NPI check digit; fictional IDs must fail it")
    return v


NpiLike = Annotated[str, AfterValidator(_npi_like)]
CarcCode = Annotated[str, Field(pattern=r"^([0-9]{1,3}|[A-Z][0-9]{1,2})$")]
RarcCode = Annotated[str, Field(pattern=r"^(M|MA|N)[0-9]{1,4}$")]
ProcedureCode = Annotated[str, Field(pattern=r"^([A-V][0-9]{4}|ZZ[0-9]{3})$")]  # HCPCS Level II or fictional ZZnnn
DiagnosisCode = Annotated[str, Field(pattern=r"^[A-TV-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$")]  # ICD-10-CM shape
GroupCode = Literal["CO", "PR", "OA", "PI"]
PlanType = Literal["commercial", "medicaid_mco", "ma_like"]


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------- parties and coverage


class Address(Record):
    line1: str
    city: str
    state: Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
    zip: Annotated[str, Field(pattern=r"^[0-9]{5}([0-9]{4})?$")]


class Party(Record):
    id: str
    name: str  # synthetic; never sent to the model for patients (invariant 4)
    role: Literal["billing_provider", "rendering_provider", "payer", "patient", "subscriber"]
    npi_like: NpiLike | None = None
    tax_id_like: Annotated[str, Field(pattern=r"^9[0-9]{8}$")] | None = None  # fictional; 9xx prefix
    address: Address | None = None
    birth_date: date | None = None
    sex: Literal["F", "M", "U"] | None = None
    synthetic: Literal[True] = True

    @model_validator(mode="after")
    def _provider_ids(self) -> Party:
        if self.role in ("billing_provider", "rendering_provider") and self.npi_like is None:
            raise ValueError("providers need npi_like")
        return self


class Coverage(Record):
    payer_id: str
    member_id: str
    plan_type: PlanType
    effective_from: date
    effective_to: date | None = None  # open-ended when None
    is_primary: bool = True
    synthetic: Literal[True] = True

    def active_on(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)


# ---------------------------------------------------------------- claim (837P)


class ServiceLine(Record):
    line_no: Annotated[int, Field(ge=1)]
    procedure_code: ProcedureCode
    modifiers: tuple[Annotated[str, Field(pattern=r"^[A-Z0-9]{2}$")], ...] = ()
    units: Annotated[Decimal, Field(gt=0)]
    charge: Money
    service_date: date
    diagnosis_pointers: tuple[Annotated[int, Field(ge=1, le=12)], ...] = (1,)


class Claim(Record):
    claim_id: Annotated[str, Field(pattern=r"^[A-Z0-9-]{1,20}$")]  # patient control number (CLM01)
    billing_provider: Party
    rendering_provider: Party | None = None
    patient: Party  # Build 3: the patient is always the subscriber (X12_SUBSET.md)
    coverage: Coverage
    diagnoses: tuple[DiagnosisCode, ...]
    lines: tuple[ServiceLine, ...]
    total_charge: Money
    submitted_on: date
    prior_auth_ref: str | None = None
    frequency_code: Literal["1", "7"] = "1"  # 1 = original, 7 = replacement (corrected)
    synthetic: Literal[True] = True

    @model_validator(mode="after")
    def _consistent(self) -> Claim:
        if not self.lines or not self.diagnoses:
            raise ValueError("a claim needs at least one line and one diagnosis")
        if self.total_charge != sum((ln.charge for ln in self.lines), ZERO):
            raise ValueError("total_charge must equal the sum of line charges")
        if [ln.line_no for ln in self.lines] != list(range(1, len(self.lines) + 1)):
            raise ValueError("line_no must run 1..n")
        if any(p > len(self.diagnoses) for ln in self.lines for p in ln.diagnosis_pointers):
            raise ValueError("diagnosis pointer out of range")
        return self


# ---------------------------------------------------------------- acknowledgment (277CA)


class Acknowledgment(Record):
    claim_id: str
    accepted: bool
    status_category: str  # claim status category code, from data/codes/claim_status.yaml
    status_code: str  # claim status code, from data/codes/claim_status.yaml
    message: str  # our own words; never X12 code-list text
    total_charge: Money
    payer_claim_ref: str | None = None  # present when accepted
    synthetic: Literal[True] = True

    @model_validator(mode="after")
    def _ref_iff_accepted(self) -> Acknowledgment:
        if self.accepted != (self.payer_claim_ref is not None):
            raise ValueError("payer_claim_ref is present exactly when the claim is accepted")
        return self


# ---------------------------------------------------------------- adjudication and remit (835)


class Adjustment(Record):
    """One CAS reason/amount pair. RARCs are NOT here: in an 835 they sit on the line (LQ) or claim (MOA), not on a
    CAS triplet, so they live on LineAdjudication.rarcs and ClaimAdjudication.claim_rarcs (decisions/M0.md)."""

    group: GroupCode
    carc: CarcCode
    amount: Money  # may be negative only for reversals, which Build 3 does not generate


class LineAdjudication(Record):
    line_no: Annotated[int, Field(ge=1)]
    procedure_code: ProcedureCode
    modifiers: tuple[str, ...] = ()
    units: Annotated[Decimal, Field(gt=0)]
    service_date: date
    charge: Money
    allowed: Money
    paid: Money
    adjustments: tuple[Adjustment, ...] = ()
    rarcs: tuple[RarcCode, ...] = ()

    @model_validator(mode="after")
    def _balances(self) -> LineAdjudication:
        if self.charge - self.paid != sum((a.amount for a in self.adjustments), ZERO):
            raise ValueError(f"line {self.line_no}: charge - paid must equal the sum of adjustments")
        return self


# (group, CARC) pairs that are not denials: patient cost share and contractual write-downs. A claim with status "paid"
# may pay 0.00 only when every adjustment is one of these (for example, the whole allowed amount goes to the deductible).
# Must equal the trap rows of data/codes/mapping.yaml (tests/test_contracts.py). Gate 1b, decisions/gate-1b.md.
NON_DENIAL_ADJUSTMENTS: frozenset[tuple[str, str]] = frozenset(
    {("PR", "1"), ("PR", "2"), ("PR", "3"), ("CO", "45"), ("CO", "253")}
)


class ClaimAdjudication(Record):
    claim_id: str
    payer_claim_ref: str
    patient_id: str
    member_id: str
    plan_type: PlanType
    status: Literal["paid", "partially_paid", "denied", "reversed"]
    charge: Money
    paid: Money
    patient_responsibility: Money
    claim_adjustments: tuple[Adjustment, ...] = ()
    claim_rarcs: tuple[RarcCode, ...] = ()
    lines: tuple[LineAdjudication, ...] = ()
    synthetic: Literal[True] = True

    def all_adjustments(self) -> tuple[Adjustment, ...]:
        return self.claim_adjustments + tuple(a for ln in self.lines for a in ln.adjustments)

    @model_validator(mode="after")
    def _balances(self) -> ClaimAdjudication:
        adj = self.all_adjustments()
        if self.charge - self.paid != sum((a.amount for a in adj), ZERO):
            raise ValueError("claim: charge - paid must equal claim-level plus line-level adjustments")
        if self.lines and self.charge != sum((ln.charge for ln in self.lines), ZERO):
            raise ValueError("claim charge must equal the sum of line charges")
        if self.patient_responsibility != sum((a.amount for a in adj if a.group == "PR"), ZERO):
            raise ValueError("patient_responsibility must equal the sum of PR adjustments")
        if self.status == "denied" and self.paid != ZERO:
            raise ValueError("a denied claim pays nothing")
        if self.status == "partially_paid" and self.paid <= ZERO:
            raise ValueError("a partially paid claim pays more than zero")
        if self.status == "paid" and self.paid < ZERO:
            raise ValueError("a paid claim never pays less than zero")
        if self.status == "paid" and self.paid == ZERO and any(
            (a.group, a.carc) not in NON_DENIAL_ADJUSTMENTS for a in adj
        ):
            raise ValueError("a processed claim that pays 0.00 may carry only cost-share and contractual adjustments")
        return self


class Remit(Record):
    payer: Party
    payee: Party
    payment_amount: Money
    payment_method: Literal["CHK", "NON"]  # no ACH in Build 3: no bank identifiers in a public corpus (gate-1b)
    payment_date: date
    trace_number: str
    claims: tuple[ClaimAdjudication, ...]
    synthetic: Literal[True] = True

    @model_validator(mode="after")
    def _balances(self) -> Remit:
        if self.payment_amount != sum((c.paid for c in self.claims), ZERO):
            raise ValueError("remit total must equal the sum of claim payments (no provider-level adjustments)")
        if (self.payment_amount == ZERO) != (self.payment_method == "NON"):
            raise ValueError("payment_method is NON exactly when nothing is paid")
        return self


# ---------------------------------------------------------------- taxonomy (D8, D9; SPEC §7)

RootCause = Literal[
    "frontend_rejection",
    "coverage_inactive",
    "prior_auth_missing",
    "timely_filing",
    "duplicate_claim",
    "non_covered_service",
    "coding_bundling",
    "missing_information",
    "other_payer_primary",
    "trap_contractual_adjustment",
    "trap_patient_responsibility",
    "abstain",
]
Route = Literal[
    "no_action", "investigate", "correct_and_resubmit", "appeal", "bill_other_payer", "bill_patient", "write_off",
    "escalate",
]

# root_cause -> (is_denial, routes a correct answer may take). SPEC §7. `escalate` is also allowed for any class
# when a scenario is ambiguous (labels) or the agent abstains (proposals).
TAXONOMY: dict[str, tuple[bool, frozenset[str]]] = {
    "frontend_rejection": (False, frozenset({"correct_and_resubmit"})),
    "coverage_inactive": (True, frozenset({"investigate", "bill_other_payer", "bill_patient"})),
    "prior_auth_missing": (True, frozenset({"appeal", "write_off"})),
    "timely_filing": (True, frozenset({"appeal", "write_off"})),
    "duplicate_claim": (True, frozenset({"no_action", "investigate"})),
    "non_covered_service": (True, frozenset({"bill_patient", "write_off"})),
    "coding_bundling": (True, frozenset({"correct_and_resubmit", "appeal"})),
    "missing_information": (True, frozenset({"correct_and_resubmit"})),
    "other_payer_primary": (True, frozenset({"bill_other_payer"})),
    "trap_contractual_adjustment": (False, frozenset({"no_action"})),
    "trap_patient_responsibility": (False, frozenset({"bill_patient"})),
    "abstain": (False, frozenset({"escalate"})),
}
# Routes that change money or payer state: only a human may take them (D9; SPEC §1).
HUMAN_DECIDES: frozenset[str] = frozenset(
    {"correct_and_resubmit", "appeal", "bill_other_payer", "bill_patient", "write_off"}
)


def _check_route(root_cause: str, route: str, escalation_ok: bool) -> None:
    allowed = TAXONOMY[root_cause][1]
    if route not in allowed and not (escalation_ok and route == "escalate"):
        raise ValueError(f"route {route!r} is not allowed for root cause {root_cause!r}")


# ---------------------------------------------------------------- labels (SPEC §6)


class ScenarioLabel(Record):
    root_cause: RootCause
    route: Route
    dollars_at_stake: Money  # written by the generator from the simulator output; never hand-entered
    is_ambiguous: bool = False
    ambiguity_note: str | None = None
    evidence_expected: tuple[str, ...]
    label_rationale: str

    @property
    def is_denial(self) -> bool:
        return TAXONOMY[self.root_cause][0]

    @model_validator(mode="after")
    def _consistent(self) -> ScenarioLabel:
        _check_route(self.root_cause, self.route, escalation_ok=self.is_ambiguous)
        if self.root_cause == "abstain" and not self.is_ambiguous:
            raise ValueError("only an ambiguous scenario can be labelled abstain")
        if self.is_ambiguous != bool(self.ambiguity_note):
            raise ValueError("ambiguity_note is required exactly when is_ambiguous")
        if self.dollars_at_stake < ZERO:
            raise ValueError("dollars_at_stake is never negative")
        return self


# ---------------------------------------------------------------- agent run (SPEC §8; docs/TOOLS.md)


class ToolCallRecord(Record):
    """One entry of an agent run's trajectory. Defined once here (demo 2 lesson: lanes defined it twice)."""

    tool_call_id: Annotated[str, Field(pattern=r"^tc-[0-9]{3}$")]  # tc-001, tc-002, ... per run
    tool: str
    input: dict[str, Any]
    output: Any  # JSON value: a canonical object dumped with mode="json", a plain value, or {"error": ...}
    is_error: bool = False


class ProposalClaim(Record):
    statement: Annotated[str, Field(min_length=1, max_length=300)]
    tool_call_id: Annotated[str, Field(pattern=r"^tc-[0-9]{3}$")]


class TriageProposal(Record):
    scenario_id: str
    is_denial: bool
    root_cause: RootCause
    route: Route
    confidence: Literal["low", "medium", "high"]
    abstain: bool
    rationale: str
    claims: tuple[ProposalClaim, ...]
    dollars_at_stake: Money  # copied from compute_dollars_at_stake; the grounding checker verifies it

    @model_validator(mode="after")
    def _consistent(self) -> TriageProposal:
        if len(self.rationale.split()) > 120:
            raise ValueError("rationale is at most 120 words")
        if (self.root_cause == "abstain") and not self.abstain:
            raise ValueError("root_cause abstain requires abstain = true")
        if self.abstain and self.route != "escalate":
            raise ValueError("an abstaining proposal routes to escalate")
        _check_route(self.root_cause, self.route, escalation_ok=self.abstain)
        if self.root_cause != "abstain" and self.is_denial != TAXONOMY[self.root_cause][0]:
            raise ValueError(f"is_denial must be {TAXONOMY[self.root_cause][0]} for {self.root_cause}")
        if not self.claims:
            raise ValueError("a proposal cites at least one tool call")
        return self


# ---------------------------------------------------------------- human decisions and audit (SPEC §9)


class HumanDecision(Record):
    scenario_id: str
    proposal_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    decision: Literal["accept", "override", "escalate"]
    route: Route | None = None  # the overriding route; required exactly for override
    reason: str | None = None  # required for override
    reviewer_id: str  # synthetic reviewer ID, e.g. REV-01
    decided_at: datetime

    @model_validator(mode="after")
    def _override_fields(self) -> HumanDecision:
        is_override = self.decision == "override"
        if is_override != (self.route is not None) or (is_override and not self.reason):
            raise ValueError("override needs route and reason; accept and escalate carry neither route")
        if self.decided_at.tzinfo is None:
            raise ValueError("decided_at must carry a UTC offset")
        return self


class AuditEntry(Record):
    seq: Annotated[int, Field(ge=1)]
    prev_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]  # 64 zeros for the first entry
    decision: HumanDecision
    entry_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]  # sha256(prev_sha256 + canonical JSON of decision)
