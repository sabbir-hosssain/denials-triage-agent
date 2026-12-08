# Dev results: prompt `triage_v1`

Split: **dev only, 26 scenarios** of the 40-scenario synthetic corpus. Model `claude-sonnet-5-5`. One recorded run per scenario, replayed from `recordings/triage_v1/`; nothing here was measured on the test split, and the prompt was tuned on this split, so these are not held-out figures. One scenario moves a rate by about 4 points. The corpus is hand-built with invented payers (data/labels_card.md); the figures say nothing about real remits.

First version. One proposal failed the grounding check: a claim citing one `lookup_code` result also explained a second code that a different lookup returned.

The baseline is perfect on root cause on this corpus by construction: the scenarios come from payer rules whose codes `data/codes/mapping.yaml` classifies, and the baseline reads the same mapping (SPEC §11).

| Metric | Agent | Baseline (frozen) |
|---|---|---|
| Root-cause top-1 (dev, n=26) | 26/26 = 1.0000 | 26/26 = 1.0000 |
| Route accuracy (dev, n=26) | 26/26 = 1.0000 | 24/26 = 0.9231 |
| Dollar-weighted route accuracy (dev, n=26) | 2661.80/2661.80 = 1.0000 | 2466.80/2661.80 = 0.9267 |
| Trap scenarios called a denial (dev, n=26) | 0 / 4 trap scenarios | 0 / 4 trap scenarios |
| Grounding pass (dev, n=26) | 25/26 = 0.9615 | n/a |
| Fallbacks: unusable answers turned into escalations (dev, n=26) | 0 / 26 runs | n/a |
| Abstentions (dev, n=26) | 4 / 26 proposals | 4 / 26 answers |
| Abstention precision on ambiguous scenarios (dev, n=26) | 4/4 = 1.0000 | 4/4 = 1.0000 |
| Abstention recall on ambiguous scenarios (dev, n=26) | 4/4 = 1.0000 | 4/4 = 1.0000 |

A fallback passes the grounding check by construction (fixed words, the tool's amount), so the grounding figure is read beside the fallback count: only with no fallback is every grounded proposal the model's own. Fallbacks in this pass: 0.

- Wrong root cause: none
- Wrong route: none
- Not grounded: S-002

## Per scenario

| Scenario | Root cause | Route | Denial | Abstain | Confidence | Grounded | Source | Tool calls | Root cause ok | Route ok |
|---|---|---|---|---|---|---|---|---|---|---|
| S-002 | coding_bundling | appeal | yes | no | medium | no | model | 7 | yes | yes |
| S-004 | non_covered_service | escalate | yes | yes | medium | yes | model | 6 | yes | yes |
| S-006 | trap_contractual_adjustment | no_action | no | no | high | yes | model | 4 | yes | yes |
| S-008 | timely_filing | write_off | yes | no | high | yes | model | 7 | yes | yes |
| S-013 | missing_information | correct_and_resubmit | yes | no | high | yes | model | 7 | yes | yes |
| S-014 | coding_bundling | correct_and_resubmit | yes | no | high | yes | model | 9 | yes | yes |
| S-015 | coverage_inactive | investigate | yes | no | high | yes | model | 7 | yes | yes |
| S-016 | abstain | escalate | yes | yes | low | yes | model | 8 | yes | yes |
| S-017 | non_covered_service | write_off | yes | no | high | yes | model | 7 | yes | yes |
| S-018 | non_covered_service | escalate | yes | yes | medium | yes | model | 6 | yes | yes |
| S-020 | frontend_rejection | correct_and_resubmit | no | no | high | yes | model | 6 | yes | yes |
| S-021 | timely_filing | appeal | yes | no | high | yes | model | 7 | yes | yes |
| S-023 | trap_contractual_adjustment | no_action | no | no | high | yes | model | 4 | yes | yes |
| S-024 | missing_information | correct_and_resubmit | yes | no | high | yes | model | 7 | yes | yes |
| S-025 | coverage_inactive | investigate | yes | no | high | yes | model | 7 | yes | yes |
| S-026 | trap_patient_responsibility | bill_patient | no | no | high | yes | model | 3 | yes | yes |
| S-027 | trap_patient_responsibility | bill_patient | no | no | high | yes | model | 5 | yes | yes |
| S-028 | abstain | escalate | yes | yes | low | yes | model | 9 | yes | yes |
| S-029 | other_payer_primary | bill_other_payer | yes | no | high | yes | model | 6 | yes | yes |
| S-031 | frontend_rejection | correct_and_resubmit | no | no | high | yes | model | 6 | yes | yes |
| S-032 | frontend_rejection | correct_and_resubmit | no | no | high | yes | model | 6 | yes | yes |
| S-033 | prior_auth_missing | appeal | yes | no | high | yes | model | 6 | yes | yes |
| S-035 | other_payer_primary | bill_other_payer | yes | no | high | yes | model | 6 | yes | yes |
| S-036 | duplicate_claim | no_action | yes | no | high | yes | model | 8 | yes | yes |
| S-039 | prior_auth_missing | appeal | yes | no | high | yes | model | 6 | yes | yes |
| S-040 | duplicate_claim | no_action | yes | no | high | yes | model | 6 | yes | yes |

Machine-readable copy: `results/dev-triage_v1.json`. A test (tests/agent/test_prompt.py) replays the recordings and compares every row and figure with it.
