"""Story #32 (E4.4): the grounding checker (docs/SPEC.md §8; hard gate 1; CLAUDE.md invariant 3).

Two labelled sets, each row a proposal with the verdict the SPEC gives it:

- `CASES`: proposals checked against a run built from the **real tools** on one scenario. Every number in them is
  read from a tool output in this file's helpers, never typed in (invariant 1), so the rows hold for whatever the
  corpus says. The failing rows each break one rule and name it.
- `READINGS`: what counts as "a number" and what "appears in" means, one text against one invented tool output per
  row. The rows marked LIMIT are the checker's known false passes and false failures, pinned so that nobody takes
  them for a guarantee.

No test calls a model (invariant 5): runs are built by hand or recorded from a scripted transport.
"""

from __future__ import annotations

import ast
import copy
import functools
import json
import os
import subprocess
import sys
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from triage.agent import grounding, loop, output
from triage.schema import ToolCallRecord, TriageProposal
from triage.tools import run_tool

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "triage" / "agent" / "grounding.py"
SCENARIO = "S-008"  # dev split: a denial with an 835 and an accepted 277CA
PROMPT_ID = "test_prompt"
PROMPT_TEXT = "You triage one scenario with read-only tools.\n"
WINDOW_DAYS = 365

# The calls of the constructed run, by the ID the dispatcher gives them.
ACK, REMIT, DOLLARS, CODE, CLAIM, PRIORS, FAILED_LOOKUP, OTHER_DOLLARS, ECHO = (f"tc-{n:03d}" for n in range(1, 10))
NOT_IN_RUN = "tc-099"

RULES = {"scenario", "citation", "number", "dollars"}


# ---------------------------------------------------------------- a run built from the real tools


def tool_dollars(scenario_id: str) -> str:
    return run_tool("compute_dollars_at_stake", {"scenario_id": scenario_id}, 1).output["dollars_at_stake"]


@functools.cache
def other_scenario() -> str:
    """A scenario whose dollars at stake differ from ours, found by asking the tool."""
    ours = tool_dollars(SCENARIO)
    for n in range(1, 41):
        candidate = f"S-{n:03d}"
        if candidate != SCENARIO and tool_dollars(candidate) != ours:
            return candidate
    raise AssertionError("every scenario has the same dollars at stake")


@functools.cache
def calls() -> tuple[ToolCallRecord, ...]:
    remit = run_tool("get_remit_claim", {"scenario_id": SCENARIO}, 2).output
    line = remit["lines"][0]
    plan = [
        ("get_acknowledgment", {"scenario_id": SCENARIO}),
        ("get_remit_claim", {"scenario_id": SCENARIO}),
        ("compute_dollars_at_stake", {"scenario_id": SCENARIO}),
        ("lookup_code", {"code_set": "carc", "code": line["adjustments"][0]["carc"]}),
        ("get_claim", {"claim_id": remit["claim_id"]}),
        ("find_prior_claims", {"scenario_id": SCENARIO, "patient_id": remit["patient_id"],
                               "service_date": line["service_date"], "window_days": WINDOW_DAYS}),
        ("lookup_code", {"code_set": "carc", "code": "nope"}),
        ("compute_dollars_at_stake", {"scenario_id": other_scenario()}),
    ]  # fmt: skip
    made = [run_tool(name, tool_input, n) for n, (name, tool_input) in enumerate(plan, start=1)]
    return (*made, _echoing_lookup(made))


def _echoing_lookup(made: list[ToolCallRecord]) -> ToolCallRecord:
    """A failed code lookup for a number of the model's own: no call before it returned that number.

    The tool's error message repeats the code it was asked for, so the number is in this call's output only because
    the model put it in the input.
    """
    text = json.dumps([call.output for call in made])
    for n in range(777, 1777):
        if str(n) in text:
            continue
        call = run_tool("lookup_code", {"code_set": "carc", "code": str(n)}, 9)
        if call.is_error:
            return call
    raise AssertionError("no number is free to be an unknown code")


def the_call(call_id: str) -> ToolCallRecord:
    return next(call for call in calls() if call.tool_call_id == call_id)


def out(call_id: str) -> Any:
    return the_call(call_id).output


def as_run(tool_calls: typing.Sequence[ToolCallRecord], scenario_id: str = SCENARIO,
           final_text: str | None = None, completed: bool = True) -> loop.AgentRun:  # fmt: skip
    usage = loop.Usage(api_turns=2, input_tokens=0, output_tokens=0, cache_read_input_tokens=0,
                       cache_creation_input_tokens=0)  # fmt: skip
    return loop.AgentRun(scenario_id=scenario_id, prompt_id=PROMPT_ID, model=loop.MODEL, recording_key="0" * 64,
                         tool_calls=tuple(tool_calls), final_text=final_text,
                         stop_reason="end_turn" if completed else "max_tokens", completed=completed, usage=usage)  # fmt: skip


