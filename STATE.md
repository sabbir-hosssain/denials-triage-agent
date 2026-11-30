# STATE (rewritten by the orchestrator at each merge; one screen max)
Milestone: **M0 bootstrap → Gate 1.** Bootstrap PR from `m0-bootstrap` is open; waiting on the architect's Gate 1 review (docs/gate-1-packet.md).
Phase 0 sign-off (STATED, 30 Nov 2026): all eight §0 items as recommended, plus test split 26/14 (not 28/12) and 11 root-cause classes (not 10). See decisions/M0.md.
Issues: epics #1–#7 (E0–E6); stories #8–#41, story ID = title prefix (E0.1 = #8 … E6.2 = #41). M0 stories #8–#12 are done in the bootstrap PR; the orchestrator closes them after it merges.
Active (by lane): none. Nothing is dispatched until Gate 1 is approved and the bootstrap PR is merged.
Blocked (architect): #11 [E0.4] code lists, root-cause mapping and the X12 reuse question. Gate 1 decides it.
Verified at bootstrap: x12sdk 3.2.0 covers 837P (X222A2) and 835 (X221A1), not 277CA (X214) (decisions/M0.md).
First M1 dispatch (after Gate 1): data #24 (E3.1) · x12 #13 (E1.1) · sim #19 (E2.1). Agent and scoring lanes idle until M3.
Standing rules: PRs say "Part of #N" · each review in its own scratch worktree · strict branch protection (set at Gate 1) · cross-lane shapes live only in src/triage/schema.py · src/triage/cli.py (lane:agent) and src/triage/codes.py (lane:sim) have one owner each · never read `.env` · never commit x12sdk-generated files.
