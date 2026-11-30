# Gate 1 review packet: M0 bootstrap

PR #42 (`m0-bootstrap`) · Mon 30 Nov 2026 · Reading time: ~25 min.
Tags: FACT (with source) · STATED · INFERENCE · UNKNOWN.

## 1. Where it stands
M0 is built and waiting on you. The repo is private (FACT: GitHub API, `private: true`). Nothing is merged and nothing is dispatched. One `blocked:architect` story is open: #11 (E0.4), which holds the code lists and an X12 reuse question (§6). Four schema/definition choices need a yes or a change (§7); each has a default already in the PR.

## 2. What was set up
- **Harness v3** from recall-investigation-agent@9abde60. Copied byte-identical: the 3 hooks, `redaction_check.py`, `protected_paths_check.py`, `protected-paths.yml`, `pages.yml`, LICENSE. Adapted: the 4 agent briefs, settings, `ci.yml`, `live-run.yml`, PR template, Makefile, `pyproject.toml` (decisions/M0.md §E0.1).
- **Demo 2 lessons applied:** "Part of #N" everywhere (a test fails on any closing keyword); cross-lane shapes (`ToolCallRecord`, `HumanDecision`, `AuditEntry`) in `schema.py`; shared `codes.py` and `cli.py` stubs on main with one owner each; one clean retry before escalating; reviewers require a source for who-checked-what claims; corpus stories framed as labelled sets with limits; gate minutes and spend logged at each gate. Strict branch protection is yours to set (§8).
- **v3 changes:** five lanes; up to two reviewers with queue-time logging; epics → stories (sub-issues) → task checklists; new CI jobs `oracle-conformance`, `oracle-pin`, `invariants`; new protected paths.
- **GitHub (FACT, REST API):** 20 labels added; milestones M0–M4; epics #1–#7; stories #8–#41, every one linked as a sub-issue of its epic. 29 stories are `ready`, #11 is `blocked:architect`, and #8–#10 and #12 are `needs-review` (done in this PR). M2 has no stories: Gate 2 is your spot-check.
- **CI on head 29fb4c2 (FACT, check runs):** `lint`, `test` (86 passed), `invariants`, `oracle-conformance`, `oracle-pin` and `score-replay` pass. Two fail as expected: `protected-paths` ("PR touches protected files", until you label it) and `redaction` ("no denylist available in CI; failing closed", until the secret exists). Placeholder jobs print why they skip, as in v2.

## 3. Contracts as committed (all protected)
| File | What it freezes |
|---|---|
| `docs/SPEC.md` | 02_SPEC plus your Phase 0 changes (26/14, 11 classes); field lists defer to `schema.py` |
| `src/triage/schema.py` | 16 Pydantic models, balancing validators, `TAXONOMY` (class → is_denial, allowed routes), `HUMAN_DECIDES` |
| `docs/TOOLS.md` | 8 read-only tools, strict-schema conventions from demo 2, one `run_tool` dispatcher, IDs not names |
| `docs/X12_SUBSET.md` | Envelope and segment lists for 837P, 277CA and 835; balancing and round-trip rules; oracle comparison fields; Gate 2 spot-check list |
| `config/payer_rules.schema.json` | 12 rule types, each with typed parameters and the codes it emits |
| `data/labels.schema.json` | Scenario spec + label; rejects a hand-entered `dollars_at_stake` |
| `scoring/gates.yaml` | The 6 hard gates, 1 soft target, corpus 40 = 26 + 14 |
| `docs/RCM_PRIMER.md`, `docs/HARNESS_DESIGN.md`, `docs/adr/0001-build-vs-borrow.md`, `data/codes/*` | 05 primer; v2 merged with v3; ADR from the scope doc; the E0.4 proposal |

Tests pin how the contracts fit together (FACT, tests/test_contracts.py). The label schema's enums match `TAXONOMY`. Every mapping row uses codes from the subsets. Every class except abstain is reachable. The test split can satisfy the coverage rule. No CPT-shaped code appears in docs or code files.

## 4. Proposed code subsets and root-cause mapping (#11)
**Subsets (FACT: values and active status checked on x12.org list pages, 30 Nov 2026):** 31 CARC · 18 RARC · 4 group codes · 6 claim status categories + 9 status codes. CARC 15 was dropped because it is deactivated. Descriptions are our own short gists, not X12 text.