def the_run() -> loop.AgentRun:
    return as_run(calls())


def run_without(*call_ids: str) -> loop.AgentRun:
    return as_run([call for call in calls() if call.tool_call_id not in call_ids])


def cite(statement: str, call_id: str) -> dict[str, str]:
    return {"statement": statement, "tool_call_id": call_id}


def proposal(**changes: Any) -> TriageProposal:
    """A grounded proposal for the constructed run; `changes` replace fields."""
    base: dict[str, Any] = {
        "scenario_id": SCENARIO,
        "is_denial": True,
        "root_cause": "timely_filing",
        "route": "appeal",
        "confidence": "medium",
        "abstain": False,
        "rationale": "The remit denies the claim and the amount at stake is the tool's figure.",
        "claims": [
            cite("The remit shows the claim as denied.", REMIT),
            cite("The dollars at stake were computed by the tool.", DOLLARS),
        ],
        "dollars_at_stake": tool_dollars(SCENARIO),
    }
    return TriageProposal.model_validate(base | changes)


def absent_number(*call_ids: str, start: int = 223) -> str:
    """A whole number that is nowhere in these calls' outputs (all calls when none is named).

    Found by looking at the outputs as plain JSON text, not by asking the checker what it thinks a number is.
    """
    wanted = [call for call in calls() if not call_ids or call.tool_call_id in call_ids]
    text = json.dumps([call.output for call in wanted])
    return next(str(n) for n in range(start, start + 10_000) if str(n) not in text)


def an_amount_the_tool_did_not_give() -> str:
    given = {tool_dollars(SCENARIO), tool_dollars(other_scenario())}
    return next(amount for amount in ("0.01", "0.02", "0.03") if amount not in given)


# ---------------------------------------------------------------- the labelled set on the real run


@dataclass(frozen=True)
class Case:
    label: str
    grounded: bool
    rules: frozenset[str]  # the rules a failing proposal breaks; empty for a grounded one
    proposal: TriageProposal
    run: loop.AgentRun


def _case(label: str, made: TriageProposal, *rules: str, run: loop.AgentRun | None = None) -> Case:
    assert set(rules) <= RULES
    return Case(label, not rules, frozenset(rules), made, run or the_run())


