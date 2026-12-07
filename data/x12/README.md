# data/x12: the generated corpus

Everything here is synthetic (`synthetic: true` in `meta.json` and `277ca.json`; every X12 file has ISA15 = `T`).
It is built by `make corpus` (`python -m data.generator.build`) from `data/scenarios/` and `data/universe/`, and a test
checks that the committed files equal a fresh build. Do not edit these files by hand.

One folder per scenario (`S-001` to `S-040`):

| File | Content |
|---|---|
| `837p.edi` | The claim as submitted (fields named in the spec's `omit_fields` are left off) |
| `277ca.edi`, `277ca.json` | The payer's acknowledgment: accepted, or rejected at the front end. The JSON is the canonical `Acknowledgment` (we do not parse 277CA) |
| `835.edi` | The remittance. Absent when the 277CA rejected the claim: a rejected claim is never processed, so no 835 exists |
| `meta.json` | Scenario ID, split, payer, the rules that fired, the label, and `dollars_at_stake` computed by code from the simulator output |

The label in `meta.json` is the hand-written label from the spec plus the computed dollars. See `data/labels_card.md`
for how labels were written and their limits.
