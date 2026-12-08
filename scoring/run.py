"""`python -m scoring.run --mode replay` (`make score`; CI job score-replay): score every system on the corpus.

Today the only system on main is the baseline. Until the agent exists, `--proposals FILE` scores fixture
proposals beside it (system name `fixture`, never `agent`): a JSON list of
`{"proposal": <TriageProposal>, "grounding_passed": bool, "tool_calls": int, "cost_usd": "0.0123"}` entries.
That file shape belongs to this lane's tests; the agent's own run records replace it when they exist.

Labels and dollar weights come from data/x12/<scenario_id>/meta.json: the label, and the `dollars_at_stake`
the generator computed (SPEC §3). Nothing here calls a model or the network, and nothing here is timed or
dated, so two runs print the same text (hard gate 5).

`--enforce-gates` (CI) evaluates the hard gates of scoring/gates.yaml (scoring/gates.py) and exits 1 when one
fails. The gates are enforced on the system `agent` only, never on fixture proposals. The agent is scored as soon
as it exists in the tree (any file under src/triage/agent/ or recordings/). Its answers come from
`load_agent_answers`, which replays the recordings of the agent lane's default prompt through
`triage.agent.grounding.replay_grounded` (no model call). A scenario with no recording, a stale recording or no
proposal has no answer: it is named on stderr with the reason, listed as missing, and the gates fail on it. That
is the intended order: fail first, pass when the replayed run is complete and good.

Each answer also carries the facts of its recorded run, from `triage.agent.output.replay_run_facts`: the number
of tool calls, whether the proposal is the model's own or the fallback escalation, and a cost worked out here
from the recorded token counts and the list prices in scoring/cost.py (an estimate, not a billed amount).

Not built here: live mode.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, get_args

from pydantic import BaseModel, ConfigDict, TypeAdapter

from scoring import cost, gates
from scoring.metrics import Answer, Ratio, Scores, Source, Truth, score
from triage.baseline import corpus
from triage.schema import ScenarioLabel, TriageProposal

ROOT = Path(__file__).resolve().parents[1]
SPLITS = corpus.SPLITS
AgentSource = Callable[[str], Sequence[Answer]]  # split -> the agent's answers for that split
ReplayFn = Callable[[str, str], tuple[TriageProposal, bool]]  # (scenario_id, prompt_id) -> proposal, grounded
FactsFn = Callable[[str, str], Mapping[str, object]]  # (scenario_id, prompt_id) -> the run facts, in builtins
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


class Unanswered(BaseModel):
    """A scenario the agent has no replayed answer for, and what the replay said."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: str
    reason: str  # "<error class>: <its message>", on one line


class AgentReplay(BaseModel):
    """One split replayed: every scenario of the split is in exactly one of `answers` and `unanswered`.
    `without_facts` names answered scenarios whose run facts (tool calls, source, cost) could not all be read."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt_id: str
    answers: tuple[Answer, ...]
    unanswered: tuple[Unanswered, ...]
    without_facts: tuple[Unanswered, ...] = ()


def agent_prompt_id() -> str:
    """The prompt whose recordings are scored: the agent lane's default, read now. No prompt is named here."""
    from triage.agent import loop

    return loop.DEFAULT_PROMPT_ID


def agent_model() -> str:
    """The model the agent lane's loop calls and its recordings are keyed by, read now."""
    from triage.agent import loop

    return loop.MODEL


def _replay_grounded(scenario_id: str, prompt_id: str, recordings_dir: Path | None = None) -> tuple[TriageProposal, bool]:
    """The agent lane's entry point for this lane (decisions/32.md). Replay only: it never calls a model."""
    from triage.agent import grounding

    if recordings_dir is None:
        return grounding.replay_grounded(scenario_id, prompt_id)
    return grounding.replay_grounded(scenario_id, prompt_id, recordings_dir=recordings_dir)


def _replay_run_facts(scenario_id: str, prompt_id: str, recordings_dir: Path | None = None) -> Mapping[str, object]:
    """The agent lane's second entry point (decisions/34.md): tool calls, API turns, the four token counts and the
    proposal's source, in builtins. Replay only."""
    from triage.agent import output

    if recordings_dir is None:
        return output.replay_run_facts(scenario_id, prompt_id)
    return output.replay_run_facts(scenario_id, prompt_id, recordings_dir=recordings_dir)


def entry_points(recordings_dir: Path) -> tuple[ReplayFn, FactsFn]:
    """Both entry points over another recordings folder (the variance runs of the results report)."""
    return (functools.partial(_replay_grounded, recordings_dir=recordings_dir),
            functools.partial(_replay_run_facts, recordings_dir=recordings_dir))  # fmt: skip


def _why(exc: Exception) -> str:
    return f"{type(exc).__name__}: {' '.join(str(exc).split())}"


