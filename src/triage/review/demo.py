"""`triage demo` and `triage trace` (`make demo`, `make traces`): replay only, synthetic data, no key, no network.

The demo walks the recorded runs of one prompt: it shows each proposal with its evidence, records a *scripted*
decision per proposal in a throwaway log, verifies the chain, then changes one entry in a copy and shows the
verification fail. The scripted decisions stand in for a billing specialist so the demo runs unattended; they are
written under a temp folder that is removed at the end, never to the real audit log. The clock is fixed so the
output is the same on every run.

The trace prints each recorded run as one line of JSON: the tool calls, the model's last text and the proposal.

A scenario with no recording is never skipped quietly: asked for by ID it is an error, and when the recorded set is
smaller than the corpus the count of scenarios without a recording is printed. Nothing here can call a model.
"""

from __future__ import annotations

import itertools
import json
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from triage.agent import loop, output
from triage.review import audit, queue

DEMO_REVIEWER = "REV-DEMO"
DEMO_TIME = datetime(2026, 1, 1, tzinfo=UTC)
DEMO_REASON = "Demo decision by a script, standing in for a billing specialist."
CORPUS_DIR = loop.ROOT.joinpath("data", "x12")  # joinpath, not `/`: this package holds no arithmetic operator
_SCRIPT = ("accept", "override", "escalate")

Replayed = tuple[loop.AgentRun, bool]


def corpus_scenarios(corpus_dir: Path = CORPUS_DIR) -> list[str]:
    """Scenario IDs of the generated corpus, from its folder names. No file is read."""
    return sorted(path.name for path in corpus_dir.glob("S-[0-9][0-9][0-9]") if path.is_dir())


def replay_all(prompt_id: str, scenario_ids: Sequence[str], recordings_dir: Path,
               prompts_dir: Path) -> tuple[list[Replayed], list[str]]:  # fmt: skip
    """The recorded runs to show, and one message per run that could not be replayed.

    With no IDs given, every scenario that has a recording file for the prompt. No recording at all is an error.
    """
    wanted = list(scenario_ids) or queue.recorded_scenarios(prompt_id, recordings_dir)
    if not wanted:
        nothing = (f"no recording for prompt {prompt_id} under {recordings_dir.name}/{prompt_id}; "
                   "replay never calls a model, so there is nothing to show")  # fmt: skip
        return [], [nothing]
    runs: list[Replayed] = []
    errors: list[str] = []
    for scenario_id in wanted:
        try:
            runs.append(queue.replay_recorded(scenario_id, prompt_id, recordings_dir=recordings_dir,
                                              prompts_dir=prompts_dir))  # fmt: skip
        except (loop.LoopError, ValueError, FileNotFoundError) as exc:
            errors.append(f"{scenario_id}: {exc}")
    return runs, errors


def coverage_line(prompt_id: str, recordings_dir: Path, corpus_dir: Path = CORPUS_DIR) -> str | None:
    """How many corpus scenarios have no recording for the prompt, or None when every one has."""
    corpus = corpus_scenarios(corpus_dir)
    recorded = set(queue.recorded_scenarios(prompt_id, recordings_dir))
    without = [scenario_id for scenario_id in corpus if scenario_id not in recorded]
    if not without:
        return None
    return (f"{len(without)} of {len(corpus)} scenarios have no recording for prompt {prompt_id} "
            "and are not shown; replay never calls a model.")  # fmt: skip


def _fail(errors: Sequence[str], command: str) -> int:
    for error in errors:
        print(f"triage {command}: {error}", file=sys.stderr)
    return 1


# ---------------------------------------------------------------- trace


