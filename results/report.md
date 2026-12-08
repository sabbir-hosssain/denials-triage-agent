# Results: the triage agent against the rule-based baseline

Prompt `triage_v2`, model `claude-sonnet-5-5`. The corpus is 40 synthetic scenarios with fictional payers: a dev split (dev, n=26), on which the prompt was tuned, and a test split (test, n=14), which was held out and run once for this report. There is one recorded run per scenario; the test split was then run 3 more times live to see how much the answers move between runs. Nothing here is a claim about real-world remittances, payers or savings (see Limits). Every figure is written with its split and size.

**No hard gate evaluated here failed.** The baseline is perfect on root cause on this corpus by construction: the scenarios are generated from payer rules whose codes `data/codes/mapping.yaml` classifies, and the baseline reads the same mapping, so the root cause is readable from the codes. So gate 4 asks only for a root-cause score at least equal to the baseline's, and for a dollar-weighted route accuracy strictly above it. On root cause the agent scores 14/14 and the baseline 14/14 (test, n=14). The agent's whole margin over the baseline on the test split is 2 routes: the agent is right and the baseline wrong on S-001, S-022, 220.00/1480.60 of the dollars at stake (test, n=14); the baseline is right and the agent wrong on no scenario, 0/1480.60 of the dollars at stake (test, n=14). On every other test scenario the two give routes that score the same.

## Hard gates

As `scoring.gates.evaluate` decides them from `scoring/gates.yaml`, on the recorded run. `OTHER CI JOB` means the gate is enforced by another required CI job and is not counted as a pass here. `inv5` is not a key of the gate file: it is the rule that a scenario with no recorded proposal is a failure.

| Gate | Key | Result | Measured on | Detail |
|---|---|---|---|---|
| 1 | `grounding_pass_rate_min` | PASS | dev, n=26 and test, n=14; one recorded run per scenario | 40/40 proposals passed the grounding checker; needs at least 1.0 of them |
| 2 | `action_tools_max` | OTHER CI JOB | another CI job; not measured here | enforced by CI job `test` (the architecture test under tests/agent/); not checked here |
| 3 | `trap_false_positive_max` | PASS | test, n=14 | 0 of 4 test-split trap scenarios called a denial; at most 0 allowed |
| 4 | `beats_baseline.root_cause_top1` | PASS | test, n=14 | test split: agent 14/14, baseline 14/14; the agent must be at least equal to (the baseline is perfect on root cause by construction, so a tie there is the ceiling: see the top of the page) |
| 4 | `beats_baseline.dollar_weighted_route_accuracy` | PASS | test, n=14 | test split: agent 1480.60/1480.60, baseline 1260.60/1480.60; the agent must be strictly above (the baseline is perfect on root cause by construction, so a tie there is the ceiling: see the top of the page) |
| 5 | `replay_deterministic` | PASS | dev, n=26 and test, n=14; one recorded run per scenario | two scorings of this tree gave identical scores |
| 6 | `oracle_pass_rate_min` | OTHER CI JOB | another CI job; not measured here | enforced by CI job `oracle-conformance` (pytest -m oracle); not checked here |
| 6 | `balancing_failures_max` | OTHER CI JOB | another CI job; not measured here | enforced by CI job `invariants` (tests/data/test_invariants.py); not checked here |
| inv5 | `agent_run_complete` | PASS | dev, n=26 and test, n=14; one recorded run per scenario | a proposal for every scenario of dev, test |

Soft target (reported, never gating): abstention recall on ambiguous scenarios of at least 0.5 of them: met on test (1/1 = 1.0000; test, n=14); met on dev (4/4 = 1.0000; dev, n=26).

## Agent and baseline, every SPEC §11 metric

### Test split (test, n=14; one recorded run per scenario)

| Metric | Agent | Baseline |
|---|---|---|
| Root-cause top-1 (test, n=14) | 14/14 = 1.0000 | 14/14 = 1.0000 |
| Route accuracy (test, n=14) | 14/14 = 1.0000 | 12/14 = 0.8571 |
| Dollar-weighted route accuracy (test, n=14) | 1480.60/1480.60 = 1.0000 | 1260.60/1480.60 = 0.8514 |
| Trap scenarios called a denial (test, n=14) | 0 of 4 trap scenarios | 0 of 4 trap scenarios |
| Abstentions (test, n=14) | 1 | 1 |
| Abstention precision on ambiguous scenarios (test, n=14) | 1/1 = 1.0000 | 1/1 = 1.0000 |
| Abstention recall on ambiguous scenarios (test, n=14) | 1/1 = 1.0000 | 1/1 = 1.0000 |
| Grounding pass rate (test, n=14) | 14/14 = 1.0000 | n/a |
| Fallbacks (test, n=14) | 0 of 14 runs | n/a |
| Tool calls per scenario (test, n=14) | 93/14 = 6.6429 | n/a |
| Estimated cost per scenario (test, n=14) | $0.0403 per scenario, $0.5637 for the split (estimate from list prices, not a billed amount) | n/a |

