# denials-triage-agent — agent constitution

Read this, then STATE.md, then your story issue. Nothing else unless the story needs it.

## What this is
A public demo with two parts. (1) A synthetic claims sandbox: scenario specs → canonical claims → a payer simulator with YAML rules → X12 837P, 277CA and 835 files, each scenario labelled with *why* it was rejected, denied or adjusted. (2) A denials triage agent: read-only tools over the 835 → a cited `TriageProposal` (root cause + route) → a billing specialist decides → hash-chained audit of human decisions. Spec: docs/SPEC.md. Tools: docs/TOOLS.md. X12: docs/X12_SUBSET.md. Domain: docs/RCM_PRIMER.md. Plan: docs/PLAN.md. Process: docs/HARNESS_DESIGN.md.

## Invariants
1. The agent never computes money. Code (simulator, tools) computes every amount, balance and dollars-at-stake figure; the proposal copies it from a tool result.
2. The agent has no action, write or network tools. src/triage/agent/ never imports review/, audit or any writer. It cannot resubmit, appeal, write off or bill.
3. Every proposal claim cites a tool call from the same run, and every number in the rationale appears in a cited result. Never relax the grounding checker to make a scenario pass.
4. Tools return patient IDs, never names. The model never sees patient names.
5. CI never calls a live model: REPLAY only; a missing recording is a failure. Send no sampling parameters; tool_choice auto.
6. Every remit balances: per line and per claim, charge − paid = Σ adjustments; remit total = Σ claim payments. Code that breaks this is wrong, not the invariant.
7. X12 segments only as listed in docs/X12_SUBSET.md; ISA15 = T. If our output and the x12sdk oracle disagree, stop and report both; fix neither side to match. The oracle is a dev-only dependency, pinned; never upgrade it.
8. Codes only from data/codes/ (no CPT, ever). Payers SH Plan A/B/C, provider TeleHealthSH; synthetic data only; `<repo-root>` instead of personal paths.
9. Don't edit protected paths (.claude/protected-paths.txt). Need to? Open a blocked:architect issue. Fix failures in code or a new prompt version; never change labels, gates, tests or the oracle to pass. Tests pin outcomes, not tuned values.
10. The key lives only in <repo-root>/.env. Live steps start with: env -u ANTHROPIC_API_KEY uv run --env-file <repo-root>/.env … Never read, print or export it.
11. PRs say "Part of #N", never a closing keyword. Only the orchestrator closes issues.

## Commands
- uv sync · uv run ruff check . · uv run pytest -q
- make corpus · make oracle · make score · make demo · make traces
- uv run python scripts/redaction_check.py
Run commands one at a time: no chains, heredocs or wrapper scripts. If a command is blocked, report it in the PR.

## Lanes (write only your own paths; HARNESS_DESIGN §2)
- lane:data → data/universe/, data/scenarios/, data/generator/, data/labels_card.md, tests/data/
- lane:x12 → src/triage/x12/, tests/x12/, tests/fixtures/x12/
- lane:sim → src/triage/sim/, tests/sim/
- lane:agent → src/triage/tools/, src/triage/agent/, src/triage/review/, prompts/ (new files only), tests/agent/
- lane:scoring → src/triage/baseline/, scoring/*.py, results/, viewer/, tests/scoring/
- shared, protected: src/triage/schema.py, docs/*.md contracts, config/payer_rules.schema.json, data/labels.schema.json, data/codes/
- shared, owned: src/triage/cli.py (lane:agent; others add subcommands, never redefine) · src/triage/codes.py (lane:sim; loader for data/codes/)

## Definition of done (per story)
Tasks checked in the PR · tests added first and passing · CI green on the head SHA · reviewer verdict on GitHub (label + comment quoting the SHA and test count) · decisions/<n>.md written · STATE.md rewritten by the orchestrator at merge (nobody else touches it).

## Style
Python 3.12, type hints, Pydantic v2, `Decimal` for money (never float), small functions, no frameworks beyond the SPEC stack. Prefer boring code.
