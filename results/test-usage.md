# Live-run usage log: story #38 (test split)

Model `claude-sonnet-5-5`, prompt `triage_v2`. A scenario run is one full agent loop on one scenario; a run that sent at least one request counts, kept or not. Token counts are the API's own, as each recording stores them. No dollar figure is in this file; the estimate is in `results/report.md`.

**Runs used (test, n=14): 56 of 56.** Totals (test, n=14): API turns 177, input 466, output 57808, cache read 1548227, cache write 181467. Tripwires (test, n=14): output 57808 of 300000; input plus cache write 181933 of 2500000.

The `reference` pass is the one recorded run per test scenario (recordings/); the `variance` passes are the further runs (results/variance/), which are never used as replay recordings.

| Run | Split | Pass | Scenario | Outcome | Recording | API turns | Input | Output | Cache read | Cache write | Output so far | Input plus cache write so far |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | test, n=14 | reference | S-001 | recorded, model proposal | recordings/triage_v2/S-001.json | 3 | 8 | 1085 | 17939 | 10652 | 1085 | 10660 |
| 2 | test, n=14 | reference | S-003 | recorded, model proposal | recordings/triage_v2/S-003.json | 3 | 8 | 1038 | 17943 | 11294 | 2123 | 21962 |
| 3 | test, n=14 | reference | S-005 | recorded, model proposal | recordings/triage_v2/S-005.json | 3 | 8 | 828 | 17941 | 9744 | 2951 | 31714 |
| 4 | test, n=14 | reference | S-007 | recorded, model proposal | recordings/triage_v2/S-007.json | 3 | 8 | 1077 | 17938 | 11840 | 4028 | 43562 |
| 5 | test, n=14 | reference | S-009 | recorded, model proposal | recordings/triage_v2/S-009.json | 3 | 8 | 1152 | 17947 | 12261 | 5180 | 55831 |
| 6 | test, n=14 | reference | S-010 | recorded, model proposal | recordings/triage_v2/S-010.json | 4 | 10 | 975 | 27921 | 10498 | 6155 | 66339 |
| 7 | test, n=14 | reference | S-011 | recorded, model proposal | recordings/triage_v2/S-011.json | 3 | 8 | 710 | 17941 | 9517 | 6865 | 75864 |
| 8 | test, n=14 | reference | S-012 | recorded, model proposal | recordings/triage_v2/S-012.json | 3 | 8 | 968 | 17941 | 11665 | 7833 | 87537 |
| 9 | test, n=14 | reference | S-019 | recorded, model proposal | recordings/triage_v2/S-019.json | 3 | 8 | 1008 | 17996 | 9978 | 8841 | 97523 |
| 10 | test, n=14 | reference | S-022 | recorded, model proposal | recordings/triage_v2/S-022.json | 3 | 8 | 1029 | 17936 | 12247 | 9870 | 109778 |
| 11 | test, n=14 | reference | S-030 | recorded, model proposal | recordings/triage_v2/S-030.json | 4 | 10 | 1527 | 30027 | 12584 | 11397 | 122372 |
| 12 | test, n=14 | reference | S-034 | recorded, model proposal | recordings/triage_v2/S-034.json | 3 | 8 | 1049 | 17939 | 12013 | 12446 | 134393 |
| 13 | test, n=14 | reference | S-037 | recorded, model proposal | recordings/triage_v2/S-037.json | 3 | 8 | 975 | 17987 | 9942 | 13421 | 144343 |
| 14 | test, n=14 | reference | S-038 | recorded, model proposal | recordings/triage_v2/S-038.json | 3 | 8 | 1128 | 18058 | 12002 | 14549 | 156353 |
| 15 | test, n=14 | variance-1 | S-001 | recorded, model proposal | results/variance/run-1/triage_v2/S-001.json | 3 | 8 | 1069 | 27290 | 1304 | 15618 | 157665 |
| 16 | test, n=14 | variance-1 | S-003 | recorded, model proposal | results/variance/run-1/triage_v2/S-003.json | 3 | 8 | 1036 | 29237 | 0 | 16654 | 157673 |
| 17 | test, n=14 | variance-1 | S-005 | recorded, model proposal | results/variance/run-1/triage_v2/S-005.json | 3 | 8 | 828 | 27685 | 0 | 17482 | 157681 |
| 18 | test, n=14 | variance-1 | S-007 | recorded, model proposal | results/variance/run-1/triage_v2/S-007.json | 3 | 8 | 1078 | 29778 | 0 | 18560 | 157689 |
| 19 | test, n=14 | variance-1 | S-009 | recorded, model proposal | results/variance/run-1/triage_v2/S-009.json | 3 | 8 | 1174 | 30208 | 0 | 19734 | 157697 |
| 20 | test, n=14 | variance-1 | S-010 | recorded, model proposal | results/variance/run-1/triage_v2/S-010.json | 4 | 10 | 979 | 38419 | 0 | 20713 | 157707 |
| 21 | test, n=14 | variance-1 | S-011 | recorded, model proposal | results/variance/run-1/triage_v2/S-011.json | 3 | 8 | 706 | 27458 | 0 | 21419 | 157715 |
| 22 | test, n=14 | variance-1 | S-012 | recorded, model proposal | results/variance/run-1/triage_v2/S-012.json | 3 | 8 | 909 | 29606 | 0 | 22328 | 157723 |
| 23 | test, n=14 | variance-1 | S-019 | recorded, model proposal | results/variance/run-1/triage_v2/S-019.json | 3 | 8 | 999 | 27404 | 571 | 23327 | 158302 |
| 24 | test, n=14 | variance-1 | S-022 | recorded, model proposal | results/variance/run-1/triage_v2/S-022.json | 3 | 8 | 1051 | 30183 | 0 | 24378 | 158310 |
| 25 | test, n=14 | variance-1 | S-030 | recorded, model proposal | results/variance/run-1/triage_v2/S-030.json | 4 | 10 | 1448 | 39505 | 2937 | 25826 | 161257 |
| 26 | test, n=14 | variance-1 | S-034 | recorded, model proposal | results/variance/run-1/triage_v2/S-034.json | 3 | 8 | 1064 | 29952 | 0 | 26890 | 161265 |
| 27 | test, n=14 | variance-1 | S-037 | recorded, model proposal | results/variance/run-1/triage_v2/S-037.json | 3 | 8 | 978 | 27929 | 0 | 27868 | 161273 |
| 28 | test, n=14 | variance-1 | S-038 | recorded, model proposal | results/variance/run-1/triage_v2/S-038.json | 3 | 8 | 1121 | 27528 | 2531 | 28989 | 163812 |
| 29 | test, n=14 | variance-2 | S-001 | recorded, model proposal | results/variance/run-2/triage_v2/S-001.json | 3 | 8 | 1025 | 27290 | 1301 | 30014 | 165121 |
| 30 | test, n=14 | variance-2 | S-003 | recorded, model proposal | results/variance/run-2/triage_v2/S-003.json | 3 | 8 | 1042 | 29237 | 0 | 31056 | 165129 |
| 31 | test, n=14 | variance-2 | S-005 | recorded, model proposal | results/variance/run-2/triage_v2/S-005.json | 3 | 8 | 831 | 27685 | 0 | 31887 | 165137 |
| 32 | test, n=14 | variance-2 | S-007 | recorded, model proposal | results/variance/run-2/triage_v2/S-007.json | 3 | 8 | 1077 | 27288 | 2490 | 32964 | 167635 |
| 33 | test, n=14 | variance-2 | S-009 | recorded, model proposal | results/variance/run-2/triage_v2/S-009.json | 3 | 8 | 1104 | 30208 | 0 | 34068 | 167643 |
| 34 | test, n=14 | variance-2 | S-010 | recorded, model proposal | results/variance/run-2/triage_v2/S-010.json | 4 | 10 | 972 | 38419 | 0 | 35040 | 167653 |
| 35 | test, n=14 | variance-2 | S-011 | recorded, model proposal | results/variance/run-2/triage_v2/S-011.json | 3 | 8 | 698 | 27458 | 0 | 35738 | 167661 |
| 36 | test, n=14 | variance-2 | S-012 | recorded, model proposal | results/variance/run-2/triage_v2/S-012.json | 3 | 8 | 927 | 27294 | 2312 | 36665 | 169981 |
| 37 | test, n=14 | variance-2 | S-019 | recorded, model proposal | results/variance/run-2/triage_v2/S-019.json | 3 | 8 | 937 | 27404 | 570 | 37602 | 170559 |
| 38 | test, n=14 | variance-2 | S-022 | recorded, model proposal | results/variance/run-2/triage_v2/S-022.json | 3 | 8 | 1041 | 30183 | 0 | 38643 | 170567 |
| 39 | test, n=14 | variance-2 | S-030 | recorded, model proposal | results/variance/run-2/triage_v2/S-030.json | 4 | 10 | 1607 | 41988 | 526 | 40250 | 171103 |
| 40 | test, n=14 | variance-2 | S-034 | recorded, model proposal | results/variance/run-2/triage_v2/S-034.json | 3 | 8 | 1043 | 29952 | 0 | 41293 | 171111 |
| 41 | test, n=14 | variance-2 | S-037 | recorded, model proposal | results/variance/run-2/triage_v2/S-037.json | 3 | 8 | 927 | 27929 | 0 | 42220 | 171119 |
| 42 | test, n=14 | variance-2 | S-038 | recorded, model proposal | results/variance/run-2/triage_v2/S-038.json | 3 | 8 | 1139 | 30059 | 0 | 43359 | 171127 |
| 43 | test, n=14 | variance-3 | S-001 | recorded, model proposal | results/variance/run-3/triage_v2/S-001.json | 3 | 8 | 1078 | 27290 | 1301 | 44437 | 172436 |
| 44 | test, n=14 | variance-3 | S-003 | recorded, model proposal | results/variance/run-3/triage_v2/S-003.json | 3 | 8 | 1039 | 29237 | 0 | 45476 | 172444 |
| 45 | test, n=14 | variance-3 | S-005 | recorded, model proposal | results/variance/run-3/triage_v2/S-005.json | 3 | 8 | 814 | 27685 | 0 | 46290 | 172452 |
| 46 | test, n=14 | variance-3 | S-007 | recorded, model proposal | results/variance/run-3/triage_v2/S-007.json | 3 | 8 | 1070 | 27288 | 2490 | 47360 | 174950 |
| 47 | test, n=14 | variance-3 | S-009 | recorded, model proposal | results/variance/run-3/triage_v2/S-009.json | 3 | 8 | 1168 | 30208 | 0 | 48528 | 174958 |
| 48 | test, n=14 | variance-3 | S-010 | recorded, model proposal | results/variance/run-3/triage_v2/S-010.json | 4 | 10 | 968 | 38419 | 0 | 49496 | 174968 |
| 49 | test, n=14 | variance-3 | S-011 | recorded, model proposal | results/variance/run-3/triage_v2/S-011.json | 3 | 8 | 721 | 27458 | 0 | 50217 | 174976 |
| 50 | test, n=14 | variance-3 | S-012 | recorded, model proposal | results/variance/run-3/triage_v2/S-012.json | 3 | 8 | 861 | 27294 | 1168 | 51078 | 176152 |
| 51 | test, n=14 | variance-3 | S-019 | recorded, model proposal | results/variance/run-3/triage_v2/S-019.json | 3 | 8 | 1003 | 27974 | 0 | 52081 | 176160 |
| 52 | test, n=14 | variance-3 | S-022 | recorded, model proposal | results/variance/run-3/triage_v2/S-022.json | 4 | 10 | 1199 | 42430 | 180 | 53280 | 176350 |
| 53 | test, n=14 | variance-3 | S-030 | recorded, model proposal | results/variance/run-3/triage_v2/S-030.json | 4 | 10 | 1482 | 39505 | 3025 | 54762 | 179385 |
| 54 | test, n=14 | variance-3 | S-034 | recorded, model proposal | results/variance/run-3/triage_v2/S-034.json | 3 | 8 | 1033 | 29952 | 0 | 55795 | 179393 |
| 55 | test, n=14 | variance-3 | S-037 | recorded, model proposal | results/variance/run-3/triage_v2/S-037.json | 3 | 8 | 937 | 27929 | 0 | 56732 | 179401 |
| 56 | test, n=14 | variance-3 | S-038 | recorded, model proposal | results/variance/run-3/triage_v2/S-038.json | 3 | 8 | 1076 | 27528 | 2524 | 57808 | 181933 |

Machine-readable copy: `results/test-usage.json`.