- No recorded proposal (test, n=14): none
- Agent wrong on root cause (test, n=14): none
- Agent wrong on route (test, n=14): none
- Agent proposals that failed the grounding checker (test, n=14): none
- Agent fallbacks (test, n=14): none
- Baseline wrong on root cause (test, n=14): none
- Baseline wrong on route (test, n=14): S-001 (said `appeal`, label `write_off`); S-022 (said `investigate`, label `bill_other_payer`)

### Dev split (dev, n=26; one recorded run per scenario)

| Metric | Agent | Baseline |
|---|---|---|
| Root-cause top-1 (dev, n=26) | 26/26 = 1.0000 | 26/26 = 1.0000 |
| Route accuracy (dev, n=26) | 26/26 = 1.0000 | 24/26 = 0.9231 |
| Dollar-weighted route accuracy (dev, n=26) | 2661.80/2661.80 = 1.0000 | 2466.80/2661.80 = 0.9267 |
| Trap scenarios called a denial (dev, n=26) | 0 of 4 trap scenarios | 0 of 4 trap scenarios |
| Abstentions (dev, n=26) | 4 | 4 |
| Abstention precision on ambiguous scenarios (dev, n=26) | 4/4 = 1.0000 | 4/4 = 1.0000 |
| Abstention recall on ambiguous scenarios (dev, n=26) | 4/4 = 1.0000 | 4/4 = 1.0000 |
| Grounding pass rate (dev, n=26) | 26/26 = 1.0000 | n/a |
| Fallbacks (dev, n=26) | 0 of 26 runs | n/a |
| Tool calls per scenario (dev, n=26) | 174/26 = 6.6923 | n/a |
| Estimated cost per scenario (dev, n=26) | $0.0412 per scenario, $1.0717 for the split (estimate from list prices, not a billed amount) | n/a |

- No recorded proposal (dev, n=26): none
- Agent wrong on root cause (dev, n=26): none
- Agent wrong on route (dev, n=26): none
- Agent proposals that failed the grounding checker (dev, n=26): none
- Agent fallbacks (dev, n=26): none
- Baseline wrong on root cause (dev, n=26): none
- Baseline wrong on route (dev, n=26): S-002 (said `correct_and_resubmit`, label `appeal`); S-008 (said `appeal`, label `write_off`)

## Per scenario (dev, n=26 and test, n=14)

### Every test scenario (test, n=14; the recorded run)