def _facts_for(scenario_id: str, prompt_id: str, facts: FactsFn) -> tuple[dict[str, Any], str | None]:
    """The run facts of one answered scenario as `Answer.from_proposal` takes them, and why any is missing.

    Nothing is guessed: facts that cannot be read or are not of the stated types give no figure at all, and a model
    the price table does not name gives no cost. The answer itself stands either way; these figures gate nothing.
    """
    known: dict[str, Any] = {}
    try:
        found = facts(scenario_id, prompt_id)
        tool_calls, source = found["tool_calls"], found["source"]
        if type(tool_calls) is not int or tool_calls < 0:
            raise TypeError(f"tool_calls is {tool_calls!r}, not a count")
        if source not in get_args(Source):
            raise ValueError(f"source is {source!r}")
        known = {"tool_calls": tool_calls, "source": source}
        return {**known, "cost_usd": cost.estimate_usd(found, agent_model())}, None
    except cost.UnknownPrice as exc:
        return known, _why(exc)
    except Exception as exc:  # noqa: BLE001  (as in `_replay_one`: one scenario's trouble stops nothing else)
        return {}, _why(exc)


def _replay_one(
    scenario_id: str, prompt_id: str, replay: ReplayFn, facts: FactsFn | None = None
) -> tuple[Answer | Unanswered, Unanswered | None]:
    """One scenario's answer, or why there is none; and, for an answer, why its run facts are missing if they are.
    Whatever stops the replay stops this scenario only."""
    try:
        proposal, grounded = replay(scenario_id, prompt_id)
        if not isinstance(proposal, TriageProposal):
            raise TypeError(f"the replay gave a {type(proposal).__name__}, not a TriageProposal")
        if proposal.scenario_id != scenario_id:
            raise ValueError(f"the replayed proposal is about {proposal.scenario_id}")
        if type(grounded) is not bool:
            raise TypeError(f"the grounding verdict is {grounded!r}, not true or false")
    except Exception as exc:  # noqa: BLE001
        # Blind on purpose, and the strict side: no recording, a stale one, no proposal or anything else the replay
        # raises (an unreadable file, a missing prompt) is no answer for this scenario, which the gates fail on.
        # A narrower list would let an unforeseen error stop the scoring and hide every other scenario.
        return Unanswered(scenario_id=scenario_id, reason=_why(exc)), None
    known, problem = ({}, None) if facts is None else _facts_for(scenario_id, prompt_id, facts)
    gap = None if problem is None else Unanswered(scenario_id=scenario_id, reason=problem)
    return Answer.from_proposal(proposal, grounding_passed=grounded, **known), gap


def replay_split(
    split: str,
    *,
    prompt_id: str | None = None,
    replay: ReplayFn | None = None,
    facts: FactsFn | None = None,
    x12_dir: Path = corpus.X12_DIR,
) -> AgentReplay:
    """Replay every scenario of the split, with no model call. Never raises for a scenario and never skips one.

    The scenarios are the corpus's, not the recordings folder's, so a scenario with no recording cannot go unseen.
    `prompt_id` defaults to the agent lane's default prompt. With nothing injected, the answers and the run facts
    both come from the agent lane's entry points. A caller that injects `replay` alone gets answers with no run
    facts: facts read from this checkout's recordings would not be facts about the injected answers.
    """
    chosen = agent_prompt_id() if prompt_id is None else prompt_id
    if replay is None and facts is None:
        facts = _replay_run_facts
    found = [_replay_one(sid, chosen, replay or _replay_grounded, facts) for sid in corpus.scenario_ids(split, x12_dir)]
    return AgentReplay(
        prompt_id=chosen,
        answers=tuple(item for item, _ in found if isinstance(item, Answer)),
        unanswered=tuple(item for item, _ in found if isinstance(item, Unanswered)),
        without_facts=tuple(gap for _, gap in found if gap is not None),
    )


def load_agent_answers(
    split: str,
    *,
    prompt_id: str | None = None,
    replay: ReplayFn | None = None,
    facts: FactsFn | None = None,
    x12_dir: Path = corpus.X12_DIR,
) -> tuple[Answer, ...]:
    """The agent's replayed answers for one split: one `Answer.from_proposal(...)` per proposal, with the grounding
    checker's verdict and the run facts of its recording (tool calls, source, estimated cost: scoring/cost.py).

    A scenario with no recording, a stale recording or no proposal has no answer here. It is named on stderr with
    the reason, the scorer lists it under `missing`, and the gates fail on it (`agent_run_complete`, gates 1 and 3).
    An answer whose run facts cannot be read keeps its place and is named on stderr too.
    """
    found = replay_split(split, prompt_id=prompt_id, replay=replay, facts=facts, x12_dir=x12_dir)
    for gap in found.unanswered:
        print(f"agent ({found.prompt_id}): no answer for {gap.scenario_id}: {gap.reason}", file=sys.stderr)
    for gap in found.without_facts:
        print(f"agent ({found.prompt_id}): run facts missing for {gap.scenario_id}: {gap.reason}", file=sys.stderr)
    return found.answers


def agent_source_for(root: Path = ROOT) -> AgentSource | None:
    """Where the agent's answers come from when the tree at `root` holds an agent; None when it holds none."""
    return load_agent_answers if gates.inspect_tree(root).agent_exists else None


