"""`python -m scoring.run --mode replay` (`make score`; CI job score-replay): score every system on the corpus.

Today the only system on main is the baseline. Until the agent exists, `--proposals FILE` scores fixture
proposals beside it (system name `fixture`, never `agent`): a JSON list of
`{"proposal": <TriageProposal>, "grounding_passed": bool, "tool_calls": int, "cost_usd": "0.0123"}` entries.
That file shape belongs to this lane's tests; the agent's own run records replace it when they exist.

Labels and dollar weights come from data/x12/<scenario_id>/meta.json: the label, and the `dollars_at_stake`
the generator computed (SPEC §3). Nothing here calls a model or the network, and nothing here is timed or
dated, so two runs print the same text (hard gate 5).

Not built here: hard-gate enforcement (E5.3, issue #37) and live mode (needs the agent loop). `--enforce-gates`
is accepted because CI passes it; it checks no gate yet, says so, and refuses to exit 0 when there are
proposals it would have had to check.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter

from scoring.metrics import Answer, Ratio, Scores, Truth, score
from triage.baseline import corpus
from triage.schema import ScenarioLabel, TriageProposal

SPLITS = corpus.SPLITS
DISPLAY_PLACES = Decimal("0.0001")  # printing only; comparisons use the exact numerators


class FixtureRun(BaseModel):
    """One entry of a `--proposals` file: a proposal and the run facts the scorer reads beside it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal: TriageProposal
    grounding_passed: bool | None = None
    tool_calls: int | None = None
    cost_usd: Decimal | None = None


def load_truths(split: str, x12_dir: Path = corpus.X12_DIR) -> tuple[Truth, ...]:
    """The label and the generated dollars at stake of every scenario of one split."""
    truths = []
    for scenario_id in corpus.scenario_ids(split, x12_dir):
        meta = json.loads((x12_dir / scenario_id / "meta.json").read_text())
        label = ScenarioLabel.model_validate(meta["label"])
        dollars = Decimal(meta["dollars_at_stake"])
        if dollars != label.dollars_at_stake:
            raise ValueError(f"{scenario_id}: meta dollars_at_stake {dollars} differs from the label's "
                             f"{label.dollars_at_stake}")  # fmt: skip
        truths.append(Truth(scenario_id=scenario_id, root_cause=label.root_cause, route=label.route,
                            is_ambiguous=label.is_ambiguous, dollars_at_stake=label.dollars_at_stake))  # fmt: skip
    return tuple(truths)


def load_fixture_answers(path: Path) -> tuple[Answer, ...]:
    runs = TypeAdapter(tuple[FixtureRun, ...]).validate_json(path.read_text())
    return tuple(
        Answer.from_proposal(
            r.proposal, grounding_passed=r.grounding_passed, tool_calls=r.tool_calls, cost_usd=r.cost_usd
        )
        for r in runs
    )


def _fixture_by_split(answers: Sequence[Answer], truths: dict[str, tuple[Truth, ...]]) -> dict[str, list[Answer]]:
    """Fixture answers under the split their scenario belongs to; one for no scenario being scored is an error."""
    home = {t.scenario_id: split for split, items in truths.items() for t in items}
    unknown = sorted({a.scenario_id for a in answers} - set(home))
    if unknown:
        raise ValueError(f"fixture proposals for scenarios outside the scored splits: {', '.join(unknown)}")
    return {split: [a for a in answers if home[a.scenario_id] == split] for split in truths}


def run(
    splits: Sequence[str] = SPLITS,
    *,
    proposals: Path | None = None,
    x12_dir: Path = corpus.X12_DIR,
    universe_dir: Path = corpus.UNIVERSE_DIR,
) -> tuple[Scores, ...]:
    """Scores per split: the baseline, then the fixture proposals when a file is given."""
    truths = {split: load_truths(split, x12_dir) for split in splits}
    fixture = _fixture_by_split(load_fixture_answers(proposals), truths) if proposals else None
    results = []
    for split in splits:
        baseline = [Answer.from_baseline(r) for r in corpus.run_split(split, x12_dir, universe_dir)]
        results.append(score("baseline", split, truths[split], baseline))
        if fixture is not None:
            results.append(score("fixture", split, truths[split], fixture[split]))
    return tuple(results)


def _show(ratio: Ratio | None) -> str:
    if ratio is None:
        return "n/a (not reported by this system)"
    rate = "undefined" if ratio.rate is None else str(ratio.rate.quantize(DISPLAY_PLACES))
    return f"{ratio.numerator}/{ratio.denominator} = {rate}"


def _ids(ids: Sequence[str]) -> str:
    return ", ".join(ids) or "none"


def _block(s: Scores) -> str:
    answered = [r for r in s.per_scenario if r.answered]
    traps = f"{s.trap_false_positives} of {s.trap_scenarios} trap scenarios"
    lines = [
        ("root_cause_top1", _show(s.root_cause_top1)),
        ("route_accuracy", _show(s.route_accuracy)),
        ("dollar_weighted_route_accuracy", _show(s.dollar_weighted_route_accuracy)),
        ("trap_false_positives", traps + (f" ({_ids(s.trap_false_positive_ids)})" if s.trap_false_positives else "")),
        ("abstention_precision", _show(s.abstention_precision)),
        ("abstention_recall", _show(s.abstention_recall)),
        ("grounding_pass_rate", _show(s.grounding_pass_rate)),
        ("tool_calls_per_scenario", _show(s.tool_calls_per_scenario)),
        ("cost_per_scenario_usd", _show(s.cost_per_scenario_usd)),
        ("missing answers", _ids(s.missing)),
        ("wrong root cause", _ids([r.scenario_id for r in answered if not r.root_cause_ok])),
        ("wrong route", _ids([r.scenario_id for r in answered if not r.route_ok])),
    ]
    head = f"== {s.system}, {s.split} split ({s.scenarios} scenarios) =="
    return "\n".join([head] + [f"  {name:<32}{value}" for name, value in lines])


def render(results: Sequence[Scores]) -> str:
    return "\n\n".join(_block(s) for s in results)


def to_json(results: Sequence[Scores]) -> str:
    return json.dumps({"scores": [s.model_dump(mode="json") for s in results]}, indent=2, sort_keys=True) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m scoring.run", description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("replay", "live"), required=True)
    parser.add_argument("--split", choices=(*SPLITS, "all"), default="all")
    parser.add_argument("--proposals", type=Path, help="JSON file of fixture proposals to score beside the baseline")
    parser.add_argument("--out", type=Path, help="also write the scores as JSON to this file")
    parser.add_argument("--enforce-gates", action="store_true", help="hard gates (E5.3, #37): not built yet")
    parser.add_argument("--runs", type=int, default=1, help="live mode only (not built yet)")
    parser.add_argument("--max-calls", type=int, help="live mode only (not built yet)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.mode == "live":
        print("scoring.run: live mode needs the agent loop, which does not exist yet; nothing was run.",
              file=sys.stderr)  # fmt: skip
        return 2
    results = run(SPLITS if args.split == "all" else (args.split,), proposals=args.proposals)
    print(render(results))
    if args.proposals is None:
        print("\nagent: not scored (no agent runs exist yet; --proposals FILE scores fixture proposals).")
    if args.out is not None:
        args.out.write_text(to_json(results))
    if args.enforce_gates:
        print("\nhard gates: not enforced. Gate enforcement is E5.3 (issue #37); no gate was checked in this run.")
        if args.proposals is not None:
            print("scoring.run: --enforce-gates cannot pass proposals it has not checked.", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
