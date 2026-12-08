"""Run the baseline over the generated corpus (data/x12/<scenario_id>/): read the 277CA and the 835, nothing else.

The baseline sees what the agent's tools see of the payer's answer: `277ca.json` (the canonical acknowledgment;
we do not parse 277CA) and `835.edi` through the 835 parser. From `meta.json` only the split is read, to pick the
scenarios; the label is never read here. The two lookups the parser needs (decisions/17.md) are built from
data/universe/ the way the generator builds them (decisions/26.md).
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

import yaml

from triage.baseline.router import BaselineResult, classify
from triage.schema import Acknowledgment, ClaimAdjudication
from triage.x12.parse_835 import parse_835

ROOT = Path(__file__).resolve().parents[3]
X12_DIR = ROOT / "data" / "x12"
UNIVERSE_DIR = ROOT / "data" / "universe"
SPLITS = ("dev", "test")


@cache
def _lookups(universe_dir: Path) -> tuple[dict[str, str], dict[str, str]]:
    """(member ID -> patient ID, payee npi_like -> party ID). IDs only: no name is read out of the files."""
    patients = yaml.safe_load((universe_dir / "patients.yaml").read_text())["patients"]
    payee = yaml.safe_load((universe_dir / "providers.yaml").read_text())["billing_provider"]
    patient_ids = {c["member_id"]: p["id"] for p in patients for c in p["coverages"]}
    return patient_ids, {payee["npi_like"]: payee["id"]}


def scenario_ids(split: str, x12_dir: Path = X12_DIR) -> tuple[str, ...]:
    """The scenario IDs of one split, sorted."""
    if split not in SPLITS:
        raise ValueError(f"split must be one of {SPLITS}, found {split!r}")
    metas = (json.loads(p.read_text()) for p in sorted(x12_dir.glob("S-*/meta.json")))
    return tuple(m["scenario_id"] for m in metas if m["split"] == split)


def load_inputs(
    scenario_id: str, x12_dir: Path = X12_DIR, universe_dir: Path = UNIVERSE_DIR
) -> tuple[Acknowledgment, ClaimAdjudication | None]:
    """One scenario's acknowledgment and, when an 835 exists, its one claim."""
    folder = x12_dir / scenario_id
    ack = Acknowledgment.model_validate_json((folder / "277ca.json").read_text())
    remit_path = folder / "835.edi"
    if not remit_path.exists():
        return ack, None
    patient_ids, payee_ids = _lookups(universe_dir)
    remit = parse_835(remit_path.read_text(), patient_ids=patient_ids, payee_ids=payee_ids)
    return ack, remit.claims[0]


def run_split(split: str, x12_dir: Path = X12_DIR, universe_dir: Path = UNIVERSE_DIR) -> tuple[BaselineResult, ...]:
    """The baseline's answer for every scenario of one split, in scenario order."""
    return tuple(
        classify(sid, *load_inputs(sid, x12_dir, universe_dir)) for sid in scenario_ids(split, x12_dir)
    )
