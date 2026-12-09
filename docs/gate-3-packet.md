# Gate 3 packet — after M4 (prepared 9 Dec 2026, M4 run 2)

For the architect. About 20 minutes: §1 leak scan (6 min), §2 read list (2 min to choose; the reading itself is separate), §3 open items (8 min), §4 your Gate 3 actions (4 min, then the actions themselves).
Tags: FACT (with source or command) · STATED · INFERENCE · UNKNOWN. Everything in the corpus is synthetic.

**Where M4 ended.** All 3 M4 stories are merged and closed (#100, #40, #41; STATE.md). Main was at cb1f0c3 when this run started. Open: #43 only. Live model calls in M4: none (STATE.md).

## 1. Leak scan (re-run for this packet, 9 Dec 2026)

**Scanner.** `scripts/leak_scan.py`, committed with this packet; tests in `tests/test_leak_scan.py` (planted term found in a blob, a path, a tree, a commit message and a ref; key and personal-path shapes found; output never contains the term). Same denylist and matching as `scripts/redaction_check.py` (whole word, case-insensitive; 32 terms from the gitignored `.redaction-denylist`), plus `sk-ant-…` key shapes, `ANTHROPIC_API_KEY=<value>` assignments, and `/Users/<name>` or `/home/<name>` paths (`/home/runner` allowed). It names a term by index only and masks every finding in any line it prints.

**Commands** (run from `<repo-root>`, one at a time; `<scratch>` is a session scratch directory, not in the repo):
1. `git clone -q --mirror <origin URL> <scratch>/mirror.git`
2. `uv run python scripts/leak_scan.py scan-git <scratch>/mirror.git --control TeleHealthSH`
3. `uv run python scripts/leak_scan.py fetch-github <scratch>/gh-records` (read-only `gh api` GETs)
4. `uv run python scripts/leak_scan.py scan-dir <scratch>/gh-records --control scenario`

**Results** (FACT, from the commands above):

| Surface | What was read | Hits |
|---|---|---|
| Git history (mirror, so `refs/pull/*` included) | 190 commits, 651 trees, 966 blobs (every object in the store), 738 distinct paths, 53 refs (2 branches, 51 PR refs), commit messages, author/committer identities | **0** terms, 0 keys, 0 personal paths. Identities: 4, all GitHub noreply (3) or noreply@anthropic.com (1) |
| GitHub records | repo record (name, description, homepage, 7 topics, settings), 105 issues and PRs (54 issues, 51 PRs: titles, bodies, head branch names, logins), 155 issue comments, 0 review comments, 0 commit comments, 2 branches, 0 tags, 0 releases, 30 labels, 5 milestones, 2 secret names, 4 workflows | **0** |
| `github-pages` artifact (unexpired; §3 item 2) | 44 files of the old viewer | **0** terms; it does hold synthetic birth dates (31 files contain `birth_date`) |
| Wiki | `git ls-remote <repo>.wiki.git` | no wiki repo exists |
| Workflow run logs | 378 runs (every attempt), 2568 log files | **58 hits of term #7 in 49 runs**; 0 keys, 0 personal paths |

Controls: `TeleHealthSH` matched 716 times in the mirror; `scenario` matched 1441 times in the records and logs. The test file is the key and path control.

**The 58 run-log hits (FACT).** Every one is line 9 of a job log, and in every one of the 58 files line 2 is `##[group]Runner Image Provisioner`. Line 9 reads `Cloud: [term #7]`; in the file read in full, the lines around it are GitHub's hosted-compute block (`Hosted Compute Agent`, `Version`, `Worker ID`, `Region`). It is printed by GitHub's runner before the checkout step, so **none of the 58 comes from repo content.** INFERENCE: it names the infrastructure the hosted runner ran on, not you. Run 1 (about 02:30Z, STATE.md at cb1f0c3) found 49 hits in 44 runs; of the 49 runs whose logs hold the term in this scan, 5 were created after 02:30Z, the first at 02:31:28Z, all `ci` or `protected-paths` runs (STATED by the orchestrator: the run IDs in `scan-dir`'s hit lines matched against `created_at` in the run list that `fetch-github` writes; GitHub's run list does not show which runs carry the term). The run list itself: `gh api "repos/{owner}/{repo}/actions/runs?per_page=100&created=2026-12-09T02:30:00Z..2026-12-09T23:59:59Z"`. Every future CI run can add more, including this PR's.

**Limits of this scan.**
- Whole-word matching, as in `scripts/redaction_check.py`: a term joined to a word character (`_term`, `term2`) is not matched in file content.
- File names in the fetched records (job, step and artifact member names) were not scanned by the version of the scanner that produced these counts; the review of this PR found that gap, and `scan-dir` now scans and masks them. INFERENCE: those names come from workflow files and viewer files that the mirror scan covered.
- **The gitignored `.redaction-denylist` was deleted** after these scans, by a command slip in this PR's review (STATED by the reviewer). The scans above ran while it existed. `scripts/leak_scan.py` refuses to scan without it, and `scripts/redaction_check.py` skips locally. It has to be restored before commands 2 and 4 can be re-run (§4, step 8).
- STATED by the orchestrator: while comparing lines it printed one hit line, unmasked, to its own session output once. It is not in any file, commit, PR or GitHub record.

## 2. Final read list
Reading time at about 230 words a minute (INFERENCE from `wc -w`); about 70 minutes for all five.

| File | Minutes | Read for |
|---|---|---|
| README.md | 9 | The claim you publish: the narrow test result, Limits, "Who checked what" |
| docs/DEMO.md | 5 | What `make demo` shows, step by step |
| results/report.md | 22 | The numbers; skim to the test-split section and the "spent" note if short of time |
| docs/HARNESS.md | 30 | Summary, the M4 row and "What I'd change" (about 10 minutes) are the parts that are yours to sign |
| data/labels_card.md | 6 | The S-020/S-032 note added in M4 |

## 3. Open items (every one carried in STATE.md), each with a recommendation

1. **Run-log term #7** (§1). **Recommend: accept it as GitHub runner boilerplate.** Deleting logs is not durable: any later run prints the line again. If you do want them gone: `gh api -X DELETE repos/{owner}/{repo}/actions/runs/<run id>/logs` for each of the 49 runs (`scan-dir` lists them), and repeat before each later publish.
2. **Unexpired `github-pages` artifact** (id 16231277633, expires 23:45Z on 9 Dec 2026; FACT, `gh api repos/{owner}/{repo}/actions/artifacts`). It holds the M3 viewer with synthetic birth dates and addresses. A public repo's artifacts can be downloaded. **Recommend: delete it before going public** (`gh api -X DELETE repos/{owner}/{repo}/actions/artifacts/16231277633`), or go public after it expires.
3. **Secrets.** `ANTHROPIC_API_KEY` was last set at 15:49Z on 7 Dec 2026 (FACT, `gh api repos/{owner}/{repo}/actions/secrets`), before the key rotation in M3 run 2 (decisions/30.md, decisions/m3-close.md). UNKNOWN whether it held the rotated-out key. **Recommend: delete it (your action 6), and disable the `live-run` workflow** (`gh workflow disable live-run`), which reads that secret and is still `active` (FACT, `gh api repos/{owner}/{repo}/actions/workflows`); it runs the spent test split live. `REDACTION_DENYLIST`: **keep** — the `redaction` CI job fails closed without it, and secret values are not exposed by a public repo.
4. **`has_wiki` is true with no wiki repo** (FACT, §1). **Recommend: turn it off** before going public (`gh repo edit --enable-wiki=false`), so no one can start one.
5. **`make demo` prints the synthetic patient's birth date, sex and address** in `get_claim` results (README Limits says so; unruled). **Recommend: accept for v0.1** as a stated limit; the data is synthetic and the viewer hides them. A display filter for the demo is a post-v0.1 story.
6. **No record shows anyone read an 837P or 277CA at Gate 2** (README "Who checked what"). **Recommend: close it with your action 3** below, and record who checked which file in decisions/gate-3.md. The README's two X12 rows (and the phrases `tests/test_readme.py` holds for them) then need a small records change before the tag, so v0.1 says what was checked.
7. **From docs/HARNESS.md: 8 merged PRs whose head differs from the reviewed SHA by one STATE.md-only commit; 7 gate or records PRs merged with no verdict.** **Recommend: accept as recorded.** Nothing unreviewed reached code; both are in "What I'd change" (1 and 2). This packet PR is reviewed, with STATE.md in it before the review.
8. **Not ruled from M3:**
   - No tool returns a filing-delay day count (decisions/32.md, 34.md); the prompt gives two dates and the limit instead. **Recommend: leave for v0.1**; do not relax the grounding checker. A `days_between` tool is a post-v0.1 story.
   - `AgentRun` lives in `src/triage/agent/loop.py`, not `schema.py` (decisions/30.md). **Recommend: leave it**; moving it edits a protected file for no change in behaviour.
   - Plan C rule C-11 emits CO-197 with no remark code (decisions/76.md, STATED at Gate 2). **Recommend: accept**; ask your reviewer during action 3 if they want to.
9. **Stale branches.** Remote `m1-carrier` (your action 6). Locally: 47 branches and 8 worktrees on merged branches (FACT, `git branch`, `git worktree list`); local only, never published. **Recommend: the orchestrator removes them after the tag.**
10. **#43, the X12 code-list email** (blocked:architect). **Recommend: go public either way**, as you decided; record the answer or its absence in decisions/gate-3.md. Option C (fictional codes) stays a fallback if X12 later objects.
11. **Your minutes and Console spend since Gate 2** (docs/HARNESS.md asks them here). Estimate for comparison: about $3.33 at list prices for 111 live runs (decisions/38.md); not a billed amount.

## 4. Your Gate 3 actions, in order
1. **Minutes and Console spend since Gate 2.** Give minutes for Gate 2b, the M3 close-out, M4 and Gate 3, and the Console spend since Gate 2. The orchestrator records them in decisions/gate-3.md and the HARNESS.md gate table.
2. **Decide the run-log hits** (§1; recommendation: accept, item 1).
3. **Spot-check one 837P and one 277CA with your reviewer.** Suggested pair, one claim from both sides: `data/x12/S-010/837p.edi` (test split, Plan A; the date of birth is left out of `DMG`) and `data/x12/S-010/277ca.edi` (the payer's rejection, `STC*A6:158`). The label is in `data/x12/S-010/meta.json`: front-end rejection → correct and resubmit. To read them, replace each `~` with a new line. Ask: is each segment one a real clearinghouse would accept, and does the 277CA say what the label says? Contract: docs/X12_SUBSET.md. Record who checked and what they found (item 6).
4. **Run `make viewer` once** (it builds, then serves on 127.0.0.1:8000; stop it with Ctrl-C). Check one scenario page says birth date, sex and address are not shown (decisions/m3-close.md ruling 6).
5. **#43** (item 10). Go public with or without an answer.
6. **Delete the `ANTHROPIC_API_KEY` secret and the `m1-carrier` branch:** `gh secret delete ANTHROPIC_API_KEY`; `git push origin --delete m1-carrier`. Recommended with it: `gh workflow disable live-run` (item 3); delete artifact 16231277633 (item 2); `gh repo edit --enable-wiki=false` (item 4).
7. **Re-enable the pages workflow and Pages:** `gh workflow enable pages`; Settings → Pages, source "GitHub Actions"; then `gh workflow run pages` (no viewer change is coming to trigger a deploy). Open the site and repeat the check from action 4.
8. **Make the repo public.** First restore `<repo-root>/.redaction-denylist` (deleted in review, §1) and re-run §1 commands 1 to 4; go ahead if they find nothing beyond the run-log line you decided on in action 2. Then `gh repo edit --visibility public --accept-visibility-change-consequences`.
9. **Tag v0.1** on main after any records change from item 6: `git tag -a v0.1 -m "v0.1" origin/main`, then `git push origin v0.1`.
