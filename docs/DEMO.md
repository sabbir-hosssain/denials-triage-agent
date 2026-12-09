# Demo walk-through

Replay only. Every command below replays recordings committed under `recordings/`. No model is called, no key is needed, and the data is synthetic.

## What you are about to see

On the held-out test split (test, n=14) the agent's whole margin over the rule-based baseline is 2 routes: S-001 and S-022, 220.00 of the 1480.60 dollars at stake. The agent made no route error of its own on that split. On root cause the agent and the baseline tie, because the baseline is perfect there by construction (`README.md` says why).

That test split is spent, and the dev split was used to tune the prompt. So read the demo as a worked example of the method on a small synthetic corpus, not as a measure of accuracy. The full results and their limits are in `results/report.md`.

## Before you start

You need `uv`. From the repo root (`<repo-root>`):

```
uv sync
```

## `make demo`: a proposal, its evidence, a decision, the audit log

```
make demo
```

For all 40 scenarios it prints the recorded proposal, in this order:

- whose proposal it is: the model's own, or an escalation that code built from an unusable answer;
- the patient ID, the proposed root cause and route, and the dollars at stake, copied from a tool result;
- the rationale, then each statement with the tool call it cites;
- the cited tool results, so each statement can be checked against its evidence.

It then records one scripted decision per proposal (accept, override and escalate in turn, by the reviewer ID REV-DEMO) in a throwaway log, verifies the hash chain, changes one entry in a copy of the log, and shows the check fail.

To read one scenario instead of all of them, name it:

```
uv run triage demo S-022
```

What to look for:

- **S-022.** The payer denied the claim because coverage had ended. `get_coverage` shows another plan active on the service date, so the agent proposes `bill_other_payer`. The baseline, which reads only the codes, says `investigate`.
- **S-001.** A claim denied as filed too late. `find_prior_claims` returns no earlier submission, so there is nothing to appeal with, and the agent proposes `write_off`. The baseline says `appeal`.
- **S-023.** A trap: the claim was paid and the only adjustment is a contractual write-down. The agent says it is not a denial and proposes `no_action`.

What it does not show:

- The decisions are scripted. Nobody reviewed these proposals in the demo run; a real review uses `triage review`, below.
- Tool results are printed as the tools gave them. `get_claim` includes the synthetic patient's birth date, sex and address. No patient name is printed (`decisions/33.md`, `decisions/39.md`).

## `make traces`: the raw runs

```
make traces
```

One line of JSON per recorded run: its tool calls with inputs and results, the final text, token counts, whose proposal it is, the proposal and its hash. It writes no file. The viewer reads its tool calls from this output.

## `make viewer`: the same runs as pages

```
make viewer
```

It builds static pages into `viewer/` from the same recordings, then serves them at `127.0.0.1:8000`, on this machine only. The pages are also committed, so you can open `viewer/index.html` from disk without running anything.

- `viewer/index.html`: every scenario with its label, the baseline's answer and the agent's, and the scorer's figures.
- `viewer/scenarios/`: one page per scenario, read top to bottom: the scenario, the payer's answer, the proposal with the tool calls it cites, the label, the baseline.
- `viewer/report.html`: the results report.
- `viewer/how-it-works.html`: the pipeline and how to read the scores.

Unlike `make demo`, the pages leave a patient's birth date, sex and address out of the tool results they show, and each call that had something left out says so. A provider's address stays (`decisions/100.md`).

A test compares the committed pages with a fresh build (`tests/scoring/test_viewer.py`). `decisions/m3-close.md` records that, when it was written, only the build step of this command had been run and the serve step had not.

## `make score`: the scorer

```
make score
```

It scores the agent and the baseline against the labels on both splits, from the recordings. CI runs the same scorer and fails if a hard gate fails (CI job `score-replay`).

## Deciding by hand

`make demo` never touches the real audit log. To record your own decisions:

```
uv run triage review list
uv run triage review show S-022
uv run triage review accept S-022 --reviewer REV-A
uv run triage audit verify
```

`override` takes `--route` and `--reason`; `escalate` passes the proposal on. The log is `<repo-root>/var/triage/audit.jsonl`, which git ignores. Only human decisions are written to it.

`verify` prints the head hash of the log. Keep it, and pass it next time with `--expect-head`: without it, `verify` cannot tell that entries were cut from the end of the log or that the whole log was rebuilt (`decisions/33.md`).

## Limits to keep in mind

- **The test split is spent and dev is saturated.** No held-out data remains for future prompt changes (`README.md`, `results/report.md`).
- **A run with no proposal never reaches the human queue.** The review commands report it and stop (`decisions/33.md`). None occurred in the 108 logged dev and test runs (`results/dev-usage.json`, `results/test-usage.json`).
- **Grounded is not the same as true.** The grounding check reads citations and numbers, not whether the reasoning is right (`results/report.md`, Limits).
- **The labels** were written by a non-biller with AI help, and nobody with billing experience has certified them (`data/labels_card.md`).

## What not to claim

From `docs/SPEC.md` §12 and `decisions/M0.md`:

- **No conformance with the X12 implementation guides (TR3).** The files are a teaching subset.
- **No accuracy on real-world remits.** Everything is synthetic: the provider, the payers, their rules, the patients and the claims are invented.
- **No operational savings.** Dollars at stake is not a forecast of what an appeal recovers.
- **Not for production or real claims.** The agent takes no action. There is no live payer or clearinghouse here, and no real codes beyond the public code sets.
- **Nothing beyond triage.** No appeal letters, and no eligibility, payment posting, underpayment detection or prior auth workflows.
- **No endorsement by X12.** The code descriptions in `data/codes/` are this project's own short wording, not X12 text, and no CPT codes are used (`decisions/M0.md`, `decisions/gate-1.md`).
- **No result without its size.** Results are reported with the corpus size and split beside them.

## Credit

Built by AI coding agents (Claude Code subagents) under an architect-defined harness: `docs/HARNESS_DESIGN.md` is the harness and `docs/HARNESS.md` is its report.
