"""The agent loop with record/replay (story #30; CLAUDE.md invariants 2, 5 and 10; docs/SPEC.md §8).

One run = one scenario: the model is sent the prompt, the eight read-only tool definitions and the scenario ID; each
tool call it makes goes through `triage.tools.run_tool`; the run ends when the model stops calling tools.

Two modes, chosen by the environment variable TRIAGE_MODE:

- `replay` (the default, and the only mode CI uses): the model's answers come from a file under `recordings/`. No
  key is read, no connection is opened, the SDK is not imported. The tools run again, and every request the loop
  builds must hash to the one that was recorded, so a recording stops replaying as soon as the prompt, a tool
  definition or a tool output the model saw has changed. A missing or stale recording raises; nothing falls back
  to a live call.
- `live`: the model is called through the Anthropic SDK and the run is written to `recordings/`.

**Replay entry point for other lanes:** `replay(scenario_id, prompt_id) -> AgentRun`.

A recording is filed as `recordings/<prompt_id>/<scenario_id>.json` and carries its key: the SHA-256 of the prompt
text, of the tool definitions, the scenario ID and the model. What is sent to the model: no sampling parameter,
`tool_choice` auto, the same tools on every turn, history only ever appended to.

    TRIAGE_MODE=replay uv run python -m triage.agent.loop S-008 --prompt loop_v0
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from triage.schema import ToolCallRecord
from triage.tools import run_tool, tool_definitions

ROOT = Path(__file__).resolve().parents[3]
PROMPTS_DIR = ROOT / "prompts"
RECORDINGS_DIR = ROOT / "recordings"

MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 16000  # per response; a response cut off here ends the run as not completed
MAX_TURNS = 20  # API calls per run; a model still calling tools after this many is stopped
DEFAULT_PROMPT_ID = "triage_v2"  # the live prompt (story #34); a new version is a new file and a new value here
RECORDING_VERSION = 1
KEY_MARKER = "sk-ant"  # how an Anthropic key starts; never allowed under recordings/ or results/
MODES = ("replay", "live")

_SCENARIO_ID = re.compile(r"S-[0-9]{3}")
_PROMPT_ID = re.compile(r"[a-z0-9_]+")
_USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")

Request = dict[str, Any]  # the keyword arguments of one Messages API call
Response = dict[str, Any]  # one answer, as `anthropic.types.Message.to_dict()` gives it
Transport = Callable[[Request], Response]


class LoopError(RuntimeError):
    """The run could not be carried out or kept."""


class MissingRecording(LoopError):
    """Replay has no recording for this prompt, these tool definitions and this scenario (invariant 5)."""


class ReplayMismatch(LoopError):
    """A recording exists, but the loop no longer asks what was asked when it was made."""


class Usage(BaseModel):
    """Token counts as the API reported them, summed over the turns of one run. Counts only: no cost."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    api_turns: int
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int


class RecordingKey(BaseModel):
    """What a recording is valid for. `sha256` covers the other five fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sha256: str
    scenario_id: str
    model: str
    prompt_sha256: str
    tools_sha256: str


class AgentRun(BaseModel):
    """One run of the loop on one scenario, live or replayed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: str
    prompt_id: str
    model: str
    recording_key: str
    tool_calls: tuple[ToolCallRecord, ...]
    final_text: str | None  # the text of the last turn; None when it had none
    stop_reason: str | None  # the last turn's stop reason
    completed: bool  # True only when the model ended its turn itself (`end_turn`)
    usage: Usage


# ---------------------------------------------------------------- keys and files


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def recording_key(prompt_text: str, tools: Sequence[dict[str, Any]], scenario_id: str, model: str = MODEL) -> RecordingKey:
    parts = {"scenario_id": scenario_id, "model": model, "prompt_sha256": _sha256(prompt_text),
             "tools_sha256": _sha256(_canonical(list(tools)))}  # fmt: skip
    return RecordingKey(sha256=_sha256(_canonical(parts)), **parts)


def _check_ids(scenario_id: str, prompt_id: str) -> None:
    """Both IDs become part of a path, so their shape is checked before anything is read."""
    if not isinstance(scenario_id, str) or not _SCENARIO_ID.fullmatch(scenario_id):
        raise ValueError(f"scenario_id must look like S-001, got {scenario_id!r}")
    if not isinstance(prompt_id, str) or not _PROMPT_ID.fullmatch(prompt_id):
        raise ValueError(f"prompt_id must be lowercase letters, digits and underscores, got {prompt_id!r}")


def load_prompt(prompt_id: str, prompts_dir: Path = PROMPTS_DIR) -> str:
    return (prompts_dir / f"{prompt_id}.md").read_text(encoding="utf-8")


def recording_path(scenario_id: str, prompt_id: str, recordings_dir: Path = RECORDINGS_DIR) -> Path:
    _check_ids(scenario_id, prompt_id)
    return recordings_dir / prompt_id / f"{scenario_id}.json"


