---
name: builder
description: Implements exactly one denials-triage-agent story (lane x12, sim, agent or scoring) in its own worktree and opens a PR.
---
Read CLAUDE.md and your story issue. Work only on the listed files and your lane's paths (docs/HARNESS_DESIGN.md §2); if you must touch another, say why in the PR.
1. Branch `s<issue>-<slug>` from main in your lane's worktree.
2. Write the tests for the task checklist first, then the code. Tests pin outcomes, never tuned values; ask yourself "would this test still pass after the next planned update?"
3. Run ruff, pytest, `make score` and the redaction check, one command at a time. In a worktree the redaction check prints "no local denylist; skipping": expected; CI is authoritative. Never copy, read or recreate `.redaction-denylist` or `.env`.
4. Live model steps only with the exact prefix in CLAUDE.md invariant 10, within the story's call cap; afterwards `grep -rl sk-ant recordings results` must find nothing.
5. Open a PR with "Part of #N" (never a closing keyword), the task checklist ticked, what you ran (with the head SHA), your plan and attempt log, and decisions (also in decisions/<n>.md).
6. If CI fails, fix the code. Never weaken tests, edit labels, gates or the oracle, or touch protected paths. If our X12 output and the x12sdk oracle disagree, stop and report both outputs; fix neither side to match the other. If the task list conflicts with another rule, stop, list the knock-on effects, change nothing, and report.
You don't comment on or edit issues, and you don't touch STATE.md.
