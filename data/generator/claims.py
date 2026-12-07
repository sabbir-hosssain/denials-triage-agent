"""Scenario spec -> canonical `Claim` (the claim as submitted).

The spec holds claim inputs only; the patient, coverage and providers come from the universe. A field named in the
spec's `omit_fields` is really absent from the claim, so the simulator's front end sees what the 837P carries.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from data.generator.universe import Universe
from triage.schema import ZERO, Claim, Coverage, Party, ServiceLine
from triage.x12 import envelope as env


def claim_id(scenario_id: str) -> str:
    """The patient control number (CLM01): TH-0007 for S-007."""
    return f"TH-{env.scenario_number(scenario_id):04d}"


def _patient(record: dict[str, Any]) -> Party:
    keys = ("id", "name", "birth_date", "sex", "address", "synthetic")
    return Party.model_validate({"role": "patient", **{k: record[k] for k in keys}})


def _coverage(record: dict[str, Any], payer_id: str, member_id: str) -> Coverage:
    """The patient's coverage with this payer. A member ID the spec makes up (a format-failure scenario) is kept as
    written on the payer's coverage record, so it reaches the front end unchanged."""
    options = [c for c in record["coverages"] if c["payer_id"] == payer_id]
    if not options:
        raise ValueError(f"patient {record['id']} has no coverage with {payer_id}")
    chosen = next((c for c in options if c["member_id"] == member_id), options[0])
    return Coverage.model_validate({**chosen, "member_id": member_id})


def _lines(spec_lines: list[dict[str, Any]]) -> tuple[ServiceLine, ...]:
    return tuple(
        ServiceLine(
            line_no=number,
            procedure_code=ln["procedure_code"],
            modifiers=tuple(ln.get("modifiers", ())),
            units=Decimal(ln["units"]),
            charge=Decimal(ln["charge"]),
            service_date=date.fromisoformat(ln["service_date"]),
            diagnosis_pointers=tuple(ln.get("diagnosis_pointers", (1,))),
        )
        for number, ln in enumerate(spec_lines, start=1)
    )


def build_claim(spec: dict[str, Any], universe: Universe) -> Claim:
    body = spec["claim"]
    omitted = set(body.get("omit_fields", ()))
    record = universe.patients[body["patient_id"]]
    lines = _lines(body["lines"])
    patient = _patient(record)
    billing = universe.billing_provider
    rendering_id = body.get("rendering_provider_id")
    rendering = universe.rendering_providers[rendering_id] if rendering_id else None
    if "rendering_provider" in omitted:
        rendering = None
    if "patient.birth_date" in omitted:
        patient = patient.model_copy(update={"birth_date": None})
    claim = Claim(
        claim_id=claim_id(spec["scenario_id"]),
        billing_provider=billing,
        rendering_provider=rendering,
        patient=patient,
        coverage=_coverage(record, spec["payer_id"], body["member_id"]),
        diagnoses=tuple(body["diagnoses"]),
        lines=lines,
        total_charge=sum((ln.charge for ln in lines), ZERO),
        submitted_on=date.fromisoformat(body["submitted_on"]),
        prior_auth_ref=body.get("prior_auth_ref"),
        frequency_code=body.get("frequency_code", "1"),
    )
    if "billing_provider.npi_like" in omitted:
        # The schema forbids a billing provider without npi_like, so (like the 837P renderer) skip validation.
        claim = claim.model_copy(update={"billing_provider": billing.model_copy(update={"npi_like": None})})
    return claim
