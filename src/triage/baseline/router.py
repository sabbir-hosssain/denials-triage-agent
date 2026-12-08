"""The deterministic baseline router (SPEC §10): codes in, (root cause, route) out, by data/codes/mapping.yaml.

Resolution order, as the mapping file states it:
  1. a 277CA with a rejection category            -> frontend_rejection
  2. a (group, CARC, RARC) row                    -> that class
  3. a (group, CARC) row                          -> that class
  4. several denial classes, or nothing matches   -> abstain (route escalate)
Cost-share and fee-schedule (trap) rows decide the class only when no denial row matches.

Strengthened (decisions/35.md): every adjustment on the claim is read, not the first; an adjustment no row
covers makes the claim abstain; a claim with only trap rows is patient responsibility when any of them is group
PR; a non-covered service is billed to the patient only under group PR; a class reached through a row the
mapping marks `ambiguity: candidate` keeps its class and escalates. The route is otherwise the first one SPEC §7
lists for the class. No amount is read or computed here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict

from triage import codes
from triage.schema import NON_DENIAL_ADJUSTMENTS, TAXONOMY, Acknowledgment, ClaimAdjudication, RootCause, Route

# The first route SPEC §7 lists for each class (a test reads the table and compares).
FIRST_ROUTE: dict[str, str] = {
    "frontend_rejection": "correct_and_resubmit",
    "coverage_inactive": "investigate",
    "prior_auth_missing": "appeal",
    "timely_filing": "appeal",
    "duplicate_claim": "no_action",
    "non_covered_service": "bill_patient",
    "coding_bundling": "correct_and_resubmit",
    "missing_information": "correct_and_resubmit",
    "other_payer_primary": "bill_other_payer",
    "trap_contractual_adjustment": "no_action",
    "trap_patient_responsibility": "bill_patient",
    "abstain": "escalate",
}
ESCALATE = FIRST_ROUTE["abstain"]
CANDIDATE = "candidate"  # mapping.yaml `ambiguity:` value
PATIENT_GROUP = "PR"
PATIENT_TRAP = "trap_patient_responsibility"
Pair = tuple[str, str]  # (group, CARC)


class BaselineResult(BaseModel):
    """The baseline's answer for one scenario. Not a `TriageProposal`: the baseline calls no tools, so it has
    nothing to cite. `reason` names the codes that decided, for the results report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: str
    is_denial: bool
    root_cause: RootCause
    route: Route
    abstain: bool
    reason: str


def _rows(pair: Pair, rarcs: Iterable[str], rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The rows one adjustment matches: its (group, CARC, RARC) rows if any match, else its (group, CARC) row."""
    mine = [r for r in rows if (r["group"], r["carc"]) == pair]
    remarks = set(rarcs)
    return [r for r in mine if r.get("rarc") in remarks] or [r for r in mine if r.get("rarc") is None]


def _adjustments(adjudication: ClaimAdjudication) -> list[tuple[Pair, tuple[str, ...]]]:
    """Every adjustment with the remarks that can explain it: the claim's, plus its own line's."""
    found = [((a.group, a.carc), adjudication.claim_rarcs) for a in adjudication.claim_adjustments]
    for line in adjudication.lines:
        found += [((a.group, a.carc), adjudication.claim_rarcs + line.rarcs) for a in line.adjustments]
    return found


def _route(root_cause: str, groups: set[str]) -> str:
    if root_cause == "non_covered_service":  # SPEC §7: bill the patient only if the patient agreed in advance
        return "bill_patient" if groups == {PATIENT_GROUP} else "write_off"
    return FIRST_ROUTE[root_cause]


def _label(pairs: Iterable[Pair]) -> str:
    return ", ".join(sorted({f"{group}-{carc}" for group, carc in pairs})) or "none"


def classify(
    scenario_id: str,
    ack: Acknowledgment | None,
    adjudication: ClaimAdjudication | None,
    *,
    mapping: Mapping[str, Any] | None = None,
) -> BaselineResult:
    """The baseline's answer from one scenario's 277CA and, when the claim was processed, its 835 claim."""
    table = codes.mapping() if mapping is None else mapping

    def answer(root_cause: str, route: str, is_denial: bool, reason: str) -> BaselineResult:
        return BaselineResult(scenario_id=scenario_id, is_denial=is_denial, root_cause=root_cause, route=route,
                              abstain=route == ESCALATE, reason=reason)  # fmt: skip

    def abstain(is_denial: bool, reason: str) -> BaselineResult:
        return answer("abstain", ESCALATE, is_denial, reason)

    if ack is not None and ack.status_category in table["frontend"]["rejection_categories"]:
        root_cause = table["frontend"]["root_cause"]
        return answer(root_cause, FIRST_ROUTE[root_cause], TAXONOMY[root_cause][0],
                      f"277CA status category {ack.status_category}")  # fmt: skip
    if adjudication is None:
        return abstain(False, "no rejection on the 277CA and no 835 claim")

    adjustments = _adjustments(adjudication)
    is_denial = any(pair not in NON_DENIAL_ADJUSTMENTS for pair, _ in adjustments)
    by_class: dict[str, set[Pair]] = {}
    unmapped: list[Pair] = []
    candidates: set[str] = set()  # classes reached through a row the mapping marks `ambiguity: candidate`
    for pair, rarcs in adjustments:
        matched = _rows(pair, rarcs, table["rows"])
        if not matched:
            unmapped.append(pair)
        for row in matched:
            by_class.setdefault(row["root_cause"], set()).add(pair)
            if row.get("ambiguity") == CANDIDATE:
                candidates.add(row["root_cause"])
    if unmapped:
        return abstain(is_denial, f"no mapping row for {_label(unmapped)}")
    if not by_class:
        return abstain(is_denial, "no adjustment on the claim")

    denials = sorted(c for c in by_class if TAXONOMY[c][0])
    if len(denials) > 1:
        return abstain(is_denial, f"several denial classes: {', '.join(denials)}")
    if denials:
        root_cause = denials[0]
    else:  # only trap rows: the group code decides which trap
        root_cause = PATIENT_TRAP if PATIENT_TRAP in by_class else min(by_class)
    pairs = by_class[root_cause]
    if root_cause in candidates:  # keep the class, hand the route to a human
        return answer(root_cause, ESCALATE, TAXONOMY[root_cause][0], f"{_label(pairs)} (candidate row)")
    return answer(root_cause, _route(root_cause, {group for group, _ in pairs}), TAXONOMY[root_cause][0], _label(pairs))
