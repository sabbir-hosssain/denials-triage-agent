"""The agent loop and its record/replay (story #30; CLAUDE.md invariants 2, 5 and 10; docs/SPEC.md §8).

No test here calls a model. A scripted transport stands in for the API: it answers each request with the next
response of a list, in the shape `anthropic.types.Message.to_dict()` gives. The tools are the real ones, run over the
real corpus. Nothing pins a prompt's wording, a recording's content, a token count or how many recordings exist.
"""

from __future__ import annotations

import ast
import copy
import json
import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from triage.agent import loop, output
from triage.schema import ToolCallRecord
from triage.tools import run_tool, tool_definitions

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "src" / "triage" / "agent"
SOURCES = sorted(AGENT_DIR.rglob("*.py"))
SCENARIO = "S-002"
PROMPT_ID = "test_prompt"
PROMPT_TEXT = "You triage one scenario with read-only tools.\n"
SAMPLING = {"temperature", "top_p", "top_k"}
FAKE_KEY = "sk-" + "ant-" + "not-a-real-key"  # built in parts so this file never holds the marker itself
COMMITTED = sorted((ROOT / "recordings").glob("*/S-*.json"))


# ---------------------------------------------------------------- a scripted model


def usage(inp: int = 100, out: int = 20, read: int = 0, write: int = 0) -> dict[str, int]:
    return {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": read,
            "cache_creation_input_tokens": write}  # fmt: skip


