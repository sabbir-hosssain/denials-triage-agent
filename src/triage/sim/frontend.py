"""Front-end edits: the first stage of the payer simulator (docs/SPEC.md §5).

A payer's front-end rules run in file order. The first one the claim fails produces a rejected Acknowledgment
carrying that rule's emit codes, and nothing else runs: a rejected claim is never adjudicated. A claim that
passes every front-end rule gets an accepted Acknowledgment with a payer claim reference.

Pure function of (claim, payer rules, seed): no clock, no randomness, no I/O. No money is computed here; the
acknowledgment copies the claim's total_charge.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from triage.schema import Acknowledgment, Claim
from triage.sim.rules import PayerRules, Rule

# Accepted = category A2 with status code 20 (docs/X12_SUBSET.md §3; both in data/codes/claim_status.yaml).
ACCEPTED_CATEGORY = "A2"
ACCEPTED_CODE = "20"
REF_DIGEST_CHARS = 12

# The `field` values config/payer_rules.schema.json allows, and where each lives on the canonical Claim.
REQUIRED_FIELDS: Mapping[str, Callable[[Claim], Any]] = {
    "member_id": lambda c: c.coverage.member_id,
    "diagnoses": lambda c: c.diagnoses,
    "rendering_provider": lambda c: c.rendering_provider,
    "billing_provider.npi_like": lambda c: c.billing_provider.npi_like,
    "billing_provider.tax_id_like": lambda c: c.billing_provider.tax_id_like,
    "patient.birth_date": lambda c: c.patient.birth_date,
}


@dataclass(frozen=True)
class FrontendResult:
    acknowledgment: Acknowledgment
    rule_id: str | None  # the front-end rule that rejected the claim; None when it was accepted


def apply_frontend(claim: Claim, payer: PayerRules, seed: int = 0) -> FrontendResult:
    """Acknowledge one claim: rejected by the first front-end rule it fails, otherwise accepted."""
    if claim.coverage.payer_id != payer.payer_id:
        raise ValueError(
            f"claim {claim.claim_id} is addressed to {claim.coverage.payer_id}, not to {payer.payer_id}"
        )
    for rule in payer.rules:
        check = _CHECKS.get(rule.type)  # adjudication rules have no front-end check
        problem = check(claim, rule) if check else None
        if problem:
            return FrontendResult(_rejected(claim, payer, rule, problem), rule.id)
    return FrontendResult(_accepted(claim, payer, seed), None)


def payer_claim_ref(claim: Claim, payer_id: str, seed: int = 0) -> str:
    """The payer's control number for an accepted claim: the payer ID's letters and digits, then the start of a
    SHA-256 over what identifies the submission. Upper-case letters and digits only, so it is safe in X12."""
    key = "|".join([str(seed), payer_id, claim.claim_id, claim.frequency_code, claim.submitted_on.isoformat()])
    digest = hashlib.sha256(key.encode()).hexdigest()[:REF_DIGEST_CHARS]
    return ("".join(ch for ch in payer_id if ch.isalnum()) + digest).upper()


def _is_missing(value: Any) -> bool:
    if isinstance(value, str):
        return not value.strip()
    return value is None or value == ()


def _required_field(claim: Claim, rule: Rule) -> str | None:
    field = rule.params["field"]
    if _is_missing(REQUIRED_FIELDS[field](claim)):
        return f"the required field {field} is missing"
    return None


def _member_id_format(claim: Claim, rule: Rule) -> str | None:
    if re.fullmatch(rule.params["pattern"], claim.coverage.member_id) is None:
        return "the member ID is not in the format this payer issues"
    return None


_CHECKS: Mapping[str, Callable[[Claim, Rule], str | None]] = {
    "frontend_required_field": _required_field,
    "frontend_member_id_format": _member_id_format,
}


def _rejected(claim: Claim, payer: PayerRules, rule: Rule, problem: str) -> Acknowledgment:
    emit = rule.params["emit"]
    return Acknowledgment(
        claim_id=claim.claim_id,
        accepted=False,
        status_category=emit["status_category"],
        status_code=emit["status_code"],
        message=f"{payer.name} rejected the claim before processing (rule {rule.id}): {problem}.",
        total_charge=claim.total_charge,
    )


def _accepted(claim: Claim, payer: PayerRules, seed: int) -> Acknowledgment:
    return Acknowledgment(
        claim_id=claim.claim_id,
        accepted=True,
        status_category=ACCEPTED_CATEGORY,
        status_code=ACCEPTED_CODE,
        message=f"{payer.name} passed the claim through its front-end edits and took it in for adjudication.",
        total_charge=claim.total_charge,
        payer_claim_ref=payer_claim_ref(claim, payer.payer_id, seed),
    )
