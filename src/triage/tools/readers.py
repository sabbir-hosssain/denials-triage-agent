"""The tool bodies (docs/TOOLS.md §1–§8). Each takes an input `check_input` has already accepted and returns a JSON
value, or raises `ToolError`. None writes, and none decides anything: they read, filter and, for
`compute_dollars_at_stake`, add up amounts so that the model never does (invariant 1).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from triage.codes import load as load_code_set
from triage.schema import NON_DENIAL_ADJUSTMENTS, ZERO
from triage.sim.rules import schema as rule_schema
from triage.tools import corpus
from triage.tools.errors import ToolError

BASIS_DENIAL = "835: sum of denial adjustments"
BASIS_UNPAID = "835: charge - paid (no denial adjustment)"
BASIS_REJECTED = "277CA rejected: total_charge"

# Where a code list's values come from, for the two files that carry no `source` key of their own.
_SOURCE_WHEN_THE_FILE_HAS_NONE = {
    "group": "https://x12.org/codes/claim-adjustment-group-codes",
    "zz_fictional": "data/codes/zz_fictional.yaml",  # invented for this demo: there is no public source
}
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_CLAIM_ID = re.compile(r"[A-Z0-9-]{1,20}")  # the shape schema.Claim gives a claim ID
_PATIENT_ID = re.compile(r"PT-[0-9]{4}")
_PARTIES_WITH_NAMES = ("patient", "billing_provider", "rendering_provider")  # every party on a Claim
MAX_WINDOW_DAYS = 365


def _day(value: str, field: str) -> date:
    """A YYYY-MM-DD date. The shape is checked first: `date.fromisoformat` alone accepts other ISO forms."""
    if _ISO_DATE.fullmatch(value) is None:
        raise ToolError("INVALID_INPUT", f"{field} must be a date written as YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError("INVALID_INPUT", f"{field} is not a calendar date") from None


def _non_empty(value: str, field: str) -> str:
    if not value:
        raise ToolError("INVALID_INPUT", f"{field} must not be empty")
    return value


# ---------------------------------------------------------------- 1, 2: the scenario's remit and acknowledgment


def get_remit_claim(scenario_id: str) -> dict[str, Any]:
    claim = corpus.remit_claim(scenario_id)
    if claim is None:
        raise ToolError("NOT_FOUND", f"{scenario_id} has no 835: the claim was not processed, so no remit exists")
    return claim.model_dump(mode="json")  # a ClaimAdjudication holds IDs only; the parser drops every name


def get_acknowledgment(scenario_id: str) -> dict[str, Any]:
    ack = corpus.acknowledgment(scenario_id)
    return {"acknowledgment": None} if ack is None else ack.model_dump(mode="json")


# ---------------------------------------------------------------- 3: the claim as submitted


def get_claim(claim_id: str) -> dict[str, Any]:
    """The canonical claim behind the 837P, with the three parties' names removed and their IDs kept."""
    if _CLAIM_ID.fullmatch(claim_id) is None:
        raise ToolError("INVALID_INPUT", "claim_id must be 1 to 20 capital letters, digits or hyphens, like TH-0001")
    claim = next((c for c in corpus.claims_by_scenario().values() if c.claim_id == claim_id), None)
    if claim is None:
        raise ToolError("NOT_FOUND", f"there is no submitted claim {claim_id}")
    output = claim.model_dump(mode="json")
    for party in _PARTIES_WITH_NAMES:
        if output[party] is not None:
            del output[party]["name"]  # a KeyError here means the claim shape changed: stop, do not guess
    return output


# ---------------------------------------------------------------- 4: codes


def _code_files(code_set: str) -> tuple[str, ...]:
    return ("hcpcs_l2", "zz_fictional") if code_set == "hcpcs_l2" else (code_set,)


def _tables(name: str, data: Mapping[str, Any]) -> list[Mapping[Any, Any]]:
    """The code tables of one file. The claim status file has two: status codes and status categories."""
    return [data["codes"], data["categories"]] if name == "claim_status" else [data["codes"]]


def lookup_code(code_set: str, code: str) -> dict[str, Any]:
    """Our own gist of one code and the public source of its list. Only the gist is returned: no other column of
    the row, and never the code-to-root-cause table, which this module does not load."""
    _non_empty(code, "code")
    for name in _code_files(code_set):
        data = load_code_set(name)
        for table in _tables(name, data):
            for key, row in table.items():
                if str(key) == code:
                    gist = row if isinstance(row, str) else row["gist"]
                    source = data.get("source") or _SOURCE_WHEN_THE_FILE_HAS_NONE[name]
                    return {"code_set": code_set, "code": code, "gist": gist, "source": source}
    raise ToolError("NOT_FOUND", f"{code!r} is not in this project's {code_set} subset")


# ---------------------------------------------------------------- 5: payer rules


def _rule_types() -> list[str]:
    return list(rule_schema()["$defs"]["rule"]["properties"]["type"]["enum"])


