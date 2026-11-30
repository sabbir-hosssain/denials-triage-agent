# PLAN — milestones, epics, stories, tasks

> Seeded from the decision pack's 03_PLAN (30 Nov 2026) with the Phase 0 sign-off applied (decisions/M0.md). Story IDs (E1.2 and so on) are stable names; GitHub issue numbers are listed in STATE.md and on each issue.
> **Size:** 7 epics, 34 stories (5 of them M0 bootstrap). Demo 2 had 29 issues; demo 1 had 36 (FACT, the architect's harness write-up).

## 1. Milestones
| Milestone | Kind | Exit criteria |
|---|---|---|
| **M0** Bootstrap → **Gate 1** | Gate | Harness files in place; contracts committed and protected; labels, milestones, epics and stories created; CARC/RARC subset and taxonomy mapping approved; oracle coverage verified; secrets, strict branch protection and spend limit set |
| **M1** Foundations | Build | The generator produces 837P, 277CA and 835 for all 40 scenarios; the oracle job is green; balancing invariants hold; data validation tests pass; tools' data sources exist |
| **M2** Label lock → **Gate 2** | Gate | The architect has spot-checked labels and sample X12; ambiguous rules are made decidable; `data/scenarios/LOCKED` exists |
| **M3** Agent and scoring | Build | Agent and baseline run on dev and test; all hard gates pass on `main`; record/replay is green in CI; results report written |
| **M4** Publish → **Gate 3** | Gate | README, DEMO.md, HARNESS.md and the viewer done; leak scan at 0; repo public |

**Run caps:** about 150 turns or 3 hours per milestone run.

## 2. Cut order if the schedule slips
Cut in this order. **M4 (publish) is never cut.**
1. Viewer polish (keep a minimal static results page)
2. Live variance run (keep the recorded reference run)
3. The 277CA rejection path (keep 835 denials; drop `frontend_rejection` from the taxonomy and record why)
4. The second reviewer (H4)
5. Corpus down to 30 scenarios (16 dev / 14 test), keeping every class in test and each trap twice (STATED, Phase 0: "10 test" can't meet the coverage rule)

## 3. Dependencies between lanes
- Everything depends on **E0** (frozen contracts) and Gate 1.
- **M1:** the `x12`, `sim` and `data` lanes run in parallel. They share only `schema.py`, `X12_SUBSET.md`, `codes.py` and the payer-rule and label schemas.
- **E3.3** (generator) depends on E2.3/E2.4 (simulator outputs) and E1.2–E1.4 (renderers).
- **E4.1** (tools) depends on E1.5 (835 parser) and E3.3 (generated corpus).
- **M3:** the `agent` and `scoring` lanes run in parallel. Scoring builds against fixture proposals until the agent exists.

## 4. Epics, stories and tasks
Story template: `docs/HARNESS_DESIGN.md` §3. Every story also includes: tests written first and passing; `decisions/<n>.md` written.

### E0 — Bootstrap (M0)
- **E0.1 Scaffold repo from harness v2** · orchestrator — copy agents, hooks, settings, workflows, scripts, Makefile; package `triage`; `pyproject.toml`, `uv.lock`; `CLAUDE.md`, `STATE.md`; labels.
- **E0.2 Commit frozen contracts** · orchestrator — `docs/SPEC.md`, `TOOLS.md`, `X12_SUBSET.md`, `RCM_PRIMER.md`, `HARNESS_DESIGN.md`, `adr/0001`; `schema.py`, `payer_rules.schema.json`, `labels.schema.json`, `gates.yaml`; protected paths with a test proving the hook blocks each.
- **E0.3 Oracle CI job** · `lane:x12` — pin `x12sdk==3.2.0` (dev-only); `oracle-conformance` and `oracle-pin` jobs; verify supported sets including 277CA (005010X214).
- **E0.4 CARC/RARC subset and taxonomy mapping** · `lane:data` → `blocked:architect` — subset with own-words descriptions and source links; mapping with sourcing notes; reuse terms; HCPCS L2 / `ZZ` / ICD-10-CM choices.
- **E0.5 Create epics and stories** · orchestrator — issues with sub-issue links, milestones and lane labels; Gate 1 packet.

**Gate 1:** the architect reviews the packet; approves contracts and code lists; sets strict branch protection, the `REDACTION_DENYLIST` secret, the Pages source and the spend limit; records minutes.

### E1 — X12 subset (M1) · `lane:x12`
- **E1.1 Envelope writer and reader** — ISA/GS/ST…SE/GE/IEA per X12_SUBSET §1; control numbers deterministic and matching; SE counts; `ISA15 = T`.
- **E1.2 Render 837P** — per X12_SUBSET §2; golden-file tests for three claims (one with prior auth, one with modifiers and two diagnoses, one front-end-rejection claim with an omitted field).
- **E1.3 Render 835** — per §4; claim and line CAS, MOA, LQ, AMT; balancing asserted on every render; zero-payment BPR.
- **E1.4 Render 277CA** — per §3; accepted and rejected; golden files; `277ca.json` sidecar helper.
- **E1.5 Parse 835 into canonical objects** — round trip canonical → 835 → canonical equal for all fixtures (names excepted, X12_SUBSET §4).
- **E1.6 Oracle fixtures and comparison** — x12sdk parses our 837P and 835 fixtures; key values compared (X12_SUBSET §5); any disagreement → `blocked:architect` with both outputs.

### E2 — Adjudication simulator (M1) · `lane:sim`
- **E2.1 Load and validate payer rules; code loader** — YAML loader validated against `payer_rules.schema.json`; clear errors; `src/triage/codes.py` loads `data/codes/` and checks every emitted code exists.
- **E2.2 Front-end edits → acknowledgments** — required-field and member-ID-format edits produce rejected `Acknowledgment`s; accepted otherwise.
- **E2.3 Adjudication engine** — rules in SPEC §5 order produce a `ClaimAdjudication`; one unit test per rule type.
- **E2.4 Fee schedule and cost share** — allowed amount, contractual `CO` adjustment, `PR` deductible/copay/coinsurance (order per the schema descriptions).
- **E2.5 Determinism and balancing** — same input and seed give identical output; property test (hypothesis): every adjudication balances.

### E3 — Scenario corpus (M1 → locked at M2) · `lane:data`
- **E3.1 Synthetic universe** — TeleHealthSH, rendering providers, SH Plan A/B/C, synthetic patients, coverage (including terminated and secondary), fee schedules, payer rule files valid against the schema; **verify every INFERENCE code in `data/codes/hcpcs_l2.yaml` and `icd10cm.yaml` against the CMS 2026 HCPCS file and CDC FY2026 ICD-10-CM list, and list any to change for the architect (the files are protected).**
- **E3.2 Scenario specs and labels** — 40 scenarios (26 dev / 14 test) per SPEC §6, meeting the class and trap coverage rules; ~10–15% ambiguous with notes, using `mapping.yaml` candidate rows.
- **E3.3 Generator** — scenario → claim → simulator → X12 files in `data/x12/<scenario_id>/` (+ `277ca.json`, `meta.json` with `dollars_at_stake` computed by code); byte-identical rebuilds.
- **E3.4 Data validation tests** — labels consistent with the rule that fired (`rules_expected`); splits and coverage per D12; every code from `data/codes/`; `tests/data/test_invariants.py` checks balancing on every generated remit; no real names or NPIs.
- **E3.5 Labels card** — `data/labels_card.md`: how labels were written (non-biller with AI help), coverage table, known limits.

**Gate 2 (architect, ~1 hour):** spot-check about 10 labels and 3 rendered 835s and the X12_SUBSET §6 list; make ambiguous rules decidable; lock the data.

### E4 — Denials triage agent (M3) · `lane:agent`
- **E4.1 Read-only tools** — every tool in `docs/TOOLS.md` via `run_tool`; architecture test proves none can write or reach the network; strict-schema conventions re-checked against current docs.
- **E4.2 Agent loop with record/replay** — recordings keyed by prompt, tools and scenario under `recordings/`; CI replays without a key; key-hygiene grep.
- **E4.3 Structured output and abstention** — `TriageProposal` validated; abstain → `escalate`.
- **E4.4 Grounding checker** — claims cite same-run tool calls; numbers in rationale and claims appear in cited results; `dollars_at_stake` equals the tool's.
- **E4.5 Human decision queue and audit log** — CLI accept/override/escalate; hash-chained log of `HumanDecision`s only.
- **E4.6 Prompt v1 (dev split only)** — `prompts/triage_v1.md`; dev results recorded; later versions are new files.

### E5 — Baseline, scoring and viewer (M3) · `lane:scoring`
- **E5.1 Strengthened rule-based baseline** — router from `data/codes/mapping.yaml`; trap handling; abstain on unmapped or multi-class claims.
- **E5.2 Scorer** — all SPEC §11 metrics, including dollar-weighted accuracy and trap false positives; `scoring/run.py`.
- **E5.3 Hard gates wired to `scoring/gates.yaml`** — CI fails on any hard-gate failure.
- **E5.4 Results report** — one recorded reference run plus one live variance run (3 runs per test scenario, within the spend cap); write-up in `results/`.
- **E5.5 Replay viewer** — GitHub Pages viewer adapted from demo 2: scenario → 835 view → proposal with cited evidence → label → baseline.

### E6 — Publish (M4)
- **E6.1 README, DEMO.md and "How it works" page** — credit line, limitations, "what not to claim".
- **E6.2 HARNESS.md** — per-milestone numbers, architect minutes, spend, blocking reviewer catches, review queue time, "what I'd change".

**Gate 3 (architect, ~1 hour):** leak scan of history, PRs, issues and metadata (target 0); final read; make the repo public.

## 5. Architect time budget (INFERENCE)
About 1 hour each for Phase 0, Gate 1, Gate 2 and Gate 3 (~4 hours). Demo 2 took about 4 hours (FACT, the architect's harness write-up). Gate 2 may run longer (new X12 work); record actual minutes.
