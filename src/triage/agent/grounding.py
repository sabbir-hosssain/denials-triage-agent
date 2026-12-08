"""The grounding checker (story #32; docs/SPEC.md §8; hard gate 1; CLAUDE.md invariant 3).

A proposal is grounded when all of these hold against the run it came from:

1. **scenario**: the proposal is about the run's scenario.
2. **citation**: every claim's `tool_call_id` is a call of this run, and so is every `tc-nnn` written in the
   rationale or in a statement.
3. **number**: every number in a claim's statement appears in the output of the call that claim cites, and every
   number in the rationale appears in the output of a call some claim cites.
4. **dollars**: `dollars_at_stake` is, character for character, the `dollars_at_stake` of a successful
   `compute_dollars_at_stake` call of this run for this scenario.

The checker verifies and nothing else. It computes no amount (invariant 1: this file has no arithmetic operator and
never handles `Decimal`), it never changes or repairs a proposal, and it reads no file but what a replay reads.

**What "a number" is.** The text is cut into tokens; anything without a digit is ignored.
- `tc-nnn` is a call ID (rule 2), not a number.
- `YYYY-MM-DD` is one date token.
- A run of digits, with an optional thousands comma and decimal part, standing on its own, is a number: `110.00`,
  `1,250.00`, the `45` of `CO-45`, the `0013` of `PT-0013`, the `008` of `S-008`.
- Letters and digits in one word are one identifier: `ZZ003`, `277CA`, `2nd`.
A digit or numeral character that is not one of 0-9 (full-width, another script, a superscript, a fraction sign) is
a number no tool wrote, so it always fails. Numbers written as words are not seen.

**What "appears in" means.** The same tokens are taken from every string and number **value** of the cited output
(never its keys, never the call's input, which the model wrote itself, and nothing at all from a call that returned
an error: its message repeats the input; such a call can be cited only by a statement without a number). A number matches when the digits are the
same after dropping thousands commas and trailing decimal zeros (`125` is `125.00`; `07` is not `7`). An identifier
matches whole, whatever the letter case. A date matches whole; a date in an output also offers its year, month and
day as written (`2026`, `02`, `03`). Nothing is added, subtracted, counted or converted: a number the model worked
out (a day count, a percentage, a sum) is not in any result and fails.

The limits of this reading (it finds a number, not what the number measures) are in decisions/32.md and pinned as
labelled rows in tests/agent/test_grounding.py.

**For lane:scoring:** `replay_grounded(scenario_id, prompt_id) -> tuple[TriageProposal, bool]`. Replay only.

    TRIAGE_MODE=replay uv run python -m triage.agent.grounding S-002 --prompt <prompt_id>
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from triage.agent import loop, output
from triage.schema import ToolCallRecord, TriageProposal

DOLLARS_TOOL = "compute_dollars_at_stake"
DOLLARS_FIELD = "dollars_at_stake"

Rule = Literal["scenario", "citation", "number", "dollars"]


class GroundingFailure(BaseModel):
    """One reason a proposal is not grounded."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule: Rule
    where: str  # scenario_id, rationale, claims[n] or dollars_at_stake
    detail: str


class GroundingVerdict(BaseModel):
    """The checker's answer for one proposal. Lane-local: other lanes read `replay_grounded`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: str  # the run's
    grounded: bool  # true exactly when `failures` is empty
    failures: tuple[GroundingFailure, ...]


# ---------------------------------------------------------------- tokens

_ALNUM = r"[^\W_]"  # a letter or a digit
_TOKEN = re.compile(
    rf"(?<!{_ALNUM})(?:"
    rf"(?P<call>tc-[0-9]{{3}})(?!{_ALNUM})"
    rf"|(?P<date>[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})(?![0-9])"
    rf"|(?P<number>(?:[0-9]{{1,3}}(?:,[0-9]{{3}})+|[0-9]+)(?:\.[0-9]+)?)(?!{_ALNUM})"
    rf"|(?P<word>{_ALNUM}*[0-9]{_ALNUM}*)"
    r")"
)


def _foreign_numerals(text: str) -> list[str]:
    """Numeral characters that are not 0-9. The tools write 0-9 only, so none of these is in a result."""
    return [ch for ch in dict.fromkeys(text) if ch.isnumeric() and not ch.isascii()]


def _number(literal: str) -> str:
    """A number as compared: no thousands commas, no trailing decimal zeros. Leading zeros are kept."""
    digits = literal.replace(",", "")
    return digits.rstrip("0").rstrip(".") if "." in digits else digits


def _tokens(text: str) -> Iterator[tuple[str, str]]:
    """(kind, value) for every token of the text that holds a digit; kind is call, date, number or word."""
    for match in _TOKEN.finditer(text):
        kind = match.lastgroup or ""
        value = match.group(kind)
        if kind == "number":
            value = _number(value)
        elif kind == "word":
            value = value.casefold()
        yield kind, value


def _strings(value: Any) -> Iterator[str]:
    """Every string and number value inside a JSON value, as text. Keys, booleans and nulls are left out."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, bool) or value is None:
        return
    elif isinstance(value, int | float):
        yield repr(value)
    elif isinstance(value, dict):
        for inner in value.values():
            yield from _strings(inner)
    elif isinstance(value, list | tuple):
        for inner in value:
            yield from _strings(inner)


def _offered(call: ToolCallRecord) -> frozenset[str]:
    """What a statement citing this call may contain: the tokens of the call's output.

    A call that failed offers nothing. Its error message repeats what the model sent (the code or ID it asked for),
    so a number in it is the model's own input, not a result. The call can still be cited by words without a number.
    """
    if call.is_error:
        return frozenset()
    found: set[str] = set()
    for text in _strings(call.output):
        for kind, value in _tokens(text):
            if kind == "call":
                continue
            found.add(value)
            if kind == "date":
                found.update(value.split("-"))
    return frozenset(found)