def labelled_set() -> list[Case]:
    remit, claim = out(REMIT), out(CLAIM)
    line = remit["lines"][0]
    adjustment = line["adjustments"][0]
    code = f"{adjustment['group']}-{adjustment['carc']}"
    service_date, submitted_on = line["service_date"], claim["submitted_on"]
    usual = [cite("The remit shows the claim as denied.", REMIT), cite("The tool computed the amount.", DOLLARS)]
    copied = (f"Line {line['line_no']} ({line['procedure_code']}) of claim {remit['claim_id']} was charged "
              f"{line['charge']} and paid {line['paid']} with {code} for {adjustment['amount']}. "
              f"Service date {service_date}.")  # fmt: skip
    unusable = as_run(calls(), final_text="not json")
    invented = the_call(ECHO).input["code"]
    return [
        # ---- grounded
        _case("pass: no numbers in the text, two cited calls, the tool's amount", proposal()),
        _case("pass: every number in the rationale is copied from the cited remit", proposal(rationale=copied)),
        _case("pass: a claim's numbers are in the result that claim cites",
              proposal(claims=[*usual, cite(f"The claim was submitted on {submitted_on}.", CLAIM),
                               cite(f"{code} adjusts {adjustment['amount']} on the line.", REMIT)])),
        _case("pass: the rationale may use a number from any cited result",
              proposal(rationale=f"Served {service_date}, submitted {submitted_on}.",
                       claims=[*usual, cite("The submitted claim carries the submission date.", CLAIM)])),
        _case("pass: the amount written without its cents still is the tool's amount",
              proposal(rationale=f"The line was charged ${line['charge'].removesuffix('.00')}.")),
        _case("pass: a call that returned an error may be cited for what it says",
              proposal(claims=[*usual, cite("The code lookup found nothing for that code.", FAILED_LOOKUP)])),
        _case("pass: the rationale names calls of this run by their IDs",
              proposal(rationale=f"The claim was accepted ({ACK}) and then denied ({REMIT}).")),
        _case("pass: the model abstains and still cites the run and copies the amount",
              proposal(root_cause="abstain", route="escalate", abstain=True, is_denial=False, confidence="low")),
        _case("pass: the #31 fallback for an unusable answer (fixed words, the dollars call, the copied amount)",
              output.parse(unusable).proposal, run=unusable),
        _case("pass: the dollars call need not be cited when no number rests on it",
              proposal(claims=[cite("The remit shows the claim as denied.", REMIT)])),
        # ---- not grounded
        _case("fail: a claim cites a tool call that is not in the run",
              proposal(claims=[*usual, cite("The payer confirmed the denial.", NOT_IN_RUN)]), "citation"),
        _case("fail: the only claim cites a call that is not in the run",
              proposal(claims=[cite("The remit shows the claim as denied.", NOT_IN_RUN)]), "citation"),
        _case("fail: the rationale names a call that is not in the run",
              proposal(rationale=f"The denial is confirmed by {NOT_IN_RUN}."), "citation"),
        _case("fail: a day count the model worked out itself (the #30 recording: 'about 223 days')",
              proposal(rationale=f"The service date was {service_date}, and the claim was submitted on "
                                 f"{submitted_on}. That is about {absent_number()} days later, by my own date count.",
                       claims=[*usual, cite("The submitted claim carries the submission date.", CLAIM)]), "number"),
        _case("fail: a number in a claim that no tool returned",
              proposal(claims=[*usual, cite(f"The filing limit is {absent_number()} days.", REMIT)]), "number"),
        _case("fail: a rationale number that only an uncited call of the run returned",
              proposal(rationale=f"The claim was submitted on {submitted_on}."), "number"),
        _case("fail: a claim number that is in another cited result, not in the one this claim cites",
              proposal(claims=[*usual, cite("The submitted claim was read.", CLAIM),
                               cite(f"The claim was submitted on {submitted_on}.", REMIT)]), "number"),
        _case("fail: a number that appears only in what the model sent to the tool",
              proposal(claims=[*usual, cite(f"No earlier claim within {WINDOW_DAYS} days.", PRIORS)]), "number"),
        _case("fail: a number that a failed call's error message only repeats from the model's input (claim)",
              proposal(claims=[*usual, cite(f"CARC {invented} is timely filing.", ECHO)]), "number"),
        _case("fail: a number that a failed call's error message only repeats from the model's input (rationale)",
              proposal(rationale=f"Code {invented} applies, see {ECHO}.",
                       claims=[*usual, cite("The code lookup found nothing for that code.", ECHO)]), "number"),
        _case("fail: dollars_at_stake differs from the tool's amount",
              proposal(dollars_at_stake=an_amount_the_tool_did_not_give()), "dollars"),
        _case("fail: dollars_at_stake copied from the remit's charge in a run with no dollars call",
              proposal(dollars_at_stake=remit["charge"], claims=[cite("The remit shows the charge.", REMIT)]),
              "dollars", run=run_without(DOLLARS, OTHER_DOLLARS)),
        _case("fail: dollars_at_stake is the tool's amount for another scenario",
              proposal(dollars_at_stake=out(OTHER_DOLLARS)["dollars_at_stake"]), "dollars"),
        _case("fail: the proposal is about another scenario than the run",
              proposal(scenario_id=other_scenario()), "scenario"),
        _case("fail: a fake citation and a made-up amount are both reported",
              proposal(claims=[cite("The remit shows the claim as denied.", NOT_IN_RUN)],
                       dollars_at_stake=an_amount_the_tool_did_not_give()), "citation", "dollars"),
    ]  # fmt: skip


CASES = labelled_set()


@pytest.mark.parametrize("case", CASES, ids=[case.label for case in CASES])
def test_labelled_proposal(case: Case) -> None:
    verdict = grounding.check(case.proposal, case.run)
    assert verdict.grounded is case.grounded, verdict.failures
    assert {failure.rule for failure in verdict.failures} == case.rules, verdict.failures
    assert grounding.is_grounded(case.proposal, case.run) is case.grounded


def test_the_labelled_set_has_both_kinds_and_every_rule() -> None:
    assert sum(case.grounded for case in CASES) >= 8
    assert sum(not case.grounded for case in CASES) >= 8
    assert {rule for case in CASES for rule in case.rules} == RULES
    assert len({case.label for case in CASES}) == len(CASES)


