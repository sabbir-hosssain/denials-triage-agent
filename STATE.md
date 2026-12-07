# STATE (rewritten by the orchestrator at each merge; one screen max)
Written on the PR #48 branch; it describes `main` once PR #48 merges (HARNESS_DESIGN §7.3). Until then #20 and PR #48 are open.
Milestone: **M1 Foundations — running (started 7 Dec 2026).** M1 has 16 stories, #13–#28 (docs/PLAN.md §4, E1–E3). Gate 1 closed 7 Dec 2026 (decisions/gate-1.md): #11 option B, code lists and mapping approved, all four schema defaults kept; architect 45 min, $0 spend.
Issues: epics #1–#7 (E0–E6; #1 closed); stories #8–#41, story ID = title prefix (E0.1 = #8 … E6.2 = #41); #8–#13, #19 and #24 closed; #20 closes at this merge. #43 = architect's X12 reuse email, due before Gate 3.
On main: #19 E2.1 (PR #46, squash b31a660) · #13 E1.1 (PR #45, squash 0c66b89) · #20 E2.2 (PR #48, this merge).
On the carrier `m1-carrier` (model-input stories; HARNESS_DESIGN §2; merges to main at the M1 close; STATE.md is never edited on it): #24 E3.1 (PR #47, squash 31f69a8; verdict at head ba15fa6 with 267 tests and the payer files loading with #19's loader: PR #47 comment 7489047798).
Active (by lane): x12 #14 (E1.2), builder dispatched · data #25 (E3.2), data-author dispatched, PR goes to `m1-carrier` · sim: dispatch #21 (E2.3) after this merge. Agent and scoring lanes idle until M3 (docs/PLAN.md §3). Blocked (architect): none for M1.
M1 exit: generator produces 837P, 277CA and 835 for all 40 scenarios; oracle job green; invariants hold; data tests pass.
For Gate 2 (read decisions/13.md, 19.md, 20.md, 24.md before repeating): unenforced payer-file conventions (#19); mapping rows no rule type can emit (#24); envelope values X12_SUBSET §1 leaves open (#13); wrong-payer claims raise an error, marked INFERENCE (#20, decisions/20.md; PR #48 comment 7489118336).
Oracle: the `oracle-conformance` job is a placeholder until E1.6 adds fixtures (PR #45 comment 7488895993 names the run); green there is not oracle evidence yet.
Harness metrics (review queue time, orchestrator catches) are kept for docs/HARNESS.md at the M1 close, with their GitHub timestamps; they are not repeated here.
Verified at bootstrap: x12sdk 3.2.0 covers 837P (X222A2) and 835 (X221A1), not 277CA (X214) (decisions/M0.md).
Repo settings: main protected, strict, 8 required checks; auto-merge off, so merge with `gh pr merge --squash` after the merge check (no `--auto`).
Standing rules: PRs say "Part of #N" · each review in its own scratch worktree · cross-lane shapes live only in src/triage/schema.py · src/triage/cli.py (lane:agent) and src/triage/codes.py (lane:sim) have one owner each · never read `.env` · never commit x12sdk-generated files.
