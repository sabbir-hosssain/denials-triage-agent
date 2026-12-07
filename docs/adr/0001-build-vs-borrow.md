# ADR-0001: Build vs borrow for the RCM sandbox

**Status:** Proposed (accepted at Gate 1). **Date:** 30 Nov 2026.

**Context.** The sandbox needs X12 generation and parsing, synthetic patients and claims, payer adjudication behaviour, and ideally a real clearinghouse. Research on 30 Nov 2026 found:
- Hosted clearinghouse sandboxes return canned or predefined responses.
- Open-source X12 libraries exist (for example x12sdk and openx12).
- Synthetic data generators exist (Synthea, plus commercial tools).
- No product found lets you script *why* a claim is denied and keep that cause as a ground-truth label, and the evaluation harness needs exactly that.

**Decision.** Own the core: data model, X12 subset, simulator and scenarios. Borrow only as a test oracle (`x12sdk==3.2.0`, dev-only, in one CI job). Defer hosted services (the Medicare Coverage Database API, a clearinghouse test mode) to later builds behind adapters.

**Consequences.**
- Positive: no runtime dependencies beyond the basics, no Gate 1 account work, deterministic CI, and full control over labels.
- Negative: more agent-built code, and X12 correctness rests on our tests plus the oracle. The 277CA has no oracle (FACT: x12sdk 3.2.0 supports 277 only as 005010X212, not 005010X214; `decisions/M0.md`).
- Revisit when Build 4 adds policy grounding, or when "works against a real clearinghouse" becomes a portfolio goal.

**Reversible?** Yes. Adapters can swap our simulator for a clearinghouse test mode later without changing the data model. INFERENCE: this holds only while `src/triage/schema.py` stays independent of how a claim is transmitted, so the X12 lane must never add transport fields to it.
