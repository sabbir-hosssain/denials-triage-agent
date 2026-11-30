# STATE (rewritten by the orchestrator at each merge; one screen max)
Milestone: **M0 bootstrap → Gate 1.** Bootstrap PR open (`m0-bootstrap`); waiting on the architect's Gate 1 review (docs/gate-1-packet.md).
Phase 0 sign-off (STATED, 30 Nov 2026): all eight §0 items as recommended, plus test split 26/14 (not 28/12) and 11 root-cause classes (not 10). See decisions/M0.md.
Plan line (M0): scaffold from harness v2 → contracts → oracle pin + 277CA check → CARC/RARC proposal → labels, milestones, epics, stories → Gate 1 packet.
Active (by lane): none. Nothing is dispatched until Gate 1 is approved and the bootstrap PR is merged.
Blocked (architect): the E0.4 story (code lists and the X12 reuse question). Gate 1 decides it.
Verified at bootstrap: x12sdk 3.2.0 covers 837P (X222A2) and 835 (X221A1), not 277CA (X214) (decisions/M0.md).
Standing rules: PRs say "Part of #N" · each review in its own scratch worktree · strict branch protection (once set at Gate 1) · cross-lane shapes live only in src/triage/schema.py · src/triage/cli.py and src/triage/codes.py have one owner each · never read `.env`.
Next after Gate 1: M1. The data, x12 and sim lanes start in parallel (docs/PLAN.md §3).
