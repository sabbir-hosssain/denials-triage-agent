# denials-triage-agent

> **Status: under construction (private until Gate 3).** This README is a placeholder; story E6.1 writes the real one.

AI agent that triages healthcare claim denials from synthetic X12 835 remits, explains the root cause with cited evidence, and proposes a route; a billing specialist decides. Includes a scenario-driven payer simulator (837P/277CA/835), where each scenario is labelled with *why* the claim was rejected, denied or adjusted. Synthetic data only.

*The claim says what was done; the remit says what was paid; the agent explains the gap and a person decides what to do about it.*

## What this is not
- No real payer rules, claims, remits or PHI. The provider (TeleHealthSH) and payers (SH Plan A/B/C) are fictional, with invented rules.
- The X12 output is a teaching subset, checked by our tests and an open-source parser. It is **not** certified against the X12 implementation guides.
- Labels are written by a non-biller with AI help and spot-checked by the author, not by certified coders or billers.
- Results come from a small synthetic corpus with wide confidence intervals.

Prototyped by Sabbir Hossain with AI coding assistants (Claude) under an architect-defined harness.

MIT License.