| Scenario | Split | Label: root cause → route | Dollars at stake | Agent: root cause → route | Denial | Abstain | Grounded | Source | Tool calls | Estimated cost | Root cause right | Route right | Baseline: root cause → route | Baseline root cause right | Baseline route right |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S-001 | test, n=14 | timely_filing → write_off | 110.00 | timely_filing → write_off | yes | no | yes | model | 7 | $0.0393 | yes | yes | timely_filing → appeal | yes | no |
| S-003 | test, n=14 | non_covered_service → bill_patient | 60.00 | non_covered_service → bill_patient | yes | no | yes | model | 7 | $0.0404 | yes | yes | non_covered_service → bill_patient | yes | yes |
| S-005 | test, n=14 | trap_contractual_adjustment → no_action | 44.00 | trap_contractual_adjustment → no_action | no | no | yes | model | 5 | $0.0345 | yes | yes | trap_contractual_adjustment → no_action | yes | yes |
| S-007 | test, n=14 | duplicate_claim → no_action | 110.00 | duplicate_claim → no_action | yes | no | yes | model | 7 | $0.0422 | yes | yes | duplicate_claim → no_action | yes | yes |
| S-009 | test, n=14 | other_payer_primary → bill_other_payer | 110.00 | other_payer_primary → bill_other_payer | yes | no | yes | model | 8 | $0.0440 | yes | yes | other_payer_primary → bill_other_payer | yes | yes |
| S-010 | test, n=14 | frontend_rejection → correct_and_resubmit | 110.00 | frontend_rejection → correct_and_resubmit | no | no | yes | model | 7 | $0.0388 | yes | yes | frontend_rejection → correct_and_resubmit | yes | yes |
| S-011 | test, n=14 | trap_contractual_adjustment → no_action | 60.00 | trap_contractual_adjustment → no_action | no | no | yes | model | 4 | $0.0327 | yes | yes | trap_contractual_adjustment → no_action | yes | yes |
| S-012 | test, n=14 | prior_auth_missing → appeal | 120.00 | prior_auth_missing → appeal | yes | no | yes | model | 6 | $0.0407 | yes | yes | prior_auth_missing → appeal | yes | yes |
| S-019 | test, n=14 | trap_patient_responsibility → bill_patient | 76.00 | trap_patient_responsibility → bill_patient | no | no | yes | model | 6 | $0.0368 | yes | yes | trap_patient_responsibility → bill_patient | yes | yes |
| S-022 | test, n=14 | coverage_inactive → bill_other_payer | 110.00 | coverage_inactive → bill_other_payer | yes | no | yes | model | 7 | $0.0427 | yes | yes | coverage_inactive → investigate | yes | no |
| S-030 | test, n=14 | coding_bundling → correct_and_resubmit | 110.00 | coding_bundling → correct_and_resubmit | yes | no | yes | model | 9 | $0.0498 | yes | yes | coding_bundling → correct_and_resubmit | yes | yes |
| S-034 | test, n=14 | missing_information → correct_and_resubmit | 170.00 | missing_information → correct_and_resubmit | yes | no | yes | model | 7 | $0.0423 | yes | yes | missing_information → correct_and_resubmit | yes | yes |
| S-037 | test, n=14 | trap_patient_responsibility → bill_patient | 65.60 | trap_patient_responsibility → bill_patient | no | no | yes | model | 6 | $0.0364 | yes | yes | trap_patient_responsibility → bill_patient | yes | yes |
| S-038 | test, n=14 | abstain → escalate (ambiguous) | 225.00 | abstain → escalate | yes | yes | yes | model | 7 | $0.0431 | yes | yes | abstain → escalate | yes | yes |

### Every dev scenario (dev, n=26; the recorded run)

