"""Model-facing tool definitions with strict input schemas (docs/TOOLS.md convention 1).

Every property is required; an optional input is `anyOf [type, null]`; every object closes with
`additionalProperties: false`; no `pattern`, `format`, length or range keyword. Formats (a scenario ID, a date) are
checked by the tool itself, which answers `INVALID_INPUT`. `strict: true` asks the API to hold the model to the
schema; `check_input` holds every caller to it, so a tool body only ever sees input of the right shape.

Re-checked against the current tool-use documentation on 2026-12-08 (decisions/29.md).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from triage.tools.errors import ToolError

CODE_SETS = ("carc", "rarc", "group", "claim_status", "hcpcs_l2", "icd10cm")

_SCENARIO_ID = {"type": "string", "description": "The scenario being triaged, for example S-001."}


def _strict(**properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _tool(name: str, description: str, **properties: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "description": description, "strict": True, "input_schema": _strict(**properties)}


DEFINITIONS: dict[str, dict[str, Any]] = {
    d["name"]: d
    for d in (
        _tool(
            "get_remit_claim",
            "Read the claim as the payer adjudicated it on this scenario's 835 remittance: status, charge, paid "
            "amount, patient responsibility, and every adjustment (group, CARC, amount) and remark code at claim and "
            "line level. Patients appear as IDs. Returns NOT_FOUND when the scenario has no 835, which is the case "
            "when the claim was rejected at the front end and never processed.",
            scenario_id=_SCENARIO_ID,
        ),
        _tool(
            "get_acknowledgment",
            "Read the payer's 277CA acknowledgment for this scenario's claim: whether the claim was accepted for "
            "processing or rejected at the front end, with the claim status category and code, the payer's message "
            "and the claim's total charge. Returns {\"acknowledgment\": null} when none was issued.",
            scenario_id=_SCENARIO_ID,
        ),
        _tool(
            "get_claim",
            "Read the claim as the provider submitted it: the submission date, the coverage billed (payer and member "
            "ID), the diagnosis codes, the prior authorization reference if one was sent, and each service line "
            "with its procedure code, modifiers, units, charge and service date. The patient and the providers "
            "appear as IDs, never names. Take the claim_id from get_acknowledgment or get_remit_claim. Returns "
            "NOT_FOUND for a claim ID that is not a submitted claim on file, which includes the earlier claims "
            "find_prior_claims lists that have no claim file of their own.",
            claim_id={"type": "string", "description": "The claim's ID exactly as it appears, for example TH-0001."},
        ),
        _tool(
            "lookup_code",
            "Look up a short plain-language description of one code from this project's code subsets, with a link "
            "to the public source. Use it for adjustment group codes, CARCs, RARCs, 277CA claim status categories "
            "and codes, procedure codes and diagnosis codes. Returns NOT_FOUND for a code outside the subset. It "
            "describes the code only; it does not say what caused a denial or what to do about it.",
            code_set={
                "type": "string",
                "enum": list(CODE_SETS),
                "description": "Which list the code belongs to. claim_status covers both status categories (A6) and "
                "status codes (562). hcpcs_l2 covers procedure codes, including the fictional ZZ codes.",
            },
            code={"type": "string", "description": "The code exactly as it appears, for example 45, N130 or ZZ003."},
        ),
        _tool(
            "get_payer_rules",
            "Read a payer's rule entries: the front-end edits and adjudication rules this fictional payer applies, "
            "each with its ID, type, parameters (for example a filing limit in days or a list of procedure codes), "
            "the codes it emits and a plain-language note. Pass a rule_type to get only rules of that type, or null "
            "for all of them.",
            payer_id={"type": "string", "description": "The payer's ID, for example SH-PLAN-A."},
            rule_type={
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "description": "A rule type such as timely_filing_days, prior_auth_required or cost_share; null "
                "returns every rule.",
            },
        ),
        _tool(
            "get_coverage",
            "Read a member's coverage records on a date. `all` lists every coverage record of the patient who holds "
            "this member ID, including ended ones and coverage with other payers; `active` lists those in force on "
            "the date. Use it to see whether coverage was active on a service date, whether it changed, and which "
            "payer is primary.",
            member_id={"type": "string", "description": "The member ID from the claim or the remittance."},
            on_date={"type": "string", "description": "The date to check, as YYYY-MM-DD; usually the service date."},
        ),
        _tool(
            "find_prior_claims",
            "List a patient's earlier claims near a service date: use it to check for a duplicate, or for an earlier "
            "submission of the same service when a claim was denied for late filing. It returns only claims that "
            "were submitted before this scenario's own claim and that have a service date within window_days of "
            "service_date; the scenario's own claim and anything submitted later are never listed. Each entry has "
            "the claim ID, submission date, service dates, procedure codes, total charge and status (the status on "
            "its remittance, or rejected when the payer turned it away before processing). The list is ordered "
            "most recent submission first, so claims[0] is the latest earlier submission; an empty list means "
            "there is none in the window.",
            scenario_id=_SCENARIO_ID,
            patient_id={"type": "string", "description": "The patient's ID, for example PT-0001."},
            service_date={
                "type": "string",
                "description": "The service date to search around, as YYYY-MM-DD; usually the claim's own.",
            },
            window_days={
                "type": "integer",
                "description": "How many days before and after service_date to include, from 0 to 365. 0 matches "
                "that exact date only.",
            },
        ),
        _tool(
            "compute_dollars_at_stake",
            "Compute the dollars at stake for this scenario, with the basis used. This is the only source for the "
            "dollars_at_stake figure in a proposal: copy the amount exactly as returned and never work it out "
            "yourself.",
            scenario_id=_SCENARIO_ID,
        ),
    )
}

_TYPES = {"string": str, "integer": int}


def _matches(schema: Mapping[str, Any], value: Any) -> bool:
    if "anyOf" in schema:
        return any(_matches(option, value) for option in schema["anyOf"])
    if schema["type"] == "null":
        return value is None
    if isinstance(value, bool) or not isinstance(value, _TYPES[schema["type"]]):
        return False
    return "enum" not in schema or value in schema["enum"]


def _expected(schema: Mapping[str, Any]) -> str:
    if "anyOf" in schema:
        return " or ".join(_expected(option) for option in schema["anyOf"])
    if "enum" in schema:
        return "one of " + ", ".join(schema["enum"])
    return {"string": "a string", "integer": "an integer", "null": "null"}[schema["type"]]


def check_input(tool: str, tool_input: Any) -> None:
    """Refuse an input that is not exactly the tool's schema: an object with every property, no other key and the
    right type for each value."""
    properties = DEFINITIONS[tool]["input_schema"]["properties"]
    if not isinstance(tool_input, dict):
        raise ToolError("INVALID_INPUT", f"the input of {tool} must be an object with: {', '.join(properties)}")
    absent = [key for key in properties if key not in tool_input]
    extra = [str(key) for key in tool_input if key not in properties]
    if absent or extra:
        problems = [f"missing {', '.join(absent)}"] if absent else []
        problems += [f"unknown {', '.join(extra)}"] if extra else []
        raise ToolError("INVALID_INPUT", f"{tool} takes exactly: {', '.join(properties)} ({'; '.join(problems)})")
    for key, schema in properties.items():
        if not _matches(schema, tool_input[key]):
            raise ToolError("INVALID_INPUT", f"{key} must be {_expected(schema)}")
