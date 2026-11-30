# RCM Primer for Agents

> Domain grounding for every agent in this build. Protected after Gate 1. If anything here conflicts with `docs/SPEC.md`, the spec wins.
> **Source tags:**
> - **[Guide]** = *A practical guide to revenue cycle automation* (Stedi, 16 Jul 2025), held in the architect's project notes, not in this repo
> - **[Outside]** = general industry knowledge not in project sources; treat it as INFERENCE until the Gate 2 spot-check

## 1. The critical path, and where this build sits
The revenue cycle's critical path runs: enrollment → eligibility → charge capture → claim submission (837) → claim acknowledgment (277CA) → remittance (835) → revenue recovery. [Guide]

This build covers **claim submission → acknowledgment → remittance**, and what happens after a denial.

**Players** [Guide]:
- **Provider:** delivers care and wants to get paid. Here, TeleHealthSH.
- **Payer:** decides what to pay. Here, SH Plan A/B/C.
- **Clearinghouse:** routes transactions and checks they are valid X12. Simulated here.
- **Billing platform:** where billing staff work. Here, the agent and the decision queue.

## 2. Rejection is not denial (the most important distinction)
- **Rejection:** the claim failed the payer's format or data checks and **was never processed**. It is reported on a 277CA. Fix it and resubmit. [Guide, Step 4]
- **Acceptance (277CA):** the claim got into the payer's system. It does **not** mean the claim was approved or paid. [Guide, Step 4]
- **Denial:** the claim **was processed but not paid**, usually because the service wasn't covered or approved. It is reported on the 835. [Guide, Step 5]
- **The 835 is the final word:** what was paid and when, what was denied and why, and what the patient owes. [Guide, Step 5]
- **After a denial:** if it was wrong or preventable, correct and resubmit. Otherwise appeal, escalate, or bill the patient; the steps depend on the payer and the plan. [Guide, Step 5]

## 3. How an 835 explains money [Outside]
- **Claim level:** billed charge, amount paid, and patient responsibility.
- **Adjustments:** each one has a **group code**, a **CARC** (Claim Adjustment Reason Code: why the amount differs from the bill) and an amount. A **RARC** (Remittance Advice Remark Code) can add explanation; on an 835 it sits on the line or the claim, not on the adjustment itself.
- **Group codes:**
  - `CO`: contractual obligation; the provider absorbs it and can't bill the patient
  - `PR`: patient responsibility (deductible, coinsurance, copay)
  - `OA`: other adjustments
  - `PI`: payer-initiated reduction
- **Reading order:** group code first, then CARC, then any RARC.
- **Balancing:** for every claim and every line, `charge − paid = sum of adjustments`.
- **Code lists:** X12 maintains the CARC list; CMS maintains the RARC list. Both are updated several times a year. **Use only the frozen subset in `data/codes/`.**

## 4. Traps that look like denials but aren't [Outside]
1. **A contractual write-down (`CO`)** on a claim that otherwise paid is a normal adjustment from the payer's fee schedule, not a denial. Correct route: `no_action`.
2. **Patient cost share (`PR`)** is the patient's portion, not a payer denial. Correct route: bill the patient after posting.

An agent that calls these denials creates useless work. The spec's hard gate 3 tests for exactly this.

## 5. Common denial causes in this build's taxonomy [Outside]
- **Coverage inactive:** eligibility wasn't checked, or coverage changed. The guide stresses checking eligibility before visits to prevent denials. [Guide, Step 1]
- **Prior auth missing:** some services need payer approval before a valid claim can be submitted. [Guide, Step 4]
- **Timely filing:** the claim was submitted after the payer's deadline.
- **Duplicate claim:** the same service was already submitted.
- **Non-covered service:** the plan doesn't cover it.
- **Coding or bundling:** a line is treated as included in another line.
- **Missing information:** the payer needs data that wasn't sent; usually explained by a RARC.
- **Other payer primary:** coordination of benefits puts another plan first. The guide's discovery and COB checks are the recovery path. [Guide, Steps 1 and 6]

## 6. Timing context [Guide, Step 5]
- An ERA usually arrives 7–20 business days after submission for approved claims.
- Claim status checks typically start at day 21 if nothing has arrived.

Build 3 doesn't simulate time, but labels may mention submission dates (for example, for timely filing).

## 7. Codes and licensing
- **CPT** codes are AMA-licensed. Don't use them. Use HCPCS Level II, ICD-10-CM, or the fictional `ZZ` namespace. [Guide] defines CPT, HCPCS and CDT; the licensing note is [Outside].
- The X12 implementation guides (TR3s) are paid documents and aren't available to this build. Our X12 is a teaching subset, checked by tests and the `x12sdk` oracle. [Outside]
- X12's code lists (CARC, group codes, claim status codes) and the RARC list it distributes are covered by X12's IP policy (FACT: https://x12.org/products/ip-use). This repo uses code values with its own short descriptions only; see `data/codes/README.md`.
