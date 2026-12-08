"""`scoring.run.load_agent_answers`: the agent's replayed answers for one split (decisions/37.md, knock-on effect 1).

What is pinned: one answer per replayed proposal with the checker's verdict; a scenario that cannot be replayed
(no recording, a stale recording, no proposal, anything else) is a missing answer that is named and that the gates
fail, never an exception, a skip or a guess; the prompt is the agent lane's default, read when the function runs.

What is not pinned: any agent score, the name of the default prompt, or how many recordings the checkout holds. The
recordings used here are made in temp folders from a scripted model (a function that returns fixed responses); no
recording is committed and no model is called.
"""

from __future__ import annotations

import copy
import functools
import json
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from scoring import gates
from scoring import run as scoring_run
from scoring.metrics import Answer, score
from triage.agent import grounding, loop, output
from triage.baseline import corpus
from triage.schema import TriageProposal
from triage.tools import run_tool

ROOT = Path(__file__).resolve().parents[2]
PROMPT_ID = "scripted_prompt"
PROMPT_TEXT = "You triage one scenario with read-only tools.\n"
CI_ARGS = ["--mode", "replay", "--enforce-gates"]
Replay = Callable[[str, str], tuple[TriageProposal, bool]]


def abstaining(scenario_id: str, dollars: str = "1.00", cited: Sequence[str] = ("tc-001",)) -> TriageProposal:
    """A proposal that is valid for any scenario: it abstains. The scorer reads its class, route and flags only."""
    return TriageProposal.model_validate({
        "scenario_id": scenario_id,
        "is_denial": False,
        "root_cause": "abstain",
        "route": "escalate",
        "confidence": "low",
        "abstain": True,
        "rationale": "The evidence does not settle the root cause.",
        "claims": [{"statement": "A tool result of this run.", "tool_call_id": call_id} for call_id in cited],
        "dollars_at_stake": dollars,
    })  # fmt: skip


def always(grounded: bool = True) -> Replay:
    return lambda scenario_id, prompt_id: (abstaining(scenario_id), grounded)