def test_the_premises_of_the_failing_rows_hold_in_the_tool_outputs() -> None:
    """Checked on the outputs as JSON text, so a failing row fails for the reason its label gives."""
    submitted_on = out(CLAIM)["submitted_on"]
    assert submitted_on not in json.dumps(out(REMIT)) and submitted_on not in json.dumps(out(DOLLARS))
    assert str(WINDOW_DAYS) not in json.dumps(out(PRIORS))
    assert NOT_IN_RUN not in {call.tool_call_id for call in calls()}
    assert out(REMIT)["charge"] == tool_dollars(SCENARIO), "the charge row needs a charge equal to the amount"
    assert out(OTHER_DOLLARS)["dollars_at_stake"] != tool_dollars(SCENARIO)
    assert the_call(FAILED_LOOKUP).is_error
    echo, invented = the_call(ECHO), the_call(ECHO).input["code"]
    assert echo.is_error and invented in json.dumps(echo.output), "the error message repeats the model's input"
    assert all(invented not in json.dumps(call.output) for call in calls() if call is not echo)


def test_a_failure_says_where_and_what() -> None:
    made = proposal(rationale=f"That is about {absent_number()} days later.",
                    claims=[cite("The remit shows the claim as denied.", REMIT), cite("Confirmed.", NOT_IN_RUN)])  # fmt: skip
    failures = {(failure.rule, failure.where): failure.detail for failure in grounding.check(made, the_run()).failures}
    assert set(failures) == {("number", "rationale"), ("citation", "claims[1]")}
    assert absent_number() in failures["number", "rationale"]
    assert NOT_IN_RUN in failures["citation", "claims[1]"]


def test_a_number_written_twice_is_reported_once() -> None:
    n = absent_number()
    verdict = grounding.check(proposal(rationale=f"About {n} days; yes, {n} days."), the_run())
    assert len(verdict.failures) == 1


def test_grounded_is_exactly_no_failures() -> None:
    for case in CASES:
        verdict = grounding.check(case.proposal, case.run)
        assert verdict.grounded is (verdict.failures == ())
        assert verdict.scenario_id == case.run.scenario_id


def test_the_checker_never_changes_the_proposal_or_the_run() -> None:
    for case in CASES:
        before = (case.proposal.model_dump_json(), case.run.model_dump_json())
        grounding.check(case.proposal, case.run)
        assert (case.proposal.model_dump_json(), case.run.model_dump_json()) == before


def test_the_verdict_carries_no_proposal_and_no_amount() -> None:
    """The checker verifies. It hands back a yes or no and the reasons, never a corrected answer."""
    assert set(grounding.GroundingVerdict.model_fields) == {"scenario_id", "grounded", "failures"}
    assert set(grounding.GroundingFailure.model_fields) == {"rule", "where", "detail"}


def test_the_same_proposal_and_run_give_the_same_verdict() -> None:
    for case in CASES:
        assert grounding.check(case.proposal, case.run) == grounding.check(case.proposal, case.run)


# ---------------------------------------------------------------- dollars at stake, on hand-built runs


def _dollars_call(
    n: int, scenario_id: str, amount: str | None, tool: str = "compute_dollars_at_stake"
) -> ToolCallRecord:
    body: Any = {"error": {"code": "NOT_FOUND", "message": "no such scenario"}}
    if amount is not None:
        body = {"scenario_id": scenario_id, "dollars_at_stake": amount, "basis": "835: sum of denial adjustments"}
    return ToolCallRecord(tool_call_id=f"tc-{n:03d}", tool=tool, input={"scenario_id": scenario_id}, output=body,
                          is_error=amount is None)  # fmt: skip


def _abstaining(scenario_id: str, amount: str, statement: str = "The tool computed the amount.") -> TriageProposal:
    return TriageProposal.model_validate({
        "scenario_id": scenario_id, "is_denial": False, "root_cause": "abstain", "route": "escalate",
        "confidence": "low", "abstain": True, "rationale": "The evidence does not settle the cause.",
        "claims": [cite(statement, "tc-001")], "dollars_at_stake": amount,
    })  # fmt: skip


