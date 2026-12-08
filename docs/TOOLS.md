# TOOLS — the agent's read-only tool contracts

> Protected after Gate 1. Implemented by `lane:agent` in `src/triage/tools/` (story E4.1). Shapes come from `src/triage/schema.py`.
> Tags: STATED · INFERENCE. Conventions 1–4 come from demo 2's TOOLS.md, where they worked with the pinned model (FACT, recall-investigation-agent decisions/M0.md); E4.1 re-checks them against the current tool-use docs.

## Conventions
1. **Strict input schemas.** Every property is required; an optional input is `anyOf [type, null]`. No `pattern`, `format` or length keywords in model-facing schemas. Tools validate formats themselves and return `INVALID_INPUT`.
2. **Errors are outputs, not exceptions.** A failing call returns `{"error": {"code": "<CODE>", "message": "<our words>"}}` with `is_error: true` on the `ToolCallRecord`. Codes: `INVALID_INPUT`, `NOT_FOUND`, `NOT_APPLICABLE`.
3. **Deterministic and read-only.** Same inputs, same bytes out. No tool writes, opens a network connection or reads `prompts/`, `data/scenarios/` labels, or anything under `src/triage/review/`.
4. **IDs, never names.** Patients appear as `PT-nnnn`; parties' `name` fields are removed from every output (invariant 4). Lists are sorted by ID or date.
5. **One dispatcher.** `triage.tools.run_tool(name: str, input: dict, call_no: int) -> schema.ToolCallRecord` is the only entry point; it assigns `tool_call_id = f"tc-{call_no:03d}"`. Canonical objects are dumped with `model_dump(mode="json")` (money as strings like `"125.00"`).
6. **Money comes from code.** Any amount the agent states must come from a tool output; `compute_dollars_at_stake` is the only source for `dollars_at_stake` (SPEC §3).
7. **Data source.** Tools read the generated corpus: `data/x12/<scenario_id>/` (835 parsed by our parser; 277CA via its canonical JSON sidecar `277ca.json`; the submitted claim via its canonical JSON sidecar `claim.json`, Gate 2b) and `data/universe/`. Never the label: no tool reads `data/scenarios/` or `meta.json`.

## Tools

### 1. `get_remit_claim`
The parsed 835 claim for this scenario.
- Input: `{"scenario_id": string}`
- Output: `ClaimAdjudication` without party names. `NOT_FOUND` if the scenario has no 835 (for example a front-end rejection).

### 2. `get_acknowledgment`
The 277CA result for this scenario's claim.
- Input: `{"scenario_id": string}`
- Output: `Acknowledgment`, or `{"acknowledgment": null}` if none was issued.

### 3. `get_claim`
The submitted claim (the canonical object behind the 837P), read from `claim.json` (convention 7); the 837P stays render-only.
- Input: `{"claim_id": string}`
- Output: `Claim` with `patient.name`, `billing_provider.name` and `rendering_provider.name` removed; `patient.id` kept.

### 4. `lookup_code`
Our own short description of a code from the frozen subsets in `data/codes/`.
- Input: `{"code_set": "carc" | "rarc" | "group" | "claim_status" | "hcpcs_l2" | "icd10cm", "code": string}` (`hcpcs_l2` also covers the fictional `ZZ` codes)
- Output: `{"code_set": ..., "code": ..., "gist": string, "source": url}`. `NOT_FOUND` for codes outside the subset. Never returns the root-cause mapping.

### 5. `get_payer_rules`
The payer's rule entries (invented rules for fictional payers).
- Input: `{"payer_id": string, "rule_type": string | null}`
- Output: `{"payer_id": ..., "rules": [<rule objects as in config/payer_rules.schema.json>]}`, filtered by `rule_type` when given.

### 6. `get_coverage`
Coverage records for a member on a date.
- Input: `{"member_id": string, "on_date": string /* YYYY-MM-DD */}`
- Output: `{"member_id": ..., "on_date": ..., "active": [Coverage, ...], "all": [Coverage, ...]}`. `all` lists every record for the member (including inactive and other payers), so the agent can see coverage changes and coordination of benefits.

### 7. `find_prior_claims`
Earlier claims for a patient near a service date (duplicate and timely-filing checks).
- Input: `{"scenario_id": string, "patient_id": string, "service_date": string, "window_days": integer}`
- Output: `{"claims": [{"claim_id", "submitted_on", "service_dates", "procedure_codes", "total_charge", "status" /* from its remit, or "rejected" */}]}`: the patient's claims with a service date within `window_days` of `service_date` that were **submitted before** the scenario's own claim; the scenario's own claim and anything submitted after it are never returned (Gate 2b, #80). Sorted by `submitted_on`, **most recent first**, then `claim_id`, so `claims[0]` is the latest earlier submission (FACT, checked against the locked labels: this keeps the `find_prior_claims:claims[0]` evidence of S-007, S-021, S-036 and S-040 on the intended claim even when the window reaches the patient's other claims, e.g. S-023 for S-007). `window_days` must be 0–365. Deterministic: the same four inputs give the same bytes.

### 8. `compute_dollars_at_stake`
- Input: `{"scenario_id": string}`
- Output: `{"scenario_id": ..., "dollars_at_stake": "<money>", "basis": "835: sum of denial adjustments" | "835: charge - paid (no denial adjustment)" | "277CA rejected: total_charge"}` (SPEC §3, revised at Gate 2).

## Output to the scorer
The agent's final answer is a `TriageProposal` (schema.py), produced through a structured final response (E4.3). It is not a tool: it has no side effects.

## Example (illustrative only; amounts invented)
Call `tc-001 get_remit_claim {"scenario_id": "S-001"}` → a `ClaimAdjudication` with `status: "paid"`, `charge: "150.00"`, `paid: "96.00"`, one line adjustment `{"group": "CO", "carc": "45", "amount": "54.00"}`. A correct proposal says `is_denial: false`, `root_cause: trap_contractual_adjustment`, `route: no_action`, and cites `tc-001` for the CO-45 adjustment and `tc-00n compute_dollars_at_stake` for `"54.00"`.
