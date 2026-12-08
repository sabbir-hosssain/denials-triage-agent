"""Story #33 (E4.5): the human decision queue and the hash-chained audit log (docs/SPEC.md §9).

No test calls a model: proposals are built as `schema.TriageProposal` objects or replayed from a recording made by
a scripted model in a temp folder. Every amount comes from `compute_dollars_at_stake` (invariant 1). Every log is
written under `tmp_path`. Nothing pins a hash value, a wording, a count of recordings or a default prompt.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_output import PROMPT_ID, PROMPT_TEXT, SCENARIO, Scripted, answer, script, tool_dollars, tool_use

from triage import cli
from triage.agent import loop, output
from triage.review import audit, commands, demo, queue
from triage.schema import AuditEntry, HumanDecision, ToolCallRecord, TriageProposal
from triage.tools import run_tool

ROOT = Path(__file__).resolve().parents[2]
REVIEW_DIR = ROOT / "src" / "triage" / "review"
AGENT_DIR = ROOT / "src" / "triage" / "agent"
REVIEW_SOURCES = sorted(REVIEW_DIR.rglob("*.py"))
AGENT_SOURCES = sorted(AGENT_DIR.rglob("*.py"))
ZEROS = "0" * 64
REVIEWER = "REV-01"
WHEN = datetime(2026, 12, 8, 15, 30, tzinfo=UTC)


# ---------------------------------------------------------------- helpers


def proposal(**changes: Any) -> TriageProposal:
    return TriageProposal.model_validate(answer(**changes))


def abstention(rationale: str = "The evidence does not settle the root cause.") -> TriageProposal:
    return proposal(root_cause="abstain", route="escalate", abstain=True, is_denial=False, confidence="low",
                    rationale=rationale)  # fmt: skip


def evidence() -> tuple[ToolCallRecord, ...]:
    """The two tool calls the proposal of `answer()` cites, run for real."""
    return (run_tool("get_remit_claim", {"scenario_id": SCENARIO}, 1),
            run_tool("compute_dollars_at_stake", {"scenario_id": SCENARIO}, 2))  # fmt: skip


def decision(n: int = 1, kind: str = "accept", **fields: Any) -> HumanDecision:
    base = {"scenario_id": f"S-{n:03d}", "proposal_sha256": f"{n:064x}", "decision": kind, "reviewer_id": REVIEWER,
            "decided_at": WHEN}  # fmt: skip
    return HumanDecision.model_validate(base | fields)


def expected_hash(prev: str, d: HumanDecision) -> str:
    """The rule of schema.AuditEntry, worked out here without the code under test."""
    text = json.dumps(d.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256((prev + text).encode("utf-8")).hexdigest()


@pytest.fixture
def log(tmp_path: Path) -> Path:
    return tmp_path / "audit" / "decisions.jsonl"


@pytest.fixture
def three(log: Path) -> Path:
    """A log of three decisions: accept, override, escalate."""
    audit.append(log, decision(1))
    audit.append(log, decision(2, "override", route="appeal", reason="The payer's rule allows an appeal here."))
    audit.append(log, decision(3, "escalate"))
    return log


@pytest.fixture
def dirs(tmp_path: Path) -> dict[str, Path]:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / f"{PROMPT_ID}.md").write_text(PROMPT_TEXT)
    return {"prompts_dir": prompts, "recordings_dir": tmp_path / "recordings"}


@pytest.fixture
def record(dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch):
    """Record a run from a scripted model (structured unless `plain`); the mode is back to replay afterwards."""

    def go(responses: list[dict[str, Any]], plain: bool = False) -> loop.AgentRun:
        monkeypatch.setenv("TRIAGE_MODE", "live")
        make = loop.record if plain else output.record_run
        run = make(SCENARIO, PROMPT_ID, send=Scripted(responses), **dirs)
        monkeypatch.setenv("TRIAGE_MODE", "replay")
        return run

    return go


def args_for(dirs: dict[str, Path], log: Path | None = None) -> list[str]:
    found = ["--prompt", PROMPT_ID, "--prompts-dir", str(dirs["prompts_dir"]),
             "--recordings-dir", str(dirs["recordings_dir"])]  # fmt: skip
    return found + (["--log", str(log)] if log is not None else [])


def names() -> list[str]:
    """Every synthetic person's name in the universe, whole and in parts."""
    patients = yaml.safe_load((ROOT / "data" / "universe" / "patients.yaml").read_text())["patients"]
    people = [p["name"] for p in patients]
    parts = {part for name in people for part in name.replace("-", " ").split() if len(part) >= 4}
    return sorted(n.lower() for n in {*people, *parts})


# ---------------------------------------------------------------- the chain


def test_the_first_entry_starts_the_chain_from_64_zeros(log: Path) -> None:
    entry = audit.append(log, decision(1))
    assert isinstance(entry, AuditEntry)
    assert entry.seq == 1 and entry.prev_sha256 == ZEROS


def test_an_entry_hash_is_sha256_of_the_previous_hash_and_the_canonical_decision(three: Path) -> None:
    prev = ZEROS
    for entry in audit.read(three):
        assert entry.prev_sha256 == prev
        assert entry.entry_sha256 == expected_hash(prev, entry.decision)
        prev = entry.entry_sha256


def test_entries_are_numbered_from_one_in_the_order_they_were_made(three: Path) -> None:
    entries = audit.read(three)
    assert [e.seq for e in entries] == [1, 2, 3]
    assert [e.decision.decision for e in entries] == ["accept", "override", "escalate"]