| Scenario | Split | Label: root cause → route | Dollars at stake | Agent: root cause → route | Denial | Abstain | Grounded | Source | Tool calls | Estimated cost | Root cause right | Route right | Baseline: root cause → route | Baseline root cause right | Baseline route right |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S-002 | dev, n=26 | coding_bundling → appeal | 85.00 | coding_bundling → appeal | yes | no | yes | model | 7 | $0.0467 | yes | yes | coding_bundling → correct_and_resubmit | yes | no |
| S-004 | dev, n=26 | non_covered_service → escalate (ambiguous) | 60.00 | non_covered_service → escalate | yes | yes | yes | model | 7 | $0.0418 | yes | yes | non_covered_service → escalate | yes | yes |
| S-006 | dev, n=26 | trap_contractual_adjustment → no_action | 44.00 | trap_contractual_adjustment → no_action | no | no | yes | model | 4 | $0.0328 | yes | yes | trap_contractual_adjustment → no_action | yes | yes |
| S-008 | dev, n=26 | timely_filing → write_off | 110.00 | timely_filing → write_off | yes | no | yes | model | 7 | $0.0393 | yes | yes | timely_filing → appeal | yes | no |
| S-013 | dev, n=26 | missing_information → correct_and_resubmit | 40.00 | missing_information → correct_and_resubmit | yes | no | yes | model | 7 | $0.0418 | yes | yes | missing_information → correct_and_resubmit | yes | yes |
| S-014 | dev, n=26 | coding_bundling → correct_and_resubmit | 25.00 | coding_bundling → correct_and_resubmit | yes | no | yes | model | 7 | $0.0433 | yes | yes | coding_bundling → correct_and_resubmit | yes | yes |
| S-015 | dev, n=26 | coverage_inactive → investigate | 110.00 | coverage_inactive → investigate | yes | no | yes | model | 7 | $0.0414 | yes | yes | coverage_inactive → investigate | yes | yes |
| S-016 | dev, n=26 | abstain → escalate (ambiguous) | 120.00 | abstain → escalate | yes | yes | yes | model | 8 | $0.0452 | yes | yes | abstain → escalate | yes | yes |
| S-017 | dev, n=26 | non_covered_service → write_off | 45.00 | non_covered_service → write_off | yes | no | yes | model | 7 | $0.0419 | yes | yes | non_covered_service → write_off | yes | yes |
| S-018 | dev, n=26 | non_covered_service → escalate (ambiguous) | 60.00 | non_covered_service → escalate | yes | yes | yes | model | 6 | $0.0404 | yes | yes | non_covered_service → escalate | yes | yes |
| S-020 | dev, n=26 | frontend_rejection → correct_and_resubmit | 110.00 | frontend_rejection → correct_and_resubmit | no | no | yes | model | 6 | $0.0399 | yes | yes | frontend_rejection → correct_and_resubmit | yes | yes |
| S-021 | dev, n=26 | timely_filing → appeal | 110.00 | timely_filing → appeal | yes | no | yes | model | 7 | $0.0407 | yes | yes | timely_filing → appeal | yes | yes |
| S-023 | dev, n=26 | trap_contractual_adjustment → no_action | 68.00 | trap_contractual_adjustment → no_action | no | no | yes | model | 4 | $0.0325 | yes | yes | trap_contractual_adjustment → no_action | yes | yes |
| S-024 | dev, n=26 | missing_information → correct_and_resubmit | 220.00 | missing_information → correct_and_resubmit | yes | no | yes | model | 7 | $0.0420 | yes | yes | missing_information → correct_and_resubmit | yes | yes |
| S-025 | dev, n=26 | coverage_inactive → investigate | 110.00 | coverage_inactive → investigate | yes | no | yes | model | 7 | $0.0430 | yes | yes | coverage_inactive → investigate | yes | yes |
| S-026 | dev, n=26 | trap_patient_responsibility → bill_patient | 48.80 | trap_patient_responsibility → bill_patient | no | no | yes | model | 6 | $0.0363 | yes | yes | trap_patient_responsibility → bill_patient | yes | yes |
| S-027 | dev, n=26 | trap_patient_responsibility → bill_patient | 76.00 | trap_patient_responsibility → bill_patient | no | no | yes | model | 6 | $0.0365 | yes | yes | trap_patient_responsibility → bill_patient | yes | yes |
| S-028 | dev, n=26 | abstain → escalate (ambiguous) | 245.00 | abstain → escalate | yes | yes | yes | model | 9 | $0.0513 | yes | yes | abstain → escalate | yes | yes |
| S-029 | dev, n=26 | other_payer_primary → bill_other_payer | 110.00 | other_payer_primary → bill_other_payer | yes | no | yes | model | 7 | $0.0430 | yes | yes | other_payer_primary → bill_other_payer | yes | yes |
| S-031 | dev, n=26 | frontend_rejection → correct_and_resubmit | 110.00 | frontend_rejection → correct_and_resubmit | no | no | yes | model | 6 | $0.0394 | yes | yes | frontend_rejection → correct_and_resubmit | yes | yes |
| S-032 | dev, n=26 | frontend_rejection → correct_and_resubmit | 150.00 | frontend_rejection → correct_and_resubmit | no | no | yes | model | 7 | $0.0432 | yes | yes | frontend_rejection → correct_and_resubmit | yes | yes |
| S-033 | dev, n=26 | prior_auth_missing → appeal | 85.00 | prior_auth_missing → appeal | yes | no | yes | model | 6 | $0.0370 | yes | yes | prior_auth_missing → appeal | yes | yes |
| S-035 | dev, n=26 | other_payer_primary → bill_other_payer | 110.00 | other_payer_primary → bill_other_payer | yes | no | yes | model | 7 | $0.0431 | yes | yes | other_payer_primary → bill_other_payer | yes | yes |
| S-036 | dev, n=26 | duplicate_claim → no_action | 110.00 | duplicate_claim → no_action | yes | no | yes | model | 9 | $0.0463 | yes | yes | duplicate_claim → no_action | yes | yes |
| S-039 | dev, n=26 | prior_auth_missing → appeal | 190.00 | prior_auth_missing → appeal | yes | no | yes | model | 6 | $0.0402 | yes | yes | prior_auth_missing → appeal | yes | yes |
| S-040 | dev, n=26 | duplicate_claim → no_action | 110.00 | duplicate_claim → no_action | yes | no | yes | model | 7 | $0.0429 | yes | yes | duplicate_claim → no_action | yes | yes |

