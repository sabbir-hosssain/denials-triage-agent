"""The human decision queue and the audit log (story #33; docs/SPEC.md §9).

A billing specialist is shown a proposal with its evidence and records `accept`, `override(route, reason)` or
`escalate`. Only those decisions are written, to a hash-chained log. Nothing here acts on a claim.

The dependency runs one way (invariant 2): this package reads the agent's replayed runs; `triage.agent` never
imports it. It never calls a model and computes no amount: money is copied from the proposal as it stands.
"""
