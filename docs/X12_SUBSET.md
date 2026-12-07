# X12 SUBSET — what we render and parse

> Protected after Gate 1. Owned by `lane:x12` (renderers, 835 parser); `lane:sim` never sees X12.
> **Honesty:** the X12 implementation guides (TR3s) are paid documents and aren't available to this build. This subset is a **teaching subset**, not TR3-conformant. Segment choices and element values below are INFERENCE from public sources and general knowledge, checked for 837P and 835 by the pinned `x12sdk==3.2.0` oracle and for all three sets by the architect's Gate 2 spot-check. Where a value is uncertain the builder records it as INFERENCE in `decisions/<n>.md` and lists it for Gate 2; nobody guesses silently.
> Never commit a file produced by x12sdk's own generators: they emit CPT codes (FACT: the SV1 segments of `x12sdk.generate.generate_837p(seed=3)` carry five-digit CPT codes, checked 30 Nov 2026). Use x12sdk only to parse our files.

## 1. Envelope (all sets)
| Item | Rule |
|---|---|
| Delimiters | element `*`, component `:`, repetition `^` (ISA11), segment `~`, no line breaks inside a file; one trailing newline after the final `~` is allowed |
| ISA | Fixed-width, 16 elements. ISA01/03 `00` with blank-padded 10-char ISA02/04; ISA05/07 `ZZ`; ISA06/08 sender/receiver IDs padded to 15 (fictional: `TELEHEALTHSH`, `SHPLANA`/`SHPLANB`/`SHPLANC`); ISA09/10 `YYMMDD`/`HHMM` from the scenario's fixed date; ISA12 `00501`; ISA13 9-digit control number; ISA14 `0`; **ISA15 `T`** always; ISA16 `:` |
| GS | GS01 functional ID (`HC` 837P, `HN` 277CA, `HP` 835); GS06 group control number; GS07 `X`; GS08 version (below) |
| ST/SE | ST01 set ID, ST02 4-digit control number, ST03 = GS08. SE01 = segment count from ST to SE inclusive; SE02 = ST02 |
| GE/IEA | GE01 = number of ST sets (always 1 in Build 3); GE02 = GS06. IEA01 = number of GS groups (1); IEA02 = ISA13 |
| Control numbers | Deterministic per scenario (derived from the scenario number), so files are byte-identical across runs |
| Versions (GS08/ST03) | 837P `005010X222A1`; 277CA `005010X214`; 835 `005010X221A1` (INFERENCE: the versions adopted under HIPAA; the oracle accepts X222A1 and X221A1, FACT: `x12sdk.support.X12_IMPLEMENTATION_VERSIONS`) |

One interchange = one functional group = one transaction set = one claim (or one remit for one claim). Batching is out of scope.

## 2. 837P — professional claim (render only)
Patient is always the subscriber (no 2000C loop). One claim per file.

| Loop | Segment | Content (canonical source) |
|---|---|---|
| header | `BHT*0019*00*<claim_id>*<submitted_on CCYYMMDD>*<HHMM>*CH` | |
| 1000A submitter | `NM1*41*2*TELEHEALTHSH*****46*<sender id>`; `PER*IC*BILLING OFFICE*TE*<fictional 555 number>` | billing provider |
| 1000B receiver | `NM1*40*2*<payer name>*****46*<payer id>` | payer Party |
| 2000A | `HL*1**20*1` | |
| 2010AA billing provider | `NM1*85*2*<name>*****XX*<npi_like>`; `N3`; `N4`; `REF*EI*<tax_id_like>` | `Claim.billing_provider` |
| 2000B | `HL*2*1*22*0`; `SBR*P*18*******<filing ind.>` | `Coverage.is_primary` → `P`/`S`; filing indicator from `plan_type`: `12` commercial (SH Plan A is a PPO product), `MC` Medicaid MCO, `16` MA-like — INFERENCE; the same code is used in the 835's CLP06 (gate-1b) |
| 2010BA subscriber | `NM1*IL*1*<last>*<first>****MI*<member_id>`; `N3`; `N4`; `DMG*D8*<birth_date>*<sex>` | `Claim.patient`, `Coverage.member_id` |
| 2010BB payer | `NM1*PR*2*<payer name>*****PI*<payer id>` | |
| 2300 claim | `CLM*<claim_id>*<total_charge>***02:B:<frequency_code>*Y*A*Y*Y` | place of service `02` = telehealth (INFERENCE) |
| 2300 | `REF*G1*<prior_auth_ref>` (only when present) | `Claim.prior_auth_ref` |
| 2300 | `HI*ABK:<dx1>*ABF:<dx2>…` (ICD-10-CM without the dot) | `Claim.diagnoses` |
| 2310B rendering | `NM1*82*1*<last>*<first>****XX*<npi_like>` (only when present) | `Claim.rendering_provider` |
| 2400 line | `LX*<line_no>`; `SV1*HC:<code>[:<mod>…]*<charge>*UN*<units>***<pointers as 1:2>`; `DTP*472*D8*<service_date>` | `ServiceLine` |

Front-end rejection scenarios omit exactly the fields listed in the scenario's `omit_fields`; the renderer must still emit a well-formed envelope. **Every 837P stays structurally valid X12, including rejection claims** (gate-1b): `omit_fields` may name only situational data whose absence still parses (`rendering_provider`, `billing_provider.npi_like`, `patient.birth_date`), and other front-end rejections come from values that are present but fail a payer edit (for example `frontend_member_id_format`). INFERENCE: a file missing segments the implementation guide requires would be rejected on the 999 acknowledgment before any 277CA, and the 999 is out of scope (SPEC §4).

