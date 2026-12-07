# Harness report
Built by AI coding agents (Claude Code subagents) under an architect-defined harness: docs/HARNESS_DESIGN.md (v3). Third run of the harness first used for compound-intake-demo and refined in recall-investigation-agent.
The orchestrator writes one row per milestone and asks the architect for minutes and Console spend at each gate.

| Milestone | Stories closed | Median fix rounds | Escalations | Blocking reviewer catches | Orchestrator catches | Hard-gate fails on main | 2+ lanes active | Review queue (median) | Oracle disagreements | Tests | Wall-clock | Live calls | Architect min | Spend |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| M0 + Gate 1 | n/a (setup session; M0 stories #8–#12 delivered in PR #42) | n/a | 0 builder escalations; 1 blocked:architect (#11, decided at Gate 1) | n/a | 1 own catch (ambiguity-candidate count 7→6 before commit) | 0 | n/a | n/a | 0 | 86 | ~26 min, Phase 0 sign-off 15:19 ET → Gate 1 packet ~15:45 ET (30 Nov 2026); Gate 1 closed 7 Dec | 0 | 45 (STATED, Phase 0 + Gate 1) | $0 (STATED, Console) |

## Process slips (bootstrap session)
- The bootstrap agent passed text through a heredoc in its own shell twice: a commit message on 30 Nov, before the repo's hooks were active, and an empty no-op on 7 Dec. Neither changed anything. The hook blocks heredocs for agents that run inside the repo.

## Sources
- M0 row: PR #42 (merged 7 Dec 2026 as 7d31d7e) and its CI runs (`test` "86 passed"); this session's timestamps; architect minutes and spend STATED at Gate 1 (decisions/gate-1.md).