## Variance: the test split run 4 times

The model is not deterministic, and a recording is one sample. Each test scenario (test, n=14) was run 4 times with the same prompt: the recorded reference run, which the scores and gates above use, and 3 further live runs kept under `results/variance/` (never used for replay scoring). Runs that gave a proposal: 56/56 (test, n=14; 4 runs per scenario); a run with no proposal counts as a value of its own (`None`). The gates are decided on the reference run only; the other run sets are shown so that a reader can see whether that one sample was typical.

- Root cause: the same in all 4 runs for 14/14 scenarios (test, n=14; 4 runs per scenario); 0/42 further runs differ from the reference run (test, n=14; 3 runs per scenario).
- Route: the same in all 4 runs for 14/14 scenarios (test, n=14; 4 runs per scenario); 0/42 further runs differ from the reference run (test, n=14; 3 runs per scenario).
- Denial flag: the same in all 4 runs for 14/14 scenarios (test, n=14; 4 runs per scenario); 0/42 further runs differ from the reference run (test, n=14; 3 runs per scenario).
- Grounding verdict: the same in all 4 runs for 14/14 scenarios (test, n=14; 4 runs per scenario); 0/42 further runs differ from the reference run (test, n=14; 3 runs per scenario).
- All four together: 14/14 scenarios gave the same root cause, route, denial flag and grounding verdict in all 4 runs (test, n=14; 4 runs per scenario).

Each run set scored on its own (test, n=14; 1 run per scenario in each set). The last column lists the hard gates that would fail if that set stood in for the reference run on the test split, as `scoring.gates.evaluate` decides them with the dev recordings unchanged (gate 5 is not meaningful there and is left out of the reading). The baseline is perfect on root cause on this corpus by construction: the scenarios are generated from payer rules whose codes `data/codes/mapping.yaml` classifies, and the baseline reads the same mapping, so the root cause is readable from the codes. That is why gate 4 can only be lost on root cause, never won there.

| Run set | Root cause | Route | Dollar-weighted route | Grounded | Traps called a denial | Fallbacks | Hard gates that would fail |
|---|---|---|---|---|---|---|---|
| reference (test, n=14; 1 run per scenario) | 14/14 | 14/14 | 1480.60/1480.60 | 14/14 | 0 of 4 trap scenarios | 0 | none |
| variance-1 (test, n=14; 1 run per scenario) | 14/14 | 14/14 | 1480.60/1480.60 | 14/14 | 0 of 4 trap scenarios | 0 | none |
| variance-2 (test, n=14; 1 run per scenario) | 14/14 | 14/14 | 1480.60/1480.60 | 14/14 | 0 of 4 trap scenarios | 0 | none |
| variance-3 (test, n=14; 1 run per scenario) | 14/14 | 14/14 | 1480.60/1480.60 | 14/14 | 0 of 4 trap scenarios | 0 | none |

Per scenario (test, n=14; 4 runs per scenario):

| Scenario | Split and runs | Root cause: distinct values (further runs that differ) | Route: distinct values (further runs that differ) | Denial flag: distinct values (further runs that differ) | Grounding verdict: distinct values (further runs that differ) | Stable | Source per run | Values where the runs differ (reference first) |
|---|---|---|---|---|---|---|---|---|
| S-001 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-003 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-005 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-007 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-009 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-010 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-011 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-012 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-019 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-022 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-030 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-034 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-037 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |
| S-038 | test, n=14; 4 runs | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | 1 (0 differ) | yes | model, model, model, model | - |

## Token usage and estimated cost of this story's live runs

Token counts are the API's own, as each recording stores them. Every dollar figure in this report is an estimate from list prices, not a billed amount: tokens times the list price of `claude-sonnet-5-5` in USD per million tokens (input 2.00, output 10.00, 5-minute cache write 2.50, cache read 0.10). The four prices were supplied by the orchestrator of story #38, who had https://platform.claude.com/docs/en/about-claude/pricing fetched on 2026-12-08; that page carries no last-updated date and itself points to claude.com/pricing as the most current source. The builder of this report did not open the page, so the prices are not verified here against it. The estimate is computed by `scoring/cost.py`, never by the agent.

