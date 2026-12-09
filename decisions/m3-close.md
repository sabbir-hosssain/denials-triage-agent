# M3 close-out — architect rulings (8 Dec 2026)

M3 ended on stop condition 1 (exit met on main at df9f72d). Tags: FACT (with source) · STATED (architect) · INFERENCE · UNKNOWN. Rulings STATED by the architect on 8 Dec 2026 21:00 ET ("go"), on the recommendations given in chat after the orchestrator's M3 summary.

| Date | Decision | Why | Reversible |
|---|---|---|---|
| 2026-12-08 | **Pages unpublished until Gate 3.** The site was publicly reachable after the M3 deploy (STATED: the architect opened it in a private window, then unpublished it). The architect disables the `pages` workflow in the Actions tab until Gate 3 (requested 8 Dec), so merges touching `viewer/` don't re-publish it. | The repo is private until Gate 3; the pages showed synthetic patients' birth dates and addresses. INFERENCE: on some plans a private repo's Pages site is public. | Y (Gate 3) |
| 2026-12-08 | **1. Viewer hides patient `birth_date`, `sex` and street `address`;** provider IDs and member ID stay. New story #100 (E5.6, lane:scoring, M4); epic #6 reopened. | Minimum necessary, as in demo 2. Display filter only: recordings and results unchanged. | Y |
| 2026-12-08 | **2. README states why the baseline is perfect on root cause** (task on #40). | Gate 2b condition. | n/a |
| 2026-12-08 | **3. Audit log tail truncation is a stated limit** (task on #40). | `verify` needs `--expect-head` to catch it (decisions/33.md). | Y |
| 2026-12-08 | **4. A run with no proposal never reaches the queue: a stated limit** (task on #40). | None occurred in 108 logged runs (results/dev-usage.md and the test runs). | Y |
| 2026-12-08 | **5. S-020 and S-032: the labels card notes that their `get_coverage` evidence is a NOT_FOUND result** (task on #40). | The member IDs belong to no patient; "not found" is itself the evidence for a front-end rejection. data/labels_card.md is not a locked path. | Y |
| 2026-12-08 | **6. The serve half of `make viewer` is run once by hand by the architect at Gate 3.** | Only the build half has been run. | n/a |
| 2026-12-08 | **7. The prompt's generic abstain example stays;** the overlap is disclosed in the results report and README. | The test split is spent either way. | Y |
| 2026-12-08 | **Framing for README and DEMO (task on #40):** lead with the narrow result. On the test split (n=14) the agent's whole margin over the baseline is two routes (S-001, S-022; 220.00 of 1480.60 dollars at stake), with no route errors of its own. No "100%" or "14/14" headline. Say the test split is spent and dev is saturated. | INFERENCE: perfect scores on a small synthetic corpus built from the baseline's own mapping say more about the corpus than the agent; the route wins are where tool evidence beats codes. | Y |
| 2026-12-08 | Checks made for this close-out (FACT, at df9f72d): no tracked file contains a key-shaped string (`git grep` for `sk-ant-…` and `ANTHROPIC_API_KEY=` values, recordings included; HEAD only, Gate 3's scan covers history); no test-split scenario ID appears in any prompt file. | After the #30 key exposure (key rotated by the architect) and before the README makes claims about the test split. | n/a |
| 2026-12-08 | Housekeeping: epic #4 closed (#87 merged via PR #89); the HARNESS.md test-count fix (4373 → 4382) added to #41. | Orchestrator misses found in the verification. | n/a |
