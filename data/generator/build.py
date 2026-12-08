"""The corpus generator: `make corpus` runs `python -m data.generator.build`.

For each scenario spec (data/scenarios/S-*.yaml): spec -> canonical Claim -> payer simulator (front end, then
adjudication) -> 837P, 277CA (+ 277ca.json), 835 (when the claim was processed) and meta.json, written to
data/x12/<scenario_id>/. The simulator and the renderers are other lanes' code; this module only wires them.

Deterministic: no clock, no randomness, fixed seed, sorted writes. Two builds write identical bytes. Money is Decimal
throughout; `dollars_at_stake` is computed here from the simulator output (SPEC §3), never read from a spec.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from data.generator.claims import build_claim
from data.generator.universe import Universe, load_universe
from triage.schema import (
    NON_DENIAL_ADJUSTMENTS,
    ZERO,
    Acknowledgment,
    Claim,
    ClaimAdjudication,
    Party,
    Remit,
    ScenarioLabel,
)
from triage.sim.engine import AdjudicationResult, adjudicate
from triage.sim.frontend import apply_frontend
from triage.x12 import envelope as env
from triage.x12.render_277ca import render_277ca
from triage.x12.render_835 import render_835
from triage.x12.render_837p import render_837p

ROOT = Path(__file__).resolve().parents[2]
SCENARIO_DIR = ROOT / "data" / "scenarios"
OUT_DIR = ROOT / "data" / "x12"
SEED = 0  # the simulator's seed: it only affects payer claim references

# The scenario's fixed file times, as offsets from the day the claim is submitted. The 837P is created on that day
# (the renderer requires it); the payer acknowledges the next morning and pays two weeks later.
SUBMIT_AT = time(9, 0)
ACK_AFTER, ACK_AT = timedelta(days=1), time(8, 0)
REMIT_AFTER, REMIT_AT = timedelta(days=14), time(10, 0)

_SCENARIO_FOLDER = re.compile(r"S-[0-9]{3}")


@dataclass(frozen=True)
class ScenarioOutput:
    spec: dict[str, Any]
    claim: Claim
    payer: Party
    ack: Acknowledgment
    front_end_rule: str | None  # the front-end rule that rejected the claim, when it did
    adjudication: AdjudicationResult | None  # None when the claim was rejected and never processed
    remit: Remit | None
    dollars_at_stake: Decimal
    rules_fired: tuple[str, ...]
    files: dict[str, str] = field(default_factory=dict)  # file name -> text, meta.json included


def dollars_at_stake(ack: Acknowledgment, adjudication: ClaimAdjudication | None) -> Decimal:
    """SPEC §3 (revised at Gate 2): for a claim on an 835 with any adjustment outside `NON_DENIAL_ADJUSTMENTS`, the sum
    of those denial adjustments (claim and line level); otherwise `charge - paid`. For a claim rejected on a 277CA,
    its total charge."""
    if adjudication is None:
        return ack.total_charge
    denials = [a.amount for a in adjudication.all_adjustments() if (a.group, a.carc) not in NON_DENIAL_ADJUSTMENTS]
    if denials:
        return sum(denials, ZERO)
    return adjudication.charge - adjudication.paid


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock)


def _remit(
    number: int, payer: Party, adjudication: ClaimAdjudication, universe: Universe, paid_on: date
) -> Remit:
    method = "CHK" if adjudication.paid > 0 else "NON"
    return Remit(
        payer=payer,
        payee=universe.billing_provider,
        payment_amount=adjudication.paid,
        payment_method=method,
        payment_date=paid_on,
        trace_number=f"{method}{number:07d}",
        claims=(adjudication,),
    )


def _meta(spec: dict[str, Any], out: ScenarioOutput, file_names: list[str]) -> str:
    label = ScenarioLabel(**spec["label"], dollars_at_stake=out.dollars_at_stake)
    meta = {
        "synthetic": True,
        "scenario_id": spec["scenario_id"],
        "split": spec["split"],
        "payer_id": spec["payer_id"],
        "claim_id": out.claim.claim_id,
        "narrative": spec["narrative"],
        "seed": SEED,
        "accepted_by_front_end": out.ack.accepted,
        "front_end_rule": out.front_end_rule,
        "rules_fired": list(out.rules_fired),
        "files": sorted([*file_names, "meta.json"]),
        "dollars_at_stake": f"{out.dollars_at_stake:.2f}",
        "label": label.model_dump(mode="json"),
    }
    return json.dumps(meta, indent=2, sort_keys=True) + "\n"


def _ack_json(ack: Acknowledgment) -> str:
    return json.dumps(ack.model_dump(mode="json"), indent=2) + "\n"  # the bytes write_277ca_json writes


def _claim_json(claim: Claim) -> str:
    return json.dumps(claim.model_dump(mode="json"), indent=2) + "\n"  # same formatting as 277ca.json


def build_scenario(spec: dict[str, Any], universe: Universe, history: list[Claim]) -> ScenarioOutput:
    number = env.scenario_number(spec["scenario_id"])
    claim = build_claim(spec, universe)
    payer = universe.payer_parties[spec["payer_id"]]
    rules = universe.payers[spec["payer_id"]]
    front = apply_frontend(claim, rules, SEED)
    ack = front.acknowledgment
    omit = list(spec["claim"].get("omit_fields", ()))
    submitted = claim.submitted_on
    created = _at(submitted, SUBMIT_AT)
    files = {
        "837p.edi": render_837p(claim, payer, scenario_number=number, created=created, omit_fields=omit) + "\n",
        "277ca.edi": render_277ca(ack, claim, payer, scenario_number=number,
                                  created=_at(submitted + ACK_AFTER, ACK_AT)) + "\n",
        "277ca.json": _ack_json(ack),
    }  # fmt: skip
    result, remit, fired = None, None, ((front.rule_id,) if front.rule_id else ())
    if ack.accepted:
        result = adjudicate(claim, rules, history, SEED)
        paid_on = submitted + REMIT_AFTER
        remit = _remit(number, payer, result.adjudication, universe, paid_on)
        files["835.edi"] = render_835(remit, claim, scenario_number=number, created=_at(paid_on, REMIT_AT)) + "\n"
        fired = result.rule_ids + result.pricing_rule_ids
    stake = dollars_at_stake(ack, result.adjudication if result else None)
    out = ScenarioOutput(spec, claim, payer, ack, front.rule_id, result, remit, stake, fired)
    files["meta.json"] = _meta(spec, out, list(files))  # meta.json's `files` stays as locked: no claim.json in it
    files["claim.json"] = _claim_json(claim)
    return replace(out, files=files)


def load_specs(directory: Path = SCENARIO_DIR) -> dict[str, dict[str, Any]]:
    return {p.stem: yaml.safe_load(p.read_text()) for p in sorted(directory.glob("S-*.yaml"))}


def build_corpus(
    specs: dict[str, dict[str, Any]] | None = None, universe: Universe | None = None
) -> dict[str, ScenarioOutput]:
    """Every scenario's output, keyed by scenario ID. Claims are built first so a duplicate scenario's `prior_claims`
    can be handed to the simulator as the payer's history."""
    specs = load_specs() if specs is None else specs
    universe = load_universe() if universe is None else universe
    claims = {sid: build_claim(spec, universe) for sid, spec in specs.items()}
    outputs = {}
    for sid, spec in specs.items():
        history = [claims[prior] for prior in spec["claim"].get("prior_claims", ())]
        outputs[sid] = build_scenario(spec, universe, history)
    return outputs


def write_corpus(outputs: dict[str, ScenarioOutput], out_dir: Path = OUT_DIR) -> None:
    """Write data/x12/<scenario_id>/ for each scenario. Scenario folders already there are replaced, so nothing stale
    survives; any other file in `out_dir` (the README) is left alone."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.iterdir():
        if old.is_dir() and _SCENARIO_FOLDER.fullmatch(old.name):
            shutil.rmtree(old)
    for sid in sorted(outputs):
        folder = out_dir / sid
        folder.mkdir()
        for name, text in sorted(outputs[sid].files.items()):
            (folder / name).write_bytes(text.encode("utf-8"))


def main() -> None:
    outputs = build_corpus()
    write_corpus(outputs)
    rejected = sorted(sid for sid, out in outputs.items() if out.remit is None)
    print(f"corpus: {len(outputs)} scenarios written to {OUT_DIR.relative_to(ROOT)}; "
          f"{len(outputs) - len(rejected)} with an 835, {len(rejected)} rejected at the front end: {', '.join(rejected)}")


if __name__ == "__main__":
    main()
