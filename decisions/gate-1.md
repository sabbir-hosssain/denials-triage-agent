# Gate 1 — architect decisions

Packet: docs/gate-1-packet.md (PR #42). Tags: FACT (with source) · STATED (architect) · INFERENCE · UNKNOWN.

| Date | Decision | Why | Reversible |
|---|---|---|---|
| 2026-12-07 | **#11 (E0.4), X12 reuse: option B.** Keep CARC/RARC/group/claim-status code values with this project's own gists and source links, as committed in `data/codes/`. The architect emails ip@x12.org before Gate 3; the go-public decision at Gate 3 is made with that answer, or its absence, in hand. Tracked as an architect action for Gate 3. | STATED by the architect, 7 Dec 2026 10:27 ET ("your recommendation"). The repo stays private until Gate 3, so M1–M3 aren't blocked. | Y (option C stays available until Gate 3) |
| 2026-12-07 | **#11 (E0.4), code lists and mapping approved as proposed**: 31 CARC, 18 RARC, 4 group codes, 6 claim status categories + 9 status codes, `mapping.yaml` (39 rows, 6 ambiguity candidates), HCPCS L2 / `ZZ` / ICD-10-CM choices. INFERENCE HCPCS and ICD codes are still verified in E3.1 (#24). | STATED: the recommendation the architect accepted was "approve the mapping as is" (packet §6). | Y via architect-approved PR |
| 2026-12-07 | **Schema defaults kept (packet §7, all four):** RARCs on line/claim, not adjustment; the extra X12 fields; `dollars_at_stake` = charge − paid (835) or total_charge (277CA rejection); `npi_like` must fail the NPI check digit. | STATED, 7 Dec 2026 ("all defaults"). | N after merge (protected) |
| 2026-12-07 | Gate 1 settings actions (packet §8: label, secrets, local files, strict branch protection, Pages, spend limit, merge) are **not done yet**. PR #42 stays open until they are. | STATED, 7 Dec 2026. FACT: GitHub API on 7 Dec shows `main` unprotected, PR #42 unlabelled, `allow_auto_merge: false`. | n/a |
| 2026-12-07 | Architect minutes and Console spend for Phase 0 + Gate 1: **pending**; asked again when the settings actions are done. | STATED: "leave it for now". | n/a |