| Pass | Recordings kept | API turns | Input | Output | Cache read | Cache write | Estimated cost |
|---|---|---|---|---|---|---|---|
| reference (test, n=14; 14 runs) | 14 | 44 | 116 | 14549 | 273454 | 156237 | $0.5637 |
| variance (test, n=14; 42 runs) | 42 | 133 | 350 | 43259 | 1274773 | 25230 | $0.6238 |
| total (test, n=14; 56 runs) | 56 | 177 | 466 | 57808 | 1548227 | 181467 | $1.1875 |

Scenario runs used: 56 of a cap of 56 (test, n=14). Tripwires (test, n=14): output tokens 57808 of 300000; input plus cache-write tokens 181933 of 2500000. One row per run: `results/test-usage.md`.

## Limits

- **Small and synthetic.** 40 synthetic scenarios with fictional payers (SH Plan A, B and C). The corpus's own card, data/labels_card.md, calls it "small and hand-built" and says its providers, patients, payers and payer rules are invented. On the test split (test, n=14) one scenario moves an accuracy by about seven points. This is no claim about real-world remittances, about TR3 conformance, or about operational savings (SPEC §12).
- **The test split is spent.** It was held out until this report and has now been run and read. Any later change to the prompt, the tools, the checker or the scorer that is scored on these 14 scenarios (test, n=14) is no longer a held-out result, and must be reported as such.
- **Why the baseline's root cause is perfect.** The baseline is perfect on root cause on this corpus by construction: the scenarios are generated from payer rules whose codes `data/codes/mapping.yaml` classifies, and the baseline reads the same mapping, so the root cause is readable from the codes. A baseline tie on root cause is therefore the ceiling, and the comparison that carries information is the route: choosing it can need evidence beyond the codes (prior claims, coverage dates, the payer's rule), which the baseline does not read.
- **One sample.** There is one recorded run per scenario, and the scores and gates are that one run. The variance section shows 3 more runs of the test split; that is still few. All of those runs were made on one day against one model version, so they say nothing about how the answers hold up when the model changes; and they compare four fields of the proposal, not its wording.
- **Few ambiguous scenarios.** Abstention precision and recall rest on the scenarios labelled ambiguous: 1 on the test split (test, n=14) and 4 on dev (dev, n=26). One answer decides the test figure.
- **Tuned on dev.** The prompt was tuned on the dev split, where the agent scores 26/26 = 1.0000 on root cause and 26/26 = 1.0000 on route (dev, n=26): dev is saturated, so the dev figures are not held-out figures and say little about new scenarios. Only the test split was held out.
- **The abstain example in the prompt.** The prompt's generic abstain example (a missing authorization together with a non-covered service on one claim) has the same structure as one dev scenario and one test scenario (noted by the reviewer of story #34). The prompt names no scenario, code or payer, but that test scenario is not a clean test of abstention.
- **What the grounding checker does and does not show** (decisions/32.md). It checks that every cited call exists, that every number in a statement is in the result that statement cites, and that the amount is the tool's. Known false passes: numbers written as words; a number found without regard to what it measures; the sign of an amount; a statement with no number passes whatever it says. Known false failures: dates written in words, two codes joined by a comma, ordinals and glued units, a number the model sent as tool input, any number in a statement that cites a failed call. A grounded proposal is one whose citations and numbers check out, not one that is true.
- **Fallbacks.** A run whose final answer is unusable becomes an abstaining escalation built by code. It counts as the agent's answer and as an abstention, and it passes the grounding checker by construction (fixed words, the tool's amount). So the grounding pass rate is read beside the fallback count: only with no fallback is every grounded proposal the model's own.
- **The baseline.** SPEC §10 says the baseline is "strengthened before the test run" (traps by group code; multi-class claims and unmapped codes escalate). STATE.md records it as frozen after its own test run and gives its figures from the reviewer's verdict on PR #82; decisions/36.md lists the same figures, and decisions/37.md, written after them, records that no agent existed on main yet. This report did not re-derive that history; it ran the frozen baseline again, and its figures are the same.
- **Cost.** Every dollar figure is an estimate from list prices, not a billed amount.
- **Evidence labels.** `expected_evidence` in the labels is not scored here; only root cause, route, the denial flag on trap scenarios, abstention and grounding are.

## How this page is made

`uv run python -m scoring.report` replays the recordings (no model call) and writes `results/report.json`, this page and `results/test-usage.md`. `tests/scoring/test_report.py` works every figure of the JSON out again from replay and checks this page against the JSON. The hard gates are enforced in CI by `uv run python -m scoring.run --mode replay --enforce-gates`.