# ---------------------------------------------------------------- the rules


def _text_failures(where: str, text: str, offered: frozenset[str], run_ids: frozenset[str]) -> list[GroundingFailure]:
    """Rule 2 for the call IDs written in a text and rule 3 for its numbers, each reported once."""
    failures: dict[tuple[str, str], GroundingFailure] = {}
    for kind, value in _tokens(text):
        if kind == "call":
            if value not in run_ids:
                failures[kind, value] = GroundingFailure(rule="citation", where=where,
                                                         detail=f"{value} is not a tool call of this run")  # fmt: skip
        elif value not in offered:
            failures[kind, value] = GroundingFailure(rule="number", where=where,
                                                     detail=f"{value} is not in a cited tool result")  # fmt: skip
    for ch in _foreign_numerals(text):
        failures["other", ch] = GroundingFailure(rule="number", where=where,
                                                 detail=f"{ch} is not a digit a tool result is written with")  # fmt: skip
    return list(failures.values())


def _dollars_results(run: loop.AgentRun) -> list[str]:
    """The amounts this run's successful `compute_dollars_at_stake` calls returned for the run's scenario."""
    amounts = []
    for call in run.tool_calls:
        ours = isinstance(call.output, dict) and call.output.get("scenario_id") == run.scenario_id
        if call.tool == DOLLARS_TOOL and not call.is_error and ours and DOLLARS_FIELD in call.output:
            amounts.append(call.output[DOLLARS_FIELD])
    return amounts


def _dollars_failures(proposal: TriageProposal, run: loop.AgentRun) -> list[GroundingFailure]:
    written = proposal.model_dump(mode="json")[DOLLARS_FIELD]  # the two-place string the schema writes
    results = _dollars_results(run)
    if written in results:
        return []
    detail = f"{written} is not what {DOLLARS_TOOL} returned for {run.scenario_id} in this run"
    if not results:
        detail = f"the run has no successful {DOLLARS_TOOL} result for {run.scenario_id}"
    return [GroundingFailure(rule="dollars", where=DOLLARS_FIELD, detail=detail)]


def check(proposal: TriageProposal, run: loop.AgentRun) -> GroundingVerdict:
    """Every way this proposal is not grounded in this run. Changes neither of them."""
    failures: list[GroundingFailure] = []
    if proposal.scenario_id != run.scenario_id:
        failures.append(GroundingFailure(rule="scenario", where="scenario_id",
                                         detail=f"the proposal is about {proposal.scenario_id}, the run about "
                                                f"{run.scenario_id}"))  # fmt: skip
    by_id = {call.tool_call_id: call for call in run.tool_calls}
    run_ids = frozenset(by_id)
    cited: set[str] = set()
    for n, claim in enumerate(proposal.claims):
        call = by_id.get(claim.tool_call_id)
        if call is None:
            failures.append(GroundingFailure(rule="citation", where=f"claims[{n}]",
                                             detail=f"{claim.tool_call_id} is not a tool call of this run"))  # fmt: skip
            continue  # there is no result to look its numbers up in; the claim has already failed
        offered = _offered(call)
        cited.update(offered)
        failures.extend(_text_failures(f"claims[{n}]", claim.statement, offered, run_ids))
    failures.extend(_text_failures("rationale", proposal.rationale, frozenset(cited), run_ids))
    failures.extend(_dollars_failures(proposal, run))
    return GroundingVerdict(scenario_id=run.scenario_id, grounded=not failures, failures=tuple(failures))


def is_grounded(proposal: TriageProposal, run: loop.AgentRun) -> bool:
    return check(proposal, run).grounded


# ---------------------------------------------------------------- replay entry point for other lanes


def replay_grounded(scenario_id: str, prompt_id: str, *, recordings_dir: Path = loop.RECORDINGS_DIR,
                    prompts_dir: Path = loop.PROMPTS_DIR) -> tuple[TriageProposal, bool]:  # fmt: skip
    """The agent's replayed answer for one scenario and whether it is grounded. Never calls a model.

    The proposal comes back as it was written, grounded or not. Raises `loop.MissingRecording`,
    `loop.ReplayMismatch` or `output.NoProposal` (all `loop.LoopError`), as `output.replay_proposal` does.
    """
    run = output.replay_run(scenario_id, prompt_id, recordings_dir=recordings_dir, prompts_dir=prompts_dir)
    proposal = output.proposal_from_run(run)
    return proposal, is_grounded(proposal, run)


# ---------------------------------------------------------------- command line


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m triage.agent.grounding",
                                     description="Replay one scenario and print its grounding verdict.")  # fmt: skip
    parser.add_argument("scenario_id")
    parser.add_argument("--prompt", required=True, help="a file name under prompts/, without .md")
    parser.add_argument("--prompts-dir", type=Path, default=loop.PROMPTS_DIR)
    parser.add_argument("--recordings-dir", type=Path, default=loop.RECORDINGS_DIR)
    args = parser.parse_args(argv)
    try:
        run = output.replay_run(args.scenario_id, args.prompt, recordings_dir=args.recordings_dir,
                                prompts_dir=args.prompts_dir)  # fmt: skip
        verdict = check(output.proposal_from_run(run), run)
    except (loop.LoopError, ValueError, FileNotFoundError) as exc:
        print(f"triage.agent.grounding: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(verdict.model_dump(mode="json")))
    return 0 if verdict.grounded else 1


if __name__ == "__main__":
    raise SystemExit(main())