def find_key_material(*folders: Path) -> list[Path]:
    """Files under the folders that contain the start of an Anthropic key. A folder that does not exist has none."""
    marker = KEY_MARKER.encode()
    files = sorted(p for folder in folders if folder.is_dir() for p in folder.rglob("*") if p.is_file())
    return [p for p in files if marker in p.read_bytes()]


def mode() -> str:
    """`replay` unless TRIAGE_MODE says `live`."""
    value = os.environ.get("TRIAGE_MODE") or "replay"
    if value not in MODES:
        raise ValueError(f"TRIAGE_MODE must be one of {', '.join(MODES)}; got {value!r}")
    return value


# ---------------------------------------------------------------- the request and the loop


def build_request(system: str, messages: list[dict[str, Any]], model: str = MODEL,
                  output_format: dict[str, Any] | None = None) -> Request:  # fmt: skip
    """One Messages API call. No sampling parameter is sent and `tool_choice` is auto (invariant 5).

    `cache_control` asks the API to cache the prefix (tools, prompt, earlier turns), which the later turns of the
    same run then read; it changes the cost of a run, not what the model sees.

    `output_format` (story #31, `triage.agent.output`) asks for the final answer in a JSON schema, as
    `output_config.format`. Without it the key is not sent at all, which is the request of story #30.
    """
    request: Request = {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": system,
        "tools": tool_definitions(),
        "tool_choice": {"type": "auto"},
        "cache_control": {"type": "ephemeral"},
        "messages": messages,
    }
    if output_format is not None:
        request["output_config"] = {"format": output_format}
    return request


def _tool_result(block: dict[str, Any], record: ToolCallRecord) -> dict[str, Any]:
    """What the model is shown for one call: our call ID (which a proposal cites) and the tool's own output."""
    result: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": block["id"],
        "content": json.dumps({"tool_call_id": record.tool_call_id, "output": record.output}),
    }
    if record.is_error:
        result["is_error"] = True
    return result


def _total(responses: Sequence[Response]) -> Usage:
    counts = {field: sum(int((r.get("usage") or {}).get(field) or 0) for r in responses) for field in _USAGE_FIELDS}
    return Usage(api_turns=len(responses), **counts)


def _final_text(response: Response) -> str | None:
    texts = [block["text"] for block in response["content"] if block.get("type") == "text"]
    return "\n".join(texts) if texts else None


def _drive(scenario_id: str, system: str, send: Transport,
           output_format: dict[str, Any] | None = None) -> tuple[list[ToolCallRecord], list[dict[str, Any]]]:  # fmt: skip
    """Run the loop to its end. Returns the tool calls and, per API call, the request hash and the response."""
    messages: list[dict[str, Any]] = [{"role": "user", "content": f"Triage scenario {scenario_id}."}]
    calls: list[ToolCallRecord] = []
    turns: list[dict[str, Any]] = []
    for _ in range(MAX_TURNS):
        request = build_request(system, messages, output_format=output_format)
        response = send(request)
        turns.append({"request_sha256": _sha256(_canonical(request)), "response": response})
        if response["stop_reason"] != "tool_use":
            return calls, turns
        results = []
        for block in response["content"]:
            if block.get("type") == "tool_use":
                calls.append(run_tool(block["name"], block["input"], len(calls) + 1))
                results.append(_tool_result(block, calls[-1]))
        # The assistant turn goes back exactly as it came (thinking blocks included); results in one user message.
        messages = [*messages, {"role": "assistant", "content": response["content"]},
                    {"role": "user", "content": results}]  # fmt: skip
    raise LoopError(f"{scenario_id}: the model was still calling tools after {MAX_TURNS} turns; run stopped")


def _as_run(scenario_id: str, prompt_id: str, key: RecordingKey, calls: Sequence[ToolCallRecord],
            turns: Sequence[dict[str, Any]]) -> AgentRun:  # fmt: skip
    last = turns[-1]["response"]
    return AgentRun(
        scenario_id=scenario_id, prompt_id=prompt_id, model=key.model, recording_key=key.sha256,
        tool_calls=tuple(calls), final_text=_final_text(last), stop_reason=last["stop_reason"],
        completed=last["stop_reason"] == "end_turn", usage=_total([t["response"] for t in turns]),
    )  # fmt: skip


# ---------------------------------------------------------------- replay


def _load_recording(path: Path, key: RecordingKey) -> list[dict[str, Any]]:
    if not path.is_file():
        raise MissingRecording(f"no recording at {path.parent.name}/{path.name}; replay never calls a model")
    stored = json.loads(path.read_text(encoding="utf-8"))
    theirs = stored.get("key") or {}
    if stored.get("recording_version") != RECORDING_VERSION or theirs.get("sha256") != key.sha256:
        names = {"prompt_sha256": "prompt", "tools_sha256": "tool definitions", "scenario_id": "scenario",
                 "model": "model"}  # fmt: skip
        changed = [name for field, name in names.items() if theirs.get(field) != getattr(key, field)]
        raise MissingRecording(
            f"the recording at {path.parent.name}/{path.name} was made for another "
            f"{' and '.join(changed) or 'recording format'}; it must be recorded again"
        )
    return stored["turns"]