def run(
    splits: Sequence[str] = SPLITS,
    *,
    proposals: Path | None = None,
    agent: AgentSource | None = None,
    x12_dir: Path = corpus.X12_DIR,
    universe_dir: Path = corpus.UNIVERSE_DIR,
) -> tuple[Scores, ...]:
    """Scores per split: the baseline, the agent when a source is given, the fixture proposals when a file is."""
    truths = {split: load_truths(split, x12_dir) for split in splits}
    fixture = _fixture_by_split(load_fixture_answers(proposals), truths) if proposals else None
    results = []
    for split in splits:
        baseline = [Answer.from_baseline(r) for r in corpus.run_split(split, x12_dir, universe_dir)]
        results.append(score("baseline", split, truths[split], baseline))
        if agent is not None:
            results.append(score("agent", split, truths[split], agent(split)))
        if fixture is not None:
            results.append(score("fixture", split, truths[split], fixture[split]))
    return tuple(results)


def rescore_in_fresh_process() -> str:
    """The score JSON of a second scoring of this checkout, made by a new interpreter with another hash seed
    (hard gate 5). The child runs this module without `--enforce-gates`, so it starts no child of its own."""
    seed = "0" if os.environ.get("PYTHONHASHSEED") != "0" else "1"
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "scores.json"
        command = [sys.executable, "-m", "scoring.run", "--mode", "replay", "--out", str(out)]
        done = subprocess.run(command, cwd=ROOT, env={**os.environ, "PYTHONHASHSEED": seed}, capture_output=True,
                              text=True, check=False)  # fmt: skip
        if done.returncode != 0:
            raise RuntimeError(f"the second scoring exited {done.returncode}: {done.stderr.strip()}")
        return out.read_text()


def _show(ratio: Ratio | None) -> str:
    if ratio is None:
        return "n/a (not reported by this system)"
    rate = "undefined" if ratio.rate is None else str(ratio.rate.quantize(DISPLAY_PLACES))
    return f"{ratio.numerator}/{ratio.denominator} = {rate}"


def _ids(ids: Sequence[str]) -> str:
    return ", ".join(ids) or "none"


def _fallbacks(s: Scores) -> str:
    if s.fallbacks is None:
        return _show(None)
    named = f" ({_ids(s.fallback_ids)})" if s.fallbacks else ""
    return f"{s.fallbacks} of {s.scenarios} scenarios: unusable answers that code escalated{named}"


def _cost(s: Scores) -> str:
    shown = _show(s.cost_per_scenario_usd)
    return shown if s.cost_per_scenario_usd is None else f"{shown} ({cost.LABEL})"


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
        ("fallbacks", _fallbacks(s)),
        ("tool_calls_per_scenario", _show(s.tool_calls_per_scenario)),
        ("cost_per_scenario_usd", _cost(s)),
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
    parser.add_argument("--enforce-gates", action="store_true",
                        help="evaluate the hard gates of scoring/gates.yaml on the agent; exit 1 when one fails")  # fmt: skip
    parser.add_argument("--runs", type=int, default=1, help="live mode only (not built yet)")
    parser.add_argument("--max-calls", type=int, help="live mode only (not built yet)")
    return parser


def _refusal(args: argparse.Namespace) -> str | None:
    """Why this invocation cannot be run at all (exit 2), or None."""
    if args.mode == "live":
        return "live mode needs the agent loop, which is not wired into the scorer; nothing was run."
    if args.enforce_gates and args.split != "all":
        return "--enforce-gates needs every split (gates 3 and 4 read the test split); drop --split."
    if args.enforce_gates and args.proposals is not None:
        return "--enforce-gates checks the agent only and never passes fixture proposals; drop --proposals."
    return None


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path = ROOT,
    agent_source: AgentSource = load_agent_answers,
    rescore: Callable[[], str] | None = None,
) -> int:
    """`root` is the tree looked at for an agent and for the tests other CI jobs run; `agent_source` gives the
    agent's answers when one exists; `rescore` makes the second scoring of gate 5 (default: a fresh interpreter).
    The three are parameters so tests can pin both states of the tree; the command line cannot set them."""
    args = _parser().parse_args(argv)
    refusal = _refusal(args)
    if refusal is not None:
        print(f"scoring.run: {refusal}", file=sys.stderr)
        return 2
    tree = gates.inspect_tree(root)
    agent = agent_source if tree.agent_exists else None
    results = run(SPLITS if args.split == "all" else (args.split,), proposals=args.proposals, agent=agent)
    print(render(results))
    if agent is None:
        print(f"\nagent: not scored, {gates.NO_AGENT}. --proposals FILE scores fixture proposals.")
    if args.out is not None:
        args.out.write_text(to_json(results))
    if not args.enforce_gates:
        print("\nhard gates: not enforced in this run (no --enforce-gates); no gate was checked.")
        return 0
    second = (rescore or rescore_in_fresh_process)()
    found = gates.evaluate(gates.load_hard(), tree=tree, scores=results, first=to_json(results), second=second)
    print("\n" + gates.render(found))
    return 1 if gates.failed(found) else 0


if __name__ == "__main__":
    raise SystemExit(main())
