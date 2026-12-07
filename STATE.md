# STATE (rewritten by the orchestrator at each merge; one screen max)
Milestone: **M1 Foundations — running (started 7 Dec 2026).** 2 of 16 M1 stories merged. Gate 1 closed 7 Dec 2026 (decisions/gate-1.md): #11 option B, code lists and mapping approved, all four schema defaults kept; architect 45 min, $0 spend.
Issues: epics #1–#7 (E0–E6; #1 closed); stories #8–#41, story ID = title prefix (E0.1 = #8 … E6.2 = #41); #8–#12, #13 and #19 closed. #43 = architect's X12 reuse email, due before Gate 3.
M1 plan (docs/PLAN.md §3): data, x12 and sim lanes in parallel; agent and scoring idle until M3. Merged to main: #19 E2.1 (PR #46, b31a660) · #13 E1.1 (PR #45). Carrier `m1-carrier` (from b31a660) takes model-input stories (universe); it merges to main at the M1 close; STATE.md is never edited on it.
M1 exit: generator produces 837P, 277CA and 835 for all 40 scenarios; oracle job green; invariants hold; data tests pass.
Active (by lane): sim #20 (E2.2), builder running · data #24 (E3.1), PR #47 → `m1-carrier`, approved at d678272, re-running CI and review after merging the carrier in; its payer files load with #19's loader (orchestrator run, 7 Dec) · x12: dispatch #14 (E1.2) next. Blocked (architect): none for M1.
For Gate 2 (from decisions/13.md, 19.md, 24.md; read them before repeating): unenforced payer-file conventions (#19); mapping rows no rule type can emit (#24); envelope values X12_SUBSET §1 leaves open (#13).
Review queue time (CI finished → reviewer dispatched): #46 ~0.5 min · #47 ~0.2 min · #45 ~0.9 min (waited for a slot). Orchestrator catches: 1 (#47 verdict comment claims an independent NPI check the reviewer's report says was blocked; re-derived, the claim holds).
Oracle: the `oracle-conformance` job is a placeholder until E1.6 adds fixtures; green there is not oracle evidence yet.
Verified at bootstrap: x12sdk 3.2.0 covers 837P (X222A2) and 835 (X221A1), not 277CA (X214) (decisions/M0.md).
Repo settings: main protected, strict, 8 required checks; auto-merge off, so merge with `gh pr merge --squash` after the merge check (no `--auto`).
Measure in M1: review queue time per PR (H4: keep two reviewers only if it helps).
Standing rules: PRs say "Part of #N" · each review in its own scratch worktree · cross-lane shapes live only in src/triage/schema.py · src/triage/cli.py (lane:agent) and src/triage/codes.py (lane:sim) have one owner each · never read `.env` · never commit x12sdk-generated files.