def failing_on(broken: dict[str, Exception], otherwise: Replay | None = None) -> Replay:
    """A replay that raises for the scenarios named and answers the rest."""
    rest = otherwise or always()

    def replay(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
        if scenario_id in broken:
            raise broken[scenario_id]
        return rest(scenario_id, prompt_id)

    return replay


def ids(split: str) -> tuple[str, ...]:
    return tuple(corpus.scenario_ids(split))


def answered(found: Sequence[Answer]) -> list[str]:
    return [a.scenario_id for a in found]


# ---------------------------------------------------------------- one answer per replayed proposal


@pytest.mark.parametrize("split", scoring_run.SPLITS)
def test_every_scenario_of_the_split_is_replayed_and_answered_from_its_proposal(split: str) -> None:
    found = scoring_run.load_agent_answers(split, replay=always())
    assert found == tuple(Answer.from_proposal(abstaining(sid), grounding_passed=True) for sid in ids(split))


def test_the_checkers_verdict_is_carried_per_proposal_true_or_false() -> None:
    ungrounded = ids("dev")[1]

    def replay(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
        return abstaining(scenario_id), scenario_id != ungrounded

    found = scoring_run.load_agent_answers("dev", replay=replay)
    assert {a.scenario_id: a.grounding_passed for a in found} == {sid: sid != ungrounded for sid in ids("dev")}


def test_the_answer_is_the_proposals_own_class_route_and_flags() -> None:
    made = TriageProposal.model_validate(
        abstaining(ids("dev")[0]).model_dump(mode="json")
        | {"root_cause": "timely_filing", "route": "appeal", "is_denial": True, "abstain": False}
    )

    def replay(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
        return (made if scenario_id == made.scenario_id else abstaining(scenario_id)), True

    first = scoring_run.load_agent_answers("dev", replay=replay)[0]
    assert (first.root_cause, first.route, first.is_denial, first.abstain) == ("timely_filing", "appeal", True, False)


def test_the_scenarios_come_from_the_corpus_and_are_asked_for_once_each() -> None:
    asked: list[str] = []

    def replay(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
        asked.append(scenario_id)
        return abstaining(scenario_id), True

    scoring_run.load_agent_answers("test", replay=replay)
    assert asked == list(ids("test"))


# ---------------------------------------------------------------- fail closed: a scenario that cannot be replayed

FAILURES = {
    "no recording": loop.MissingRecording("no recording at some_prompt/S-000.json; replay never calls a model"),
    "stale recording": loop.ReplayMismatch("request 2 differs from the recorded one; it must be recorded again"),
    "no proposal": output.NoProposal("the run has no compute_dollars_at_stake result; no proposal was made"),
    "loop stopped": loop.LoopError("the model was still calling tools after 20 turns; run stopped"),
    "no prompt file": FileNotFoundError("prompts/some_prompt.md"),
    "unreadable recording": json.JSONDecodeError("Expecting value", "{", 1),
    "malformed recording": KeyError("turns"),
}


@pytest.mark.parametrize("why", FAILURES)
def test_a_scenario_that_cannot_be_replayed_is_a_missing_answer_and_hides_no_other(why: str) -> None:
    broken = ids("dev")[2]
    found = scoring_run.replay_split("dev", replay=failing_on({broken: FAILURES[why]}))
    assert answered(found.answers) == [sid for sid in ids("dev") if sid != broken]
    assert [gap.scenario_id for gap in found.unanswered] == [broken]
    assert type(FAILURES[why]).__name__ in found.unanswered[0].reason


@pytest.mark.parametrize("why", FAILURES)
def test_the_scorer_lists_that_scenario_as_missing(why: str) -> None:
    broken = ids("test")[0]
    found = scoring_run.load_agent_answers("test", replay=failing_on({broken: FAILURES[why]}))
    assert score("agent", "test", scoring_run.load_truths("test"), found).missing == (broken,)


def test_the_reason_says_what_the_replay_said() -> None:
    broken = ids("dev")[0]
    found = scoring_run.replay_split("dev", replay=failing_on({broken: FAILURES["no recording"]}))
    assert "replay never calls a model" in found.unanswered[0].reason


def test_when_no_scenario_can_be_replayed_there_are_no_answers_and_every_scenario_is_named() -> None:
    found = scoring_run.replay_split("dev", replay=failing_on(dict.fromkeys(ids("dev"), FAILURES["no recording"])))
    assert found.answers == ()
    assert tuple(gap.scenario_id for gap in found.unanswered) == ids("dev")


def test_several_failures_of_different_kinds_are_all_reported() -> None:
    first, second, third = ids("dev")[:3]
    broken = {first: FAILURES["no recording"], second: FAILURES["stale recording"], third: FAILURES["no proposal"]}
    found = scoring_run.replay_split("dev", replay=failing_on(broken))
    assert {gap.scenario_id: gap.reason.split(":")[0] for gap in found.unanswered} == {
        first: "MissingRecording", second: "ReplayMismatch", third: "NoProposal",
    }  # fmt: skip
    assert answered(found.answers) == list(ids("dev")[3:])


def test_a_proposal_about_another_scenario_answers_neither_scenario() -> None:
    asked, other = ids("dev")[:2]

    def replay(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
        return abstaining(other if scenario_id == asked else scenario_id), True

    found = scoring_run.replay_split("dev", replay=replay)
    assert answered(found.answers) == list(ids("dev")[1:])  # `other` keeps its own answer, once
    assert [gap.scenario_id for gap in found.unanswered] == [asked]
    assert other in found.unanswered[0].reason


@pytest.mark.parametrize("verdict", [None, "true", 1, 0])
def test_a_proposal_without_a_true_or_false_verdict_is_a_missing_answer(verdict: object) -> None:
    unchecked = ids("dev")[0]

    def replay(scenario_id: str, prompt_id: str) -> tuple[Any, Any]:
        return abstaining(scenario_id), verdict if scenario_id == unchecked else True

    found = scoring_run.replay_split("dev", replay=replay)
    assert [gap.scenario_id for gap in found.unanswered] == [unchecked]
    assert unchecked not in answered(found.answers)


def test_something_that_is_not_a_proposal_is_a_missing_answer() -> None:
    odd = ids("dev")[0]

    def replay(scenario_id: str, prompt_id: str) -> tuple[Any, bool]:
        made = abstaining(scenario_id)
        return (made.model_dump(mode="json") if scenario_id == odd else made), True

    found = scoring_run.replay_split("dev", replay=replay)
    assert [gap.scenario_id for gap in found.unanswered] == [odd]


def test_every_scenario_is_either_answered_or_named_never_both_never_neither() -> None:
    broken = dict.fromkeys(ids("test")[::3], FAILURES["stale recording"])
    found = scoring_run.replay_split("test", replay=failing_on(broken))
    named = [gap.scenario_id for gap in found.unanswered]
    assert sorted(answered(found.answers) + named) == sorted(ids("test"))
    assert named == list(broken)


def test_load_agent_answers_names_each_missing_scenario_and_its_reason_on_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    first, second = ids("dev")[:2]
    broken = {first: FAILURES["no recording"], second: FAILURES["no proposal"]}
    scoring_run.load_agent_answers("dev", prompt_id="some_prompt", replay=failing_on(broken))
    captured = capsys.readouterr()
    lines = captured.err.splitlines()
    assert captured.out == ""
    assert len(lines) == 2
    assert first in lines[0] and "MissingRecording" in lines[0] and "some_prompt" in lines[0]
    assert second in lines[1] and "NoProposal" in lines[1]


def test_nothing_is_written_to_stderr_when_every_scenario_is_answered(capsys: pytest.CaptureFixture[str]) -> None:
    scoring_run.load_agent_answers("dev", replay=always())
    assert capsys.readouterr().err == ""


# ---------------------------------------------------------------- which prompt is replayed


def prompts_asked_for(**kwargs: Any) -> set[str]:
    asked: set[str] = set()

    def replay(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
        asked.add(prompt_id)
        return abstaining(scenario_id), True

    scoring_run.load_agent_answers("test", replay=replay, **kwargs)
    return asked


def test_the_prompt_replayed_is_the_agent_lanes_default() -> None:
    assert prompts_asked_for() == {loop.DEFAULT_PROMPT_ID}
    assert scoring_run.agent_prompt_id() == loop.DEFAULT_PROMPT_ID


def test_the_default_is_read_when_the_answers_are_loaded_so_a_switch_in_the_agent_lane_is_followed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(loop, "DEFAULT_PROMPT_ID", "a_prompt_of_a_later_story")
    assert prompts_asked_for() == {"a_prompt_of_a_later_story"}
    assert scoring_run.replay_split("test", replay=always()).prompt_id == "a_prompt_of_a_later_story"


def test_a_caller_can_name_another_prompt() -> None:
    assert prompts_asked_for(prompt_id="named_by_the_caller") == {"named_by_the_caller"}


def test_the_scorer_names_no_prompt_of_its_own() -> None:
    """One source for the prompt ID: no prompt file name is written in scoring/."""
    names = {path.stem for path in (ROOT / "prompts").glob("*.md")} | {"triage_v1", loop.DEFAULT_PROMPT_ID}
    for source in sorted((ROOT / "scoring").glob("*.py")):
        text = source.read_text()
        assert not [name for name in sorted(names) if f'"{name}"' in text or f"'{name}'" in text], source.name


def test_with_nothing_injected_the_agent_lanes_replay_entry_point_is_what_is_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []

    def entry_point(scenario_id: str, prompt_id: str) -> tuple[TriageProposal, bool]:
        calls.append((scenario_id, prompt_id))
        return abstaining(scenario_id), True

    monkeypatch.setattr(grounding, "replay_grounded", entry_point)
    found = scoring_run.load_agent_answers("test")
    assert calls == [(sid, loop.DEFAULT_PROMPT_ID) for sid in ids("test")]
    assert answered(found) == list(ids("test"))


# ---------------------------------------------------------------- the gates see a missing answer as a failure


def write(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def agent_tree(root: Path) -> Path:
    """A temp tree with an agent and what the other CI jobs need (as in test_gates.py)."""
    write(root / "tests/data/test_invariants.py", "def test_balances() -> None: ...\n")
    write(root / "tests/x12/test_oracle.py", "import pytest\npytestmark = pytest.mark.oracle\n")
    write(root / "src/triage/agent/loop.py", "")
    write(root / "tests/agent/test_architecture.py", "def test_no_action_tools() -> None: ...\n")
    return root


def gate_lines(out: str) -> dict[str, str]:
    block = out[out.index("== hard gates") :].splitlines()
    return {ln.split()[2]: ln for ln in block if ln.startswith("  gate ")}


@pytest.mark.parametrize("why", ["no recording", "stale recording", "no proposal"])
def test_one_scenario_that_cannot_be_replayed_fails_the_ci_invocation_and_is_named(
    why: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = ids("test")[1]
    source = functools.partial(scoring_run.load_agent_answers, replay=failing_on({broken: FAILURES[why]}))
    second = scoring_run.to_json(scoring_run.run(agent=source))
    code = scoring_run.main(CI_ARGS, root=agent_tree(tmp_path), agent_source=source, rescore=lambda: second)
    out = capsys.readouterr().out
    assert code != 0
    lines = gate_lines(out)
    assert "FAIL" in lines[gates.COMPLETE] and broken in lines[gates.COMPLETE]
    assert "FAIL" in lines["grounding_pass_rate_min"]
    assert " PASS " in lines["replay_deterministic"]  # the same gap twice is still the same scores


def test_one_ungrounded_proposal_fails_gate_1_but_is_not_a_missing_answer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ungrounded = ids("dev")[0]
    source = functools.partial(scoring_run.load_agent_answers,
                               replay=lambda sid, prompt: (abstaining(sid), sid != ungrounded))  # fmt: skip
    second = scoring_run.to_json(scoring_run.run(agent=source))
    code = scoring_run.main(CI_ARGS, root=agent_tree(tmp_path), agent_source=source, rescore=lambda: second)
    lines = gate_lines(capsys.readouterr().out)
    assert code != 0
    assert "FAIL" in lines["grounding_pass_rate_min"]
    assert " PASS " in lines[gates.COMPLETE]


# ---------------------------------------------------------------- through the agent lane's real entry point
# Recordings made in a temp folder from a scripted model, then replayed by `grounding.replay_grounded` itself.


@functools.cache
def recorded_scenario() -> str:
    """A dev scenario whose remit and dollars tools both answer, found by asking the tools."""
    for scenario_id in ids("dev"):
        probes = (run_tool("get_remit_claim", {"scenario_id": scenario_id}, 1),
                  run_tool("compute_dollars_at_stake", {"scenario_id": scenario_id}, 2))  # fmt: skip
        if not any(call.is_error for call in probes):
            return scenario_id
    raise AssertionError("no dev scenario has both a remit and a dollars-at-stake result")


def tool_dollars(scenario_id: str) -> str:
    return run_tool("compute_dollars_at_stake", {"scenario_id": scenario_id}, 1).output["dollars_at_stake"]


def _response(content: list[dict[str, Any]], stop_reason: str, n: int) -> dict[str, Any]:
    tokens = {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 0,
              "cache_creation_input_tokens": 0}  # fmt: skip
    return {"id": f"msg_{n:03d}", "type": "message", "role": "assistant", "model": loop.MODEL, "content": content,
            "stop_reason": stop_reason, "stop_sequence": None, "usage": tokens}  # fmt: skip


def script(scenario_id: str, final_text: str, *, with_dollars: bool = True) -> list[dict[str, Any]]:
    """A scripted model: the remit (tc-001), the dollars (tc-002) unless left out, then its final text."""
    calls = [{"type": "tool_use", "id": "toolu_a", "name": "get_remit_claim", "input": {"scenario_id": scenario_id}}]
    if with_dollars:
        calls.append({"type": "tool_use", "id": "toolu_b", "name": "compute_dollars_at_stake",
                      "input": {"scenario_id": scenario_id}})  # fmt: skip
    return [_response(calls, "tool_use", 1), _response([{"type": "text", "text": final_text}], "end_turn", 2)]


def final_answer(scenario_id: str, cited: Sequence[str] = ("tc-001", "tc-002")) -> str:
    return json.dumps(abstaining(scenario_id, tool_dollars(scenario_id), cited).model_dump(mode="json"))


@pytest.fixture
def dirs(tmp_path: Path) -> dict[str, Path]:
    write(tmp_path / "prompts" / f"{PROMPT_ID}.md", PROMPT_TEXT)
    return {"prompts_dir": tmp_path / "prompts", "recordings_dir": tmp_path / "recordings"}


@pytest.fixture
def record(dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> Callable[[list[dict[str, Any]]], Path]:
    """Record the scripted run of `recorded_scenario()`; the mode is back to replay afterwards. No model is called:
    `send` is the script."""

    def go(responses: list[dict[str, Any]]) -> Path:
        replies = iter(copy.deepcopy(responses))
        monkeypatch.setenv("TRIAGE_MODE", "live")
        output.record_run(recorded_scenario(), PROMPT_ID, send=lambda request: next(replies), **dirs)
        monkeypatch.setenv("TRIAGE_MODE", "replay")
        return loop.recording_path(recorded_scenario(), PROMPT_ID, dirs["recordings_dir"])

    return go


def replayed(dirs: dict[str, Path]) -> scoring_run.AgentReplay:
    entry_point = functools.partial(grounding.replay_grounded, **dirs)
    return scoring_run.replay_split("dev", prompt_id=PROMPT_ID, replay=entry_point)


def reasons(found: scoring_run.AgentReplay) -> dict[str, str]:
    return {gap.scenario_id: gap.reason for gap in found.unanswered}


def test_a_recorded_scenario_is_answered_with_a_true_verdict_and_the_unrecorded_ones_are_named(
    record, dirs: dict[str, Path]
) -> None:
    sid = recorded_scenario()
    record(script(sid, final_answer(sid)))
    found = replayed(dirs)
    assert found.answers == (Answer.from_proposal(abstaining(sid, tool_dollars(sid)), grounding_passed=True),)
    why = reasons(found)
    assert set(why) == set(ids("dev")) - {sid}
    assert all(reason.startswith("MissingRecording") for reason in why.values())


def test_a_recorded_proposal_that_cites_a_call_the_run_never_made_is_answered_with_a_false_verdict(
    record, dirs: dict[str, Path]
) -> None:
    sid = recorded_scenario()
    record(script(sid, final_answer(sid, cited=("tc-099",))))
    found = replayed(dirs)
    assert answered(found.answers) == [sid]
    assert found.answers[0].grounding_passed is False


def test_a_recording_made_for_another_prompt_text_is_a_missing_answer(record, dirs: dict[str, Path]) -> None:
    sid = recorded_scenario()
    record(script(sid, final_answer(sid)))
    (dirs["prompts_dir"] / f"{PROMPT_ID}.md").write_text(PROMPT_TEXT + "One more instruction.\n")
    found = replayed(dirs)
    assert found.answers == ()
    assert "recorded again" in reasons(found)[sid]


def test_a_recording_whose_requests_no_longer_match_is_a_missing_answer(record, dirs: dict[str, Path]) -> None:
    sid = recorded_scenario()
    path = record(script(sid, final_answer(sid)))
    stored = json.loads(path.read_text())
    stored["turns"][1]["request_sha256"] = "0" * 64  # as if a tool output the model saw had changed since
    path.write_text(json.dumps(stored))
    found = replayed(dirs)
    assert found.answers == ()
    assert reasons(found)[sid].startswith("ReplayMismatch")


def test_a_recorded_run_with_no_usable_answer_and_no_dollars_result_is_a_missing_answer(
    record, dirs: dict[str, Path]
) -> None:
    sid = recorded_scenario()
    record(script(sid, "not json", with_dollars=False))
    found = replayed(dirs)
    assert found.answers == ()
    assert reasons(found)[sid].startswith("NoProposal")


@pytest.mark.parametrize("text", ["", "{", "{}", "[]", '{"recording_version": 1}'])
def test_a_recording_file_that_is_not_a_recording_is_a_missing_answer(text: str, dirs: dict[str, Path]) -> None:
    sid = recorded_scenario()
    write(loop.recording_path(sid, PROMPT_ID, dirs["recordings_dir"]), text)
    found = replayed(dirs)
    assert found.answers == ()
    assert set(reasons(found)) == set(ids("dev"))


def test_a_prompt_with_no_file_leaves_every_scenario_missing_and_named(dirs: dict[str, Path]) -> None:
    entry_point = functools.partial(grounding.replay_grounded, **dirs)
    found = scoring_run.replay_split("dev", prompt_id="a_prompt_nobody_wrote", replay=entry_point)
    assert found.answers == ()
    assert tuple(gap.scenario_id for gap in found.unanswered) == ids("dev")


# ---------------------------------------------------------------- gate 5 and invariant 5, in fresh interpreters

RESCORE = """
import functools, sys
from pathlib import Path
from scoring import run
from triage.agent import grounding
folder = Path(sys.argv[1])
entry_point = functools.partial(grounding.replay_grounded, prompts_dir=folder / "prompts",
                                recordings_dir=folder / "recordings")
source = functools.partial(run.load_agent_answers, prompt_id=sys.argv[2], replay=entry_point)
sys.stdout.write(run.to_json(run.run(("dev",), agent=source)))
"""

NO_MODEL = """
import socket, sys

def refuse(*args, **kwargs):
    raise AssertionError("scoring tried to open a connection")

socket.socket.connect = refuse
socket.create_connection = refuse
from scoring import run
for split in run.SPLITS:
    found = run.replay_split(split)
    assert len(found.answers) + len(found.unanswered) == len(run.load_truths(split)), split
assert "anthropic" not in sys.modules, "the SDK was imported"
print("ok")
"""


def fresh_interpreter(code: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    return subprocess.run([sys.executable, "-c", code, *args], cwd=ROOT, env={**base, **env}, capture_output=True,
                          text=True, check=False)  # fmt: skip


def test_two_fresh_interpreters_score_a_replayed_run_to_the_same_bytes(record, dirs: dict[str, Path]) -> None:
    sid = recorded_scenario()
    record(script(sid, final_answer(sid)))
    folder = str(dirs["prompts_dir"].parent)
    first = fresh_interpreter(RESCORE, folder, PROMPT_ID, PYTHONHASHSEED="0")
    second = fresh_interpreter(RESCORE, folder, PROMPT_ID, PYTHONHASHSEED="1")
    assert first.returncode == 0 and second.returncode == 0, first.stderr + second.stderr
    assert first.stdout == second.stdout
    agent = next(s for s in json.loads(first.stdout)["scores"] if s["system"] == "agent")
    assert sorted(agent["missing"]) == sorted(set(ids("dev")) - {sid})  # the replayed answer is in what was compared
    assert first.stderr == second.stderr  # the named gaps come out in the same order too


@pytest.mark.parametrize("mode", ["replay", "live"])
def test_loading_the_answers_of_this_checkout_opens_no_connection_and_loads_no_sdk(mode: str) -> None:
    """Invariant 5, on the tree as it is (whatever recordings it holds), with no key in the environment."""
    done = fresh_interpreter(NO_MODEL, TRIAGE_MODE=mode)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"


# ---------------------------------------------------------------- this checkout, whatever it holds


@pytest.mark.parametrize("split", scoring_run.SPLITS)
def test_on_this_checkout_every_scenario_is_answered_with_a_verdict_or_named_with_a_reason(split: str) -> None:
    found = scoring_run.replay_split(split)
    assert found.prompt_id == loop.DEFAULT_PROMPT_ID
    named = [gap.scenario_id for gap in found.unanswered]
    assert sorted(answered(found.answers) + named) == sorted(ids(split))
    assert all(type(a.grounding_passed) is bool for a in found.answers)
    assert all(gap.reason for gap in found.unanswered)
    assert scoring_run.load_agent_answers(split) == found.answers