def _replay_transport(recorded: Sequence[dict[str, Any]], label: str) -> Transport:
    position = 0

    def send(request: Request) -> Response:
        nonlocal position
        if position >= len(recorded):
            raise ReplayMismatch(f"{label}: the loop asked for turn {position + 1}, the recording has {len(recorded)}")
        turn = recorded[position]
        position += 1
        if turn["request_sha256"] != _sha256(_canonical(request)):
            raise ReplayMismatch(
                f"{label}: request {position} differs from the recorded one (a tool output or the request shape "
                "has changed since the recording); it must be recorded again"
            )
        return turn["response"]

    return send


def replay(scenario_id: str, prompt_id: str = DEFAULT_PROMPT_ID, *, recordings_dir: Path = RECORDINGS_DIR,
           prompts_dir: Path = PROMPTS_DIR, output_format: dict[str, Any] | None = None) -> AgentRun:  # fmt: skip
    """The recorded run of one scenario, with no model call. Raises `MissingRecording` or `ReplayMismatch`.

    `output_format` must be the one the recording was made with (none for a plain run): it is part of every
    request, so another one is a `ReplayMismatch` on the first turn.
    """
    path = recording_path(scenario_id, prompt_id, recordings_dir)
    system = load_prompt(prompt_id, prompts_dir)
    key = recording_key(system, tool_definitions(), scenario_id)
    recorded = _load_recording(path, key)
    send = _replay_transport(recorded, f"{prompt_id}/{scenario_id}")
    calls, turns = _drive(scenario_id, system, send, output_format)
    if len(turns) != len(recorded):
        raise ReplayMismatch(f"{prompt_id}/{scenario_id}: the loop made {len(turns)} turns, {len(recorded)} recorded")
    return _as_run(scenario_id, prompt_id, key, calls, turns)


# ---------------------------------------------------------------- live


def live_transport(client: Any = None) -> Transport:
    """Calls the Messages API. The SDK is imported here and nowhere else; it reads the key from the environment."""
    if client is None:
        import anthropic

        client = anthropic.Anthropic()

    def send(request: Request) -> Response:
        return client.messages.create(**request).to_dict()

    return send


def _save(path: Path, key: RecordingKey, turns: Sequence[dict[str, Any]], usage: Usage) -> None:
    stored = {"recording_version": RECORDING_VERSION, "key": key.model_dump(mode="json"), "turns": list(turns),
              "usage": usage.model_dump(mode="json")}  # fmt: skip
    text = json.dumps(stored, indent=2, sort_keys=True) + "\n"
    if KEY_MARKER in text:
        raise LoopError(f"{path.name}: the run contains key material ({KEY_MARKER}...); nothing was written")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def record(scenario_id: str, prompt_id: str = DEFAULT_PROMPT_ID, *, send: Transport | None = None,
           recordings_dir: Path = RECORDINGS_DIR, prompts_dir: Path = PROMPTS_DIR,
           output_format: dict[str, Any] | None = None) -> AgentRun:  # fmt: skip
    """Run one scenario against the model and write its recording. Only when TRIAGE_MODE=live."""
    if mode() != "live":
        raise LoopError("recording calls a live model; it runs only with TRIAGE_MODE=live")
    path = recording_path(scenario_id, prompt_id, recordings_dir)
    system = load_prompt(prompt_id, prompts_dir)
    key = recording_key(system, tool_definitions(), scenario_id)
    calls, turns = _drive(scenario_id, system, send or live_transport(), output_format)
    run = _as_run(scenario_id, prompt_id, key, calls, turns)
    _save(path, key, turns, run.usage)
    return run


def run(scenario_id: str, prompt_id: str = DEFAULT_PROMPT_ID, *, recordings_dir: Path = RECORDINGS_DIR,
        prompts_dir: Path = PROMPTS_DIR, output_format: dict[str, Any] | None = None) -> AgentRun:  # fmt: skip
    """Replay, unless TRIAGE_MODE=live, in which case call the model and record."""
    action = record if mode() == "live" else replay
    return action(scenario_id, prompt_id, recordings_dir=recordings_dir, prompts_dir=prompts_dir,
                  output_format=output_format)  # fmt: skip


# ---------------------------------------------------------------- command line


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m triage.agent.loop", description="Run the agent on one scenario.")
    parser.add_argument("scenario_id")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT_ID, help="a file name under prompts/, without .md")
    parser.add_argument("--prompts-dir", type=Path, default=PROMPTS_DIR)
    parser.add_argument("--recordings-dir", type=Path, default=RECORDINGS_DIR)
    args = parser.parse_args(argv)
    try:
        result = run(args.scenario_id, args.prompt, recordings_dir=args.recordings_dir, prompts_dir=args.prompts_dir)
    except (LoopError, ValueError, FileNotFoundError) as exc:
        print(f"triage.agent.loop: {exc}", file=sys.stderr)
        return 1
    summary = {"mode": mode(), "scenario_id": result.scenario_id, "prompt_id": result.prompt_id,
               "stop_reason": result.stop_reason, "completed": result.completed,
               "tool_calls": [call.tool for call in result.tool_calls], **result.usage.model_dump(mode="json")}  # fmt: skip
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
