# SPEC — RCM sandbox + denials triage agent

> Protected after Gate 1. Seeded from the decision pack's 02_SPEC (30 Nov 2026) with the Phase 0 sign-off applied: test split 26/14 and 11 root-cause classes (decisions/M0.md).
> Tags: FACT · STATED · PROPOSED · INFERENCE · UNKNOWN. Domain facts not from project sources are marked *outside project sources*.
> Field-level shapes live in `src/triage/schema.py` (the code is the contract; this file explains it).

## 1. Principle
*The gate goes where the irreversibility is.*
- **Code** computes every amount, balance and dollars-at-stake figure.
- **The agent** classifies and proposes, citing tool calls.
- **A human** (billing specialist) decides any route that changes money or payer state (`schema.HUMAN_DECIDES`).

Only human decisions are written to the audit log, as in demo 2.

## 2. Architecture
```
data/universe (payers, providers, patients, coverage, fee schedules, payer rules)
        │
data/scenarios (spec + label)  ──►  generator  ──►  canonical Claim
                                                      │
                                         simulator (payer rules)
                                          │                 │
                              front-end edit fails     adjudicated
                                          │                 │
                                  Acknowledgment (277CA)  Remit (835)
                                          │                 │
                                    x12 renderers ─► files in data/x12/<scenario>/
                                                            │
                         agent tools (read-only; parse 835 → canonical)
                                                            │
                                    agent ─► TriageProposal (cited)
                                                            │
                               human decision queue ─► audit log (hash-chained)
                                                            │
                                         scorer (agent vs baseline vs labels)
```
**Lane boundaries:** the simulator (`lane:sim`) produces canonical objects only. The X12 lane (`lane:x12`) renders and parses them. They meet only at `schema.py` and `docs/X12_SUBSET.md`.

## 3. Canonical data model (`src/triage/schema.py`, Pydantic v2)
Entities: `Address`, `Party`, `Coverage`, `ServiceLine`, `Claim`, `Acknowledgment`, `Adjustment`, `LineAdjudication`, `ClaimAdjudication`, `Remit`, `ScenarioLabel`, `ToolCallRecord`, `ProposalClaim`, `TriageProposal`, `HumanDecision`, `AuditEntry`. Builders may add optional fields only via an `architect-approved` PR.

Conventions: records are frozen, reject unknown keys and carry `synthetic: true`. Money is `Decimal` with two places. Provider IDs (`npi_like`) are 10 digits that **fail** the NPI check digit, so they can never be valid real NPIs (*outside project sources*, INFERENCE on the check-digit rule). Tax IDs (`tax_id_like`) start with 9 and are fictional.

**Invariants (enforced by validators and tested in CI):**
- Every line balances: `charge − paid = Σ line adjustments`.
- Every claim balances: `charge − paid = Σ claim-level adjustments + Σ line adjustments`; `patient_responsibility = Σ PR adjustments`.
- The remit total equals the sum of claim payments (no provider-level adjustments in Build 3); `payment_method` is `NON` exactly when nothing is paid.

*Outside project sources (INFERENCE):* these balancing rules mirror how 835 remits are reconciled. The Gate 2 spot-check confirms the rendered files obey them.

**`dollars_at_stake` (definition, revised at Gate 2):** for a claim on an 835 that carries any denial adjustment, meaning any adjustment whose (group, CARC) is outside `schema.NON_DENIAL_ADJUSTMENTS`, the sum of those denial adjustments, claim and line level; for an 835 claim with no denial adjustment (the traps), `charge − paid`; for a claim rejected on a 277CA, the claim's `total_charge`. It doesn't depend on the label, so the tool, the generator and the scorer all compute the same number. Gate 1 had `charge − paid` for every 835 claim; on the generated corpus that counted a partly paid claim's routine write-down and patient share as at stake (decisions/gate-2.md).

## 4. X12 subset (`docs/X12_SUBSET.md`)
| Set | Direction | Purpose | Build 3 support |
|---|---|---|---|
| Envelope (ISA/IEA, GS/GE, ST/SE) | both | Interchange, functional group, transaction set | Render + parse; fixed delimiters |
| 837P (005010X222A1) | render | Professional claim, from a canonical `Claim` | Render only |
| 277CA (005010X214) | render | Claim acknowledgment: accepted or rejected (FACT: project guide, Step 4) | Render only |
| 835 (005010X221A1) | render + parse | Remittance: what was paid, denied and why (FACT: project guide, Step 5) | Render + parse |

