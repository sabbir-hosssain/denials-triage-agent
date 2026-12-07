# Harness report
Built by AI coding agents (Claude Code subagents) under an architect-defined harness: docs/HARNESS_DESIGN.md (v3). Third run of the harness first used for compound-intake-demo and refined in recall-investigation-agent.
The orchestrator writes one row per milestone and asks the architect for minutes and Console spend at each gate.

| Milestone | Stories closed | Median fix rounds | Escalations | Blocking reviewer catches | Orchestrator catches | Hard-gate fails on main | 2+ lanes active | Review queue (median) | Oracle disagreements | Tests | Wall-clock | Live calls | Architect min | Spend |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| M0 + Gate 1 | n/a (setup session; M0 stories #8–#12 delivered in PR #42) | n/a | 0 builder escalations; 1 blocked:architect (#11, decided at Gate 1) | n/a | 1 own catch (ambiguity-candidate count 7→6 before commit) | 0 | n/a | n/a | 0 | 86 | ~26 min, Phase 0 sign-off 15:19 ET → Gate 1 packet ~15:45 ET (30 Nov 2026); Gate 1 closed 7 Dec | 0 | 45 (STATED, Phase 0 + Gate 1) | $0 (STATED, Console) |
| M1 run 1 (7 Dec 2026; stopped on stop condition 4, exit not met) | 9 of 16 (#13, #16, #19–#23 on main; #24, #25 on `m1-carrier`); epic #3 closed | 0 over the 9 merged PRs (rounds: 0,0,0,0,0,1,1,2,2); the 2 on PR #45 were both on the orchestrator's STATE.md | 2 blocked:architect (#50, #53), both from builders who stopped and reported (#14, #15) | 7 changes-requested verdicts: unsourced or stale claims in STATE.md, decisions or a PR body (PRs #45 ×2, #49 ×2, #51, #52); a test that could not fail (#48); a test pinning a tuned value and a label rule that conflicted with SPEC §6 (#49) | 1 (PR #47 comment 7488875896 claimed a check its author's report said was blocked; re-derived, the claim held) | 0 (7 pushes to main, `ci` success on each) | 3 lanes (data, x12, sim) from first dispatch until x12 and data ran out of unblocked stories; sim alone for the last two stories | 22 s median over the 6 dispatches that were timed (8–51 s); later dispatches were not timed | 2 issues: #50 (837P with an omitted required field is refused) and #53 (CLP06 `CI`; bare ACH BPR) | 450 on main; 721 on `m1-carrier` | ~1 h: PR #45 opened 16:32Z → PR #56 merged 17:28Z; first dispatch a few minutes earlier, not timestamped | 0 | not asked (no gate reached) | not asked (no gate reached) |

## M1 run 1: what the numbers hide
- **Reviewing STATE.md on the PR branch is expensive.** HARNESS_DESIGN §2 has the orchestrator rewrite STATE.md on the PR branch before merge. That moves the head, so CI and the reviewer run again. PR #45 took four reviews for a builder diff that never changed; the three extra rounds were defects in the orchestrator's STATE.md. From PR #51 on, STATE.md was pushed before the first review, which removed the extra round (PRs #54, #55 and #56 were approved on their first review).
- **Strict branch protection serialises main-bound PRs.** Each merge puts the other open PRs behind, and each then needs main merged in, CI and (by the rule) a re-review.
- **Two reviewers (H4).** The second reviewer slot was needed once (PR #45 waited 51 s for a slot). Every timed queue was under a minute.
- **The `oracle-conformance` trigger.** `ci.yml` runs the oracle-marked tests as soon as tests/fixtures/x12 exists and fails when none is collected. PR #54 added one oracle-marked test that pins the documented 277CA coverage fact so the job could run (lane decision on #16; raised in #53).
- **The carrier.** `m1-carrier` holds the universe and scenarios (PRs #47, #49). STATE.md is not edited on it, which departs from the letter of HARNESS_DESIGN §7.3; the carrier's state is recorded in STATE.md on main.

## Process slips (M1 run 1)
- Builders reported chaining two commands in one call on five stories (#13, #19, #20, #21, #22; STATED in their hand-back reports to the orchestrator); none was blocked by a hook.
- `gh pr checks --watch` exits with an error when started before checks register; the orchestrator restarted it each time.

## Process slips (bootstrap session)
- The bootstrap agent passed text through a heredoc in its own shell twice: a commit message on 30 Nov, before the repo's hooks were active, and an empty no-op on 7 Dec. Neither changed anything. The hook blocks heredocs for agents that run inside the repo.

## Sources
- M1 run 1 row: merged PRs #45, #46, #47, #48, #49, #51, #54, #55, #56 and open PR #52, with their verdict comments (fix rounds = changes-requested verdicts per PR); issues #50 and #53; `ci` runs on main for b31a660, 0c66b89, a4d098f, aad0ad4, f4d161d, ec3f618, ae409cc; test counts from the reviewer verdicts on PR #56 (450) and PR #49 (721); review queue = each PR's last check `completedAt` on GitHub to the orchestrator's dispatch time in its session (STATED by the orchestrator; not on GitHub).
- M0 row: PR #42 (merged 7 Dec 2026 as 7d31d7e) and its CI runs (`test` "86 passed"); this session's timestamps; architect minutes and spend STATED at Gate 1 (decisions/gate-1.md).