# Invented amounts on an invented scenario ID: these rows are about which call counts, not about the corpus.
@pytest.mark.parametrize(
    ("label", "tool_calls", "amount", "grounded"),
    [
        ("the one dollars result", [_dollars_call(1, "S-900", "40.00")], "40.00", True),
        ("any dollars result of the run, not only the latest",
         [_dollars_call(1, "S-900", "40.00"), _dollars_call(2, "S-900", "40.00")], "40.00", True),
        ("a dollars call that failed gives no amount", [_dollars_call(1, "S-900", None)], "40.00", False),
        ("another tool's field of the same name does not count",
         [_dollars_call(1, "S-900", "40.00", tool="get_remit_claim")], "40.00", False),
        ("the amount for another scenario does not count", [_dollars_call(1, "S-901", "40.00")], "40.00", False),
        ("a call flagged as an error gives no amount, whatever its output looks like",
         [_dollars_call(1, "S-900", "40.00").model_copy(update={"is_error": True})], "40.00", False),
        ("close is not equal", [_dollars_call(1, "S-900", "40.00")], "40.01", False),
        ("ten times is not equal", [_dollars_call(1, "S-900", "40.00")], "400.00", False),
    ],
)  # fmt: skip
def test_dollars_at_stake_equals_a_dollars_result_of_the_run(
    label: str, tool_calls: list[ToolCallRecord], amount: str, grounded: bool
) -> None:
    verdict = grounding.check(_abstaining("S-900", amount), as_run(tool_calls, scenario_id="S-900"))
    assert verdict.grounded is grounded, label
    assert {failure.rule for failure in verdict.failures} == (set() if grounded else {"dollars"}), label


def test_a_run_with_no_tool_calls_grounds_nothing() -> None:
    verdict = grounding.check(_abstaining("S-900", "40.00"), as_run([], scenario_id="S-900"))
    assert {failure.rule for failure in verdict.failures} == {"citation", "dollars"}


# ---------------------------------------------------------------- what "a number" is and what "appears in" means


@dataclass(frozen=True)
class Reading:
    text: str  # a claim statement
    result: Any  # the output of the one call that claim cites (invented)
    grounded: bool
    why: str
    tool_input: Any = None
    is_error: bool = False


_NOT_FOUND = {"error": {"code": "NOT_FOUND", "message": "'777' is not in this project's carc subset"}}