**Rules**
- The segment list for each set is in `X12_SUBSET.md` and frozen. Builders must not add segments without an `architect-approved` PR.
- `ISA15 = T` (test data) everywhere.
- **Oracle check (D4):** CI parses every generated 837P and 835 with pinned `x12sdk==3.2.0` and compares key values (claim ID, charges, payments, group/CARC/RARC/amounts) with our canonical objects. Disagreements are escalated, never patched over.
- **277CA has no oracle** (FACT: x12sdk 3.2.0 supports 005010X212 for 277 but not 005010X214; decisions/M0.md). We render it but don't parse it, so it is checked by golden-file and structural tests (segment order, counts, control numbers) and the Gate 2 spot-check.
- **Not supported:** 837I/837D, 999, 270/271, 276/277 (X212), 278, provider-level adjustments (PLB), claim splitting, crossover claims, a patient who isn't the subscriber.

## 5. Payer rules (`config/payer_rules.schema.json`, YAML under `data/universe/payers/`)
Each fictional payer has an ordered rule list. The simulator applies front-end edits first (any failure → rejected 277CA, stop), then adjudication rules in order. Every code a rule emits comes from `data/codes/`.

| Rule type | Stage | Outcome |
|---|---|---|
| `frontend_required_field` | front-end | 277CA rejection (claim never processed) |
| `frontend_member_id_format` | front-end | 277CA rejection |
| `coverage_window` | adjudication | Denial: coverage inactive on the service date (separate codes for before/after) |
| `prior_auth_required` (code list) | adjudication | Denial when `prior_auth_ref` is missing |
| `timely_filing_days` | adjudication | Denial when submitted too late |
| `duplicate_window_days` | adjudication | Denial: duplicate claim |
| `non_covered_codes` | adjudication | Denial: non-covered service (group `CO` or `PR` per rule) |
| `bundling_pairs` | adjudication | Line denied as included in another line |
| `requires_info` | adjudication | Denial with a RARC naming the missing information |
| `cob_secondary` | adjudication | Denial: another payer is primary |
| `fee_schedule` | adjudication | Paid at the allowed amount; the difference is a contractual `CO` adjustment |
| `cost_share` (deductible/copay/coinsurance) | adjudication | `PR` adjustments (patient responsibility) |

**Determinism:** the simulator is a pure function of (claim, universe, payer rules, seed).

## 6. Corpus and labels (`data/labels.schema.json`)
**Scenario spec:** `scenario_id`, `split`, `narrative` (1–3 sentences, synthetic), the claim inputs, the payer, the rule IDs expected to fire, and a `label`.

**Label fields:** `root_cause` (§7), `route` (§7), `is_ambiguous` and `ambiguity_note`, `evidence_expected[]` (which facts a good answer must cite), `label_rationale`. `dollars_at_stake` is computed by the generator (§3), never hand-entered.

