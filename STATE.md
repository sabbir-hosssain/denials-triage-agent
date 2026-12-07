# STATE (rewritten by the orchestrator at each merge; one screen max)
Milestone: **M1 Foundations — ready to start.** Gate 1 closed 7 Dec 2026 (decisions/gate-1.md): #11 option B, code lists and mapping approved, all four schema defaults kept; architect 45 min, $0 spend.
Issues: epics #1–#7 (E0–E6; #1 closed); stories #8–#41, story ID = title prefix (E0.1 = #8 … E6.2 = #41); #8–#12 closed. #43 = architect's X12 reuse email, due before Gate 3.
M1 plan (docs/PLAN.md §3): data, x12 and sim lanes in parallel; agent and scoring idle until M3. First dispatch: data #24 (E3.1) · x12 #13 (E1.1) · sim #19 (E2.1).
M1 exit: generator produces 837P, 277CA and 835 for all 40 scenarios; oracle job green; invariants hold; data tests pass.
Active (by lane): none. Blocked (architect): none for M1.
Verified at bootstrap: x12sdk 3.2.0 covers 837P (X222A2) and 835 (X221A1), not 277CA (X214) (decisions/M0.md).
Repo settings: main protected, strict, 8 required checks; auto-merge off, so merge with `gh pr merge --squash` after the merge check (no `--auto`).
Measure in M1: review queue time per PR (H4: keep two reviewers only if it helps).
Standing rules: PRs say "Part of #N" · each review in its own scratch worktree · cross-lane shapes live only in src/triage/schema.py · src/triage/cli.py (lane:agent) and src/triage/codes.py (lane:sim) have one owner each · never read `.env` · never commit x12sdk-generated files.
