# Harness report
Built by AI coding agents (Claude Code subagents) under an architect-defined harness: docs/HARNESS_DESIGN.md (v3). Third run of the harness first used for compound-intake-demo and refined in recall-investigation-agent.
The orchestrator writes a row per milestone and asks the architect for minutes and Console spend at each gate.

## How to read this page
- **Records.** `tests/test_harness_doc.py` recomputes the counts, times, durations and amounts on this page from `results/harness-records.json` (a snapshot of this repository's GitHub records: PRs, issues, label and close events, reviewer verdict comments, `ci` runs on main; written by `scripts/harness_records.py`), from `results/`, or from a file under `decisions/`. Such a number fails the test when it stands outside a phrase the test derives, and so does a commit SHA.
- **STATED** marks a statement that exists only because the architect or an agent made it. Where a file records it, the file is named and the test checks that the file still holds it. The rest (session timings, hand-back reports, the text of a verdict comment) are pinned in the test's `NOT_REDERIVED` list with a reason each. For a pinned phrase the test checks that the phrase is on the page unchanged, and that its sentence or table cell carries the attribution the list records for it (STATED and who stated it; in the per-milestone table, STATED alone). For a phrase a file records, the sentence or cell must name the file. The test cannot check a pinned statement against any record.
- **What the test does not check.** A statement with no number in it is not checked at all. That covers who did, said or checked something (a reviewer or a builder, the architect or the orchestrator), a STATED or FACT label on such a statement, a new sentence with no number, and the names of sections, labels and sources. A reviewer has to read those. A PR, issue or comment number is tied to its sentence only inside a phrase the test derives or pins. In free prose the test checks that the number exists, that a "PR" is a PR and an "epic" an epic, and that a comment belongs to the PR named before it; it cannot tell whether the sentence names the right PR or issue. A number that is part of a name (Gate 2, run 1, stop condition 4, hard gate 4, H4, §7.3) is not checked outside such a phrase. The words first, second and third are read as an order, not as counts. The catch categories, the list of files the orchestrator wrote and the list of oracle issues are readings held in the test, not derived. decisions/41.md lists each blind spot, and the test holds a case for each.
- **Rows** are consecutive windows of time. Each ends at the merge of the PR that recorded the stop (PRs #44, #57, #67, #75, #79, #86, #101). A story belongs to the window in which its own PR merged, a verdict to the window in which it was posted. A row's counts cover its window. Its Wall-clock cell is the shorter span between the records that cell names, and a count written beside a wall-clock span is counted over that span. Fix rounds are changes-requested verdicts per PR. A "story review" is a verdict comment on a story PR. Times are UTC (`Z`) unless marked ET.
- The summary and the notes cover M0 to M3. The M4 row covers M4 run 1, which stopped at the run cap before the Gate 3 packet was written (STATE.md).

## Summary (M0 to M3)
**What was built.** A synthetic claims sandbox (40 scenarios: 26 dev, 14 test) and a read-only denials triage agent with a rule-based baseline, a scorer, hard gates and a replay viewer. 36 stories in 4 milestones (M0 5, M1 18, M2 1, M3 12), merged through 47 PRs (#42 to #101).

**Totals.**
- Reviews: 65 verdict comments on 40 PRs. 21 asked for changes: 15 on story PRs, 6 on records and carrier PRs. Median fix rounds per story PR: 0 over 31 story PRs (19 with 0, 9 with 1, 3 with 2).
- Escalations: 6 blocked:architect issues (#43, #50, #53, #62, #80, #83), 4 stories that carried the label while they waited (#11, #14, #15, #29) and 2 scope-question issues (#63, #71).
- Main: 0 failures in 33 `ci` runs, one per merge to main.
- Live model calls: 111 scenario runs counted of 139 allowed, all in M3 run 2. Estimated $3.28 at list prices for the 108 runs logged under results/; not a billed amount.
- Architect: 120 minutes and $0 Console spend through Gate 2 (STATED by the architect; decisions/gate-1.md, decisions/gate-2.md). Minutes and spend since Gate 2 are asked in the Gate 3 packet.
- Run time, M1 to M3: 6 h 25 min over 6 runs (2 h 10 min + 51 min + 3 h 24 min).

**What mattered.**
1. **Reviews mostly caught written records, and mostly the orchestrator's.** 18 of the 21 changes-requested verdicts included a wrong, stale or unsourced statement in a written record. 11 of the 21 included a defect in a file the orchestrator wrote (STATE.md, this page, a gate packet). 4 named a test gap and 2 a product defect.
2. **Builders stopped instead of forcing a conflict.** #50 and #53 (our X12 against the oracle), #80 (a tool contract that contradicts itself) and #83 (a hard gate that could not pass) each came from a builder who stopped and reported. The architect ruled on each at Gate 1b or Gate 2b, and the protected edits landed in `architect-approved` PRs (#59, #88); hard gate 4 was changed before any agent run existed (decisions/gate-2b.md).
3. **The reviews with the largest effect were the ones that built a counter-example.** The grounding checker passed all its tests while a claim citing a failed tool call was grounded by the model's own input (PR #94). Reviewers also found a test that could not fail (PR #48) and fail-closed paths with no test (PR #85).
4. **A single reviewer was enough (H4; ruled in decisions/gate-2.md).** STATED by the orchestrator: every timed review queue was under 1 minute; the limit on throughput was branch protection and fix rounds on records, not reviewer slots.
5. **The held-out result is small and now spent.** On the test split (n=14) the agent's whole margin over the baseline is 2 routes, 220.00 of 1480.60 dollars at stake (results/report.md).
6. **The harness's own records needed a test.** This page had a stale test count, an epic left open and a row written before the events it described; the corrections are in decisions/41.md.

## Per-milestone rows
| Milestone | Stories closed | Median fix rounds | Escalations | Blocking reviewer catches | Orchestrator catches | Hard-gate fails on main | 2+ lanes active | Review queue (median) | Oracle disagreements | Tests | Wall-clock | Live calls | Architect min | Spend |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| M0 + Gate 1 | 5 of 5 (#8–#12), delivered together in PR #42 | n/a (no reviewer in the setup session) | 1 blocked:architect issue (#43); 1 blocked story (#11) | n/a | 1 (STATED) | 0 failures in 2 `ci` runs | n/a | n/a | 0 | 86 (STATED) | 21 min: Phase 0 sign-off 15:19 ET (20:19Z), STATED in decisions/M0.md → PR #42 opened 20:40Z | 0 | 45 (STATED, decisions/gate-1.md) | $0 (STATED, decisions/gate-1.md) |
| M1 run 1 | 9 of 16 (#13, #16, #19–#25): 7 into main, 2 into `m1-carrier` | 0 (per PR: 0,0,0,0,0,1,1,2,2) | 2 blocked:architect issues (#50, #53); 2 blocked stories (#14, #15) | 7 changes-requested verdicts in 19 story reviews; 1 on other PRs | 1 (STATED) | 0 failures in 8 `ci` runs | 3 lanes, then 1 (STATED) | 22 s over 6 timed dispatches (STATED) | 2 issues (#50, #53) | 450 passed at PR #56's head 81d3b14; 721 passed at PR #49's head 6505c0e (carrier) | 56 min: PR #45 opened 16:32Z → PR #56 merged 17:28Z | 0 | not asked (no gate) | not asked (no gate) |
| M1 run 2 | 4 of 17 (#14, #15, #17, #18): 4 into main | 0.5 (per PR: 0,0,1,1) | 1 blocked:architect issue (#62); 1 scope-question issue (#63) | 4 changes-requested verdicts in 8 story reviews; 1 on other PRs | 1 (STATED) | 0 failures in 6 `ci` runs | 2 lanes, then 1 (STATED) | 19 s over 7 timed dispatches (STATED) | 0 | 795 passed at PR #66's head f97f06d; 1117 passed at PR #61's head 24ab600 (carrier) | 45 min: run start 18:08Z (STATED) → PR #66 merged 18:53Z | 0 | not asked (no gate) | not asked (no gate) |
| M1 run 3 | 5 of 18 (#26–#28, #58, #68): 1 into main, 4 into `m1-carrier` | 1 (per PR: 0,0,1,1,2); 0 counting only this run's verdicts | 0 blocked:architect issues; 1 scope-question issue (#71) | 1 changes-requested verdict in 6 story reviews; 2 on other PRs | 1 (STATED) | 0 failures in 4 `ci` runs | 2 lanes, then 1 (STATED) | not timed | 0 | 798 passed at PR #70's head 598f011; 2187 passed, 1 skipped at PR #52's head b8ef7fb (carrier) | 29 min: PR #69 merged 19:58Z → PR #52 merged 20:27Z | 0 | asked at Gate 2 (M1 total) | asked at Gate 2 (M1 total) |
| **M1 total** | 18 of 18 (#13–#28, #58, #68): 9 + 4 + 5 | 0.5 over 18 story PRs (9 with 0, 6 with 1, 3 with 2) | 3 blocked:architect issues (#50, #53, #62); 2 blocked stories (#14, #15); 2 scope-question issues (#63, #71) | 12 changes-requested verdicts in 33 story reviews; 4 on other PRs | 3 (STATED) | 0 failures in 18 `ci` runs | 3 lanes at most (STATED) | under 1 min in every timed dispatch (STATED) | 2 issues (#50, #53) | 2187 passed, 1 skipped at PR #52's head b8ef7fb | 2 h 10 min (56 + 45 + 29 min) | 0 | 75 for Gate 1b through M1; 120 with Gate 1 (STATED, decisions/gate-2.md) | $0 (STATED, decisions/gate-2.md) |
| M2 label lock | 1 of 1 (#76): 1 into main | 0 (per PR: 0) | 0 blocked:architect issues | 0 changes-requested verdicts in 1 story review; 0 on other PRs | 1 (STATED) | 0 failures in 3 `ci` runs | 1 lane (STATED) | not timed | 0 | 2205 passed, 1 skipped at PR #79's head 7f17a7a | 51 min: PR #77 merged 19:05Z → PR #79 merged 19:56Z | 0 | not asked (no gate in this run) | not asked; no live call made |
| M3 run 1 | 3 of 11 (#35–#37): 3 into main | 0 (per PR: 0,0,0) | 2 blocked:architect issues (#80, #83); 1 blocked story (#29) | 0 changes-requested verdicts in 4 story reviews; 1 on other PRs | 0 (STATED) | 0 failures in 4 `ci` runs | 2 lanes, then 1 (STATED) | not timed | 0 | 2407 passed, 1 skipped at PR #84's head d68941d; 2705 passed, 1 skipped at PR #85's head eb6a048 (first review) | 46 min: PR #79 merged 19:56Z → PR #85's first verdict 20:42Z | 0 | not asked (no gate) | not asked; no live call made |
| M3 run 2 | 9 of 12 (#29–#34, #38, #39, #87): 3 into main, 6 into `m3-carrier` | 0 (per PR: 0,0,0,0,0,0,1,1,1) | 0 blocked:architect issues; 2 stops for the architect (STATED) | 3 changes-requested verdicts in 12 story reviews; 1 on other PRs | 0 (STATED) | 0 failures in 6 `ci` runs | 2 lanes (STATED) | not timed | 0 | 3928 passed, 1 skipped at PR #99's head 83c2cea; 4382 passed, 1 skipped at PR #85's head c8d83dd | 2 h 38 min: PR #88 merged 21:07Z → PR #85 merged 23:45Z | 111 scenario runs counted of 139 allowed | asked in the Gate 3 packet | $3.28 estimated at list prices; Console spend asked in the Gate 3 packet |
| **M3 total** | 12 of 12 (#29–#39, #87): 3 + 9 | 0 over 12 story PRs (9 with 0, 3 with 1) | 2 blocked:architect issues (#80, #83); 1 blocked story (#29) | 3 changes-requested verdicts in 16 story reviews; 2 on other PRs | 0 (STATED) | 0 failures in 10 `ci` runs | 2 lanes at most (STATED) | not timed | 0 | 4382 passed, 1 skipped at PR #85's head c8d83dd | 3 h 24 min (46 + 158 min) | 111 scenario runs counted of 139 allowed | asked in the Gate 3 packet | $3.28 estimated at list prices; Console spend asked in the Gate 3 packet |
| M4 | 3 of 3 (#40, #41, #100); 3 into main | 2 (per PR: 0,2,2) | 0 blocked:architect issues | 4 changes-requested verdicts in 7 story reviews; 0 on other PRs | none (STATED) | 0 failures in 3 `ci` runs | story #100 in the scoring lane with #40 and #41 in worktrees of their own, in parallel, then fewer as each merged (STATED) | not timed; each review was dispatched in the turn its builder handed back (STATED) | 0 | 4643 passed, 1 skipped at PR #104's head 8ff4a78 | 3 h 26 min: PR #101 merged 02:04Z → PR #104 merged 05:30Z | 0 | asked in the Gate 3 packet | asked in the Gate 3 packet |

Test counts are the reviewer's own run at the SHA its verdict comment quotes. "Other PRs" are records, packet and carrier PRs, which carry no story. Detail and sources for each row are in the notes per run below.

## Architect minutes and Console spend per gate
| Gate | Minutes | Console spend | Source |
|---|---|---|---|
| Phase 0 + Gate 1 | 45 | $0 | STATED by the architect, 7 Dec 2026 11:04 ET (decisions/gate-1.md) |
| Gate 1b through M1, asked at Gate 2 | 75 | $0 | STATED by the architect, 7 Dec 2026 15:58 ET (decisions/gate-2.md) |
| Total through Gate 2 | 120 | $0 | decisions/gate-2.md |
| Gate 2b, the M3 close-out and Gate 3 | asked in the Gate 3 packet | asked in the Gate 3 packet | decisions/gate-2b.md and decisions/m3-close.md record no minutes and no spend |

The plan budgeted about 1 hour each for Phase 0, Gate 1, Gate 2 and Gate 3, ~4 hours in all (docs/PLAN.md §5, INFERENCE).
The agent's live runs: 111 scenario runs counted against 139 allowed (#30 3 of 3 in decisions/30.md, #34 52 of 80, #38 56 of 56). The 108 runs of #34 and #38 are logged with their tokens in results/dev-usage.json and results/test-usage.json; at the list prices in results/report.json they come to $3.28 ($2.09 dev, $1.19 test). decisions/38.md gives about $3.33 for all 111, against the $30 tripwire (decisions/gate-2b.md) and the $40 cap (decisions/M0.md). These are estimates from list prices, not billed amounts. Console spend for M3 has not been asked.

## Review queue time and the H4 verdict
H4 allowed up to 2 reviewers at once and asked for each PR's review queue time in M1 (docs/HARNESS_DESIGN.md §1).
- **Measured.** From the orchestrator's own session times; GitHub holds each check's completion time but not the dispatch time. STATED by the orchestrator for M1 run 1: 22 s median over the 6 dispatches that were timed (8 to 51 s). STATED by the orchestrator for M1 run 2: 19 s median over 7 timed dispatches (7 to 26 s); 1 more, PR #61's re-review, went out 34 min after its CI finished because the orchestrator held it for #62.
- **Not measured.** M1 run 3, M2, M3 run 1 and M3 run 2: the orchestrator did not timestamp its dispatches (a process slip). STATED by the orchestrator: in those runs each review was dispatched on the builder's hand-back and nothing queued.
- **Use of the second slot.** STATED by the orchestrator: it removed 1 wait of 51 s in M1 run 1 (PR #45) and was used once more in M1 run 2 (PRs #60 and #61 overlapped) with nothing waiting; in M1 run 3 no reviews overlapped.
- **Verdict.** The orchestrator recommended 1 reviewer for M3 at the M1 close, and the architect ruled it at Gate 2 (decisions/gate-2.md: "one reviewer in M3"). STATED by the orchestrator: M3 ran that way. On GitHub, counted between the records that bound each run's Wall-clock cell: 16 verdict comments in the 2 h 38 min of M3 run 2, against 19 in the 56 min of M1 run 1, which had the second slot. STATED by the orchestrator: the only wait in M3 was PR #94's re-review, which waited for PR #95's review; on GitHub those verdicts are at 22:14Z (PR #95) and 22:15Z (PR #94).
- **What limited review throughput instead.** Strict branch protection serialising main-bound PRs (M1 run 1) and fix rounds on written records (every run). The second slot was not needed in this build.

## Blocking reviewer catches by category
All 21 changes-requested verdicts of M0 to M3, by what the reviewer required. The categories overlap, so the rows add up to more than the total. The assignment is this page's reading of each comment (the snapshot stores no comment text); the test holds the table and fails when a verdict has no category.

| Category | Verdicts | Where |
|---|---|---|
| Written record wrong, stale or unsourced (STATE.md, this page, a decisions file, a PR body, a packet, the labels card, the results page) | 18 | PRs #45 (2), #49 (2), #51, #52, #57, #61, #65, #66, #67, #72, #74, #75, #85, #86, #98, #99 |
| Test gap (a test that could not fail, a missing test, a surviving mutation, a test pinning a tuned value) | 4 | PRs #48, #49, #85, #94 |
| Product defect, code or data (a label rule that conflicted with SPEC §6; the grounding checker hole) | 2 | PRs #49, #94 |
| Red required check | 2 | PR #61 (2) |

- 11 of the 21 included a defect in a file the orchestrator wrote: PRs #45 (2), #57, #65, #66, #67, #74, #75, #85, #86, #99.
- Only 3 of the 21 had no written-record defect: PR #48, PR #61's re-review (the red check alone) and PR #94.
- By run, on story PRs: 7, 4, 1, 0, 0, 3. On other PRs: 1, 1, 2, 0, 1, 1.

## What I'd change
Drawn from the notes per run below and from decisions/. Written by the builder of #41 from the records; the architect's own list is the architect's to add.
1. **Take STATE.md off the story PR.** HARNESS_DESIGN §2 has the orchestrator rewrite STATE.md on the PR branch before merge. That moved the head after review on 8 merged PRs (#46, #78, #79, #81, #82, #84, #89, #90): the SHA the approving verdict quotes is not the head that merged. On each of the 8 the difference is 1 commit that changes STATE.md only, so nothing unreviewed reached the code, but on those PRs no verdict comment quotes the head that merged, which is what the merge check asks for. It is also where 11 of the 21 changes-requested verdicts landed. Write STATE.md in its own records PR after the merge, or make the merge check compare the files changed since the reviewed SHA.
2. **Give records PRs the same merge check.** 7 PRs merged with no reviewer verdict: #42, #59, #77 and #88 carried `architect-approved`; #44, #69 and #101 carried neither label. All 7 are gate or records PRs, and CI was green on each merge.
3. **Check the written records by machine.** Until this story, the numbers on this page were checked only by a reviewer reading them. A test that recomputes a number from its record is stronger. This page now has such a test for what its records hold; "How to read this page" and decisions/41.md say what the test cannot see.
4. **Timestamp every dispatch in the harness, not by hand.** The review queue, the reason H4 existed, was measured in 2 runs of 6.
5. **Run each frozen contract against a small generated sample before Gate 1 closes.** 4 of the 6 blocked:architect issues (#50, #53, #80, #83) were a frozen contract that could not be met as written, each found only when a builder reached it (this page's reading of the issues).
6. **Plan the carrier's way back to main before opening it.** A squash-only carrier cannot be opened against main (PR #74), and the first main → carrier sync after Gate 1b tripped `protected-paths` (#62).
7. **Enforce the single-command rule with a hook, or drop it.** The heredoc hook blocked every attempt it saw. Chained commands have no hook, and builders reported chaining on 8 stories (STATED in their hand-back reports).
8. **Keep secrets away from tool error messages.** Invariant 10's prefix was followed exactly and `uv` still printed a line of a malformed `.env` into a transcript. Sending live stderr to a file is now a standing rule in STATE.md; it should be a wrapper the harness owns.
9. **Write the live-call caps at Gate 1.** Only the $40 total existed (decisions/M0.md) until Gate 2b set per-story caps (decisions/gate-2b.md).
10. **Derive epic state.** Epic #4 was reopened for #87 at 21:00Z on 8 Dec and stayed open after #87 closed at 21:16Z, until the M3 close-out closed it at 02:00Z on 9 Dec.
11. **Watch a workflow run by ID.** `gh pr checks --watch` exits when started before checks register (STATED by the orchestrator in 3 runs).

## Comparison with the earlier demos
Only figures that a file on main states are used.
- **Size.** Demo 2 had 29 issues and demo 1 had 36 (docs/PLAN.md, FACT from the architect's harness write-up). This build planned 7 epics and 34 stories (docs/PLAN.md) and has 7 epics and 39 stories on GitHub at the M3 close-out: 5 stories were added during the build (#58, #68, #76, #87, #100).
- **Architect time.** Demo 2 took about 4 hours (docs/PLAN.md §5, FACT from the architect's harness write-up). This build: 120 minutes through Gate 2 (STATED by the architect; decisions/gate-2.md), with Gate 2b, the M3 close-out and Gate 3 still to be asked.
- **Harness.** v3 is harness v2 plus the eight lessons in demo 2's "What I'd change" and the v3 changes H3 to H5 and H14 (docs/HARNESS_DESIGN.md).
- **Everything else** (fix rounds, reviewer catches, review queue, spend and wall-clock of the earlier demos): main holds no figure. That comparison is the architect's to add.

## Notes: M0 and Gate 1 (30 Nov to 7 Dec 2026)
- A setup session, not a dispatched run: stories #8–#12 were delivered in PR #42 (merged 7 Dec 2026 as 7d31d7e, `architect-approved`). Gate 1 closed with PR #44.
- **Escalations.** #11 (code lists and X12 reuse) is the bootstrap story that ended blocked:architect by plan and was decided at Gate 1. #43 is the architect's own Gate 3 action that the #11 ruling created.
- **Orchestrator catch.** STATED by the bootstrap session: it corrected the ambiguity-candidate count from 7 to 6 before the commit. decisions/gate-1.md records 6 ambiguity candidates.
- **Tests.** 86 passed in the CI `test` job of PR #42 (STATED: read from the job log, which the snapshot does not hold).
- **Wall-clock.** Phase 0 sign-off is STATED at 15:19 ET on 30 Nov 2026 (decisions/M0.md); PR #42 opened at 20:40Z the same day.
- **Process slips.** STATED by the bootstrap session: its agent passed text through a heredoc in its own shell 3 times: a commit message on 30 Nov, before the repo's hooks were active, and 2 empty no-ops on 7 Dec (Gate 1 close-out and the Gate 1b PR). None changed anything. That agent runs outside the repo's Claude Code hooks.

## Notes: M1 run 1 (7 Dec 2026; stopped on stop condition 4, exit not met)
- **Stories.** Epic #3 closed at 17:28Z. #24 and #25 went into `m1-carrier`, which held the universe and scenarios. STATE.md was not edited on the carrier, a departure from the letter of HARNESS_DESIGN §7.3.
- **Fix rounds.** 2 on PR #45, 1 on PR #48, 2 on PR #49, 1 on PR #51. The 2 on PR #45 were on the orchestrator's STATE.md.
- **Escalations.** #50 (an 837P with an omitted required field is refused by the oracle) and #53 (CLP06 `CI`; bare ACH BPR), each from a builder who stopped and reported (#14, #15).
- **Blocking catches.** Unsourced or stale claims in STATE.md, a decisions file or a PR body (PR #45 comments 7489054410 and 7489116448; PR #49 comments 7489339227 and 7489442413; PR #51 comment 7489578081; PR #52 comment 7489568794); a test that could not fail (PR #48 comment 7489118336); a test pinning a tuned value and a label rule that conflicted with SPEC §6 (PR #49 comment 7489339227). The records PR #57 had 1 of its own (comment 7490492438).
- **Orchestrator catch.** STATED by the orchestrator: PR #47 comment 7488875896 claimed a check that its author's hand-back report said was blocked; the orchestrator re-derived it and the claim held. Neither the report nor the re-derivation is on GitHub.
- **Main.** The scoring hard gates were not wired until E5.3 (#37), so a green `ci` says nothing about them in M1.
- **Lanes.** STATED by the orchestrator: 3 lanes (data, x12, sim) from first dispatch until x12 and data ran out of unblocked stories; sim alone for the last 2 stories.
- **Wall-clock.** The first dispatch was shortly before PR #45 opened and was not timestamped.
- **What the numbers hide.**
  - Reviewing STATE.md on the PR branch is expensive. PR #45 took 4 reviews for a builder diff that never changed. From PR #51 on, STATE.md was pushed before the first review, and PRs #54, #55 and #56 were approved on their first review.
  - Strict branch protection serialises main-bound PRs. Each merge puts the other open PRs behind, and each then needs main merged in, CI and a re-review.
  - `ci.yml` ran the oracle-marked tests as soon as tests/fixtures/x12 existed and failed when none was collected. PR #54 added 1 oracle-marked test so the job could run (decisions/16.md; raised in #53; Gate 1b changed the trigger).
- **Process slips.** Builders reported chaining commands in a single call on 5 stories (#13, #19, #20, #21, #22; STATED in their hand-back reports); no hook blocked it. STATED by the orchestrator: `gh pr checks --watch` exited with an error when started before checks had registered, and was restarted each time.

## Notes: M1 run 2 (7 Dec 2026, after Gate 1b; stopped on stop condition 4, exit not met)
- **Stories.** 13 of 17 M1 stories closed by the end of this run; epic #2 closed at 18:54Z.
- **Fix rounds.** 1 on PR #65 (the orchestrator's STATE.md) and 1 on PR #66 (a builder fix and a STATE.md fix). PR #61, still open at the end of this run, had 2 changes-requested verdicts in it (comments 7491644129 and 7492694321). The M1 close corrected this page's count for PR #61, which had counted fix commits instead of verdicts.
- **Escalations.** #62 was raised by the orchestrator from a red `protected-paths` check on PR #61; #63 is a scope question. No builder stopped.
- **Blocking catches.** A red required check and an unsourced FACT tag in a decisions file (PR #61 comment 7491644129), then the red check alone (comment 7492694321); an unsourced claim in STATE.md about who accepted a design (PR #65 comment 7492246163); an unsourced number in a decisions file and a stop condition worded more broadly than the facts (PR #66 comment 7492658684). The records PR #67 had 1 of its own (comment 7492860128).
- **Orchestrator catch.** The first review of PR #61 (comment 7491644129) says data/labels_card.md "does not exist on this branch" and so did not check it; the re-review (comment 7492694321) checked it. STATED by the orchestrator: it noticed, and `git ls-tree origin/m1-carrier` showed the file.
- **Lanes.** STATED by the orchestrator: 2 lanes (x12, data) at first dispatch; x12 alone after PR #61 was held on #62.
- **Oracle.** 0 raised. The 82 oracle-marked fixture tests of that time (decisions/26.md) parse every 837P and 835 fixture with x12sdk 3.2.0.
- **What the numbers hide.**
  - Merging main into the carrier trips `protected-paths`: the check diffs a carrier-bound PR against the carrier, so any protected file that changed on main shows up as touched even when it is byte-identical (#62).
  - Holding a review to protect a fix round was the wrong call. The orchestrator held PR #61's content re-review until the red check could clear; the reviewer of PR #66 pointed out that the re-review was available work.
  - A schema ruling the simulator did not follow yet: Gate 1b lets a processed claim pay nothing, and the engine still refused it (#63, fixed by #68 in run 3). The 835 renderer had a golden file for a case the engine could not emit.
  - STATE.md is still where reviews catch the orchestrator: 2 of this run's 4 changes-requested verdicts on story PRs included a defect in its STATE.md (PRs #65 and #66).
- **Process slips.** A builder reported chaining `git add` and `git commit` in a single call (#17; STATED in its hand-back report). STATED by the orchestrator: `gh pr checks --watch` again exited early; for the last PR it watched the workflow run by ID.

## Notes: M1 run 3 (7 Dec 2026, after the #62 and #63 rulings; stopped on stop condition 1, exit met)
- **Stories.** Epic #3, reopened for #68, closed again at 20:05Z; epic #4 closed at 20:36Z with the close PR #74.
- **Fix rounds.** 1 on PR #72 in this run. PR #61 carried 2 from run 2 and PR #52 carried 1 from run 1, which is why the median is 1 at lifetime counts and 0 for this run's verdicts alone.
- **Escalations.** #71 was raised by the orchestrator from the #68 builder's stop-and-report: a claim with a denied line whose other lines pay nothing has no ruled status.
- **Blocking catches.** A wrong file count and a source that did not hold the numbers it was cited for, each in a decisions file (PR #72 comment 7494685936). On other PRs: the close PR #74 (comment 7495294748: this page's fix-round tally counted PR #61 against its own definition; the orchestrator's defect) and the Gate 2 packet PR #75 (comment 7495500174: milestone labels wrong in the packet).
- **Orchestrator catch.** STATED by the orchestrator: the re-review of PR #72 (comment 7494779807) proposed asserting that status `paid` implies payment above zero, which contradicts the Gate 1b ruling; the orchestrator left it out of #27's brief, and the review of PR #73 (comment 7494981922) confirmed the merged test does not assert it.
- **Lanes.** STATED by the orchestrator: 2 lanes (data, sim) until PR #70 merged; data alone for the rest.
- **Oracle.** 0 raised. decisions/26.md records as FACT that `pytest -m oracle` gave 201 passed, 82 earlier fixture tests plus 119 that parse every generated 837P and 835, with no disagreement on any scenario.
- **Wall-clock.** The close PR #74 merged at 20:36Z and the Gate 2 packet PR #75 at 20:43Z. The count on main after the close: 2187 passed, 1 skipped at PR #74's head 787f177.
- **What the numbers hide.**
  - A squash-only carrier cannot be opened against main: its merge base never moved, so `protected_paths_check.py` listed every protected file Gate 1b changed. The close went through a branch cut from main that merges the carrier (PR #74). The same history made each main → carrier sync show conflicts in files the carrier never edited; each was resolved by taking main's copy, and each review checked the result byte for byte against main.
  - The fix round was a decisions file again: a file count (200 written, STATED in the PR #72 verdict comment 7494685936; decisions/26.md now records 197 files) and a claim that numbers were "in the PR body" when they were not. Over M1, 10 of the 12 changes-requested verdicts on story PRs included a written-record defect.
  - What the orchestrator changed in its briefs, and what the records show. STATED by the orchestrator in the earlier version of this page, and held by no file or GitHub record: from PR #73 on, briefs said every number must name the command that reproduces it. On GitHub, PR #73 was approved on its first review. Story reviews posted before PR #73 opened had 12 changes-requested verdicts in 31, and those from then to the M3 close-out 3 in 19. The records give the counts and not a cause: the later stories were different work, and the page cannot say the briefs made the difference.
  - A builder narrowed a task instead of forcing it. #68 said "remove the guard"; the builder kept the error only for a denied line whose other lines pay nothing and reported it, and the orchestrator raised #71. No generated scenario hits the case (PR #72 comment 7494685936).
  - A test weaker than its name got through a review: the data author's own fix-round report flagged it, and #27 tightened it (PR #73).
  - #27's validation tests could not be written red-first because the corpus already existed. Each new check instead has a counter-example test that feeds the same helper a broken input (PR #73); the reviewer accepted that.
- **Process slips.** STATED in hand-back reports: 3 reviewers and a data author each tried a heredoc once, and the hook blocked every attempt. The re-review of PR #72 changed the label before its comment was posted, because the blocked heredoc was the comment step; later review briefs say to post the comment first. The reviewer of PR #73 ran a multi-step command against the single-command rule.

## Notes: M2 label lock (8 Dec 2026, after Gate 2; exit met: `data/scenarios/LOCKED` on main)
- **Stories.** #76 through PR #78; epic #4, reopened for it, closed again at 19:56Z. PR #77 (Gate 2 records) and PR #79 (the lock) are not story PRs.
- **The lock PR waited for the architect.** With LOCKED in its head, the check protects the file the PR adds, so PR #79 needed `architect-approved`: opened 19:16Z, labelled 19:55Z, 39 min of the run's 51.
- **Orchestrator catch.** STATED by the orchestrator: with LOCKED present, `tests/test_harness.py` failed locally on 2 data paths it listed as unprotected; the lock PR replaced them and added a test that the hook blocks the locked paths.
- **Reviews.** STATED by the orchestrator: each review was dispatched after it read the checks on the head under review.
- **Lanes.** STATED by the orchestrator: 1 lane (data).
- **Oracle.** 0 raised.

## Notes: M3 run 1 (8 Dec 2026; stopped on stop condition 4, exit not met)
- **Stories.** #35, #36 and #37 on main. Built but open at the stop: #39 (PR #85, approved at eb6a048, merge held on inferred #38) and #29 (6 of 8 tools on branch `agent/e4-1-tools`, no PR; the tool count is in decisions/29.md, and the branch is STATED in the builder's hand-back report).
- **Escalations.** #80: docs/TOOLS.md contradicted itself on `find_prior_claims` and named no source for `get_claim`; the #29 builder stopped before writing code. #83: hard gate 4 could not pass because the baseline is 14/14 on test-split root cause (ruled in decisions/gate-2b.md); reported by the #35 and #36 builders. Neither builder changed anything to get past its finding. decisions/29.md records as FACT the 3 scenario pairs behind #80 (S-005/S-007, S-026/S-040, S-027/S-036), and that run 1 built 6 tools and stopped on the other 2. STATED by the orchestrator: it checked the pairs against the files. The reviewer of PR #82 recomputed #83's dollar figure by hand.
- **Blocking catches.** None on the 4 story reviews. The records PR #86 had 1 (comment 7530750872: statements in this page and STATE.md; the orchestrator's defects).
- **Main.** The scoring hard gates are wired since PR #84. With no agent on main the agent gates printed `NOT EVALUATED`, which is not a pass.
- **Lanes.** STATED by the orchestrator: 2 lanes (agent, scoring) until the #29 builder handed back its partial build; scoring alone after that.
- **What the numbers hide.**
  - The corpus makes root cause easy for a rule router: the scenarios come from payer rules whose codes the baseline's own mapping classifies (INFERENCE). Route is where the baseline misses: 2 of 14 on test, 2 of 26 on dev.
  - Wiring the gates changed how the agent lane had to land: any file under `src/triage/agent/` or `recordings/` switches enforcement on, and a run must then cover all 40 scenarios, so the agent stories went through a carrier (decisions/37.md).
  - No changes-requested verdict on a story PR in M2 or in this run; 5 story reviews is a small sample. STATED by the orchestrator: each review brief carried a "check also" list. The reviews of PRs #84 and #85 did their own mutation and name searches.
- **Process slips.** The #76 author and the #39 builder each reported chaining commands in a single call, and the #76 author wrote decisions/76.md into the main checkout first and moved it into its worktree before committing (STATED in their hand-back reports). The #37 builder wrote its tests before the code but did not run them red first (PR #84 attempt log); STATED in the PR #84 verdict comment: the reviewer applied 6 single-line mutations and each turned tests red. STATED by the orchestrator: `gh pr checks --watch` still exited when started before checks had registered.

## Notes: M3 run 2 (8 Dec 2026, after Gate 2b; stopped on stop condition 1, exit met)
- **Exit.** The hard gates passed on main at 45655c7, the merge of the carrier PR #99 at 23:27Z, 2 h 20 min into the run. The viewer (#39, PR #85) merged at 23:45Z as df9f72d.
- **Stories.** #87 was added at Gate 2b, so M3 has 12 stories. Epic #5 closed at 23:29Z and epic #6 at 23:45Z. After the run, at the M3 close-out (recorded by PR #101): epic #4, reopened for #87, was closed at 02:00Z on 9 Dec, and epic #6 was reopened at 02:00Z for the M4 story #100.
- **Fix rounds.** 1 each on PR #94, PR #98 and PR #85. PR #85's final head c8d83dd was approved in comment 7534976071.
- **Stops for the architect.** STATED by the orchestrator: the `architect-approved` label on PR #89 (the locked generator), and a key rotation after #30's first live command printed the key line of a malformed `.env` into a builder's transcript. No request was sent and the repo holds no key (decisions/30.md).
- **Blocking catches.** PR #94 (comment 7532872267: a cited tool call that returned an error offered the numbers in its error text, so an invented code came back grounded; a mutation survived the tests). PR #98 (comment 7534351187: the report page did not say how narrow the test margin is or that the test split is spent; 3 unsourced statements). PR #85 (comment 7534848271: the viewer's fail-closed paths had no test; a decisions row and the PR body quoted an older STATE.md; closes written into STATE.md and this page before they happened, and a stale repo setting). On other PRs: the carrier PR #99 (comment 7534574419: 4 STATE.md statements stronger than their sources or stale; the orchestrator's defects).
- **Main.** From 45655c7 the agent gates are evaluated for real and pass.
- **Lanes.** STATED by the orchestrator: 2 lanes (agent, scoring) while #30 and #34 were built; 2 agent-lane builders at once in separate worktrees for #32 with #33, a departure from a single story per lane.
- **Live calls.** #30 3, #34 52, #38 56. 110 of the 111 reached the API: decisions/30.md records that #30's first run failed before any request. STATED by the orchestrator: that run is counted because a failed attempt counts.
- **What the numbers hide.**
  - The grounding checker had a hole that only a constructed proposal found. All 102 of its tests passed while a claim citing a failed `lookup_code` call was grounded by the model's own input echoed in the error text (STATED in the PR #94 verdict comment 7532872267). The fix made the checker stricter, at the cost of a stated false failure.
  - The test split was run once: the scorer, the report generator and their tests were committed before any test-split run, and the 14 reference recordings were committed unscored (STATED in the PR #98 verdict comments: commit order 884f5b7, 60236e5, e52c6f4; 56 distinct recordings, none replaced).
  - Dev (n=26) was saturated by tuning and the test split (n=14) is spent. The reviewer of PR #98 required the report page itself to say so; it was first only in the PR body.
  - `score-replay` stayed red on every carrier PR until the last recording landed, then went green with no change to gates or scorer (PR #98). A scoring test that assumed no agent in the tree had to be corrected first (PR #91).
  - STATE.md is still where reviews catch the orchestrator (PR #99 and PR #85), as in M1.

## Sources
- **GitHub records:** `results/harness-records.json`, written by `scripts/harness_records.py` (how to refresh: decisions/41.md). It holds numbers, story IDs, SHAs, branch names, timestamps, labels and file paths only.
- **Results:** results/report.json, results/dev-usage.json, results/test-usage.json.
- **Architect statements:** decisions/M0.md, decisions/gate-1.md, decisions/gate-1b.md, decisions/gate-2.md, decisions/gate-2b.md, decisions/m3-close.md.
- **Builder and author records:** decisions/16.md, decisions/26.md, decisions/29.md, decisions/30.md, decisions/38.md.
- **Not on GitHub and not in a file:** orchestrator session statements and hand-back reports, each marked STATED above and pinned in `NOT_REDERIVED` in `tests/test_harness_doc.py` with who stated it.
