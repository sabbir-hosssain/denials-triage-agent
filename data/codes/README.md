# data/codes — frozen code subsets (E0.4 proposal → approved at Gate 1)

Protected path. Every code the simulator emits, the agent looks up or the baseline maps comes from these files and nowhere else (CLAUDE.md invariant 8).

| File | What | Source of the code values | Descriptions |
|---|---|---|---|
| `group.yaml` | Claim adjustment group codes (CO, PR, OA, PI) | X12 external code list 974, https://x12.org/codes/claim-adjustment-group-codes | Our own words |
| `carc.yaml` | 31 Claim Adjustment Reason Codes | X12 external code list 139, https://x12.org/codes/claim-adjustment-reason-codes | Our own words |
| `rarc.yaml` | 18 Remittance Advice Remark Codes | X12 external code list 411 (maintained by CMS), https://x12.org/codes/remittance-advice-remark-codes | Our own words |
| `claim_status.yaml` | 277CA claim status categories and codes | X12 external code lists 507 and 508, https://x12.org/codes | Our own words |
| `mapping.yaml` | (group, CARC [, RARC]) → root-cause class | This project's editorial judgement | n/a |
| `hcpcs_l2.yaml` | HCPCS Level II procedure codes | CMS HCPCS Level II, https://www.cms.gov/medicare/coding-billing/healthcare-common-procedure-system | Our own words |
| `zz_fictional.yaml` | Fictional `ZZnnn` procedure codes | Invented for this demo | Invented |
| `icd10cm.yaml` | ICD-10-CM diagnosis codes | CDC/CMS ICD-10-CM, https://www.cdc.gov/nchs/icd/icd-10-cm/ | Our own words |

## How these lists were written
- Code values and active status were checked against the public x12.org list pages on 30 Nov 2026. Only the code values are used here. **No X12 or CMS description text is copied or paraphrased line by line.** Each description is a short gist in this project's own words, written for a reader who doesn't know the code. The official text lives at the source link.
- Each mapping to a root-cause class is INFERENCE from general revenue-cycle knowledge, by a non-biller with AI help. It isn't a payer's rule or a certified coder's judgement. The architect spot-checks it at Gate 2.
- No CPT codes, ever (AMA-licensed). E/M-style visits use the fictional `ZZ` namespace.

## Reuse terms (E0.4 finding, open at Gate 1)
X12's IP policy lists external code lists among the X12 products, and those require a license or written permission to reproduce, distribute or reference (https://x12.org/products/ip-use). It shows no carve-out for bare code values. Whether listing code values like these, without X12 text, needs permission is a legal question this project doesn't answer. The architect decides at Gate 1 (decisions/M0.md; the blocked:architect E0.4 story). The repo stays private until that decision.
