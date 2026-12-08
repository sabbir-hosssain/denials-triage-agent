"""Read-only access to what the tools may read (docs/TOOLS.md convention 7): the generated corpus in
data/x12/<scenario_id>/ and the universe in data/universe/.

Read here: `835.edi` (through our parser), `277ca.json` (the canonical acknowledgment), `claim.json` (the canonical
claim as submitted, Gate 2b), and the universe's patient, provider, payer and earlier-submission files. Never read:
the other file in a scenario folder that carries the label, the 837P and 277CA renderings, the scenario specs,
prompts/ or the human-decision code. Nothing here writes; every loader returns canonical objects.

Patient names, birth dates and addresses are dropped as the patient file is read: only IDs and coverage records are
kept (invariant 4). `claim.json` is the one source that holds party names in clear; `get_claim` removes them.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from triage.schema import Acknowledgment, Claim, ClaimAdjudication, Coverage
from triage.sim.rules import PayerRules, load_payers
from triage.tools.errors import ToolError
from triage.x12.parse_835 import parse_835

ROOT = Path(__file__).resolve().parents[3]
X12_DIR = ROOT / "data" / "x12"
UNIVERSE_DIR = ROOT / "data" / "universe"
REMIT_FILE = "835.edi"
ACK_FILE = "277ca.json"
CLAIM_FILE = "claim.json"
PRIOR_FILE = "prior_submissions.yaml"
REJECTED = "rejected"  # the status of a claim turned away on the 277CA: it has no remit to take a status from

_SCENARIO_ID = re.compile(r"S-[0-9]{3}")


def _yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- universe


@cache
def coverages_by_patient() -> dict[str, tuple[Coverage, ...]]:
    """patient ID -> that patient's coverage records. Nothing else of the patient record is kept."""
    records = _yaml(UNIVERSE_DIR / "patients.yaml")["patients"]
    return {r["id"]: tuple(Coverage.model_validate(c) for c in r["coverages"]) for r in records}


@cache
def patient_ids_by_member() -> dict[str, str]:
    """member ID -> patient ID, over every coverage of every patient: the first lookup `parse_835` takes from its
    caller, built as the generator built it (decisions/17.md, decisions/26.md)."""
    return {c.member_id: pid for pid, records in coverages_by_patient().items() for c in records}


@cache
def payee_ids() -> dict[str, str]:
    """The billing provider's npi_like -> its party ID: the second lookup `parse_835` takes from its caller."""
    provider = _yaml(UNIVERSE_DIR / "providers.yaml")["billing_provider"]
    return {provider["npi_like"]: provider["id"]}


@cache
def payers() -> dict[str, PayerRules]:
    """payer ID -> its validated rule file (data/universe/payers/)."""
    return load_payers(UNIVERSE_DIR / "payers")


# ---------------------------------------------------------------- corpus


def scenario_folder(scenario_id: str) -> Path:
    """The scenario's folder. The ID is checked for shape before it is used in a path."""
    if not isinstance(scenario_id, str) or _SCENARIO_ID.fullmatch(scenario_id) is None:
        raise ToolError("INVALID_INPUT", "scenario_id must look like S-001: the letter S, a hyphen and three digits")
    folder = X12_DIR / scenario_id
    if not folder.is_dir():
        raise ToolError("NOT_FOUND", f"there is no scenario {scenario_id}")
    return folder


@cache
def remit_claim(scenario_id: str) -> ClaimAdjudication | None:
    """The one claim on the scenario's 835, or None when the scenario has no 835 (a front-end rejection)."""
    path = scenario_folder(scenario_id) / REMIT_FILE
    if not path.is_file():
        return None
    remit = parse_835(path.read_text(encoding="utf-8"), patient_ids=patient_ids_by_member(), payee_ids=payee_ids())
    (claim,) = remit.claims  # one remit carries one claim (docs/X12_SUBSET.md §1)
    return claim


@cache
def acknowledgment(scenario_id: str) -> Acknowledgment | None:
    """The scenario's 277CA result from its canonical JSON sidecar, or None when none was issued."""
    path = scenario_folder(scenario_id) / ACK_FILE
    if not path.is_file():
        return None
    return Acknowledgment.model_validate(json.loads(path.read_text(encoding="utf-8")))


@cache
def claims_by_scenario() -> dict[str, Claim]:
    """scenario ID -> the claim as submitted, from its canonical JSON sidecar, for every scenario folder that has
    one. The claim objects hold party names; `get_claim` removes them and nothing else here returns a party."""
    found: dict[str, Claim] = {}
    for folder in sorted(X12_DIR.iterdir()):
        path = folder / CLAIM_FILE
        if _SCENARIO_ID.fullmatch(folder.name) is not None and path.is_file():
            found[folder.name] = Claim.model_validate(json.loads(path.read_text(encoding="utf-8")))
    return found


def submitted_claim(scenario_id: str) -> Claim:
    """The scenario's own claim as submitted."""
    scenario_folder(scenario_id)  # checks the ID's shape and that the scenario exists
    claim = claims_by_scenario().get(scenario_id)
    if claim is None:
        raise ToolError("NOT_FOUND", f"{scenario_id} has no submitted claim on file")
    return claim


# ---------------------------------------------------------------- claim history


class Submission(NamedTuple):
    """One claim a payer has seen, reduced to what `find_prior_claims` lists (docs/TOOLS.md §7)."""

    claim_id: str
    patient_id: str
    submitted_on: date
    service_dates: tuple[date, ...]  # distinct, oldest first
    procedure_codes: tuple[str, ...]  # one per service line, in line order
    total_charge: Decimal
    status: str | None  # the claim's status on its remit, or "rejected"; None while it has neither


def _scenario_status(scenario_id: str) -> str | None:
    remit = remit_claim(scenario_id)
    if remit is not None:
        return remit.status
    ack = acknowledgment(scenario_id)
    return REJECTED if ack is not None and not ack.accepted else None


def _earlier_submissions() -> list[Submission]:
    """Submissions that are not scenarios of their own (data/universe/prior_submissions.yaml). Only the listed
    fields are kept: not the payer's message, and not which field the submission left out."""
    records = _yaml(UNIVERSE_DIR / PRIOR_FILE)["prior_submissions"]
    return [
        Submission(
            claim_id=r["claim_id"],
            patient_id=r["patient_id"],
            submitted_on=r["submitted_on"],
            service_dates=tuple(sorted(set(r["service_dates"]))),
            procedure_codes=tuple(r["procedure_codes"]),
            total_charge=Decimal(str(r["total_charge"])),
            status=r["status"],
        )
        for r in records
    ]


@cache
def submissions() -> tuple[Submission, ...]:
    """Every submission on file: each scenario's claim, then the earlier submissions from the universe."""
    scenario_claims = [
        Submission(
            claim_id=claim.claim_id,
            patient_id=claim.patient.id,
            submitted_on=claim.submitted_on,
            service_dates=tuple(sorted({line.service_date for line in claim.lines})),
            procedure_codes=tuple(line.procedure_code for line in claim.lines),
            total_charge=claim.total_charge,
            status=_scenario_status(scenario_id),
        )
        for scenario_id, claim in claims_by_scenario().items()
    ]
    return (*scenario_claims, *_earlier_submissions())


def clear_caches() -> None:
    """Forget everything read so far. The files never change during a run; tests use this to re-read them."""
    for loader in (coverages_by_patient, patient_ids_by_member, payee_ids, payers, remit_claim, acknowledgment,
                   claims_by_scenario, submissions):  # fmt: skip
        loader.cache_clear()
