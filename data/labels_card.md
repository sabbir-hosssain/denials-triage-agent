# Labels card: the scenario corpus

Everything here is synthetic (`synthetic: true`). The providers, patients, payers (SH Plan A, B, C) and their rules are invented. Nothing describes a real payer, patient or provider.

## What this is

A labelled corpus of 40 scenarios (`data/scenarios/S-001.yaml` to `S-040.yaml`): 26 in the dev split and 14 in the test split. Each spec holds the claim inputs, the payer, the payer rule IDs that must fire, and a label: `root_cause`, `route`, `is_ambiguous` (with a note), `evidence_expected` and `label_rationale`. `dollars_at_stake` is not in the specs. Code computes it from the simulator output.

## How the labels were written

By a non-biller with AI help, from the scenario design. Each label says what a careful billing specialist would conclude from the 835 (or the 277CA for a rejection) and the claim. It is not a biller's or a coder's judgement, and nobody with billing experience has certified it. STATED by the author (not independently verified): the labels were written without reading the agent, its tools or its prompts, so they are not fitted to its behaviour. A Gate 2 spot-check by a person is how the code and rule meanings get checked.

The code-to-class mapping is `data/codes/mapping.yaml`. Every row of it is also an inference.

## Coverage

Scenarios by label class and split. A data test (`tests/data/test_labels_card.py`) recomputes this table from the specs, so it cannot drift.

<!-- coverage:start -->
| Class | Dev | Test | Total |
|---|---|---|---|
| `frontend_rejection` | 3 | 1 | 4 |
| `coverage_inactive` | 2 | 1 | 3 |
| `prior_auth_missing` | 2 | 1 | 3 |
| `timely_filing` | 2 | 1 | 3 |
| `duplicate_claim` | 2 | 1 | 3 |
| `non_covered_service` | 3 | 1 | 4 |
| `coding_bundling` | 2 | 1 | 3 |
| `missing_information` | 2 | 1 | 3 |
| `other_payer_primary` | 2 | 1 | 3 |
| `trap_contractual_adjustment` | 2 | 2 | 4 |
| `trap_patient_responsibility` | 2 | 2 | 4 |
| `abstain` | 2 | 1 | 3 |
| Total | 26 | 14 | 40 |
<!-- coverage:end -->

The `abstain` row is the three multi-class claims. The two CO-119 scenarios are counted under `non_covered_service` (route `escalate`) and are ambiguous. Ambiguous scenarios: 4 in dev, 1 in test.

- Test split: every one of the 11 classes at least once, each trap at least twice, plus one ambiguous scenario labelled `abstain`.
- Dev split: every class at least once, plus four ambiguous scenarios.
- 5 scenarios are ambiguous (12.5%). Two are CO-119 benefit-maximum denials, the only row marked `ambiguity: candidate` in `data/codes/mapping.yaml` that a payer rule emits (CO-31, CO-198, CO-146, CO-50 and PR-119 are candidates too but are never emitted; a data test checks this). Three are claims with two unrelated denial classes, where the mapping says to abstain and escalate. Each has an `ambiguity_note`.
- Duplicate scenarios point at an earlier clean paid scenario (`prior_claims`), so the duplicate claim is checkable.

## Known limits

1. **Small and hand-built.** 40 scenarios cannot measure real-world accuracy. Counts are for a demo, not a benchmark. One scenario moves a rate by 2.5 points, or 7 points in the 14-scenario test split.
2. **Invented payers.** Payer rules are made up and simpler than real ones. Each scenario fires between 1 and 3 payer rules (a denial rule, plus the fee-schedule and cost-share rules on lines that pay), so the corpus is cleaner than real remits.
3. **Judgement calls in the routes.** Several routes are the author's reading, not a fact in the data:
   - Timely filing: appeal when the claim is no more than 30 days past the payer's limit (proof of earlier submission may exist), write off when later. The 30 days is an invented cut-off. The data cannot show whether proof exists.
   - Traps follow what is in the 835. Plan B has no cost-share rule (orchestrator decision, decisions/25.md), so its paid claims carry only the CO-45 write-down and are `trap_contractual_adjustment` (no action). Plan A and Plan C paid claims carry a PR share and are `trap_patient_responsibility` (bill the patient). Plan B having no patient cost share is an invented simplification.
   - Coverage ended with no other coverage: `investigate`. With other active coverage: `bill_other_payer`.
   - Prior authorization missing: `appeal` (retroactive authorization) in every case. No scenario is labelled `write_off` for this class.
   - Non-covered service: `bill_patient` only for the PR-group denial (the patient agreed in advance, INFERENCE), otherwise `write_off`.
4. **Not covered.** 17 rows of `data/codes/mapping.yaml` are never emitted by any payer rule in `data/universe/payers/`, so no scenario has them: CO-253 (sequestration), CO-31, CO-198, CO-146, CO-50, CO-109, CO-11, CO-167, CO-252, CO-39, CO-4, CO-5, CO-B13, PR-119, PR-204, and the two CO-A1 rows with remark codes M127 and N479. The list is derived by a data test that compares each mapping row (group, CARC and remark code where the row has one) with every `emit` block in the payer rules; a second test checks that none of these codes appears in the generated `data/x12/*/835.edi` files. The payer rules emit only the 277CA rejection categories A6 and A7, so CO-4, CO-5 and CO-11 (835 adjustment codes in the mapping) are not reachable through the 277CA either. Reversals, payer-level adjustments and multi-claim remits are out of scope.
5. **Evidence references are a plan.** `evidence_expected` entries are `tool:field` paths written from the tool contract (docs/TOOLS.md) before the simulator exists. The generator (`data/generator/`) has since run every `get_remit_claim` and `get_claim` path against the generated output, and all of them resolve; in the denial scenarios the cited adjustment index is the denial. A correct cite of the same fact should still count.
6. **Labels are frozen once `data/scenarios/LOCKED` exists.** Until then they may change, only with a note in decisions.
