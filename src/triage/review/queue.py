"""The decision queue: a proposal with its evidence, as a billing specialist sees it, and the decision they record.

A queue item is a `schema.TriageProposal`, its SHA-256, the tool calls of the run it came from and where it came
from (`origin`). Items are read from the agent's replay and never from a live call: `triage.agent.output.replay_run`
and `loop.replay` answer from `recordings/` whatever TRIAGE_MODE says, and nothing here can record.

The queue keeps no state of its own. A proposal is pending until the audit log holds a decision carrying its hash.

Money is copied, never worked out (invariant 1): the amount shown is the proposal's own field as text. Patients
appear as the IDs the tools returned (invariant 4); nothing here reads a file that holds a name.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from triage.agent import loop, output
from triage.review import audit
from triage.schema import AuditEntry, HumanDecision, ToolCallRecord, TriageProposal

# Where a proposal came from. A bare TriageProposal cannot say (decisions/31.md), so the queue carries it beside.
#   model      the model's own answer, valid as it stood (it may itself abstain)
#   fallback   the model was asked for a proposal and gave nothing usable; code built an escalation
#   plain_run  the recording was made without the proposal format (story #30), so no proposal was ever asked for;
#              code built an escalation
#   unknown    a proposal handed over with no run behind it
Origin = Literal["model", "fallback", "plain_run", "unknown"]
ORIGIN_TEXT: dict[str, str] = {
    "model": "the model's own proposal",
    "fallback": "NOT A MODEL PROPOSAL. The model gave no usable answer; code escalated the run",
    "plain_run": "NOT A MODEL PROPOSAL. This recording never asked for a proposal (a plain run); code escalated it",
    "unknown": "not recorded (a proposal with no run behind it; it may be a model answer or a code escalation)",
}
PLAIN_RUN_PROBLEM = "the run was recorded without the proposal format, so its answer is free text by design"
DECISIONS = ("accept", "override", "escalate")
_REVIEWER_PREFIX = "REV-"


class AlreadyDecided(ValueError):
    """The audit log already holds a decision on this proposal."""


class QueueItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal: TriageProposal
    proposal_sha256: str
    origin: Origin = "unknown"
    problem: str | None = None  # for a fallback or a plain run: why there is no model proposal
    prompt_id: str | None = None
    tool_calls: tuple[ToolCallRecord, ...] = ()  # the whole trajectory of the run, cited or not
    model_text: str | None = None  # the model's last text when it was not a proposal, for the human to read


# ---------------------------------------------------------------- from replay to an item


def item_from_proposal(proposal: TriageProposal, tool_calls: Sequence[ToolCallRecord] = ()) -> QueueItem:
    """An item for a proposal with no run behind it. Its origin is unknown: the words of a proposal prove nothing."""
    return QueueItem(proposal=proposal, proposal_sha256=audit.sha256_of(proposal), tool_calls=tuple(tool_calls))


def replay_recorded(scenario_id: str, prompt_id: str, *, recordings_dir: Path = loop.RECORDINGS_DIR,
                    prompts_dir: Path = loop.PROMPTS_DIR) -> tuple[loop.AgentRun, bool]:  # fmt: skip
    """The recorded run and whether it was recorded with the proposal format. Never calls a model.

    A recording does not say which kind it is, and the format is part of every request, so a plain recording
    fails a structured replay on its first request and the reverse. The structured replay is tried first; only
    when it does not match is the plain one tried, and when neither matches the first error is the one raised.
    Raises `loop.MissingRecording` or `loop.ReplayMismatch`.
    """
    try:
        return output.replay_run(scenario_id, prompt_id, recordings_dir=recordings_dir, prompts_dir=prompts_dir), True
    except loop.ReplayMismatch as structured_error:
        try:
            return loop.replay(scenario_id, prompt_id, recordings_dir=recordings_dir, prompts_dir=prompts_dir), False
        except loop.ReplayMismatch:
            raise structured_error from None


def item_from_run(run: loop.AgentRun, structured: bool = True) -> QueueItem:
    """The run's proposal as a queue item. Raises `output.NoProposal` when the run gives none."""
    result = output.parse(run)
    origin: Origin = result.source if structured else "plain_run"
    problem = result.problem if structured else PLAIN_RUN_PROBLEM
    return QueueItem(proposal=result.proposal, proposal_sha256=audit.sha256_of(result.proposal), origin=origin,
                     problem=problem, prompt_id=run.prompt_id, tool_calls=run.tool_calls,
                     model_text=None if origin == "model" else run.final_text)  # fmt: skip


def load_item(scenario_id: str, prompt_id: str, *, recordings_dir: Path = loop.RECORDINGS_DIR,
              prompts_dir: Path = loop.PROMPTS_DIR) -> QueueItem:  # fmt: skip
    run, structured = replay_recorded(scenario_id, prompt_id, recordings_dir=recordings_dir, prompts_dir=prompts_dir)
    return item_from_run(run, structured)


def recorded_scenarios(prompt_id: str, recordings_dir: Path = loop.RECORDINGS_DIR) -> list[str]:
    """Scenario IDs that have a recording file for this prompt, in order. File names only; nothing is replayed."""
    loop.recording_path("S-000", prompt_id, recordings_dir)  # checks the prompt ID's shape before it is a path
    return sorted(path.stem for path in recordings_dir.joinpath(prompt_id).glob("S-[0-9][0-9][0-9].json"))


# ---------------------------------------------------------------- deciding


