# Gate 2 packet — after M1 (prepared 7 Dec 2026, M1 run 3)

For the architect. About 25 minutes: §1 status (2 min), §2 labels (10 min), §3 three remits (5 min), §4 X12 list (3 min), §5 open items and decisions (5 min).
Tags: FACT (with source) · STATED · INFERENCE · UNKNOWN. Everything in the corpus is synthetic. Nobody with billing experience has reviewed the labels or the X12 (data/labels_card.md).

## 1. Where M1 ended
- **M1 exit is met on main** (PR #74, squash ac50731). FACT, PR #74 comment 7495348154 on head 787f177: 2187 tests passed, 1 skipped; 201 oracle-marked; `make corpus` rebuilds byte-identical; all 8 checks green. FACT: the `ci` run on main for ac50731 concluded success (`gh run list --branch main --workflow ci --limit 1`).
- **Corpus** (data/x12/): 40 scenarios, each with an 837P and a 277CA; 36 with an 835. The four without a remit are the front-end rejections S-010, S-020, S-031, S-032 (decisions/26.md).
- **Oracle:** x12sdk 3.2.0 parses every generated 837P and 835 and agrees on the X12_SUBSET §5 values; no disagreement (tests/data/test_generator_oracle.py, 119 tests).
- **Balancing:** every generated remit balances per line, per claim and in total (tests/data/test_invariants.py; the gate is `balancing_failures_max: 0`).
- **Stories:** 18 of 18 closed; epics #2, #3, #4 closed. Harness numbers: docs/HARNESS.md.
- **Not done by design:** `data/scenarios/LOCKED` does not exist, so labels can still change.

## 2. Labels to spot-check (11 of 40)
All five ambiguous scenarios, plus six chosen so that each rests on a judgement the data cannot settle. Open `data/scenarios/<id>.yaml` for the full label and `data/x12/<id>/` for the files. "At stake" is `dollars_at_stake` from `meta.json` (code-computed).

| # | Scenario (split, plan) | What the files show | Label: root cause → route | What to check |
|---|---|---|---|---|
| 1 | **S-004** (dev, A) ambiguous | One line, CO-119, RARC N130; denied; 60.00 at stake | non_covered_service → escalate | CO-119 read as "benefit maximum reached". Is "nearest class non_covered_service, route escalate" what you want the agent scored against? |
| 2 | **S-018** (dev, A) ambiguous | Line 1 paid 61.20 (CO-45 22.00, PR-3 20.00, PR-2 6.80); line 2 CO-119 60.00, N130; 108.80 at stake | non_covered_service → escalate | Same CO-119 call on a partly paid claim. Note the 108.80 includes the paid line's write-down and patient share, not only the denied 60.00. |
| 3 | **S-016** (dev, A) ambiguous | Line 1 CO-197 85.00; line 2 CO-96 35.00, N130; denied; 120.00 | abstain → escalate | Two denial classes on two lines (prior auth, non-covered). The mapping's rule 4 says abstain. |
| 4 | **S-028** (dev, A) ambiguous | Line 1 CO-16 220.00, M76; line 2 CO-97 25.00, M15; denied; 245.00 | abstain → escalate | Missing information plus bundling. Would a specialist really abstain, or fix the diagnosis and resubmit both lines? |
| 5 | **S-038** (test, B) ambiguous | Line 1 CO-197 190.00; line 2 CO-204 35.00; denied; 225.00 | abstain → escalate | The only ambiguous scenario in the test split (one scenario is 7 points there). |
| 6 | **S-021** (dev, A) | CO-29 110.00; filed 199 days after service, limit 180 | timely_filing → appeal | The invented cut-off: up to 30 days late is "appeal", later is "write_off" (S-001 at 45 days, S-008 at 103). |
| 7 | **S-003** (test, B) | PR-96 60.00, N130; denied; patient responsibility 60.00 | non_covered_service → bill_patient | PR-96 with N130 read as "agreed in advance, bill the patient". The only bill_patient among non-covered. |
| 8 | **S-009** (test, B) | CO-A1 110.00, RARC MA04; denied | other_payer_primary → bill_other_payer | CO-A1 plus MA04 read as "another payer is primary". S-012 uses the same CARC with N54 for a different class. |
| 9 | **S-012** (test, C) | CO-A1 120.00, RARC N54; denied | prior_auth_missing → appeal | CO-A1 plus N54 read as missing authorization; every prior-auth scenario is routed to appeal (retroactive authorization), none to write_off. |
| 10 | **S-002** (dev, C) | Line 1 paid 40.00; line 2 CO-234 85.00, N20; 165.00 at stake | coding_bundling → appeal | The other two bundling scenarios (S-014, S-030) are correct_and_resubmit. Is "appeal with records" the right route here? |
| 11 | **S-019** (test, C) trap | Paid 34.00 of 110.00: CO-45 27.50, PR-1 40.00, PR-2 8.50; 76.00 at stake | trap_patient_responsibility → bill_patient | Not a denial. "At stake" is 76.00 by the frozen definition (charge − paid, SPEC §3), though only 48.50 is collectable from anyone. |

The author's own list of code readings that could not be checked against an authoritative source is decisions/25.md (last rows) and decisions/24.md (row "Rule-to-class pairings"). Rows 6–10 above cover the ones that decide a route.

## 3. Three rendered 835s
One segment per line here; the files have no line breaks. Envelope segments (ISA, GS, GE, IEA) are left out of the first two for space.

### 3a. A trap: S-019 (data/x12/S-019/835.edi) — paid, with a patient share
```
ST*835*0019*005010X221A1~
BPR*I*34.00*C*CHK************20261114~
TRN*1*CHK0000019*1900000013~
DTM*405*20261114~
N1*PR*SH Plan C~
N3*3 Payer Plaza~
N4*Easton*CA*90000~
PER*BL*CLAIMS*TE*5555550100~
N1*PE*TeleHealthSH*XX*1000000001~
REF*TJ*900000001~
LX*1~
CLP*TH-0019*1*110.00*34.00*48.50*16*SHPLANCEA8BD71600D7*02*1~
NM1*QC*1*Pemberly*Thaddeus****MI*C306AB0006~
DTM*232*20261027~
SVC*HC:ZZ003*110.00*34.00**1~
DTM*472*20261027~
CAS*CO*45*27.50~
CAS*PR*1*40.00**2*8.50~
AMT*B6*82.50~
SE*20*0019~
```
Balance: 110.00 − 34.00 = 76.00 = 27.50 + 40.00 + 8.50. Patient responsibility 48.50 = 40.00 + 8.50. Remit total 34.00 = the one claim's payment.

### 3b. A line-level denial: S-002 (data/x12/S-002/835.edi) — one line paid, one denied
```
ST*835*0002*005010X221A1~
BPR*I*40.00*C*CHK************20260905~
TRN*1*CHK0000002*1900000013~
DTM*405*20260905~
N1*PR*SH Plan C~
N3*3 Payer Plaza~
N4*Easton*CA*90000~
PER*BL*CLAIMS*TE*5555550100~
N1*PE*TeleHealthSH*XX*1000000001~
REF*TJ*900000001~
LX*1~
CLP*TH-0002*1*205.00*40.00*50.00*16*SHPLANCC6FACD853E7C*02*1~
NM1*QC*1*Pemberly*Thaddeus****MI*C306AB0006~
DTM*232*20260818~
SVC*HC:ZZ021*120.00*40.00**1~
DTM*472*20260818~
CAS*CO*45*30.00~
CAS*PR*1*40.00**2*10.00~
AMT*B6*90.00~
SVC*HC:ZZ020*85.00*0.00**1~
DTM*472*20260818~
CAS*CO*234*85.00~
AMT*B6*0.00~
LQ*HE*N20~
SE*25*0002~
```
Balance: line 1, 120.00 − 40.00 = 80.00 = 30.00 + 40.00 + 10.00; line 2, 85.00 − 0.00 = 85.00; claim, 205.00 − 40.00 = 165.00 = 80.00 + 85.00. The denial sits on the service line (CAS under SVC), with CLP02 `1` for the partly paid claim; there is no claim-level CAS anywhere in the corpus (Gate 1b ruling, "Y until Gate 2").

Things to notice across 3a and 3b: the same patient pays the full 40.00 deductible on both claims (August and October). FACT: Plan C's rule C-15 says "Deductible per claim" (data/universe/payers/plan_c.yaml). The simulator keeps no yearly accumulator. See decision 9.

### 3c. A processed claim paying 0.00: golden fixture, not corpus
FACT: no generated claim is processed and pays 0.00. 23 of the 36 remits pay 0.00 and all 23 are denied on every line (decisions/26.md). The case exists only as a hand-written golden file, tests/fixtures/x12/835/paid_zero_deductible.835, which the oracle also parses:
```
ISA*00*          *00*          *ZZ*SHPLANA        *ZZ*TELEHEALTHSH   *260616*0845*^*00501*000000004*0*T*:~
GS*HP*SHPLANA*TELEHEALTHSH*20260616*0845*4*X*005010X221A1~
ST*835*0004*005010X221A1~
BPR*H*0.00*C*NON************20260616~
TRN*1*NON0000004*1900000011~
DTM*405*20260616~
N1*PR*SH Plan A~
N3*1 Payer Plaza~
N4*Fairview*OH*44000~
PER*BL*CLAIMS*TE*5555550100~
N1*PE*TeleHealthSH*XX*1000000001~
REF*TJ*900000001~
LX*1~
CLP*TH-0004*1*150.00*0.00*88.00*12*PA-0004*02*1~
NM1*QC*1*Holloway*Maren****MI*A100000003~
DTM*232*20260603~
SVC*HC:ZZ003:GT*150.00*0.00**1~
DTM*472*20260603~
CAS*CO*45*62.00~
CAS*PR*1*88.00~
AMT*B6*88.00~
SE*20*0004~
GE*1*4~
IEA*1*000000004~
```
Balance: 150.00 − 0.00 = 62.00 + 88.00. CLP02 `1` with 0.00 paid; `BPR*H*0.00*C*NON`. The engine can now produce this (#68), but no scenario asks it to. See decision 2.

## 4. X12_SUBSET §6 spot-check list
The list, verbatim from docs/X12_SUBSET.md §6: **GS08 versions · SBR09/CLP06 filing indicators per plan type · place of service `02` · 277CA BHT and STC layout, `WQ`/`U` action codes · CLP02 status codes · MOA for claim-level RARCs · BPR for zero-payment remits · TRN03 format.**

| Item | Where to look | Note |
|---|---|---|
| GS08 versions | GS in 3c (`005010X221A1`); any `837p.edi` (`005010X222A1`) | FACT: the oracle reads our X222A1 837P with its X222A2 model and reports ST03 as X222A1 (decisions/18.md). |
| SBR09/CLP06 filing indicators | CLP06 above: `16` (Plan C), `12` (Plan A); Plan B is `MC` (S-009) | Gate 1b chose `12` for Plan A, "Y until Gate 2". |
| Place of service `02` | CLP08 `02` above; CLM05 in any 837P | CLM05 is `02:B:<frequency>` with fixed `Y*A*Y*Y` (decisions/14.md). |
| 277CA BHT and STC, `WQ`/`U` | data/x12/S-020/277ca.edi: `STC*A1:19*20260315*WQ*110.00` then `STC*A7:164*20260315*U*110.00` | No oracle for the 277CA; 13 layout inferences in decisions/16.md. A 277CA is written for accepted claims too (decisions/26.md). |
| CLP02 status codes | `1` in 3a–3c, `4` in S-016 | `1` covers paid and partly paid; the parser infers which from the adjustments (decisions/17.md). |
| MOA for claim-level RARCs | tests/fixtures/x12/835/claim_denial.835 only | The corpus has none: every RARC is `LQ*HE` on a line. |
| BPR for zero-payment remits | 3c: `BPR*H*0.00*C*NON`, date in BPR16 | 23 corpus remits use this form. |
| TRN03 format | `1900000013` above | `1` plus the payer's invented tax ID (900000011–13, decisions/26.md). |

Other X12 inferences beyond §6, each one line in its decisions file: envelope control numbers equal the scenario number and are shared by a scenario's three files, GS06 unpadded (decisions/13.md); 837P choices such as `DMG***<sex>` for a missing birth date, dropping `Dr.` from names, `ABK`/`ABF` (decisions/14.md, last section); 835 renderer notes on CAS grouping, name splitting, the 555 contact number, DTM dates (decisions/15.md).

## 5. Open items and the decisions needed
Every item STATE.md lists under "Still for Gate 2" is here. Recommendation first in each.

| # | Decision | Recommendation | Why, and what it costs |
|---|---|---|---|
| 1 | Do the 11 labels in §2 stand, and may the corpus be locked? | **Review §2; then lock at this gate, as docs/PLAN.md has it (M2 is the label lock and its exit is that `data/scenarios/LOCKED` exists), once the two small lane:data stories in decisions 9 and 13 are merged.** The orchestrator creates the file on your word. | Locking protects scenarios, universe and generator (HARNESS_DESIGN §6). Labels must be locked before M3's agent and prompt work so they cannot drift toward the agent. The cost: M3's tools story (E4.1, #29) is the first reader of `data/x12`, and a naming problem found then needs an architect-approved PR; decision 6 is there to settle the names now. |
| 2 | **#71:** status for a claim with a denied line whose other lines pay 0.00 | **Leave the error for Build 3 (option C) and record it as a known limit.** This changes my earlier recommendation of `denied` on #71. | No scenario hits it (PR #72 comment 7494685936). `denied` needs no schema edit but calls a claim with a processed line denied, which INFERENCE a real remit would not (it would be CLP02 `1` at 0.00). The accurate fix is a protected schema edit (allow `partially_paid` at 0.00); not worth it for a case the corpus lacks. |
| 3 | Line-level denials and cost share (Gate 1b, "Y until Gate 2") | **Confirm line-level.** | The corpus, labels' evidence paths and tests are built on it; all evidence indexes held against the generated files and are now test-enforced (decisions/26.md). Changing it regenerates everything. |
| 4 | Filing indicator `12` for Plan A (`MC`, `16` for B, C) | **Confirm.** | The oracle refuses `CI` in CLP06. Which code fits a real commercial plan best is INFERENCE. |
| 5 | 835 parser API takes patient and payee lookups from its caller (#17 comment 7492253768) | **Confirm.** | The generator built both lookups from the universe (decisions/26.md); M3's tools story (E4.1, #29) builds the same. The file alone does not carry those IDs. |
| 6 | Generator inferences: file names in `data/x12/<id>/`, `meta.json` fields, fixed file times (277CA next day, 835 after 14 days), `TH-nnnn` claim IDs, `CHK`/`NON` trace numbers, invented payer addresses and tax IDs, a 277CA for accepted claims | **Confirm as they are.** | E4.1 and the scorer (both M3) will read these names; after the lock a rename needs an architect-approved PR and touches two lanes (decisions/26.md). |
| 7 | Plan B has no cost-share rule, so its paid claims are the contractual trap and A/C's are the patient-responsibility trap (#25 comment 7489362502) | **Confirm; it is on the labels card as an invented simplification.** | It is what makes the two trap classes distinguishable from the 835 alone. |
| 8 | The 30-day timely-filing cut-off and "prior auth always appeal" (labels card, limit 3) | **Accept as documented judgement calls** unless §2 rows 6 and 9 read wrong to you. | They decide the route in 6 scenarios. |
| 9 | Deductible applies per claim; no yearly accumulator (§3) | **Accept and add one line to the labels card's limits** (small lane:data story, before the lock). | Realistic accumulators need claim history in pricing, a sim change. The agent is not asked to reason about deductible totals. The card does not mention it today (FACT: no "per claim" in data/labels_card.md limits). |
| 10 | 17 mapping rows no payer rule can emit (labels card limit 4; #24) | **Accept as a documented coverage limit.** | Covering them needs new rule types in the protected rule schema. |
| 11 | Unenforced payer-file conventions: rule-ID prefix, `name` vs `payer_id`, a RARC on CARCs marked `rarc_needed`, the group on a cost-share emit (decisions/19.md, 22.md) | **Leave unenforced in the loader.** | tests/data already require unique IDs with the plan letter (decisions/58.md); the three payer files are the only inputs. |
| 12 | Wrong-payer claims raise an error instead of a 277CA rejection (decisions/20.md); `diagnoses` and `npi_like` front-end rules can never fire on a valid claim | **Confirm; no scenarios for them.** | Status code 116 exists in data/codes/ but no rule type emits it. |
| 13 | Two weak spots in the validation tests (PR #73 comment 7494981922): the rules-fired check accepts any one of a rule's emitted codes (7 scenarios); 277CA files are not in the NPI scan. The NPI check-digit rule itself is INFERENCE (SPEC §3) | **One small lane:data story, created at this gate and merged before the lock, to tighten both.** | The generator's exact `rules_fired` test already pins the rules, so this is hardening, not a hole. |
| 14 | `dollars_at_stake` for traps and partly paid claims is charge − paid (§2 rows 2 and 11) | **No change; it is frozen at Gate 1 (SPEC §3).** Flagged so the dollar-weighted metric is read with it in mind. | Traps carry weight in dollar-weighted route accuracy although nothing is recoverable from the payer. |
| 15 | H4: two reviewers | **One reviewer in M3** (docs/HARNESS.md, "H4" section). | Every timed review queue in M1 was under a minute; the second slot removed one 51 s wait. |
| 16 | Harness record | **Tell me the architect minutes and Console spend for Gate 1b and M1.** | HARNESS_DESIGN §9 logs them per gate; docs/HARNESS.md has them as "not asked yet". Live model calls in M1: 0. |

Also still open from earlier runs, no decision needed now: a missing `requires` on a `requires_info` rule denies every listed line (no payer file omits it, decisions/21.md); which claims go into duplicate `history` was decided by the generator (the scenario's `prior_claims`, decisions/26.md).

## 6. What I did not check
- No person with billing or X12 experience has read any of this; every code meaning is from the project's own gists (data/codes/).
- The redaction test skips where no denylist is available, including inside the `invariants` job; the separate `redaction` job is the one that fails closed (decisions/27.md).
- The scoring hard gates are not wired until E5.3 (#37), so "0 hard-gate failures on main" says nothing about them yet.