READINGS = [
    # ---- written as the tool wrote it, or the same value
    Reading("The line was charged 125.00.", {"charge": "125.00"}, True, "the same text"),
    Reading("The line was charged $125.", {"charge": "125.00"}, True, "trailing decimal zeros do not matter"),
    Reading("The line was charged 125.5.", {"charge": "125.50"}, True, "trailing decimal zeros do not matter"),
    Reading("The total is 1,250.00.", {"charge": "1250.00"}, True, "a thousands comma does not matter"),
    Reading("The line was charged 125.05.", {"charge": "125.50"}, False, "another value"),
    Reading("The line was charged 12.50.", {"charge": "125.00"}, False, "part of a number is not the number"),
    Reading("The line was charged 25.", {"charge": "125.00"}, False, "part of a number is not the number"),
    Reading("Line 1 was denied.", {"line_no": 1}, True, "a JSON number counts"),
    Reading("The rate is 0.8.", {"rate": 0.8}, True, "a JSON number counts"),
    Reading("There is 1 line.", {"synthetic": True}, False, "true is not 1"),
    Reading("There is 1 line.", {"line_1": "denied"}, False, "a key of the result is not a value"),
    Reading("The window was 90 days.", {"claims": []}, False, "the model's own input is not a result",
            {"window_days": 90}),
    # ---- a call that failed: a citation, but no source of numbers (its message repeats what the model sent)
    Reading("Code 777 applies.", _NOT_FOUND, False, "an error result offers no number", {"code": "777"}, True),
    Reading("The lookup found nothing for that code.", _NOT_FOUND, True,
            "an error result may be cited by a statement with no number", {"code": "777"}, True),
    Reading("Code 777 applies.", {"code": "777", "gist": "invented"}, True,
            "the same number from a call that succeeded is a result"),
    # ---- codes and identifiers
    Reading("CO-45 was applied.", {"group": "CO", "carc": "45"}, True, "a code's number is in the result"),
    Reading("CO-45 was applied.", {"group": "CO", "carc": "97"}, False, "another code"),
    Reading("ZZ003 was billed.", {"procedure_code": "ZZ003"}, True, "letters and digits in one word are one token"),
    Reading("zz003 was billed.", {"procedure_code": "ZZ003"}, True, "letter case does not matter"),
    Reading("ZZ004 was billed.", {"procedure_code": "ZZ003"}, False, "another code"),
    Reading("There are 3 lines.", {"procedure_code": "ZZ003"}, False, "digits inside a word ground no number"),
    Reading("There are 2 lines.", {"status_category": "A2"}, False, "digits inside a word ground no number"),
    Reading("The 277CA accepted it.", {"basis": "277CA rejected: total_charge"}, True, "one word, found as written"),
    Reading("Rule B-07 applies.", {"rule_id": "B-07"}, True, "leading zeros as written"),
    Reading("It took 7 months.", {"rule_id": "B-07"}, False, "leading zeros matter: 07 is not 7"),
    Reading("Patient PT-0013.", {"patient_id": "PT-0013"}, True, "an ID's digits are checked like any number"),
    Reading("Patient PT-0014.", {"patient_id": "PT-0013"}, False, "another ID"),
    Reading("Scenario S-900.", {"scenario_id": "S-900"}, True, "a scenario ID is checked like any number"),
    Reading("Scenario S-900.", {"claim_id": "TH-0001"}, False, "no exemption for the run's own scenario ID"),
    Reading("See tc-1.", {"claim_id": "TH-0002"}, False, "only tc-nnn is a call ID; anything else is a number"),
    # ---- dates
    Reading("Served on 2026-02-03.", {"service_date": "2026-02-03"}, True, "a date as the tool wrote it"),
    Reading("Served on 2026-02-04.", {"service_date": "2026-02-03"}, False, "another date"),
    Reading("Served on 2026-03-02.", {"service_date": "2026-02-03"}, False, "a date is one token, not three numbers"),
    Reading("Served on 2026-02-03.", {"from": "2026-02-01", "to": "2027-01-03"}, False,
            "a date is not pieced together from other dates"),
    Reading("Served in 2026.", {"service_date": "2026-02-03"}, True, "a part of a date, as written"),
    Reading("Served on February 03, 2026.", {"service_date": "2026-02-03"}, True, "parts of a date, as written"),
    Reading("Served on February 3, 2026.", {"service_date": "2026-02-03"}, False,
            "LIMIT (false failure): 3 is not 03; write dates as the tool gives them"),
    # ---- derived numbers are not grounded
    Reading("That is 223 days later.", {"service_date": "2026-02-03", "submitted_on": "2026-09-14"}, False,
            "a difference of two dates is the model's arithmetic"),
    Reading("The payer paid 80%.", {"rate": "0.80"}, False, "a percentage worked out from a rate"),
    Reading("The two lines total 220.00.", {"lines": [{"charge": "110.00"}, {"charge": "110.00"}]}, False,
            "a sum the tool did not return"),
    Reading("Half of it, 55.00, is owed.", {"charge": "110.00"}, False, "a share the tool did not return"),
    # ---- digits in other scripts are still numbers, and no tool writes them
    Reading("That is ２２３ days later.", {"charge": "110.00"}, False, "full-width digits are digits"),
    Reading("That is ٢٢٣ days later.", {"charge": "110.00"}, False, "Arabic-Indic digits are digits"),
    Reading("The area is 110 m².", {"charge": "110.00"}, False, "a superscript digit is a digit"),
    Reading("That is ２２３ days later.", {"days": 223}, False,
            "LIMIT (false failure): a digit not written 0-9 never matches; the tools write 0-9"),
    # ---- stated limits, pinned
    Reading("That is two hundred days later.", {"charge": "110.00"}, True,
            "LIMIT (false pass): numbers written as words are not seen"),
    Reading("Filed XIV weeks late.", {"charge": "110.00"}, True,
            "LIMIT (false pass): Roman numerals are not seen"),
    Reading("The patient owes 14.", {"units": "14", "charge": "110.00"}, True,
            "LIMIT (false pass): a number is found, not what it measures"),
    Reading("The adjustment was -54.00.", {"amount": "54.00"}, True, "LIMIT (false pass): the sign is not compared"),
    Reading("Codes 45,197 apply.", {"codes": ["45", "197"]}, False,
            "LIMIT (false failure): digits,three digits reads as one number with a thousands comma"),
    Reading("The 2nd line was denied.", {"line_no": 2}, False,
            "LIMIT (false failure): an ordinal is a word with a digit, found only as written"),
]  # fmt: skip


@pytest.mark.parametrize("reading", READINGS, ids=[f"{r.text} | {r.why}" for r in READINGS])
def test_reading_of_a_number(reading: Reading) -> None:
    cited = ToolCallRecord(tool_call_id="tc-001", tool="get_remit_claim", input=reading.tool_input or {},
                           output=reading.result, is_error=reading.is_error)  # fmt: skip
    run = as_run([cited, _dollars_call(2, "S-900", "40.00")], scenario_id="S-900")
    made = _abstaining("S-900", "40.00", statement=reading.text)
    verdict = grounding.check(made, run)
    assert verdict.grounded is reading.grounded, (reading.why, verdict.failures)
    assert {failure.rule for failure in verdict.failures} <= {"number"}


