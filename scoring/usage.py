"""The log of story #38's live runs on the test split: results/test-usage.json, one row per scenario run.

A scenario run is one full agent loop on one scenario; any run that sent a request counts against the cap, kept
or not. This module never calls a model. It reads what a finished live run left behind (its recording) through
the agent lane's `replay_run_facts`, appends a row with the API's own token counts and a running count, and says
whether a tripwire has been passed.

    uv run python -m scoring.usage sync reference      # log the new recordings of that pass, in scenario order
    uv run python -m scoring.usage failed reference S-001 "APIConnectionError, no recording"
    uv run python -m scoring.usage status

Passes: `reference` is the one recorded run per test scenario, written to recordings/ (the replay recordings);
`variance-1` to `variance-3` are the further runs, written under results/variance/ so that they can never be
taken for replay recordings.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scoring import run as scoring_run
from triage.baseline import corpus

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "results" / "test-usage.json"
STORY, SPLIT = 38, "test"
CAP = 56  # scenario runs for this story (decisions/gate-2b.md; STATED by the orchestrator: 14 + 42)
VARIANCE_RUNS = 3  # further live runs per test scenario
REFERENCE = "reference"
PASSES: tuple[str, ...] = (REFERENCE, *(f"variance-{k}" for k in range(1, VARIANCE_RUNS + 1)))
# STATED by the orchestrator for this story: stop and report when a cumulative count passes its limit.
TRIPWIRES: dict[str, int] = {"output_tokens": 300_000, "input_plus_cache_write_tokens": 2_500_000}
TOKEN_FIELDS = ("api_turns", "input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def pass_dir(name: str) -> Path:
    """The recordings folder of one pass. Only the reference pass writes to recordings/."""
    if name not in PASSES:
        raise ValueError(f"pass must be one of {', '.join(PASSES)}; found {name!r}")
    return ROOT / "recordings" if name == REFERENCE else ROOT / "results" / "variance" / f"run-{name.rsplit('-', 1)[1]}"


def recording_of(name: str, scenario_id: str, prompt_id: str) -> Path:
    return pass_dir(name) / prompt_id / f"{scenario_id}.json"


def empty() -> dict[str, Any]:
    return {"story": STORY, "split": SPLIT, "model": scoring_run.agent_model(),
            "prompt_id": scoring_run.agent_prompt_id(), "cap": CAP, "tripwires": dict(TRIPWIRES), "runs_used": 0,
            "totals": dict.fromkeys(TOKEN_FIELDS, 0), "runs": []}  # fmt: skip


def load(path: Path = LEDGER) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.is_file() else empty()


def save(ledger: dict[str, Any], path: Path = LEDGER) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ledger, indent=2) + "\n")


def _fresh(row: dict[str, Any]) -> int:
    return row["input_tokens"] + row["cache_creation_input_tokens"]


def append(ledger: dict[str, Any], *, name: str, scenario_id: str, outcome: str, recording: str | None,
           tokens: dict[str, int]) -> dict[str, Any]:  # fmt: skip
    """Add one run and bring the totals and the running count up to date."""
    runs = ledger["runs"]
    row = {"run": len(runs) + 1, "pass": name, "scenario_id": scenario_id, "outcome": outcome, "recording": recording,
           **{field: tokens[field] for field in TOKEN_FIELDS}}  # fmt: skip
    row["running"] = {"runs": row["run"], "output_tokens": sum(r["output_tokens"] for r in runs) + row["output_tokens"],
                      "input_plus_cache_write_tokens": sum(_fresh(r) for r in runs) + _fresh(row)}  # fmt: skip
    runs.append(row)
    ledger["runs_used"] = len(runs)
    ledger["totals"] = {field: sum(r[field] for r in runs) for field in TOKEN_FIELDS}
    return row


def _read(name: str, scenario_id: str, prompt_id: str) -> tuple[str, dict[str, int]]:
    """What a recording says about its run: the outcome and the token counts."""
    _, facts = scoring_run.entry_points(pass_dir(name))
    try:
        found = facts(scenario_id, prompt_id)
        words = "model proposal" if found["source"] == "model" else "fallback escalation (unusable model answer)"
        return f"recorded, {words}", {field: found[field] for field in TOKEN_FIELDS}
    except Exception as exc:  # noqa: BLE001  (a paid run with no proposal is still logged, with the file's own counts)
        stored = json.loads(recording_of(name, scenario_id, prompt_id).read_text())
        tokens = {"api_turns": len(stored["turns"]), **{f: stored["usage"][f] for f in TOKEN_FIELDS[1:]}}
        return f"recorded, no proposal ({type(exc).__name__})", tokens


def sync(ledger: dict[str, Any], name: str) -> list[dict[str, Any]]:
    """Log every recording of the pass that is not in the ledger yet, in scenario order."""
    prompt_id = ledger["prompt_id"]
    logged = {row["recording"] for row in ledger["runs"]}
    added = []
    for scenario_id in corpus.scenario_ids(SPLIT):
        path = recording_of(name, scenario_id, prompt_id)
        relative = str(path.relative_to(ROOT))
        if path.is_file() and relative not in logged:
            outcome, tokens = _read(name, scenario_id, prompt_id)
            added.append(append(ledger, name=name, scenario_id=scenario_id, outcome=outcome, recording=relative,
                                tokens=tokens))  # fmt: skip
    return added


def tripped(ledger: dict[str, Any]) -> list[str]:
    """The tripwires passed, and the cap if it is exceeded."""
    totals = ledger["totals"]
    used = {"output_tokens": totals["output_tokens"],
            "input_plus_cache_write_tokens": totals["input_tokens"] + totals["cache_creation_input_tokens"]}  # fmt: skip
    found = [f"{key}: {used[key]} exceeds {limit}" for key, limit in ledger["tripwires"].items() if used[key] > limit]
    if ledger["runs_used"] > ledger["cap"]:
        found.append(f"runs: {ledger['runs_used']} exceeds the cap of {ledger['cap']}")
    return found


def status(ledger: dict[str, Any]) -> str:
    totals = ledger["totals"]
    fresh = totals["input_tokens"] + totals["cache_creation_input_tokens"]
    return (f"runs {ledger['runs_used']} of {ledger['cap']}; output tokens {totals['output_tokens']} of "
            f"{ledger['tripwires']['output_tokens']}; input plus cache-write tokens {fresh} of "
            f"{ledger['tripwires']['input_plus_cache_write_tokens']}")  # fmt: skip


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scoring.usage", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("sync", help="log the new recordings of one pass")
    one.add_argument("name", choices=PASSES)
    lost = commands.add_parser("failed", help="log a run that left no recording")
    lost.add_argument("name", choices=PASSES)
    lost.add_argument("scenario_id", choices=corpus.scenario_ids(SPLIT))
    lost.add_argument("reason")
    commands.add_parser("status")
    args = parser.parse_args(argv)
    ledger = load()
    if args.command == "sync":
        for row in sync(ledger, args.name):
            print(f"run {row['run']}: {row['pass']} {row['scenario_id']}: {row['outcome']}; "
                  f"{row['api_turns']} turns, output {row['output_tokens']}")  # fmt: skip
        save(ledger)
    elif args.command == "failed":
        append(ledger, name=args.name, scenario_id=args.scenario_id, recording=None,
               outcome=f"no recording: {args.reason} (token counts unknown, logged as 0)",
               tokens=dict.fromkeys(TOKEN_FIELDS, 0))  # fmt: skip
        save(ledger)
    print(status(ledger))
    problems = tripped(ledger)
    for problem in problems:
        print(f"STOP: {problem}", file=sys.stderr)
    return 3 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
