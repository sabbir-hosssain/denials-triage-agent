"""Read-only access to what the tools may read (docs/TOOLS.md convention 7): the generated corpus in
data/x12/<scenario_id>/ and the universe in data/universe/.

Read here: `835.edi` (through our parser), `277ca.json` (the canonical acknowledgment), and the universe's patient,
provider and payer files. Never read: the other file in a scenario folder that carries the label, the scenario
specs, prompts/ or the human-decision code. Nothing here writes; every loader returns canonical objects.

Patient names, birth dates and addresses are dropped as the patient file is read: only IDs and coverage records are
kept (invariant 4).
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from triage.schema import Acknowledgment, ClaimAdjudication, Coverage
from triage.sim.rules import PayerRules, load_payers
from triage.tools.errors import ToolError
from triage.x12.parse_835 import parse_835

ROOT = Path(__file__).resolve().parents[3]
X12_DIR = ROOT / "data" / "x12"
UNIVERSE_DIR = ROOT / "data" / "universe"
REMIT_FILE = "835.edi"
ACK_FILE = "277ca.json"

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


def clear_caches() -> None:
    """Forget everything read so far. The files never change during a run; tests use this to re-read them."""
    for loader in (coverages_by_patient, patient_ids_by_member, payee_ids, payers, remit_claim, acknowledgment):
        loader.cache_clear()