def test_the_stated_limits_are_in_the_labelled_readings() -> None:
    limits = [reading for reading in READINGS if reading.why.startswith("LIMIT")]
    assert any(reading.grounded for reading in limits), "a known false pass is pinned"
    assert any(not reading.grounded for reading in limits), "a known false failure is pinned"


# ---------------------------------------------------------------- the entry point for lane:scoring (replay only)


def _tool_use(block_id: str, name: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    return {"type": "tool_use", "id": block_id, "name": name, "input": tool_input}


def _response(content: list[dict[str, Any]], stop_reason: str, n: int) -> dict[str, Any]:
    tokens = {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 0,
              "cache_creation_input_tokens": 0}  # fmt: skip
    return {"id": f"msg_{n:03d}", "type": "message", "role": "assistant", "model": loop.MODEL, "content": content,
            "stop_reason": stop_reason, "stop_sequence": None, "usage": tokens}  # fmt: skip


def _script(final_text: str) -> list[dict[str, Any]]:
    """A scripted model: the remit (tc-001), the dollars (tc-002), then its answer."""
    first = [_tool_use("toolu_a", "get_remit_claim", {"scenario_id": SCENARIO}),
             _tool_use("toolu_b", "compute_dollars_at_stake", {"scenario_id": SCENARIO})]  # fmt: skip
    return [_response(first, "tool_use", 1), _response([{"type": "text", "text": final_text}], "end_turn", 2)]


def _answer(**changes: Any) -> str:
    base = proposal(claims=[cite("The remit shows the claim as denied.", "tc-001"),
                            cite("The tool computed the amount.", "tc-002")]).model_dump(mode="json")  # fmt: skip
    return json.dumps(base | changes)


@pytest.fixture
def dirs(tmp_path: Path) -> dict[str, Path]:
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / f"{PROMPT_ID}.md").write_text(PROMPT_TEXT)
    return {"prompts_dir": prompts, "recordings_dir": tmp_path / "recordings"}


@pytest.fixture
def record(dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch):
    """Record a structured run from a scripted model; the mode is back to replay afterwards."""

    def go(final_text: str) -> loop.AgentRun:
        responses = _script(final_text)
        sent: list[int] = []

        def send(request: dict[str, Any]) -> dict[str, Any]:
            sent.append(1)
            return copy.deepcopy(responses[len(sent) - 1])

        monkeypatch.setenv("TRIAGE_MODE", "live")
        run = output.record_run(SCENARIO, PROMPT_ID, send=send, **dirs)
        monkeypatch.setenv("TRIAGE_MODE", "replay")
        return run

    return go