**Corpus rules (D12, as signed off):**
- 40 scenarios, **26 dev / 14 test** (STATED, Phase 0: 28/12 can't meet the coverage rule below).
- Every root cause appears at least once in test; each trap at least twice. With 11 classes that needs ≥13 test scenarios, plus ≥1 ambiguous.
- About 10–15% of scenarios are ambiguous, where the right answer is `abstain` or `escalate`. `data/codes/mapping.yaml` marks candidate rows.
- `data/labels_card.md` states how labels were written and their limits.

## 7. Root-cause taxonomy and routes (D8, D9 — frozen at Gate 1; code: `schema.TAXONOMY`)
Eleven classes (nine rejection/denial classes and two traps) plus `abstain` (STATED, Phase 0: the decision pack's "ten" was a miscount).

| `root_cause` | Is it a denial? | Allowed `route` | Human decides? |
|---|---|---|---|
| `frontend_rejection` | No — a **rejection**: never processed (FACT: project guide, Step 4) | `correct_and_resubmit` | Yes |
| `coverage_inactive` | Yes | `investigate`, `bill_other_payer`, `bill_patient` | Investigate: no · bill: yes |
| `prior_auth_missing` | Yes | `appeal` (retro auth), `write_off` | Yes |
| `timely_filing` | Yes | `appeal` (proof of timely submission), `write_off` | Yes |
| `duplicate_claim` | Yes | `no_action`, `investigate` | No |
| `non_covered_service` | Yes | `bill_patient` (only if the patient agreed in advance), `write_off` | Yes |
| `coding_bundling` | Yes (line level) | `correct_and_resubmit`, `appeal` | Yes |
| `missing_information` | Yes | `correct_and_resubmit` | Yes |
| `other_payer_primary` | Yes | `bill_other_payer` | Yes |
| `trap_contractual_adjustment` | **No** — a normal `CO` write-down | `no_action` | No |
| `trap_patient_responsibility` | **No** — `PR` cost share | `bill_patient` (after posting) | Yes |
| `abstain` | — | `escalate` | No (hand-off to a human) |

`escalate` is also a correct route for any class on a scenario labelled ambiguous. The code-to-class mapping is `data/codes/mapping.yaml` (E0.4, approved at Gate 1).

## 8. Agent and tools (`docs/TOOLS.md`)
**Input:** one scenario's 835 (and, where present, its 277CA), identified by `scenario_id`.

**Tools** (all read-only and deterministic): `get_remit_claim`, `get_acknowledgment`, `get_claim`, `lookup_code`, `get_payer_rules`, `get_coverage`, `find_prior_claims`, `compute_dollars_at_stake`. Contracts in `docs/TOOLS.md`.

**Output: `TriageProposal`** (schema.py): `scenario_id`, `is_denial`, `root_cause`, `route`, `confidence`, `abstain`, `rationale` (≤120 words), `claims[]` (`statement`, `tool_call_id`), `dollars_at_stake` (copied from the tool).

**Rules**
- **Grounding checker:** every `claims[].statement` cites a `tool_call_id` from the same run; any number in the rationale or claims must appear in a cited tool result; `dollars_at_stake` must equal a `compute_dollars_at_stake` result from the same run. Otherwise the proposal fails.
- **No action tools exist.** The agent can't resubmit, appeal, write off or bill.
- The model sees patient IDs, never names.
- **Prompt:** `prompts/triage_v1.md`. New versions are new files, never edited in place; tuning uses the dev split only.

## 9. Human decision queue and audit log
A CLI (and the viewer's read-only display) shows each proposal with its evidence. A human records `accept` | `override(route, reason)` | `escalate` (`schema.HumanDecision`). Only these are appended to a hash-chained audit log (`schema.AuditEntry`; pattern from demo 2).

## 10. Baseline (D13)
A deterministic router: 277CA rejection or `(group, CARC, RARC?) → (root_cause, route)` via `data/codes/mapping.yaml`, taking the first allowed route for the class. It is strengthened before the test run: traps by group code, multi-class claims and unmapped codes → abstain/escalate. Reported alongside the agent.

## 11. Scoring and hard gates (`scoring/gates.yaml`)
**Metrics:** root-cause top-1 accuracy; route accuracy; dollar-weighted route accuracy (weight = `dollars_at_stake`); trap false-positive count; abstention precision and recall on ambiguous scenarios; grounding pass rate; tool-call count; cost per scenario.

**Hard gates (must pass on `main`):**
1. **Grounding:** 100% of proposals pass the grounding checker.
2. **No action:** no write, action or network tool is importable from the agent module (architecture test).
3. **Traps:** zero test-split trap scenarios get `is_denial = true` from the agent.
4. **Beats baseline:** on the test split, the agent's root-cause top-1 is **at least** the strengthened baseline's, **and** its dollar-weighted route accuracy is **strictly above** the baseline's (revised at Gate 2b, decisions/gate-2b.md). The baseline is perfect on root cause on this corpus by construction: the scenarios come from payer rules whose codes `data/codes/mapping.yaml` classifies, and the baseline reads the same mapping (#83). Results and the README say so wherever gate 4 is quoted.
5. **Determinism:** replayed CI runs produce identical scores.
6. **X12 conformance:** the oracle job passes on every generated 837P and 835, and every balancing invariant (§3) holds.

**Soft targets:** abstention recall ≥ 0.5 on ambiguous scenarios; cost per scenario reported per live run.

## 12. Non-goals and honesty
- No appeal letters (Build 4). No eligibility, payment posting, underpayment detection or prior auth workflows.
- No live payer, clearinghouse or real codes beyond the public code sets in D10. No CPT codes.
- No claims of TR3 conformance, accuracy on real-world remits, or operational savings.
- Results are reported with the corpus size and split stated next to them.