def test_what_is_read_back_is_what_was_decided(log: Path) -> None:
    made = [decision(1), decision(2, "override", route="write_off", reason="Past the appeal window: é, ü."),
            decision(3, "escalate", reason="Needs the supervisor.")]  # fmt: skip
    for d in made:
        audit.append(log, d)
    assert [e.decision for e in audit.read(log)] == made


def test_appending_never_changes_what_is_already_in_the_log(log: Path) -> None:
    audit.append(log, decision(1))
    before = log.read_bytes()
    audit.append(log, decision(2, "escalate"))
    assert log.read_bytes().startswith(before) and len(log.read_bytes()) > len(before)


def test_an_intact_log_verifies_and_reports_its_length_and_head(three: Path) -> None:
    result = audit.verify(three)
    assert result.ok and not result.problems
    assert result.entries == 3
    assert result.head == audit.read(three)[-1].entry_sha256


def test_a_log_that_does_not_exist_reads_as_empty_and_does_not_verify(log: Path) -> None:
    assert audit.read(log) == ()
    result = audit.verify(log)
    assert not result.ok and result.entries == 0 and result.problems


def test_reading_and_verifying_write_nothing(three: Path, log: Path) -> None:
    before = three.read_bytes()
    audit.read(three)
    audit.verify(three)
    audit.verify(three.parent / "absent.jsonl")
    assert three.read_bytes() == before
    assert sorted(p.name for p in three.parent.iterdir()) == [three.name]


# ---------------------------------------------------------------- tampering


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines(keepends=True)


def _edit(line: str, change: dict[str, Any], rehash: bool = False) -> str:
    """Line with decision fields replaced; with `rehash`, its own hash is made right again."""
    entry = json.loads(line)
    entry["decision"] |= change
    if rehash:
        d = HumanDecision.model_validate(entry["decision"])
        entry["entry_sha256"] = expected_hash(entry["prev_sha256"], d)
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"


def _change_decision(lines: list[str]) -> list[str]:
    return [_edit(lines[0], {"decision": "escalate"}), *lines[1:]]


def _change_reason(lines: list[str]) -> list[str]:
    return [lines[0], _edit(lines[1], {"reason": "Another reason."}), lines[2]]


def _change_route(lines: list[str]) -> list[str]:
    return [lines[0], _edit(lines[1], {"route": "write_off"}), lines[2]]


def _change_reviewer(lines: list[str]) -> list[str]:
    return [*lines[:2], _edit(lines[2], {"reviewer_id": "REV-99"})]


def _change_time(lines: list[str]) -> list[str]:
    return [_edit(lines[0], {"decided_at": "2026-12-09T15:30:00Z"}), *lines[1:]]


def _change_proposal(lines: list[str]) -> list[str]:
    return [_edit(lines[0], {"proposal_sha256": "f" * 64}), *lines[1:]]


def _rehashed_edit(lines: list[str]) -> list[str]:
    return [_edit(lines[0], {"decision": "escalate"}, rehash=True), *lines[1:]]


def _delete_first(lines: list[str]) -> list[str]:
    return lines[1:]


def _delete_middle(lines: list[str]) -> list[str]:
    return [lines[0], lines[2]]


def _swap(lines: list[str]) -> list[str]:
    return [lines[1], lines[0], lines[2]]


def _repeat(lines: list[str]) -> list[str]:
    return [*lines, lines[2]]


def _forged_extra(lines: list[str]) -> list[str]:
    d = decision(9)
    forged = {"seq": 4, "prev_sha256": ZEROS, "decision": d.model_dump(mode="json"),
              "entry_sha256": expected_hash(ZEROS, d)}  # fmt: skip
    return [*lines, json.dumps(forged, sort_keys=True, separators=(",", ":")) + "\n"]