def traced(run: loop.AgentRun, structured: bool) -> dict[str, object]:
    """One run as a JSON value: the trajectory, the model's last text and the proposal the queue would show."""
    record: dict[str, object] = {
        "scenario_id": run.scenario_id, "prompt_id": run.prompt_id, "model": run.model,
        "recording_key": run.recording_key, "stop_reason": run.stop_reason, "completed": run.completed,
        "tool_calls": [call.model_dump(mode="json") for call in run.tool_calls], "final_text": run.final_text,
        "usage": run.usage.model_dump(mode="json"),
    }  # fmt: skip
    try:
        item = queue.item_from_run(run, structured)
    except output.NoProposal as exc:
        return record | {"origin": None, "problem": str(exc), "proposal": None, "proposal_sha256": None}
    return record | {"origin": item.origin, "problem": item.problem,
                     "proposal": item.proposal.model_dump(mode="json"), "proposal_sha256": item.proposal_sha256}  # fmt: skip


def trace(prompt_id: str, scenario_ids: Sequence[str] = (), *, recordings_dir: Path = loop.RECORDINGS_DIR,
          prompts_dir: Path = loop.PROMPTS_DIR) -> int:  # fmt: skip
    runs, errors = replay_all(prompt_id, scenario_ids, recordings_dir, prompts_dir)
    if errors:
        return _fail(errors, "trace")
    for run, structured in runs:
        print(json.dumps(traced(run, structured), sort_keys=True))
    return 0


# ---------------------------------------------------------------- demo


def _scripted_decision(item: queue.QueueItem, kind: str, log: Path) -> str:
    """Record one scripted decision in the throwaway log and say what it was."""
    route = None
    if kind == "override":
        route = "investigate" if item.proposal.route != "investigate" else "appeal"
    entry = queue.decide(item, kind, DEMO_REVIEWER, log, route=route, reason=DEMO_REASON if route else None,
                         decided_at=DEMO_TIME)  # fmt: skip
    return f"Scripted decision on {item.proposal.scenario_id}: {queue.status_text(entry)}"


def _tampered_copy(log: Path) -> Path:
    """A copy of the log in which the first decision has another reviewer. The log itself is left alone."""
    lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
    first = json.loads(lines[0])
    first["decision"]["reviewer_id"] = "REV-OTHER"
    copy = log.with_name("copy-with-one-entry-changed.jsonl")
    copy.write_text(json.dumps(first, sort_keys=True, separators=(",", ":")) + "\n" + "".join(lines[1:]),
                    encoding="utf-8")  # fmt: skip
    return copy


def _show_the_chain(log: Path) -> int:
    intact = audit.verify(log)
    if not intact.ok:
        return _fail(intact.problems, "demo")
    print(f"Audit log verified: {intact.entries} entries, chain intact, head {intact.head}")
    for entry in audit.read(log):
        print(f"  {entry.seq}  {entry.decision.scenario_id}  {entry.decision.decision}  {entry.entry_sha256}")
    changed = audit.verify(_tampered_copy(log))
    if changed.ok:
        return _fail(["a changed entry went unnoticed"], "demo")
    print("Tampered copy (the reviewer of entry 1 changed): the check fails, as it must:")
    for problem in changed.problems:
        print(f"  {problem}")
    return 0


def demo(prompt_id: str, scenario_ids: Sequence[str] = (), *, recordings_dir: Path = loop.RECORDINGS_DIR,
         prompts_dir: Path = loop.PROMPTS_DIR) -> int:  # fmt: skip
    runs, errors = replay_all(prompt_id, scenario_ids, recordings_dir, prompts_dir)
    items: list[queue.QueueItem] = []
    for run, structured in runs:
        try:
            items.append(queue.item_from_run(run, structured))
        except output.NoProposal as exc:
            errors.append(f"{run.scenario_id}: {exc}")
    if errors:
        return _fail(errors, "demo")
    print(f"Denials triage demo. Replay only: no model is called. Synthetic data. Prompt {prompt_id}.")
    print(coverage_line(prompt_id, recordings_dir) or "Every corpus scenario has a recording for this prompt.")
    print("Decisions below are scripted, in a throwaway log; a real review uses `triage review`.")
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder).joinpath("audit.jsonl")
        for item, kind in zip(items, itertools.cycle(_SCRIPT), strict=False):
            print()
            print(queue.render(item))
            print(_scripted_decision(item, kind, log))
        print()
        return _show_the_chain(log)