**Mapping** (`data/codes/mapping.yaml`; every row INFERENCE: written by a non-biller with AI help, spot-checked at Gate 2):
| Class | Signals (group-CARC[/RARC]) |
|---|---|
| frontend_rejection | 277CA category A3, A6, A7 or A8 |
| trap_patient_responsibility | PR-1, PR-2, PR-3 |
| trap_contractual_adjustment | CO-45; CO-253 (sequestration, SH Plan C only) |
| coverage_inactive | CO-26, CO-27, CO-31* |
| prior_auth_missing | CO-197, CO-39, CO-198*, CO-A1/N54 |
| timely_filing | CO-29 |
| duplicate_claim | CO-18, CO-B13, CO-A1/M86 |
| non_covered_service | CO/PR-96, CO/PR-204, CO-167, CO/PR-119*, CO-50* |
| coding_bundling | CO-97, CO-234, CO-236, CO-4, CO-5, CO-11, CO-146* |
| missing_information | CO-16 (+RARC such as MA130, M76, N290), CO-252, CO-A1/M127 |
| other_payer_primary | CO/OA-22, CO-109, CO-A1/N479, CO-A1/MA04 |

\* = 6 rows marked `ambiguity: candidate`, which feed the ~10–15% ambiguous scenarios. Resolution order for the baseline: 277CA rejection → (group, CARC, RARC) → (group, CARC) → several classes or no match = abstain. Cost-share and fee-schedule rows only decide when no denial row matches.

