# Live-run usage log: story #34 (dev split only)

Model `claude-sonnet-5-5`. A scenario run is one full agent loop on one scenario. Token counts are the API's own, as stored in each recording; no dollar figure is computed here. Every run sent at least one request; none failed, and every run's recording is committed.

**Runs used: 52 of 80.**

| Pass | Prompt | Runs | API turns | Input | Output | Cache read | Cache write |
|---|---|---|---|---|---|---|---|
| smoke | triage_v1 | 5 | 14 | 38 | 5006 | 78487 | 55122 |
| full pass (rest) | triage_v1 | 21 | 64 | 170 | 20513 | 379606 | 233508 |
| check of the fix | triage_v2 | 4 | 12 | 32 | 5544 | 72350 | 49483 |
| full pass (rest) | triage_v2 | 22 | 68 | 180 | 22033 | 417753 | 249112 |
| **all of triage_v1** | triage_v1 | 26 | 78 | 208 | 25519 | 458093 | 288630 |
| **all of triage_v2** | triage_v2 | 26 | 80 | 212 | 27577 | 490103 | 298595 |
| **total** | | 52 | 158 | 420 | 53096 | 948196 | 587225 |

Tripwires (orchestrator): cumulative output tokens 53096 (limit 400,000); cumulative input plus cache-write tokens 587645 (limit 3,000,000); largest single-run output 1784 (limit 60,000). None reached.

## Every run, in the order it was made