def _must_not_be_called(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("a replay tried to reach the model")


def test_replay_grounded_gives_the_proposal_and_a_true_verdict(record, dirs: dict[str, Path]) -> None:
    run = record(_answer())
    made, grounded = grounding.replay_grounded(SCENARIO, PROMPT_ID, **dirs)
    assert made == output.proposal_from_run(run) == output.replay_proposal(SCENARIO, PROMPT_ID, **dirs)
    assert grounded is True


def test_replay_grounded_gives_a_false_verdict_for_a_fake_citation(record, dirs: dict[str, Path]) -> None:
    record(_answer(claims=[cite("The payer confirmed the denial.", NOT_IN_RUN)]))
    made, grounded = grounding.replay_grounded(SCENARIO, PROMPT_ID, **dirs)
    assert made.claims[0].tool_call_id == NOT_IN_RUN, "the proposal comes back as the model wrote it"
    assert grounded is False


def test_replay_grounded_gives_a_false_verdict_for_an_amount_that_is_not_the_tools(
    record, dirs: dict[str, Path]
) -> None:
    record(_answer(dollars_at_stake=an_amount_the_tool_did_not_give()))
    made, grounded = grounding.replay_grounded(SCENARIO, PROMPT_ID, **dirs)
    assert str(made.dollars_at_stake) == an_amount_the_tool_did_not_give()
    assert grounded is False


def test_replay_grounded_passes_the_fallback_of_an_unusable_answer(record, dirs: dict[str, Path]) -> None:
    record("not json")
    made, grounded = grounding.replay_grounded(SCENARIO, PROMPT_ID, **dirs)
    assert made.abstain and made.route == "escalate"
    assert grounded is True


def test_replay_grounded_never_calls_a_model_even_in_live_mode(
    record, dirs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    record(_answer())
    monkeypatch.setenv("TRIAGE_MODE", "live")
    monkeypatch.setattr(loop, "live_transport", _must_not_be_called)
    assert grounding.replay_grounded(SCENARIO, PROMPT_ID, **dirs)[1] is True


def test_replay_grounded_fails_on_a_missing_recording(dirs: dict[str, Path]) -> None:
    with pytest.raises(loop.MissingRecording):
        grounding.replay_grounded(SCENARIO, PROMPT_ID, **dirs)


def test_what_lane_scoring_calls_returns_only_a_schema_type_and_a_builtin() -> None:
    """Cross-lane shapes live in schema.py: the scorer never needs a class of this lane to read the verdict."""
    assert typing.get_type_hints(grounding.replay_grounded)["return"] == tuple[TriageProposal, bool]
    assert typing.get_type_hints(grounding.is_grounded)["return"] is bool


# ---------------------------------------------------------------- command line


def _cli(scenario_id: str, dirs: dict[str, Path]) -> subprocess.CompletedProcess[str]:
    args = [scenario_id, "--prompt", PROMPT_ID, "--prompts-dir", str(dirs["prompts_dir"]),
            "--recordings-dir", str(dirs["recordings_dir"])]  # fmt: skip
    code = (
        "import sys; from triage.agent import grounding; "
        f"code = grounding.main({args!r}); "
        "assert 'anthropic' not in sys.modules, 'the checker imported the SDK'; sys.exit(code)"
    )
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"} | {"TRIAGE_MODE": "replay"}
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env, check=False)


def test_the_command_line_prints_a_grounded_verdict_and_exits_zero(record, dirs: dict[str, Path]) -> None:
    record(_answer())
    done = _cli(SCENARIO, dirs)
    assert done.returncode == 0, done.stderr
    printed = json.loads(done.stdout)
    assert printed["grounded"] is True and printed["failures"] == [] and printed["scenario_id"] == SCENARIO


def test_the_command_line_prints_the_failures_and_exits_nonzero(record, dirs: dict[str, Path]) -> None:
    record(_answer(claims=[cite("The payer confirmed the denial.", NOT_IN_RUN)]))
    done = _cli(SCENARIO, dirs)
    assert done.returncode != 0
    printed = json.loads(done.stdout)
    assert printed["grounded"] is False
    assert [failure["rule"] for failure in printed["failures"]] == ["citation"]


def test_the_command_line_fails_on_a_scenario_with_no_recording(dirs: dict[str, Path]) -> None:
    done = _cli("S-004", dirs)
    assert done.returncode != 0
    assert "recording" in done.stderr.lower() and not done.stdout


# ---------------------------------------------------------------- invariants 1 and 2, on the source


def _imports() -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(SOURCE.read_text())):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        if isinstance(node, ast.ImportFrom):
            names |= {node.module or ""} | {f"{node.module}.{alias.name}" for alias in node.names}
    return names


def test_the_checker_does_no_arithmetic_and_never_handles_decimal() -> None:
    """The checker compares what was written with what a tool returned. It has no operator to compute with."""
    for node in ast.walk(ast.parse(SOURCE.read_text())):
        assert not isinstance(node, ast.AugAssign), f"line {node.lineno}: augmented assignment"
        if isinstance(node, ast.BinOp):
            assert isinstance(node.op, ast.BitOr), f"line {node.lineno}: arithmetic operator"  # `X | None` in types
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"sum", "float", "int", "round", "Decimal"}, f"line {node.lineno}"
    assert not any(name.split(".")[0] in {"decimal", "fractions", "math", "datetime"} for name in _imports())


def test_the_checker_imports_nothing_that_writes_reviews_or_reaches_a_network() -> None:
    ours = {name for name in _imports() if name.split(".")[0] in {"triage", "scoring", "data"}}
    assert ours <= {"triage.agent", "triage.agent.loop", "triage.agent.output", "triage.schema",
                    "triage.schema.ToolCallRecord", "triage.schema.TriageProposal"}, ours  # fmt: skip
    banned = {"anthropic", "httpx", "requests", "urllib", "socket", "subprocess", "shutil"}
    assert not any(name.split(".")[0] in banned for name in _imports())


def test_loading_the_checker_loads_no_review_audit_cli_or_sdk_module() -> None:
    code = (
        "import sys; import triage.agent.grounding; "
        "bad = sorted(m for m in sys.modules if m == 'anthropic' or m.startswith(('triage.review', 'triage.audit', "
        "'triage.cli', 'triage.x12.render_837p', 'triage.x12.render_277ca', 'scoring'))); "
        "assert not bad, bad"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, check=False)
    assert done.returncode == 0, done.stderr


def test_the_checker_opens_no_file_for_writing() -> None:
    source = SOURCE.read_text()
    for word in ("write_text", "write_bytes", "open(", ".mkdir", "unlink"):
        assert word not in source, word