**Procedure and diagnosis codes:**
- 8 HCPCS Level II codes. Only G2211 is confirmed current: FACT (CMS CR 14447, effective 1 Jan 2026). The other 7 are INFERENCE.
- 9 fictional `ZZ` codes stand in for visit-type services that would otherwise need CPT.
- 12 ICD-10-CM codes, all INFERENCE.
- Story E3.1 (#24) checks the INFERENCE codes against the CMS and CDC 2026 files. Because the code files are protected, any change comes back to you.

## 5. Verification results
| Item | Result | Evidence |
|---|---|---|
| **E0.3: does pinned x12sdk cover 277CA?** | **No.** FACT | Installed 3.2.0 wheel: `v5010/` has 277 only as `005010X212`; no file contains `X214`; `get_latest_implementation_version("005010X214")` raises "not supported". 835 (X221A1) and 837P (X222A1 → X222A2) parse in a smoke test. So the 277CA relies on golden-file tests and your Gate 2 spot-check, as D4 anticipated. |
| x12sdk release churn | FACT | PyPI: 3.0.0 (28 Nov), 3.1.0 (29 Nov) and 3.2.0 (30 Nov). Pinned exactly; `oracle-pin` fails on any drift (tested). |
| x12sdk generators emit CPT | FACT | Its 837P generator puts five-digit CPT codes in SV1. Rule: we parse with x12sdk, and never commit its generated files. |
| **E0.4: can the CARC/RARC lists be reused in a public repo?** | **UNKNOWN; your decision (§6).** | FACT: X12's IP policy (https://x12.org/products/ip-use) lists external code lists as X12 products. Copying, distributing or deriving from them, "in whole or in part", needs a license or X12's written permission, unless the law permits the use. It also covers works that cite or reference them. It states no carve-out for bare code values. FACT: x12sdk (Apache-2.0) ships CARC values with its own categories but no X12 descriptions. |
| Redaction (local, pre-secret) | No hits | A grep for the job-search and employer names I know of found only the substring inside "TeleHealthSH". The CI check matches whole words, so it won't trip. The real check runs once you add the secret. |

## 6. Open blocked:architect item: #11 (E0.4), the code lists and X12 reuse
I'm not a lawyer, and this isn't legal advice. The same question covers the segment layouts in `docs/X12_SUBSET.md`.
- **Option A: keep code values with our own gists and source links (as committed).** This is how x12sdk does it. Decide about going public at Gate 3.
- **Option B (recommended): A, plus you email ip@x12.org before Gate 3.** Describe it as a non-commercial, synthetic teaching demo that uses code values only, with no X12 text. Nothing is distributed while the repo is private, so M1–M3 aren't blocked. At Gate 3 you decide with their answer (or with no answer) in hand.
- **Option C: fictional reason codes (for example `ZR-01`) in the 835.** This removes the question but weakens the demo's main point, which is reading real CARC/RARC signals. It also means redoing the mapping.

Also on #11: approve the mapping as is, or change rows.

## 7. Decisions I need (defaults are in the PR; reply "all defaults" or change any)
1. **RARCs on the line and claim, not on each adjustment** (deviation from the 02 sketch). On an 835, RARCs sit on the line or the claim, not on a reason/amount pair (INFERENCE), so keeping them on `Adjustment` would break the 835 round trip. *Keep.*
2. **Extra fields the X12 needs:** line procedure/units/date; claim patient_id/member_id/plan_type; 277CA total; party tax ID, address, birth date and sex; remit payment method. Without them, M1 lanes would need architect-approved PRs. *Keep.*
3. **`dollars_at_stake` = claim `charge − paid` (835), or `total_charge` for a 277CA rejection.** I read "denied plus at-risk" as "unpaid amount" (INFERENCE). This doesn't depend on the label, and traps get a non-zero weight. *Keep.*
4. **Fictional provider IDs must fail the NPI check digit**, so none can be a valid real NPI. The rule comes from general knowledge of the NPI standard (INFERENCE). *Keep.*

## 8. Gate 1 actions only you can take
1. Answer §6 and §7, then label PR #42 `architect-approved` (this re-runs `protected-paths`).
2. **Repo secret `REDACTION_DENYLIST`** (same terms as demos 1 and 2), then re-run the `redaction` job on #42. Add `ANTHROPIC_API_KEY` too, before M3's live runs.
3. **Locally, gitignored:** `.redaction-denylist` and `.env` at the root of your clone.
4. **Strict branch protection on `main`:** turn on "Require branches to be up to date". Required checks: `lint`, `test`, `invariants`, `oracle-conformance`, `oracle-pin`, `score-replay`, `redaction`, `protected-paths`. Also: Settings → General → allow auto-merge; deleting branches on merge is optional. Both are off today (FACT: API `allow_auto_merge: false`, `delete_branch_on_merge: false`).
5. **Settings → Pages → Source: GitHub Actions.**
6. **Spend limit $40** on the API key in the Anthropic Console (D15).
7. Squash-merge #42. Then I close #8–#10 and #12, and #11 once you've decided.

## 9. Deviations from the decision pack
1. Test split 26/14 and 11 classes (your Phase 0 sign-off). Cut-order item 5 is now "30 scenarios (16 dev / 14 test)".
2. The §7 schema items above.
3. `data/codes/*` is protected from bootstrap, not from Gate 1. Nothing can be dispatched before Gate 1, so this closes a gap without changing anything else.
4. E4.1 depends on E3.3 (the generated corpus), not E3.1, because the tools read `data/x12/`.
5. Story E3.1 gains a task to verify the INFERENCE HCPCS and ICD codes.
6. `lookup_code` also takes `claim_status`, and `get_coverage` returns every record for the member, not just the active ones. Both are there so the agent can read 277CA codes and see coordination of benefits.
7. **Process slip:** I passed one commit message through a heredoc in my own shell before the repo's hooks were active. It's harmless, but recorded here because the harness bans heredocs.

## 10. Risks for M1
- **277CA has no oracle.** Its correctness rests on our tests and your Gate 2 check (§6 of X12_SUBSET lists what to look at). If time slips, the 277CA path is cut-order item 3.
- **x12sdk is young and changes fast.** A parser bug on its side would show up as an oracle disagreement, which escalates to you rather than being patched.
- **GitHub GraphQL in cloud sessions:** v2 found it blocked (FACT, v2 decisions/M0.md). This session used REST only. M1 runs from your terminal Claude Code, where `gh pr` commands should work (INFERENCE).

## 11. Harness numbers I can't see
For `docs/HARNESS.md` and `decisions/gate-1.md`: **how many minutes did Phase 0 and this review take you, and what does the Anthropic Console show as spend so far?** Setup ran from your sign-off at 15:19 ET to this packet at about 15:45 ET on 30 Nov (about 26 minutes).