def get_payer_rules(payer_id: str, rule_type: str | None) -> dict[str, Any]:
    """The payer's rules in file order, each as the rule object the rule schema describes."""
    if rule_type is not None and rule_type not in _rule_types():
        raise ToolError("INVALID_INPUT", f"rule_type must be null or one of: {', '.join(_rule_types())}")
    payer = corpus.payers().get(_non_empty(payer_id, "payer_id"))
    if payer is None:
        raise ToolError("NOT_FOUND", f"there is no payer {payer_id!r}")
    rules = [
        {"id": rule.id, "type": rule.type, **rule.params, **({} if rule.note is None else {"note": rule.note})}
        for rule in payer.rules
        if rule_type is None or rule.type == rule_type
    ]
    return {"payer_id": payer.payer_id, "rules": json.loads(json.dumps(rules))}  # plain copies, not the cached rules


# ---------------------------------------------------------------- 6: coverage


def get_coverage(member_id: str, on_date: str) -> dict[str, Any]:
    """Every coverage record of the patient who holds this member ID, oldest first, and those active on the date."""
    on = _day(on_date, "on_date")
    patient_id = corpus.patient_ids_by_member().get(_non_empty(member_id, "member_id"))
    if patient_id is None:
        raise ToolError("NOT_FOUND", f"no patient holds the member ID {member_id!r}")
    records = sorted(
        corpus.coverages_by_patient()[patient_id], key=lambda c: (c.effective_from, c.payer_id, c.member_id)
    )
    return {
        "member_id": member_id,
        "on_date": on.isoformat(),
        "active": [c.model_dump(mode="json") for c in records if c.active_on(on)],
        "all": [c.model_dump(mode="json") for c in records],
    }


# ---------------------------------------------------------------- 7: earlier claims


def _listed(entry: corpus.Submission) -> dict[str, Any]:
    return {
        "claim_id": entry.claim_id,
        "submitted_on": entry.submitted_on.isoformat(),
        "service_dates": [day.isoformat() for day in entry.service_dates],
        "procedure_codes": list(entry.procedure_codes),
        "total_charge": f"{entry.total_charge:.2f}",
        "status": entry.status,
    }


def find_prior_claims(scenario_id: str, patient_id: str, service_date: str, window_days: int) -> dict[str, Any]:
    """The patient's claims with a service date within the window that were submitted before the scenario's own
    claim, most recent first, then by claim ID (Gate 2b). "Before" is strict, so the scenario's own claim and
    anything submitted on the same day or later are never listed."""
    own = corpus.submitted_claim(scenario_id)
    if _PATIENT_ID.fullmatch(patient_id) is None:
        raise ToolError("INVALID_INPUT", "patient_id must look like PT-0001: PT, a hyphen and four digits")
    on = _day(service_date, "service_date")
    if not 0 <= window_days <= MAX_WINDOW_DAYS:
        raise ToolError("INVALID_INPUT", f"window_days must be a whole number from 0 to {MAX_WINDOW_DAYS}")
    if patient_id not in corpus.coverages_by_patient():
        raise ToolError("NOT_FOUND", f"there is no patient {patient_id}")
    earlier = [
        entry
        for entry in corpus.submissions()
        if entry.patient_id == patient_id
        and entry.submitted_on < own.submitted_on
        and any(abs((day - on).days) <= window_days for day in entry.service_dates)
    ]
    earlier.sort(key=lambda entry: (-entry.submitted_on.toordinal(), entry.claim_id))
    return {"claims": [_listed(entry) for entry in earlier]}


# ---------------------------------------------------------------- 8: dollars at stake


def compute_dollars_at_stake(scenario_id: str) -> dict[str, Any]:
    """SPEC §3 as revised at Gate 2, recomputed from the parsed 835 or the 277CA sidecar: the sum of the denial
    adjustments when the claim has any, else charge - paid; the total charge for a claim rejected on the 277CA."""
    claim = corpus.remit_claim(scenario_id)
    if claim is not None:
        denials = [a.amount for a in claim.all_adjustments() if (a.group, a.carc) not in NON_DENIAL_ADJUSTMENTS]
        amount, basis = (sum(denials, ZERO), BASIS_DENIAL) if denials else (claim.charge - claim.paid, BASIS_UNPAID)
    else:
        ack = corpus.acknowledgment(scenario_id)
        if ack is None or ack.accepted:
            raise ToolError("NOT_APPLICABLE", f"{scenario_id} has no 835 and no 277CA rejection: nothing is at stake yet")
        amount, basis = ack.total_charge, BASIS_REJECTED
    return {"scenario_id": scenario_id, "dollars_at_stake": f"{amount:.2f}", "basis": basis}


TOOLS: dict[str, Callable[..., Any]] = {  # in docs/TOOLS.md order
    "get_remit_claim": get_remit_claim,
    "get_acknowledgment": get_acknowledgment,
    "get_claim": get_claim,
    "lookup_code": lookup_code,
    "get_payer_rules": get_payer_rules,
    "get_coverage": get_coverage,
    "find_prior_claims": find_prior_claims,
    "compute_dollars_at_stake": compute_dollars_at_stake,
}