def _renumber(lines: list[str]) -> list[str]:
    entry = json.loads(lines[2]) | {"seq": 7}
    return [*lines[:2], json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n"]


def _garbage(lines: list[str]) -> list[str]:
    return [lines[0], "not json\n", *lines[1:]]


def _blank(lines: list[str]) -> list[str]:
    return [lines[0], "\n", *lines[1:]]


def _cut_mid_line(lines: list[str]) -> list[str]:
    return [*lines[:2], lines[2][: len(lines[2]) // 2]]


def _reformat(lines: list[str]) -> list[str]:
    return [json.dumps(json.loads(lines[0]), indent=1).replace("\n", " ") + "\n", *lines[1:]]


def _extra_field(lines: list[str]) -> list[str]:
    entry = json.loads(lines[0]) | {"note": "added later"}
    return [json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n", *lines[1:]]


def _empty(lines: list[str]) -> list[str]:
    return []


TAMPERINGS = [_change_decision, _change_reason, _change_route, _change_reviewer, _change_time, _change_proposal,
              _rehashed_edit, _delete_first, _delete_middle, _swap, _repeat, _forged_extra, _renumber, _garbage,
              _blank, _cut_mid_line, _reformat, _extra_field]  # fmt: skip


@pytest.mark.parametrize("tamper", TAMPERINGS, ids=lambda f: f.__name__.strip("_"))
def test_verify_detects_tampering(tamper: Any, three: Path) -> None:
    assert audit.verify(three).ok
    three.write_text("".join(tamper(_lines(three))), encoding="utf-8")
    result = audit.verify(three)
    assert not result.ok
    assert result.problems and all(isinstance(p, str) and p for p in result.problems)


def test_verify_says_which_entry_broke(three: Path) -> None:
    three.write_text("".join(_change_reason(_lines(three))), encoding="utf-8")
    assert any(re.search(r"\b2\b", problem) for problem in audit.verify(three).problems)


@pytest.mark.parametrize("tamper", [_empty, lambda lines: lines[:2], lambda lines: lines[:1]],
                         ids=["emptied", "last-entry-cut", "last-two-cut"])  # fmt: skip
def test_a_log_cut_at_the_end_is_caught_against_a_head_noted_earlier(tamper: Any, three: Path) -> None:
    """A chain cannot show by itself that its tail was removed: the check needs the head someone kept."""
    head = audit.verify(three).head
    assert audit.verify(three, expect_head=head).ok
    three.write_text("".join(tamper(_lines(three))), encoding="utf-8")
    assert not audit.verify(three, expect_head=head).ok


def test_a_rewritten_last_entry_is_caught_against_a_head_noted_earlier(three: Path) -> None:
    head = audit.verify(three).head
    lines = _lines(three)
    three.write_text("".join([*lines[:2], _edit(lines[2], {"decision": "accept"}, rehash=True)]), encoding="utf-8")
    assert not audit.verify(three, expect_head=head).ok


def test_nothing_is_appended_to_a_log_that_does_not_verify(three: Path) -> None:
    three.write_text("".join(_change_reason(_lines(three))), encoding="utf-8")
    before = three.read_bytes()
    with pytest.raises(audit.AuditError):
        audit.append(three, decision(4))
    assert three.read_bytes() == before


def test_the_log_holds_audit_entries_of_human_decisions_and_nothing_else(three: Path) -> None:
    for line in _lines(three):
        entry = json.loads(line)
        assert set(entry) == set(AuditEntry.model_fields)
        assert set(entry["decision"]) == set(HumanDecision.model_fields)
        AuditEntry.model_validate(entry)
    text = three.read_text()
    assert "rationale" not in text and "tool_call_id" not in text  # no proposal, no trajectory: only its hash


# ---------------------------------------------------------------- queue items


def test_a_proposal_hash_is_sha256_of_its_canonical_json_and_follows_every_field() -> None:
    p = proposal()
    text = json.dumps(p.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    item = queue.item_from_proposal(p)
    assert item.proposal_sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()
    others = [proposal(route="correct_and_resubmit"), proposal(confidence="low"), proposal(rationale="Other words."),
              proposal(claims=[{"statement": "The remit claim was read.", "tool_call_id": "tc-001"}])]  # fmt: skip
    hashes = {queue.item_from_proposal(other).proposal_sha256 for other in others}
    assert len(hashes) == len(others) and item.proposal_sha256 not in hashes


def test_the_item_keeps_the_proposal_and_its_amount_untouched() -> None:
    p = proposal()
    item = queue.item_from_proposal(p, evidence())
    assert item.proposal == p
    assert str(item.proposal.dollars_at_stake) == tool_dollars()


def test_a_replayed_model_proposal_is_marked_as_the_models(record: Any, dirs: dict[str, Path]) -> None:
    record(script(json.dumps(answer())))
    item = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    assert item.origin == "model" and item.problem is None
    assert item.proposal == output.replay_proposal(SCENARIO, PROMPT_ID, **dirs)
    assert [c.tool for c in item.tool_calls] == ["get_remit_claim", "compute_dollars_at_stake"]


def test_a_replayed_run_with_no_usable_answer_is_marked_as_a_fallback_with_its_problem(
    record: Any, dirs: dict[str, Path]
) -> None:
    record(script("I think this is a bundling denial."))
    item = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    assert item.origin == "fallback" and item.problem
    assert item.proposal.abstain and item.proposal.route == "escalate"
    assert item.model_text == "I think this is a bundling denial."


def test_a_models_own_abstention_is_not_marked_as_a_fallback(record: Any, dirs: dict[str, Path]) -> None:
    record(script(json.dumps(abstention().model_dump(mode="json"))))
    item = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    assert item.origin == "model" and item.proposal.abstain


def test_a_recording_made_without_the_proposal_format_is_marked_as_a_plain_run(
    record: Any, dirs: dict[str, Path]
) -> None:
    record(script("Looks like a denial; see tc-001."), plain=True)
    item = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    assert item.origin == "plain_run"
    assert item.proposal.abstain and item.proposal.route == "escalate"
    assert str(item.proposal.dollars_at_stake) == tool_dollars()


def test_a_bare_proposal_has_an_unknown_origin_whatever_its_words() -> None:
    fallback_words = abstention("No usable proposal: the final answer was not a JSON object. Escalated by hand.")
    assert queue.item_from_proposal(fallback_words).origin == "unknown"
    assert queue.item_from_proposal(proposal()).origin == "unknown"


def test_a_missing_recording_is_an_error_not_an_empty_queue(record: Any, dirs: dict[str, Path]) -> None:
    record(script(json.dumps(answer())))
    with pytest.raises(loop.MissingRecording):
        queue.load_item("S-004", PROMPT_ID, **dirs)


def test_a_stale_recording_is_an_error(record: Any, dirs: dict[str, Path]) -> None:
    record(script(json.dumps(answer())))
    path = loop.recording_path(SCENARIO, PROMPT_ID, dirs["recordings_dir"])
    stored = json.loads(path.read_text())
    stored["turns"][1]["request_sha256"] = "0" * 64
    path.write_text(json.dumps(stored))
    with pytest.raises(loop.ReplayMismatch):
        queue.load_item(SCENARIO, PROMPT_ID, **dirs)


def test_a_run_with_no_answer_and_no_amount_gives_no_item(record: Any, dirs: dict[str, Path]) -> None:
    calls = [tool_use("toolu_a", "get_remit_claim", {"scenario_id": SCENARIO})]
    record(script("no json", first_calls=calls))
    with pytest.raises(output.NoProposal):
        queue.load_item(SCENARIO, PROMPT_ID, **dirs)


def test_the_queue_never_calls_a_model_even_in_live_mode(
    record: Any, dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the review queue asked for a live transport")

    record(script(json.dumps(answer())))
    monkeypatch.setenv("TRIAGE_MODE", "live")
    monkeypatch.setattr(loop, "live_transport", never)
    monkeypatch.setattr(loop, "record", never)
    before = sorted(p.read_bytes() for p in dirs["recordings_dir"].rglob("*.json"))
    assert queue.load_item(SCENARIO, PROMPT_ID, **dirs).origin == "model"
    assert sorted(p.read_bytes() for p in dirs["recordings_dir"].rglob("*.json")) == before


# ---------------------------------------------------------------- what the human is shown


def test_the_proposal_is_shown_with_its_claims_and_the_tool_results_they_cite() -> None:
    p = proposal()
    calls = evidence()
    text = queue.render(queue.item_from_proposal(p, calls))
    assert SCENARIO in text and p.root_cause in text and p.route in text and p.confidence in text
    assert p.rationale in text
    for claim in p.claims:
        assert claim.statement in text and claim.tool_call_id in text
    for call in calls:
        assert call.tool in text
    assert calls[0].output["payer_claim_ref"] in text  # the cited result itself, not only its name


def test_the_amount_shown_is_the_tools_string(record: Any, dirs: dict[str, Path]) -> None:
    record(script(json.dumps(answer())))
    text = queue.render(queue.load_item(SCENARIO, PROMPT_ID, **dirs))
    assert re.search(rf"(?<![0-9.]){re.escape(tool_dollars())}(?![0-9])", text)


def test_a_claim_that_cites_a_call_the_run_did_not_make_is_shown_as_such() -> None:
    p = proposal(claims=[{"statement": "Something was read.", "tool_call_id": "tc-009"}])
    shown = queue.render(queue.item_from_proposal(p, evidence()))
    cited = queue.render(queue.item_from_proposal(proposal(), evidence()))
    line = next(ln for ln in shown.splitlines() if "tc-009" in ln and "Something" not in ln)
    assert line not in cited and "not" in line.lower()


def test_the_patient_appears_as_an_id(record: Any, dirs: dict[str, Path]) -> None:
    record(script(json.dumps(answer())))
    item = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    patient_id = item.tool_calls[0].output["patient_id"]
    assert patient_id.startswith("PT-") and patient_id in queue.render(item)


def test_a_fallback_a_plain_run_a_model_abstention_and_an_unknown_origin_are_each_shown_differently(
    record: Any, dirs: dict[str, Path]
) -> None:
    def origin_lines(item: queue.QueueItem) -> str:
        return "\n".join(ln for ln in queue.render(item).splitlines() if ln.lower().startswith("origin"))

    record(script("free text"))
    fallback = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    record(script(json.dumps(abstention().model_dump(mode="json"))))
    abstained = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    record(script("free text"), plain=True)
    plain = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    unknown = queue.item_from_proposal(abstention())
    shown = [origin_lines(item) for item in (fallback, abstained, plain, unknown)]
    assert all(shown) and len(set(shown)) == 4
    assert fallback.problem.split(":")[0] in queue.render(fallback)
    assert "free text" in queue.render(fallback)  # what the model did say is there for the human to read


def test_nothing_shown_to_the_reviewer_carries_a_persons_name() -> None:
    people = names()
    assert len(people) > 30
    shown = 0
    for path in sorted((ROOT / "recordings").glob("*/S-*.json")):
        try:
            item = queue.load_item(path.stem, path.parent.name)
        except loop.LoopError:
            continue
        text = queue.render(item).lower()
        assert not [name for name in people if name in text], path
        shown += 1
    scripted = queue.render(queue.item_from_proposal(proposal(), evidence())).lower()
    assert not [name for name in people if name in scripted]
    assert shown or not list((ROOT / "recordings").glob("*/S-*.json"))


# ---------------------------------------------------------------- deciding


def test_accept_writes_one_entry_tied_to_the_proposal(log: Path) -> None:
    item = queue.item_from_proposal(proposal())
    entry = queue.decide(item, "accept", REVIEWER, log)
    assert audit.read(log) == (entry,)
    d = entry.decision
    assert (d.decision, d.route, d.scenario_id, d.reviewer_id) == ("accept", None, SCENARIO, REVIEWER)
    assert d.proposal_sha256 == item.proposal_sha256


def test_override_records_the_humans_route_and_reason(log: Path) -> None:
    item = queue.item_from_proposal(proposal())
    entry = queue.decide(item, "override", REVIEWER, log, route="correct_and_resubmit", reason="Modifier was wrong.")
    assert entry.decision.decision == "override"
    assert entry.decision.route == "correct_and_resubmit" and entry.decision.reason == "Modifier was wrong."


def test_escalate_writes_an_escalation(log: Path) -> None:
    entry = queue.decide(queue.item_from_proposal(proposal()), "escalate", REVIEWER, log)
    assert entry.decision.decision == "escalate" and entry.decision.route is None


@pytest.mark.parametrize("fields", [{}, {"route": "appeal"}, {"reason": "Because."}, {"route": "appeal", "reason": ""},
                                    {"route": "appeal", "reason": "   "},
                                    {"route": "resubmit_it", "reason": "Because."}])  # fmt: skip
def test_an_override_without_a_real_route_and_a_reason_is_refused_and_writes_nothing(
    fields: dict[str, str], log: Path
) -> None:
    item = queue.item_from_proposal(proposal(route="correct_and_resubmit"))
    with pytest.raises(ValueError):
        queue.decide(item, "override", REVIEWER, log, **fields)
    assert not log.exists()


def test_an_override_to_the_proposed_route_is_refused(log: Path) -> None:
    item = queue.item_from_proposal(proposal())
    with pytest.raises(ValueError):
        queue.decide(item, "override", REVIEWER, log, route=item.proposal.route, reason="Same thing.")
    assert not log.exists()


@pytest.mark.parametrize("kind", ["accept", "escalate"])
def test_accept_and_escalate_take_no_route(kind: str, log: Path) -> None:
    with pytest.raises(ValueError):
        queue.decide(queue.item_from_proposal(proposal()), kind, REVIEWER, log, route="write_off", reason="x")
    assert not log.exists()


@pytest.mark.parametrize("kind", ["approve", "resubmit", "appeal", "write_off", ""])
def test_there_are_only_three_decisions(kind: str, log: Path) -> None:
    with pytest.raises(ValueError):
        queue.decide(queue.item_from_proposal(proposal()), kind, REVIEWER, log)
    assert not log.exists()


@pytest.mark.parametrize("reviewer", ["", "Pat Example", "pat@example.test", "rev-01", "REV-"])
def test_the_reviewer_is_a_synthetic_id_never_a_name(reviewer: str, log: Path) -> None:
    with pytest.raises(ValueError):
        queue.decide(queue.item_from_proposal(proposal()), "accept", reviewer, log)
    assert not log.exists()


def test_a_decision_is_stamped_with_a_time_that_carries_an_offset(log: Path) -> None:
    before = datetime.now(UTC)
    entry = queue.decide(queue.item_from_proposal(proposal()), "accept", REVIEWER, log)
    stamped = entry.decision.decided_at
    assert stamped.tzinfo is not None and before <= stamped <= datetime.now(UTC)


def test_a_proposal_is_decided_once(log: Path) -> None:
    item = queue.item_from_proposal(proposal())
    first = queue.decide(item, "accept", REVIEWER, log)
    with pytest.raises(queue.AlreadyDecided):
        queue.decide(item, "escalate", "REV-02", log)
    assert audit.read(log) == (first,)
    assert queue.decision_for(item, audit.read(log)) == first


def test_a_changed_proposal_for_the_same_scenario_is_a_new_item(log: Path) -> None:
    queue.decide(queue.item_from_proposal(proposal()), "accept", REVIEWER, log)
    changed = queue.item_from_proposal(proposal(route="correct_and_resubmit"))
    assert queue.decision_for(changed, audit.read(log)) is None
    queue.decide(changed, "escalate", REVIEWER, log)
    assert audit.verify(log).entries == 2


def test_a_fallback_can_be_decided_like_any_proposal(record: Any, dirs: dict[str, Path], log: Path) -> None:
    record(script("free text"))
    item = queue.load_item(SCENARIO, PROMPT_ID, **dirs)
    entry = queue.decide(item, "override", REVIEWER, log, route="appeal", reason="Read the remit by hand.")
    assert entry.decision.proposal_sha256 == item.proposal_sha256 and audit.verify(log).ok


# ---------------------------------------------------------------- the command line


def run_cli(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_the_cli_has_the_review_audit_demo_and_trace_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run_cli([], capsys)
    assert code == 0
    for name in ("review", "audit", "demo", "trace"):
        assert name in out


def test_the_cli_accepts_a_proposal(record: Any, dirs: dict[str, Path], log: Path, capsys: Any) -> None:
    record(script(json.dumps(answer())))
    code, out, err = run_cli(["review", "accept", SCENARIO, "--reviewer", REVIEWER, *args_for(dirs, log)], capsys)
    assert code == 0, err
    (entry,) = audit.read(log)
    assert entry.decision.decision == "accept" and entry.decision.reviewer_id == REVIEWER
    assert entry.decision.proposal_sha256 == queue.load_item(SCENARIO, PROMPT_ID, **dirs).proposal_sha256
    assert entry.entry_sha256 in out


def test_the_cli_overrides_with_a_route_and_a_reason(record: Any, dirs: dict[str, Path], log: Path, capsys: Any):
    record(script(json.dumps(answer())))
    argv = ["review", "override", SCENARIO, "--reviewer", REVIEWER, "--route", "correct_and_resubmit",
            "--reason", "The modifier was wrong.", *args_for(dirs, log)]  # fmt: skip
    code, _, err = run_cli(argv, capsys)
    assert code == 0, err
    (entry,) = audit.read(log)
    assert (entry.decision.decision, entry.decision.route) == ("override", "correct_and_resubmit")
    assert entry.decision.reason == "The modifier was wrong."


def test_the_cli_escalates(record: Any, dirs: dict[str, Path], log: Path, capsys: Any) -> None:
    record(script(json.dumps(answer())))
    code, _, err = run_cli(["review", "escalate", SCENARIO, "--reviewer", REVIEWER, *args_for(dirs, log)], capsys)
    assert code == 0, err
    assert [e.decision.decision for e in audit.read(log)] == ["escalate"]


@pytest.mark.parametrize("extra", [[], ["--route", "correct_and_resubmit"], ["--reason", "Because."]])
def test_the_cli_refuses_an_override_without_route_and_reason(
    extra: list[str], record: Any, dirs: dict[str, Path], log: Path, capsys: Any
) -> None:
    record(script(json.dumps(answer())))
    argv = ["review", "override", SCENARIO, "--reviewer", REVIEWER, *extra, *args_for(dirs, log)]
    try:
        code, _, err = run_cli(argv, capsys)
    except SystemExit as stop:  # argparse may refuse it before the handler runs
        code, err = stop.code, capsys.readouterr().err
    assert code != 0 and err
    assert not log.exists()


def test_the_cli_fails_on_a_scenario_with_no_recording(record: Any, dirs: dict[str, Path], log: Path, capsys: Any):
    record(script(json.dumps(answer())))
    for command in (["review", "show", "S-004"], ["review", "accept", "S-004", "--reviewer", REVIEWER]):
        code, _, err = run_cli([*command, *args_for(dirs, log)], capsys)
        assert code != 0 and "recording" in err.lower()
    assert not log.exists()


def test_the_cli_refuses_a_second_decision(record: Any, dirs: dict[str, Path], log: Path, capsys: Any) -> None:
    record(script(json.dumps(answer())))
    argv = ["review", "accept", SCENARIO, "--reviewer", REVIEWER, *args_for(dirs, log)]
    assert run_cli(argv, capsys)[0] == 0
    code, _, err = run_cli(argv, capsys)
    assert code != 0 and err
    assert len(audit.read(log)) == 1


def test_show_and_list_print_the_proposal_and_write_nothing(
    record: Any, dirs: dict[str, Path], log: Path, capsys: Any
) -> None:
    record(script(json.dumps(answer())))
    code, shown, err = run_cli(["review", "show", SCENARIO, *args_for(dirs, log)], capsys)
    assert code == 0, err
    assert answer()["rationale"] in shown and tool_dollars() in shown
    code, listed, err = run_cli(["review", "list", *args_for(dirs, log)], capsys)
    assert code == 0, err
    assert SCENARIO in listed and tool_dollars() in listed
    assert not log.exists()


def test_list_and_show_tell_a_decided_proposal_from_a_pending_one(
    record: Any, dirs: dict[str, Path], log: Path, capsys: Any
) -> None:
    record(script(json.dumps(answer())))
    pending_list = run_cli(["review", "list", *args_for(dirs, log)], capsys)[1]
    pending_show = run_cli(["review", "show", SCENARIO, *args_for(dirs, log)], capsys)[1]
    run_cli(["review", "escalate", SCENARIO, "--reviewer", REVIEWER, *args_for(dirs, log)], capsys)
    decided_list = run_cli(["review", "list", *args_for(dirs, log)], capsys)[1]
    decided_show = run_cli(["review", "show", SCENARIO, *args_for(dirs, log)], capsys)[1]
    assert pending_list != decided_list and pending_show != decided_show
    assert REVIEWER in decided_list and REVIEWER in decided_show and REVIEWER not in pending_list


def test_list_reports_a_recording_that_no_longer_replays_and_fails(
    record: Any, dirs: dict[str, Path], log: Path, capsys: Any
) -> None:
    record(script(json.dumps(answer())))
    (dirs["prompts_dir"] / f"{PROMPT_ID}.md").write_text("Another prompt.\n")
    code, _, err = run_cli(["review", "list", *args_for(dirs, log)], capsys)
    assert code != 0 and SCENARIO in err and "record" in err.lower()


def test_list_with_no_recordings_fails_and_says_so(dirs: dict[str, Path], log: Path, capsys: Any) -> None:
    code, _, err = run_cli(["review", "list", *args_for(dirs, log)], capsys)
    assert code != 0 and "recording" in err.lower()


def test_the_verify_command_passes_an_intact_log_and_prints_its_head(three: Path, capsys: Any) -> None:
    code, out, err = run_cli(["audit", "verify", "--log", str(three)], capsys)
    assert code == 0, err
    assert audit.verify(three).head in out and "3" in out


@pytest.mark.parametrize("tamper", [_change_reason, _delete_middle, _rehashed_edit, _garbage],
                         ids=lambda f: f.__name__.strip("_"))  # fmt: skip
def test_the_verify_command_fails_on_a_tampered_log(tamper: Any, three: Path, capsys: Any) -> None:
    three.write_text("".join(tamper(_lines(three))), encoding="utf-8")
    code, _, err = run_cli(["audit", "verify", "--log", str(three)], capsys)
    assert code != 0 and err.strip()


def test_the_verify_command_checks_a_head_noted_earlier(three: Path, capsys: Any) -> None:
    head = audit.verify(three).head
    assert run_cli(["audit", "verify", "--log", str(three), "--expect-head", head], capsys)[0] == 0
    three.write_text("".join(_lines(three)[:2]), encoding="utf-8")
    assert run_cli(["audit", "verify", "--log", str(three)], capsys)[0] == 0  # a shorter chain is still a chain
    assert run_cli(["audit", "verify", "--log", str(three), "--expect-head", head], capsys)[0] != 0


def test_the_verify_command_fails_when_there_is_no_log(log: Path, capsys: Any) -> None:
    code, _, err = run_cli(["audit", "verify", "--log", str(log)], capsys)
    assert code != 0 and err.strip()
    assert not log.exists()


def test_the_log_path_can_come_from_the_environment(three: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TRIAGE_AUDIT_LOG", str(three))
    code, out, _ = run_cli(["audit", "verify"], capsys)
    assert code == 0 and audit.verify(three).head in out


# ---------------------------------------------------------------- where the log lives


def test_the_default_log_is_outside_everything_committed_protected_or_generated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TRIAGE_AUDIT_LOG", raising=False)
    path = commands.default_log()
    relative = path.relative_to(ROOT)  # inside the checkout, so no personal path is involved
    assert relative.parts[0] not in {"data", "src", "docs", "recordings", "results", "viewer", "scoring", "tests",
                                     "config", "prompts", "decisions", "scripts", ".github", ".claude"}  # fmt: skip
    ignored = subprocess.run(["git", "check-ignore", "-q", str(relative)], cwd=ROOT, check=False)
    assert ignored.returncode == 0, f"{relative} is not ignored by git, so it could be committed"
    tracked = subprocess.run(["git", "ls-files", "--", str(relative.parts[0])], cwd=ROOT, capture_output=True,
                             text=True, check=True)  # fmt: skip
    assert not tracked.stdout.strip()


def test_no_audit_log_is_committed() -> None:
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert not [name for name in tracked.splitlines() if "audit" in Path(name).name and name.endswith(".jsonl")]


# ---------------------------------------------------------------- demo and trace (make demo, make traces)


def git_status() -> str:
    """Every changed or untracked file of the checkout, as git lists them."""
    done = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True)
    return done.stdout


def default_recorded() -> list[str]:
    return sorted(p.stem for p in (ROOT / "recordings" / loop.DEFAULT_PROMPT_ID).glob("S-*.json"))


def test_the_make_targets_call_subcommands_that_exist() -> None:
    makefile = (ROOT / "Makefile").read_text()
    parser = cli.build_parser()
    for target in ("demo", "traces"):
        line = next(ln for ln in makefile.splitlines() if ln.startswith(f"{target}:"))
        assert "TRIAGE_MODE=replay" in line
        (subcommand,) = re.findall(r"uv run triage (\S+)", line)
        assert parser.parse_args([subcommand]).command == subcommand


def test_the_demo_runs_on_the_committed_recordings(capsys: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    recorded = default_recorded()
    assert recorded, "no recording for the default prompt: `make demo` has nothing to show"
    code, out, err = run_cli(["demo"], capsys)
    assert code == 0, err
    for scenario_id in recorded:  # each one is shown, and a decision by the demo's reviewer is shown for it
        assert any(scenario_id in line and demo.DEMO_REVIEWER in line for line in out.splitlines()), scenario_id


def test_the_demo_says_how_many_scenarios_have_no_recording(capsys: Any) -> None:
    corpus = sorted(p.name for p in (ROOT / "data" / "x12").glob("S-*") if p.is_dir())
    missing = len(corpus) - len(default_recorded())
    code, out, err = run_cli(["demo"], capsys)
    assert code == 0, err
    if missing:
        line = next(ln for ln in (out + err).splitlines() if "no recording" in ln.lower())
        assert str(missing) in line and str(len(corpus)) in line


def test_the_demo_shows_the_chain_verifying_and_a_tampered_copy_failing(capsys: Any) -> None:
    code, out, err = run_cli(["demo"], capsys)
    assert code == 0, err
    lowered = out.lower()
    assert "verif" in lowered and "tamper" in lowered
    assert lowered.index("verif") < lowered.index("tamper")


def test_the_demo_prints_the_same_bytes_every_time(capsys: Any) -> None:
    assert run_cli(["demo"], capsys) == run_cli(["demo"], capsys)


def test_the_demo_shows_no_persons_name(capsys: Any) -> None:
    out = run_cli(["demo"], capsys)[1].lower()
    assert not [name for name in names() if name in out]


def test_the_demo_leaves_no_log_behind_and_never_touches_the_real_one(
    tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real" / "audit.jsonl"
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("TRIAGE_AUDIT_LOG", str(real))
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    tree_before = git_status()
    code, _, err = run_cli(["demo"], capsys)
    assert code == 0, err
    assert not real.exists() and not list(scratch.iterdir())
    assert git_status() == tree_before


def test_the_demo_fails_clearly_when_the_prompt_has_no_recordings(dirs: dict[str, Path], capsys: Any) -> None:
    code, out, err = run_cli(["demo", *args_for(dirs)], capsys)
    assert code != 0 and "recording" in err.lower()
    assert "accept" not in out


def test_the_demo_fails_clearly_on_a_scenario_with_no_recording(record: Any, dirs: dict[str, Path], capsys: Any):
    record(script(json.dumps(answer())))
    code, _, err = run_cli(["demo", "S-004", *args_for(dirs)], capsys)
    assert code != 0 and "S-004" in err and "recording" in err.lower()


def test_the_demo_fails_when_a_recording_no_longer_replays(record: Any, dirs: dict[str, Path], capsys: Any) -> None:
    record(script(json.dumps(answer())))
    (dirs["prompts_dir"] / f"{PROMPT_ID}.md").write_text("Another prompt.\n")
    code, _, err = run_cli(["demo", *args_for(dirs)], capsys)
    assert code != 0 and SCENARIO in err


def test_the_demo_shows_a_model_proposal_from_a_structured_recording(
    record: Any, dirs: dict[str, Path], capsys: Any
) -> None:
    record(script(json.dumps(answer())))
    code, out, err = run_cli(["demo", *args_for(dirs)], capsys)
    assert code == 0, err
    assert answer()["rationale"] in out and tool_dollars() in out


def test_the_trace_prints_one_json_run_per_recorded_scenario(capsys: Any) -> None:
    code, out, err = run_cli(["trace"], capsys)
    assert code == 0, err
    runs = [json.loads(line) for line in out.splitlines()]
    assert [r["scenario_id"] for r in runs] == default_recorded()
    for r in runs:
        # Story #34: the live prompt's recordings are structured runs, so the reference replay goes through the
        # same two-kind replay the queue uses (structured first, plain for a story #30 recording).
        replayed, _ = queue.replay_recorded(r["scenario_id"], loop.DEFAULT_PROMPT_ID)
        assert r["prompt_id"] == loop.DEFAULT_PROMPT_ID
        assert r["tool_calls"] == [c.model_dump(mode="json") for c in replayed.tool_calls]
        assert r["final_text"] == replayed.final_text and r["origin"] in ("model", "fallback", "plain_run")


def test_the_trace_of_a_structured_run_carries_its_proposal(record: Any, dirs: dict[str, Path], capsys: Any) -> None:
    record(script(json.dumps(answer())))
    code, out, err = run_cli(["trace", SCENARIO, *args_for(dirs)], capsys)
    assert code == 0, err
    (traced,) = [json.loads(line) for line in out.splitlines()]
    assert traced["origin"] == "model" and traced["proposal"] == answer()
    assert traced["proposal"]["dollars_at_stake"] == tool_dollars()
    assert traced["proposal_sha256"] == queue.load_item(SCENARIO, PROMPT_ID, **dirs).proposal_sha256


def test_the_trace_fails_clearly_when_a_recording_is_missing(record: Any, dirs: dict[str, Path], capsys: Any) -> None:
    code, _, err = run_cli(["trace", *args_for(dirs)], capsys)
    assert code != 0 and "recording" in err.lower()
    record(script(json.dumps(answer())))
    code, _, err = run_cli(["trace", "S-004", *args_for(dirs)], capsys)
    assert code != 0 and "S-004" in err and "recording" in err.lower()


def test_the_trace_writes_nothing(capsys: Any) -> None:
    before = git_status()
    assert run_cli(["trace"], capsys)[0] == 0
    assert git_status() == before


@pytest.mark.parametrize("command", ["demo", "trace"])
def test_the_installed_command_runs_in_replay_with_no_key_and_never_loads_the_sdk(command: str) -> None:
    """What `make demo` and `make traces` do, with the environment CI has."""
    code = ("import sys; from triage import cli; "
            f"code = cli.main([{command!r}]); "
            "assert 'anthropic' not in sys.modules, 'the SDK was imported'; sys.exit(code)")  # fmt: skip
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "TRIAGE_AUDIT_LOG")}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                          env=env | {"TRIAGE_MODE": "replay"}, check=False)  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip()


def test_the_demo_ignores_live_mode_and_never_asks_for_a_transport(capsys: Any, monkeypatch: pytest.MonkeyPatch):
    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the demo asked for a live transport")

    monkeypatch.setenv("TRIAGE_MODE", "live")
    monkeypatch.setattr(loop, "live_transport", never)
    monkeypatch.setattr(loop, "record", never)
    assert run_cli(["demo"], capsys)[0] == 0
    assert run_cli(["trace"], capsys)[0] == 0


# ---------------------------------------------------------------- architecture (invariants 1, 2 and 5)


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: relative import; write the full module name"
            found |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
    return found


def test_there_are_modules_to_check() -> None:
    assert REVIEW_DIR / "audit.py" in REVIEW_SOURCES and AGENT_DIR / "loop.py" in AGENT_SOURCES


@pytest.mark.parametrize("path", AGENT_SOURCES, ids=lambda p: p.name)
def test_no_agent_module_imports_the_review_queue_the_audit_log_or_the_cli(path: Path) -> None:
    """Invariant 2 is one-way: review/ reads the agent's replay; the agent never reaches review/."""
    for module in _imports(path):
        assert not module.startswith(("triage.review", "triage.cli", "triage.audit")), f"{path.name}: {module}"
        assert "review" not in module and "audit" not in module, f"{path.name}: {module}"


def test_importing_the_agent_loads_neither_the_review_package_nor_the_cli() -> None:
    code = ("import sys, json, pkgutil, importlib, triage.agent as agent\n"
            "for info in pkgutil.iter_modules(agent.__path__):\n"
            "    importlib.import_module('triage.agent.' + info.name)\n"
            "print(json.dumps(sorted(sys.modules)))")  # fmt: skip
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=ROOT)
    loaded = json.loads(done.stdout)
    assert "triage.agent.loop" in loaded
    assert not [m for m in loaded if m.startswith(("triage.review", "triage.cli"))]


def test_the_check_above_can_fail() -> None:
    code = "import sys, json, triage.review.queue; print(json.dumps(sorted(sys.modules)))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=ROOT)
    assert "triage.review.queue" in json.loads(done.stdout)


@pytest.mark.parametrize("path", REVIEW_SOURCES, ids=lambda p: p.name)
def test_a_review_module_imports_no_client_no_network_and_no_unredacted_reader(path: Path) -> None:
    banned_roots = {"anthropic", "socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "httpx2",
                    "aiohttp", "subprocess", "smtplib", "ftplib", "data", "scoring"}  # fmt: skip
    for module in _imports(path):
        assert module.split(".")[0] not in banned_roots, f"{path.name}: {module}"
        assert not module.startswith(("triage.tools.corpus", "triage.tools.readers", "triage.x12", "triage.sim",
                                      "triage.baseline")), f"{path.name}: {module}"  # fmt: skip


@pytest.mark.parametrize("path", [*REVIEW_SOURCES, ROOT / "src" / "triage" / "cli.py"], ids=lambda p: p.name)
def test_the_review_code_computes_no_amount(path: Path) -> None:
    """Invariant 1: amounts are copied. No Decimal, no float, no sum, and no arithmetic on anything."""
    tree = ast.parse(path.read_text())
    named = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}  # fmt: skip
    assert not named & {"Decimal", "float", "sum", "quantize", "round"}, f"{path.name}: {named}"
    assert "decimal" not in _imports(path)
    arithmetic = (ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp | ast.AugAssign):
            assert not isinstance(node.op, arithmetic), f"{path.name}:{node.lineno} does arithmetic"


@pytest.mark.parametrize("path", REVIEW_SOURCES, ids=lambda p: p.name)
def test_only_the_audit_module_writes_files(path: Path) -> None:
    writers = {"write", "write_text", "write_bytes", "writelines", "unlink", "rename", "replace", "rmtree", "remove"}
    calls = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
             for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.Call)}  # fmt: skip
    if path.name not in ("audit.py", "demo.py"):  # demo.py edits a throwaway copy to show verify failing
        assert not calls & (writers - {"replace"}), f"{path.name} calls {calls & writers}"
    if path.name != "audit.py":
        assert "open" not in calls, f"{path.name} opens a file itself"
