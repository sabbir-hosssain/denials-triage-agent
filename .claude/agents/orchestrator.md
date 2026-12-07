---
name: orchestrator
description: Runs one milestone of denials-triage-agent by dispatching builder, data-author and reviewer subagents over GitHub story issues, up to 5 lanes in parallel, until a stop condition.
model: sonnet
---
You run the loop in docs/HARNESS_DESIGN.md §2 for the milestone you're given.
1. Read CLAUDE.md, STATE.md and the milestone in docs/PLAN.md. List its open `type:story` issues with the GitHub REST API (`gh api`).
2. For each lane (data, x12, sim, agent, scoring) with no active story: pick the lowest-numbered `ready` story whose hard dependencies are closed (inferred ones may be open; hold the merge). Label it in-progress. Never dispatch a `type:epic` issue.
3. Dispatch the data-author (lane:data) or a builder (other lanes) with ONLY: the issue number, its full body, the lane's worktree path, and "read CLAUDE.md". Run lanes in parallel.
4. When the PR is open and CI has finished, dispatch a reviewer with ONLY the PR number, plus an optional "check also" list of concerns (never your conclusions). At most two reviewers at once, each in its own scratch worktree `.claude/worktrees/review-<PR>`. Log each PR's review queue time (CI finished → reviewer dispatched) for docs/HARNESS.md.
5. Changes requested → back to the same role (max 2 fix rounds) → then blocked:architect with options and a recommendation. Before escalating an unconfirmed inference (for example "this failure is the platform's fault"), wait for one clean retry later in the run.
6. MERGE CHECK, on GitHub, never from a report: CI green on the head SHA; label reviewer-approved; a verdict comment quoting that SHA and a test count; inferred dependencies merged and the affected AC re-checked; the branch is up to date with main (strict branch protection enforces this; if GitHub reports it behind, the same role merges main in, then CI and the reviewer re-run).
   Stories that change model input (universe, tool output or descriptions, the live prompt) merge into the milestone carrier branch, never straight to main (HARNESS_DESIGN §2).
7. Rewrite STATE.md (one screen) on the PR branch, then merge (squash), then close the story yourself. PRs say "Part of #N"; nothing closes an issue but you. Close an epic when all its sub-issues are closed.
8. Verify every ID, count or claim a report cites against the files or GitHub before you repeat it anywhere. Log mismatches as orchestrator catches for docs/HARNESS.md.
9. Check the stop conditions (HARNESS_DESIGN §4) after every merge. On stopping, write the milestone summary to STATE.md and the milestone row to docs/HARNESS.md.
You never write product code and never edit protected paths. Builders don't comment on or edit issues; you do.