def decision_for(item: QueueItem, entries: Sequence[AuditEntry]) -> AuditEntry | None:
    """The logged decision on exactly this proposal, if there is one."""
    for entry in entries:
        if entry.decision.proposal_sha256 == item.proposal_sha256:
            return entry
    return None


def _check_reviewer(reviewer_id: str) -> None:
    """A synthetic ID such as REV-01. A name or an address is refused, so none reaches the log."""
    text = reviewer_id if isinstance(reviewer_id, str) else ""
    rest = text.removeprefix(_REVIEWER_PREFIX)
    if rest == text or not rest.isascii() or not rest.isalnum() or rest != rest.upper():
        raise ValueError(f"reviewer must be a synthetic ID like REV-01, got {reviewer_id!r}")


def decide(item: QueueItem, decision: str, reviewer_id: str, log_path: Path, *, route: str | None = None,
           reason: str | None = None, decided_at: datetime | None = None) -> AuditEntry:  # fmt: skip
    """Record a human's decision on one proposal. Raises `ValueError` (nothing written) when it is not a valid one."""
    _check_reviewer(reviewer_id)
    reason = reason.strip() if reason else None
    if decision == "override" and route == item.proposal.route:
        raise ValueError(f"the proposal already routes to {route}; to agree with it, accept it")
    made = HumanDecision.model_validate({
        "scenario_id": item.proposal.scenario_id, "proposal_sha256": item.proposal_sha256, "decision": decision,
        "route": route, "reason": reason, "reviewer_id": reviewer_id, "decided_at": decided_at or datetime.now(UTC),
    })  # fmt: skip
    earlier = decision_for(item, audit.read(log_path))
    if earlier is not None:
        raise AlreadyDecided(f"{made.scenario_id}: this proposal was already decided (entry {earlier.seq}, "
                             f"{earlier.decision.decision} by {earlier.decision.reviewer_id})")  # fmt: skip
    return audit.append(log_path, made)


# ---------------------------------------------------------------- what the human is shown


def _walk(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for inner in value.values():
            yield from _walk(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _walk(inner)


def patient_ids(tool_calls: Sequence[ToolCallRecord]) -> list[str]:
    """Patient IDs as the tools returned them. The tools return no names (docs/TOOLS.md), so none can appear."""
    found: set[str] = set()
    for call in tool_calls:
        for node in _walk(call.output):
            patient = node.get("patient")
            for value in (node.get("patient_id"), patient.get("id") if isinstance(patient, dict) else None):
                if isinstance(value, str):
                    found.add(value)
    return sorted(found)


def _yes(flag: bool) -> str:
    return "yes" if flag else "no"


def _compact(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True)


def _evidence_lines(item: QueueItem) -> list[str]:
    """One line per cited tool call, in the order first cited: the call and exactly what it returned."""
    by_id = {call.tool_call_id: call for call in item.tool_calls}
    lines = []
    for call_id in dict.fromkeys(claim.tool_call_id for claim in item.proposal.claims):
        call = by_id.get(call_id)
        if call is None:
            lines.append(f"  {call_id}: not among the tool calls of this run")
        else:
            failed = " (the tool returned an error)" if call.is_error else ""
            lines.append(f"  {call_id} {call.tool} {_compact(call.input)}{failed} -> {_compact(call.output)}")
    return lines


def status_text(entry: AuditEntry | None) -> str:
    if entry is None:
        return "pending"
    made = entry.decision
    route = f" to {made.route}" if made.route else ""
    return f"{made.decision}{route} by {made.reviewer_id} at {made.decided_at.isoformat()} (entry {entry.seq})"


def render(item: QueueItem, entry: AuditEntry | None = None) -> str:
    """The proposal and its evidence as text. Every amount and ID is copied from the proposal or a tool result."""
    p = item.proposal
    patients = ", ".join(patient_ids(item.tool_calls)) or "not in this run's tool results"
    lines = [
        f"Scenario {p.scenario_id}" + (f" (prompt {item.prompt_id})" if item.prompt_id else ""),
        f"Origin: {ORIGIN_TEXT[item.origin]}",
    ]
    if item.problem:
        lines.append(f"Origin detail: {item.problem.splitlines()[0]}")
    proposed = (f"Proposed: root cause {p.root_cause}; route {p.route}; denial {_yes(p.is_denial)}; "
                f"confidence {p.confidence}; abstains {_yes(p.abstain)}")  # fmt: skip
    lines += [
        f"Patient: {patients}",
        proposed,
        f"Dollars at stake: {p.dollars_at_stake}",
        f"Rationale: {p.rationale}",
        "Claims:",
        *[f"  [{claim.tool_call_id}] {claim.statement}" for claim in p.claims],
        "Evidence (the tool results the claims cite):",
        *_evidence_lines(item),
    ]
    if item.tool_calls:
        lines.append("Tool calls of the run: " + ", ".join(f"{c.tool_call_id} {c.tool}" for c in item.tool_calls))
    if item.model_text:
        lines += ["What the model wrote (not a proposal):", *[f"  | {ln}" for ln in item.model_text.splitlines()]]
    lines += [f"Proposal sha256: {item.proposal_sha256}", f"Decision: {status_text(entry)}"]
    return "\n".join(lines)


def summary(item: QueueItem, entry: AuditEntry | None = None) -> str:
    """One line for the list."""
    p = item.proposal
    return f"{p.scenario_id}  {item.origin:<9}  {p.root_cause} -> {p.route}  at stake {p.dollars_at_stake}  " \
           f"[{status_text(entry)}]"  # fmt: skip