## 3. 277CA — claim acknowledgment (render only; no oracle)
| Loop | Segment | Content |
|---|---|---|
| header | `BHT*0085*08*<claim_id>*<date>*<time>*TH` | |
| 2000A info source | `HL*1**20*1`; `NM1*PR*2*<payer name>*****PI*<payer id>`; `TRN*1*<batch trace>`; `DTP*050*D8*<received>`; `DTP*009*D8*<processed>` | |
| 2000B info receiver | `HL*2*1*21*1`; `NM1*41*2*TELEHEALTHSH*****46*<sender id>`; `TRN*2*<batch trace>`; `STC*A1:19*<date>*WQ*<total_charge>` | receipt of the batch |
| 2000C billing provider | `HL*3*2*19*1`; `NM1*85*2*<name>*****XX*<npi_like>` | |
| 2000D patient | `HL*4*3*PT`; `NM1*QC*1*<last>*<first>****MI*<member_id>` | |
| 2200D claim status | `TRN*2*<claim_id>`; `STC*<category>:<code>*<date>*<WQ accepted / U rejected>*<total_charge>`; `REF*1K*<payer_claim_ref>` (accepted only); `DTP*472*RD8*<first>-<last service date>` | `Acknowledgment` |

Accepted = category `A2`, code `20`. Rejected = a rejection category from `data/codes/claim_status.yaml` (`A3`, `A6`, `A7`, `A8`) with a status code. The element layout of STC (status composite, action code, amount) is INFERENCE and on the Gate 2 spot-check list. The generator also writes the canonical `Acknowledgment` as `277ca.json` next to the file, because we don't parse 277CA.

## 4. 835 — remittance (render and parse)
| Loop | Segment | Content (canonical source) |
|---|---|---|
| header | `BPR*I*<payment_amount>*C*CHK************<payment_date>` (for `NON`: `BPR*H*0.00*C*NON************<payment_date>`). **No ACH in Build 3** (gate-1b): ACH needs bank identifiers in BPR05–BPR15, which a public synthetic corpus shouldn't carry | `Remit` |
| header | `TRN*1*<trace_number>*1<payer tax id like>` | |
| header | `DTM*405*<production date>` | |
| 1000A payer | `N1*PR*<payer name>`; `N3`; `N4`; `PER*BL*CLAIMS*TE*<fictional 555 number>` | `Remit.payer` |
| 1000B payee | `N1*PE*<name>*XX*<npi_like>`; `REF*TJ*<tax_id_like>` | `Remit.payee` |
| 2000 | `LX*1` | |
| 2100 claim | `CLP*<claim_id>*<status code>*<charge>*<paid>*<patient_responsibility>*<filing ind.>*<payer_claim_ref>*02*<frequency_code>` | `ClaimAdjudication`; status code `1` paid/partially paid (including a processed claim that pays 0.00), `4` denied, `22` reversed (INFERENCE); CLP06 = the SBR09 code for the plan (`12`, `MC`, `16`); `CI` isn't valid in CLP06 (FACT: x12sdk 3.2.0 enum, #53) |
| 2100 | `CAS*<group>*<carc>*<amount>[*<qty>]*<carc>*<amount>…` — one CAS per group, up to 6 reason/amount pairs | `claim_adjustments` |
| 2100 | `NM1*QC*1*<last>*<first>****MI*<member_id>` | patient (name from the universe; the parser drops it before tools) |
| 2100 | `MOA***<rarc>*<rarc>…` (only when `claim_rarcs`) | `claim_rarcs` (INFERENCE: MOA carries claim-level remarks on professional remits) |
| 2100 | `DTM*232*<first service date>` | |
| 2110 line | `SVC*HC:<code>[:<mod>…]*<charge>*<paid>**<units>`; `DTM*472*<service_date>`; `CAS…` (as above); `AMT*B6*<allowed>`; `LQ*HE*<rarc>` per line RARC | `LineAdjudication` |

**Balancing (asserted on every render and parse):** for each SVC, charge − paid = Σ its CAS amounts; for each CLP, CLP03 − CLP04 = Σ claim CAS + Σ line CAS, and CLP05 = Σ PR amounts; BPR02 = Σ CLP04. No PLB segments.

**Round trip:** parse(render(remit)) == remit for every fixture, except party names and addresses, which the parser drops (they aren't in `ClaimAdjudication`; a separate test checks they appear in the file).

## 5. Oracle comparison (E1.6)
For each generated 837P and 835, x12sdk must parse the file without error, and these values must equal our canonical object: claim ID; total charge; per line: procedure code, charge, units, service date; for 835 also: payment amount, CLP status, paid, patient responsibility, and every (group, CARC, amount) and RARC at claim and line level. Any mismatch → stop, `blocked:architect` with both outputs.

## 6. Spot-check list for Gate 2 (INFERENCE items)
GS08 versions · SBR09/CLP06 filing indicators per plan type · place of service `02` · 277CA BHT and STC layout, `WQ`/`U` action codes · CLP02 status codes · MOA for claim-level RARCs · BPR for zero-payment remits · TRN03 format.
