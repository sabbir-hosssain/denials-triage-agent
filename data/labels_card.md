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
   - Timely filing: appeal only with evidence of an earlier timely submission of the same service, otherwise write off. How late the claim was does not decide the route. S-021 (appeal) has that evidence: `find_prior_claims` shows an earlier claim for the same patient, code and service date, submitted inside Plan A's 180 days and rejected on the 277CA (`data/universe/prior_submissions.yaml`). S-001 and S-008 (write off) have no earlier submission. That an earlier submission wins an appeal is general RCM knowledge (INFERENCE), not something the simulator models.
   - Traps follow what is in the 835. Plan B has no cost-share rule (orchestrator decision, decisions/25.md), so its paid claims carry only the CO-45 write-down and are `trap_contractual_adjustment` (no action). Plan A and Plan C paid claims carry a PR share and are `trap_patient_responsibility` (bill the patient). Plan B having no patient cost share is an invented simplification.
   - Coverage ended with no other coverage: `investigate`. With other active coverage: `bill_other_payer`.
   - Prior authorization always routes to `appeal` (retroactive authorization) in this corpus. No scenario is labelled `write_off` for this class, so the corpus cannot show whether an agent would ever write one off. Plan C's missing-authorization denial (S-012) uses CO-197, the same code as Plans A and B.
   - Non-covered service: `bill_patient` only for the PR-group denial (the patient agreed in advance, INFERENCE), otherwise `write_off`.
4. **Not covered.** 18 rows of `data/codes/mapping.yaml` are never emitted by any payer rule in `data/universe/payers/`, so no scenario has them: CO-253 (sequestration), CO-31, CO-198, CO-146, CO-50, CO-109, CO-11, CO-167, CO-252, CO-39, CO-4, CO-5, CO-B13, PR-119, PR-204, and the three CO-A1 rows with remark codes M127, N479 and N54 (the N54 row lost its only emitter when S-012 moved to the missing-authorization code). The list is derived by a data test that compares each mapping row (group, CARC and remark code where the row has one) with every `emit` block in the payer rules; a second test checks that none of these codes appears in the generated `data/x12/*/835.edi` files. The payer rules emit only the 277CA rejection categories A6 and A7, so CO-4, CO-5 and CO-11 (835 adjustment codes in the mapping) are not reachable through the 277CA either. Reversals, payer-level adjustments and multi-claim remits are out of scope.
5. **Evidence references are a plan.** `evidence_expected` entries are `tool:field` paths written from the tool contract (docs/TOOLS.md) before the simulator exists. The generator (`data/generator/`) has since run every `get_remit_claim` and `get_claim` path against the generated output, and all of them resolve; in the denial scenarios the cited adjustment index is the denial. A correct cite of the same fact should still count. For S-020 and S-032 the expected `get_coverage` evidence is a `NOT_FOUND` result: the member ID on the claim belongs to no patient, so the tool finds no coverage for it, and that is itself the evidence for the front-end rejection (architect ruling, decisions/m3-close.md).
6. **Labels are frozen once `data/scenarios/LOCKED` exists.** Until then they may change, only with a note in decisions.
7. **Deductible.** The deductible applies per claim in the payer rules (Plan C's rule C-15), with no yearly accumulator: every claim starts with the full deductible, whatever the patient has paid before. Real plans track a running deductible, so a real remit's patient share would differ.
8. **A denied line next to lines that pay 0.00 (#71).** The simulator raises an error for a claim that has a denied line while its other lines pay 0.00 (a processed claim that pays 0.00 must be `denied` with a denial on every line, or `paid` with only cost share and write-downs). No scenario hits it, so the corpus does not show how such a claim would read. Known limit, accepted at Gate 2.
9. **`dollars_at_stake`** is computed by code, never written in a spec. It counts only denial adjustments: for a claim on an 835 with any adjustment outside `NON_DENIAL_ADJUSTMENTS` (patient cost share PR-1, PR-2, PR-3 and the contractual write-downs CO-45 and CO-253), it is the sum of those denial adjustments, claim and line level; with none (the two trap classes), it is charge minus paid; for a 277CA rejection, the claim's `total_charge`. A paid line's write-down and patient share on a partly denied claim are not counted, so S-018 shows 60.00 and S-002 85.00. The value is not a forecast of what an appeal recovers.
10. **What the Gate 3 X12 spot-check found.** The architect, with AI assistance, read one 837P and one 277CA (S-010, `data/x12/S-010/837p.edi` and `data/x12/S-010/277ca.edi`) on 9 Dec 2026 and found three known limits, left as they are for v0.1 (decisions/gate-3.md):
   - S-010's 837P leaves the birth date out of `DMG`, and the 277CA rejects it. A missing required element is arguably a 999-level structural error, not a 277CA rejection. A wrong birth date (`STC*A7:158`) would be the more realistic 277CA case.
   - `STC` carries no entity component: the rejection reads `A6:158`, where a real 277CA would usually say whose data is wrong (for example `A6:158:IL`).
   - The 277CA has no `QTY`/`AMT` summary of accepted and rejected claims.

   The spot-check is not a certification: nobody with X12 or billing experience is recorded as having read these files.