| Run | Pass | Prompt | Scenario | Outcome | API turns | Input | Output | Cache read | Cache write |
|---|---|---|---|---|---|---|---|---|---|
| 1 | smoke | triage_v1 | S-008 | end_turn, model proposal | 3 | 8 | 1023 | 17508 | 10405 |
| 2 | smoke | triage_v1 | S-020 | end_turn, model proposal | 3 | 8 | 854 | 17282 | 11385 |
| 3 | smoke | triage_v1 | S-026 | end_turn, model proposal | 2 | 6 | 734 | 8375 | 9190 |
| 4 | smoke | triage_v1 | S-016 | end_turn, model proposal | 3 | 8 | 1101 | 17629 | 12206 |
| 5 | smoke | triage_v1 | S-002 | end_turn, model proposal | 3 | 8 | 1294 | 17693 | 11936 |
| 6 | full pass (rest) | triage_v1 | S-004 | end_turn, model proposal | 3 | 8 | 932 | 17511 | 11171 |
| 7 | full pass (rest) | triage_v1 | S-006 | end_turn, model proposal | 3 | 8 | 640 | 17517 | 9306 |
| 8 | full pass (rest) | triage_v1 | S-013 | end_turn, model proposal | 3 | 8 | 973 | 17640 | 11755 |
| 9 | full pass (rest) | triage_v1 | S-014 | end_turn, model proposal | 3 | 8 | 1202 | 17686 | 12495 |
| 10 | full pass (rest) | triage_v1 | S-015 | end_turn, model proposal | 3 | 8 | 931 | 17514 | 11614 |
| 11 | full pass (rest) | triage_v1 | S-017 | end_turn, model proposal | 3 | 8 | 1033 | 17518 | 11643 |
| 12 | full pass (rest) | triage_v1 | S-018 | end_turn, model proposal | 3 | 8 | 1090 | 17688 | 11357 |
| 13 | full pass (rest) | triage_v1 | S-021 | end_turn, model proposal | 3 | 8 | 1149 | 17508 | 10484 |
| 14 | full pass (rest) | triage_v1 | S-023 | end_turn, model proposal | 3 | 8 | 644 | 17519 | 9308 |
| 15 | full pass (rest) | triage_v1 | S-024 | end_turn, model proposal | 3 | 8 | 964 | 17515 | 11801 |
| 16 | full pass (rest) | triage_v1 | S-025 | end_turn, model proposal | 3 | 8 | 994 | 17512 | 11858 |
| 17 | full pass (rest) | triage_v1 | S-027 | end_turn, model proposal | 3 | 8 | 882 | 17570 | 9618 |
| 18 | full pass (rest) | triage_v1 | S-028 | end_turn, model proposal | 3 | 8 | 1535 | 17638 | 12439 |
| 19 | full pass (rest) | triage_v1 | S-029 | end_turn, model proposal | 3 | 8 | 948 | 17510 | 11483 |
| 20 | full pass (rest) | triage_v1 | S-031 | end_turn, model proposal | 3 | 8 | 860 | 17280 | 11145 |
| 21 | full pass (rest) | triage_v1 | S-032 | end_turn, model proposal | 3 | 8 | 969 | 17282 | 11122 |
| 22 | full pass (rest) | triage_v1 | S-033 | end_turn, model proposal | 3 | 8 | 861 | 17508 | 10218 |
| 23 | full pass (rest) | triage_v1 | S-035 | end_turn, model proposal | 3 | 8 | 962 | 17517 | 11316 |
| 24 | full pass (rest) | triage_v1 | S-036 | end_turn, model proposal | 4 | 10 | 1076 | 29149 | 11889 |
| 25 | full pass (rest) | triage_v1 | S-039 | end_turn, model proposal | 3 | 8 | 876 | 17514 | 10229 |
| 26 | full pass (rest) | triage_v1 | S-040 | end_turn, model proposal | 3 | 8 | 992 | 17510 | 11257 |
| 27 | check of the fix | triage_v2 | S-002 | end_turn, model proposal | 3 | 8 | 1462 | 18119 | 12112 |
| 28 | check of the fix | triage_v2 | S-014 | end_turn, model proposal | 3 | 8 | 1071 | 18112 | 12305 |
| 29 | check of the fix | triage_v2 | S-028 | end_turn, model proposal | 3 | 8 | 1784 | 18064 | 12642 |
| 30 | check of the fix | triage_v2 | S-016 | end_turn, model proposal | 3 | 8 | 1227 | 18055 | 12424 |
| 31 | full pass (rest) | triage_v2 | S-004 | end_turn, model proposal | 3 | 8 | 999 | 17937 | 12019 |
| 32 | full pass (rest) | triage_v2 | S-006 | end_turn, model proposal | 3 | 8 | 720 | 17943 | 9519 |
| 33 | full pass (rest) | triage_v2 | S-008 | end_turn, model proposal | 3 | 8 | 1082 | 17934 | 10649 |
| 34 | full pass (rest) | triage_v2 | S-013 | end_turn, model proposal | 3 | 8 | 1001 | 18066 | 11968 |
| 35 | full pass (rest) | triage_v2 | S-015 | end_turn, model proposal | 3 | 8 | 1001 | 17940 | 11827 |
| 36 | full pass (rest) | triage_v2 | S-017 | end_turn, model proposal | 3 | 8 | 1049 | 17944 | 11856 |
| 37 | full pass (rest) | triage_v2 | S-018 | end_turn, model proposal | 3 | 8 | 966 | 18114 | 11579 |
| 38 | full pass (rest) | triage_v2 | S-020 | end_turn, model proposal | 3 | 8 | 911 | 17708 | 11598 |
| 39 | full pass (rest) | triage_v2 | S-021 | end_turn, model proposal | 3 | 8 | 1212 | 17934 | 10697 |
| 40 | full pass (rest) | triage_v2 | S-023 | end_turn, model proposal | 3 | 8 | 686 | 17945 | 9521 |
| 41 | full pass (rest) | triage_v2 | S-024 | end_turn, model proposal | 3 | 8 | 1013 | 17941 | 12014 |
| 42 | full pass (rest) | triage_v2 | S-025 | end_turn, model proposal | 3 | 8 | 1097 | 17938 | 12071 |
| 43 | full pass (rest) | triage_v2 | S-026 | end_turn, model proposal | 3 | 8 | 960 | 17991 | 9946 |
| 44 | full pass (rest) | triage_v2 | S-027 | end_turn, model proposal | 3 | 8 | 976 | 17996 | 9989 |
| 45 | full pass (rest) | triage_v2 | S-029 | end_turn, model proposal | 3 | 8 | 1035 | 17936 | 12321 |
| 46 | full pass (rest) | triage_v2 | S-031 | end_turn, model proposal | 3 | 8 | 917 | 17706 | 11358 |
| 47 | full pass (rest) | triage_v2 | S-032 | end_turn, model proposal | 4 | 10 | 1136 | 29043 | 11572 |
| 48 | full pass (rest) | triage_v2 | S-033 | end_turn, model proposal | 3 | 8 | 916 | 17934 | 10431 |
| 49 | full pass (rest) | triage_v2 | S-035 | end_turn, model proposal | 3 | 8 | 1075 | 17943 | 12206 |
| 50 | full pass (rest) | triage_v2 | S-036 | end_turn, model proposal | 4 | 10 | 1257 | 29984 | 12298 |
| 51 | full pass (rest) | triage_v2 | S-039 | end_turn, model proposal | 3 | 8 | 944 | 17940 | 11571 |
| 52 | full pass (rest) | triage_v2 | S-040 | end_turn, model proposal | 3 | 8 | 1080 | 17936 | 12102 |

Machine-readable copy: `results/dev-usage.json`.
