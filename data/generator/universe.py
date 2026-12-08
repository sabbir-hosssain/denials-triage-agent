"""Load the synthetic universe (data/universe/) into the canonical shapes the simulator and renderers take.

Everything here is invented and marked `synthetic: true` in the files. Nothing is computed: parties and payer rules
are read as written.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from triage.schema import Party
from triage.sim.rules import PayerRules, load_payers

ROOT = Path(__file__).resolve().parents[2]
UNIVERSE_DIR = ROOT / "data" / "universe"


@dataclass(frozen=True)
class Universe:
    billing_provider: Party
    rendering_providers: dict[str, Party]
    payer_parties: dict[str, Party]  # payer ID -> the payer as a Party, with the address and tax ID the 835 needs
    payers: dict[str, PayerRules]
    patients: dict[str, dict[str, Any]]  # patient ID -> the raw record (name, birth date, address, coverages)
    charges: dict[str, str]
    # earlier submissions that are not scenarios (data/universe/prior_submissions.yaml); `find_prior_claims` lists them
    prior_submissions: tuple[dict[str, Any], ...] = ()

    def patient_ids_by_member(self) -> dict[str, str]:
        """member ID -> patient ID: the lookup `parse_835` takes from its caller (decisions/17.md). Member IDs are
        unique across the universe (a test checks it), so one flat map is enough."""
        return {c["member_id"]: pid for pid, p in self.patients.items() for c in p["coverages"]}

    def payee_ids(self) -> dict[str, str]:
        """The payee's npi_like -> its Party.id: the second lookup `parse_835` takes from its caller."""
        return {self.billing_provider.npi_like: self.billing_provider.id}


def _yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text())


def load_universe(directory: Path = UNIVERSE_DIR) -> Universe:
    providers = _yaml(directory / "providers.yaml")
    parties = _yaml(directory / "payer_parties.yaml")
    patients = _yaml(directory / "patients.yaml")["patients"]
    return Universe(
        billing_provider=Party.model_validate(providers["billing_provider"]),
        rendering_providers={p["id"]: Party.model_validate(p) for p in providers["rendering_providers"]},
        payer_parties={p["id"]: Party.model_validate(p) for p in parties["payers"]},
        payers=load_payers(directory / "payers"),
        patients={p["id"]: p for p in patients},
        charges=_yaml(directory / "chargemaster.yaml")["charges"],
        prior_submissions=tuple(_yaml(directory / "prior_submissions.yaml")["prior_submissions"]),
    )