def tool_use(block_id: str, name: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    return {"type": "tool_use", "id": block_id, "name": name, "input": tool_input}


def response(content: list[dict[str, Any]], stop_reason: str, n: int = 1, **tokens: int) -> dict[str, Any]:
    return {"id": f"msg_{n:03d}", "type": "message", "role": "assistant", "model": loop.MODEL, "content": content,
            "stop_reason": stop_reason, "stop_sequence": None, "usage": usage(**tokens)}  # fmt: skip


def script() -> list[dict[str, Any]]:
    """Three turns: one tool call, then two tool calls in one turn (one of them to no real tool), then an answer."""
    thinking = {"type": "thinking", "thinking": "", "signature": "opaque-signature"}
    return [
        response([thinking, tool_use("toolu_a", "get_acknowledgment", {"scenario_id": SCENARIO})], "tool_use", 1,
                 inp=900, out=40, write=800),
        response([{"type": "text", "text": "Checking the amount."},
                  tool_use("toolu_b", "compute_dollars_at_stake", {"scenario_id": SCENARIO}),
                  tool_use("toolu_c", "no_such_tool", {})], "tool_use", 2, inp=50, out=30, read=800),
        response([{"type": "text", "text": "Done: see tc-001 and tc-002."}], "end_turn", 3, inp=60, out=25, read=850),
    ]


class Scripted:
    """A transport that answers from a list and keeps every request it was sent."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def __call__(self, request: dict[str, Any]) -> dict[str, Any]:
        self.requests.append(copy.deepcopy(request))
        return copy.deepcopy(self.responses[len(self.requests) - 1])


@pytest.fixture
def dirs(tmp_path: Path) -> dict[str, Path]:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / f"{PROMPT_ID}.md").write_text(PROMPT_TEXT)
    return {"prompts_dir": prompts, "recordings_dir": tmp_path / "recordings"}


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_MODE", "live")


@pytest.fixture
def recorded(dirs: dict[str, Path], live: None, monkeypatch: pytest.MonkeyPatch) -> tuple[loop.AgentRun, Scripted]:
    """A run recorded from the scripted model; the mode is back to replay afterwards."""
    model = Scripted(script())
    run = loop.record(SCENARIO, PROMPT_ID, send=model, **dirs)
    monkeypatch.setenv("TRIAGE_MODE", "replay")
    return run, model


def _keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from _keys(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _keys(inner)


def _text(system: Any) -> str:
    """The system prompt as text, whether it is sent as a string or as text blocks."""
    return system if isinstance(system, str) else "".join(block["text"] for block in system)


# ---------------------------------------------------------------- what is sent (invariant 5)


def test_no_request_carries_a_sampling_parameter(recorded: tuple[loop.AgentRun, Scripted]) -> None:
    _, model = recorded
    assert len(model.requests) == 3
    for request in model.requests:
        assert not SAMPLING & set(_keys(request)), "sampling parameters are never sent (invariant 5)"


def test_tool_choice_is_auto_on_every_request(recorded: tuple[loop.AgentRun, Scripted]) -> None:
    _, model = recorded
    assert all(request["tool_choice"] == {"type": "auto"} for request in model.requests)


def test_every_request_names_the_model_the_prompt_and_the_same_eight_tools(
    recorded: tuple[loop.AgentRun, Scripted],
) -> None:
    _, model = recorded
    for request in model.requests:
        assert request["model"] == loop.MODEL
        assert request["tools"] == tool_definitions()
        assert PROMPT_TEXT in _text(request["system"])
        assert request["max_tokens"] > 0
    assert SCENARIO in json.dumps(model.requests[0]["messages"][0])


def test_the_live_transport_passes_the_request_to_the_sdk_and_adds_nothing() -> None:
    class Message:
        def to_dict(self) -> dict[str, Any]:
            return response([{"type": "text", "text": "ok"}], "end_turn")

    class Messages:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def create(self, **kwargs: Any) -> Message:
            self.calls.append(kwargs)
            return Message()

    class Client:
        messages = Messages()

    request = loop.build_request(PROMPT_TEXT, [{"role": "user", "content": "x"}])
    answer = loop.live_transport(Client())(request)
    assert Client.messages.calls == [request]
    assert not SAMPLING & set(Client.messages.calls[0])
    assert answer["stop_reason"] == "end_turn"


# ---------------------------------------------------------------- the loop


def test_each_tool_call_runs_through_run_tool_and_is_numbered_in_order(
    recorded: tuple[loop.AgentRun, Scripted],
) -> None:
    run, _ = recorded
    assert [c.tool_call_id for c in run.tool_calls] == ["tc-001", "tc-002", "tc-003"]
    assert all(isinstance(c, ToolCallRecord) for c in run.tool_calls)
    assert run.tool_calls[0] == run_tool("get_acknowledgment", {"scenario_id": SCENARIO}, 1)
    assert run.tool_calls[1] == run_tool("compute_dollars_at_stake", {"scenario_id": SCENARIO}, 2)


def test_a_call_to_a_tool_that_does_not_exist_is_an_error_result_not_a_crash(
    recorded: tuple[loop.AgentRun, Scripted],
) -> None:
    run, model = recorded
    assert run.tool_calls[2].is_error and run.tool_calls[2].output["error"]["code"] == "INVALID_INPUT"
    results = model.requests[2]["messages"][-1]["content"]
    assert [bool(block.get("is_error")) for block in results] == [False, True]


def test_the_assistant_turn_goes_back_unchanged_and_results_follow_in_one_user_message(
    recorded: tuple[loop.AgentRun, Scripted],
) -> None:
    _, model = recorded
    turns = script()
    second, third = model.requests[1]["messages"], model.requests[2]["messages"]
    assert second[-2] == {"role": "assistant", "content": turns[0]["content"]}  # thinking block included, as sent
    assert third[: len(second)] == second, "history is only ever appended to"
    assert third[-2] == {"role": "assistant", "content": turns[1]["content"]}
    results = third[-1]
    assert results["role"] == "user"
    assert [block["type"] for block in results["content"]] == ["tool_result", "tool_result"]
    assert [block["tool_use_id"] for block in results["content"]] == ["toolu_b", "toolu_c"]


def test_a_tool_result_shows_the_model_the_call_id_and_the_tools_own_output(
    recorded: tuple[loop.AgentRun, Scripted],
) -> None:
    run, model = recorded
    shown = json.loads(model.requests[1]["messages"][-1]["content"][0]["content"])
    assert shown == {"tool_call_id": "tc-001", "output": run.tool_calls[0].output}


def test_the_run_reports_the_final_text_and_that_it_completed(recorded: tuple[loop.AgentRun, Scripted]) -> None:
    run, _ = recorded
    assert run.completed and run.stop_reason == "end_turn"
    assert run.final_text == "Done: see tc-001 and tc-002."
    assert (run.scenario_id, run.prompt_id, run.model) == (SCENARIO, PROMPT_ID, loop.MODEL)


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal", "pause_turn"])
def test_a_turn_that_stops_for_another_reason_ends_the_run_as_not_completed(
    stop_reason: str, dirs: dict[str, Path], live: None
) -> None:
    model = Scripted([response([{"type": "text", "text": "partial"}], stop_reason)])
    run = loop.record(SCENARIO, PROMPT_ID, send=model, **dirs)
    assert not run.completed and run.stop_reason == stop_reason
    assert len(model.requests) == 1


def test_a_model_that_never_stops_calling_tools_is_cut_off(dirs: dict[str, Path], live: None) -> None:
    call = response([tool_use("toolu_x", "get_acknowledgment", {"scenario_id": SCENARIO})], "tool_use")
    model = Scripted([call] * (loop.MAX_TURNS + 5))
    with pytest.raises(loop.LoopError):
        loop.record(SCENARIO, PROMPT_ID, send=model, **dirs)
    assert len(model.requests) == loop.MAX_TURNS


@pytest.mark.parametrize("scenario_id", ["S-1", "../S-002", "s-002", "S-0020", ""])
def test_a_malformed_scenario_id_is_refused_before_anything_is_read(scenario_id: str, dirs: dict[str, Path]) -> None:
    with pytest.raises(ValueError):
        loop.replay(scenario_id, PROMPT_ID, **dirs)


# ---------------------------------------------------------------- token usage


def test_usage_is_kept_per_turn_as_reported_and_totalled(recorded: tuple[loop.AgentRun, Scripted]) -> None:
    run, _ = recorded
    assert run.usage.api_turns == 3
    assert run.usage.input_tokens == 900 + 50 + 60
    assert run.usage.output_tokens == 40 + 30 + 25
    assert run.usage.cache_read_input_tokens == 800 + 850
    assert run.usage.cache_creation_input_tokens == 800


def test_the_recording_holds_each_turns_usage_and_the_totals(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]
) -> None:
    run, _ = recorded
    stored = json.loads(loop.recording_path(SCENARIO, PROMPT_ID, dirs["recordings_dir"]).read_text())
    assert [turn["response"]["usage"] for turn in stored["turns"]] == [r["usage"] for r in script()]
    assert stored["usage"] == run.usage.model_dump(mode="json")


# ---------------------------------------------------------------- record, then replay


def test_a_recorded_run_replays_to_the_same_run_without_a_model(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    run, _ = recorded
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(loop, "live_transport", _must_not_be_called)
    assert loop.replay(SCENARIO, PROMPT_ID, **dirs) == run
    assert loop.run(SCENARIO, PROMPT_ID, **dirs) == run  # TRIAGE_MODE=replay


def test_replaying_twice_gives_the_same_bytes(recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]) -> None:
    first = loop.replay(SCENARIO, PROMPT_ID, **dirs).model_dump_json()
    assert loop.replay(SCENARIO, PROMPT_ID, **dirs).model_dump_json() == first


def test_replay_writes_nothing(recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]) -> None:
    before = {p: p.read_bytes() for p in dirs["recordings_dir"].rglob("*") if p.is_file()}
    loop.replay(SCENARIO, PROMPT_ID, **dirs)
    assert {p: p.read_bytes() for p in dirs["recordings_dir"].rglob("*") if p.is_file()} == before


def test_recordings_are_filed_by_prompt_and_scenario(recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]):
    path = loop.recording_path(SCENARIO, PROMPT_ID, dirs["recordings_dir"])
    assert path.is_file()
    assert path.relative_to(dirs["recordings_dir"]).parts == (PROMPT_ID, f"{SCENARIO}.json")


def _must_not_be_called(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("replay must never build a live client")


def test_a_missing_recording_fails_and_never_falls_back_to_a_live_call(
    dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "present-but-must-not-be-used")
    monkeypatch.setattr(loop, "live_transport", _must_not_be_called)
    for mode in ("replay", None):  # unset means replay
        if mode is None:
            monkeypatch.delenv("TRIAGE_MODE", raising=False)
        else:
            monkeypatch.setenv("TRIAGE_MODE", mode)
        with pytest.raises(loop.MissingRecording):
            loop.run(SCENARIO, PROMPT_ID, **dirs)
        with pytest.raises(loop.MissingRecording):
            loop.replay(SCENARIO, PROMPT_ID, **dirs)


def test_a_recording_of_another_scenario_does_not_answer_for_this_one(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]
) -> None:
    with pytest.raises(loop.MissingRecording):
        loop.replay("S-004", PROMPT_ID, **dirs)
    wrong = loop.recording_path("S-004", PROMPT_ID, dirs["recordings_dir"])
    wrong.write_bytes(loop.recording_path(SCENARIO, PROMPT_ID, dirs["recordings_dir"]).read_bytes())
    with pytest.raises(loop.MissingRecording):
        loop.replay("S-004", PROMPT_ID, **dirs)


def test_an_unknown_mode_is_refused(dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_MODE", "record")
    with pytest.raises(ValueError):
        loop.run(SCENARIO, PROMPT_ID, **dirs)


@pytest.mark.parametrize("mode", ["replay", None])
def test_recording_is_refused_outside_live_mode(
    mode: str | None, dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    if mode is None:
        monkeypatch.delenv("TRIAGE_MODE", raising=False)
    else:
        monkeypatch.setenv("TRIAGE_MODE", mode)
    model = Scripted(script())
    with pytest.raises(loop.LoopError):
        loop.record(SCENARIO, PROMPT_ID, send=model, **dirs)
    assert not model.requests and not dirs["recordings_dir"].exists()


# ---------------------------------------------------------------- the key: prompt, tool definitions, scenario


def test_the_key_changes_with_the_prompt_the_tool_definitions_the_scenario_and_the_model() -> None:
    tools = tool_definitions()
    base = loop.recording_key(PROMPT_TEXT, tools, SCENARIO)
    changed_tools = copy.deepcopy(tools)
    changed_tools[0]["description"] += " More."
    others = [
        loop.recording_key(PROMPT_TEXT + "One more rule.\n", tools, SCENARIO),
        loop.recording_key(PROMPT_TEXT, changed_tools, SCENARIO),
        loop.recording_key(PROMPT_TEXT, tools[:-1], SCENARIO),
        loop.recording_key(PROMPT_TEXT, tools, "S-004"),
        loop.recording_key(PROMPT_TEXT, tools, SCENARIO, model="another-model"),
    ]
    assert len({base.sha256, *(k.sha256 for k in others)}) == 6
    assert loop.recording_key(PROMPT_TEXT, copy.deepcopy(tools), SCENARIO) == base


def test_a_recording_made_with_another_prompt_counts_as_missing(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]
) -> None:
    (dirs["prompts_dir"] / f"{PROMPT_ID}.md").write_text(PROMPT_TEXT + "Edited in place.\n")
    with pytest.raises(loop.MissingRecording, match="prompt"):
        loop.replay(SCENARIO, PROMPT_ID, **dirs)


def test_a_recording_made_with_other_tool_definitions_counts_as_missing(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    changed = tool_definitions()
    changed[3]["description"] += " Changed."
    monkeypatch.setattr(loop, "tool_definitions", lambda: copy.deepcopy(changed))
    with pytest.raises(loop.MissingRecording, match="tool definitions"):
        loop.replay(SCENARIO, PROMPT_ID, **dirs)


def test_replay_fails_when_a_tool_now_answers_differently_from_what_the_model_saw(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def drifted(name: str, tool_input: dict, call_no: int) -> ToolCallRecord:
        record = run_tool(name, tool_input, call_no)
        return record.model_copy(update={"output": {"changed": True}}) if call_no == 1 else record

    monkeypatch.setattr(loop, "run_tool", drifted)
    with pytest.raises(loop.ReplayMismatch):
        loop.replay(SCENARIO, PROMPT_ID, **dirs)


def test_replay_fails_on_a_recording_cut_short(recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]):
    path = loop.recording_path(SCENARIO, PROMPT_ID, dirs["recordings_dir"])
    stored = json.loads(path.read_text())
    stored["turns"] = stored["turns"][:-1]
    path.write_text(json.dumps(stored))
    with pytest.raises(loop.ReplayMismatch):
        loop.replay(SCENARIO, PROMPT_ID, **dirs)


# ---------------------------------------------------------------- key hygiene (invariant 10)


def test_no_file_under_recordings_or_results_holds_key_material() -> None:
    assert loop.find_key_material(ROOT / "recordings", ROOT / "results") == []


def test_the_key_hygiene_scan_finds_a_planted_key(tmp_path: Path) -> None:
    (tmp_path / "recordings" / "p").mkdir(parents=True)
    clean = tmp_path / "recordings" / "p" / "S-001.json"
    dirty = tmp_path / "recordings" / "p" / "S-002.json"
    clean.write_text('{"text": "nothing to see"}')
    dirty.write_text(json.dumps({"headers": {"x-api-key": FAKE_KEY}}))
    assert loop.find_key_material(tmp_path / "recordings", tmp_path / "results") == [dirty]


def test_a_run_whose_responses_hold_key_material_is_not_written(dirs: dict[str, Path], live: None) -> None:
    model = Scripted([response([{"type": "text", "text": f"the key is {FAKE_KEY}"}], "end_turn")])
    with pytest.raises(loop.LoopError):
        loop.record(SCENARIO, PROMPT_ID, send=model, **dirs)
    assert loop.find_key_material(dirs["recordings_dir"]) == []
    assert not loop.recording_path(SCENARIO, PROMPT_ID, dirs["recordings_dir"]).exists()


def test_a_recording_holds_no_request_headers_or_environment(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]
) -> None:
    stored = json.loads(loop.recording_path(SCENARIO, PROMPT_ID, dirs["recordings_dir"]).read_text())
    assert set(stored) == {"recording_version", "key", "turns", "usage"}
    assert all(set(turn) == {"request_sha256", "response"} for turn in stored["turns"])
    assert not {"headers", "api_key", "x-api-key", "authorization"} & {k.lower() for k in _keys(stored)}


# ---------------------------------------------------------------- the committed recordings replay in CI


def test_there_is_a_committed_recording_to_replay() -> None:
    assert COMMITTED, "recordings/ holds no recording; CI would replay nothing"


@pytest.mark.parametrize("path", COMMITTED, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_every_committed_recording_replays_with_no_key_and_no_network(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def blocked(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("replay opened a network connection")

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("TRIAGE_MODE", "replay")
    monkeypatch.setattr(loop, "live_transport", _must_not_be_called)
    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, blocked)
    # Story #34: a recording replays with the request it was made with, and only with that one. The loop_v0
    # recordings are plain runs (story #30); the triage prompts' are structured (story #31: the proposal format is
    # part of every request). Each committed recording must replay as exactly one of the two.
    replayed = []
    for output_format in (None, output.proposal_format()):
        try:
            replayed.append((output_format, loop.run(path.stem, path.parent.name, output_format=output_format)))
        except loop.ReplayMismatch:
            continue
    assert len(replayed) == 1, f"{path.parent.name}/{path.stem} replays as {len(replayed)} kinds of run, not one"
    ((output_format, run),) = replayed
    assert run.scenario_id == path.stem and run.prompt_id == path.parent.name
    assert run.usage.api_turns >= 1
    assert all(c.tool_call_id == f"tc-{n:03d}" for n, c in enumerate(run.tool_calls, start=1))
    assert run == loop.replay(path.stem, path.parent.name, output_format=output_format)


def _keyless_replay_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"} | {"TRIAGE_MODE": "replay"}


def _cli_args(scenario_id: str, dirs: dict[str, Path]) -> list[str]:
    return [scenario_id, "--prompt", PROMPT_ID, "--prompts-dir", str(dirs["prompts_dir"]),
            "--recordings-dir", str(dirs["recordings_dir"])]  # fmt: skip


def test_the_command_line_replays_without_a_key_and_without_loading_the_sdk(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]
) -> None:
    """What CI does: no key in the environment, TRIAGE_MODE=replay, and the SDK is never even imported."""
    script_text = (
        "import sys; from triage.agent import loop; "
        f"code = loop.main({_cli_args(SCENARIO, dirs)!r}); "
        "assert 'anthropic' not in sys.modules, 'replay imported the SDK'; sys.exit(code)"
    )
    done = subprocess.run([sys.executable, "-c", script_text], capture_output=True, text=True, cwd=ROOT,
                          env=_keyless_replay_env(), check=False)  # fmt: skip
    assert done.returncode == 0, done.stderr
    printed = json.loads(done.stdout)
    assert printed["scenario_id"] == SCENARIO and printed["mode"] == "replay"
    assert {"api_turns", "input_tokens", "output_tokens", "cache_read_input_tokens",
            "cache_creation_input_tokens"} <= set(printed)  # fmt: skip


def test_the_command_line_fails_on_a_scenario_with_no_recording(
    recorded: tuple[loop.AgentRun, Scripted], dirs: dict[str, Path]
) -> None:
    command = [sys.executable, "-m", "triage.agent.loop", *_cli_args("S-004", dirs)]
    done = subprocess.run(command, capture_output=True, text=True, cwd=ROOT, env=_keyless_replay_env(), check=False)
    assert done.returncode != 0
    assert "recording" in done.stderr.lower() and not done.stdout


# ---------------------------------------------------------------- architecture (invariant 2)

ALLOWED_IMPORTS = {
    "__future__", "argparse", "collections.abc", "copy", "hashlib", "json", "os", "pathlib", "re", "sys", "typing",
    "pydantic", "anthropic", "triage.schema", "triage.tools", "triage.agent",
}  # fmt: skip


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: relative import; write the full module name"
            found |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
    return found


def test_there_are_agent_modules_to_check() -> None:
    assert AGENT_DIR / "loop.py" in SOURCES


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_an_agent_module_imports_only_from_the_allowed_list(path: Path) -> None:
    for module in _imports(path):
        assert any(module == ok or module.startswith(ok + ".") for ok in ALLOWED_IMPORTS), f"{path.name}: {module}"


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_an_agent_module_never_imports_review_audit_a_writer_or_the_unredacted_corpus(path: Path) -> None:
    for module in _imports(path):
        assert not module.startswith(("triage.review", "triage.audit", "triage.cli", "triage.x12", "triage.sim",
                                      "triage.baseline", "triage.tools.corpus", "triage.tools.readers",
                                      "triage.tools.schemas", "data", "scoring")), f"{path.name}: {module}"  # fmt: skip
        assert "audit" not in module and "render" not in module and "corpus" not in module, f"{path.name}: {module}"


def test_importing_the_loop_loads_no_sdk_review_audit_or_renderer() -> None:
    code = "import sys, json; import triage.agent.loop; print(json.dumps(sorted(sys.modules)))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=ROOT)
    loaded = set(json.loads(done.stdout))
    banned = [m for m in loaded if m.split(".")[0] in {"anthropic", "httpx", "httpx2", "requests", "scoring"}
              or m.startswith(("triage.review", "triage.audit", "triage.cli", "triage.x12.render_837p",
                               "triage.x12.render_277ca", "triage.sim.engine", "triage.sim.frontend"))]  # fmt: skip
    assert not banned, banned


def test_the_only_tools_the_loop_offers_are_the_read_only_ones() -> None:
    request = loop.build_request(PROMPT_TEXT, [{"role": "user", "content": "x"}])
    assert [tool["name"] for tool in request["tools"]] == [tool["name"] for tool in tool_definitions()]
    assert all(tool.get("strict") is True and "type" not in tool for tool in request["tools"])  # no server tools
