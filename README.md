# denials-triage-agent

An AI agent that triages healthcare claim denials from synthetic X12 835 remits, explains the root cause with cited evidence, and proposes a route. A billing specialist decides. It comes with a payer simulator that writes 837P, 277CA and 835 files for a set of scenarios, each labelled with *why* the claim was rejected, denied or adjusted. Synthetic data only.

*The claim says what was done; the remit says what was paid; the agent explains the gap and a person decides what to do about it.*

## The result, stated narrowly

On the held-out test split (test, n=14) the agent's whole margin over a rule-based baseline is 2 routes: S-001 and S-022, 220.00 of the 1480.60 dollars at stake. The agent made no route error of its own on that split. On root cause the agent and the baseline tie, and that tie says little about the agent, for the reason below.

**Why the baseline ties on root cause.** The baseline is perfect on root cause on this corpus by construction: the scenarios are generated from payer rules whose codes `data/codes/mapping.yaml` classifies, and the baseline reads the same mapping. So hard gate 4 (`scoring/gates.yaml`, `docs/SPEC.md` §11) asks only that the agent's root-cause score be at least the baseline's, and that its dollar-weighted route accuracy be strictly above the baseline's (ruling in `decisions/gate-2b.md`). A tie on root cause is the ceiling. The route is the comparison that carries information.

| Test split (test, n=14; one recorded run per scenario) | Agent | Baseline |
|---|---|---|
| Root cause right | 14/14 | 14/14 |
| Route right | 14/14 | 12/14 |
| Dollar-weighted route: dollars at stake on the scenarios routed right | 1480.60/1480.60 | 1260.60/1480.60 |
| Trap scenarios called a denial (a normal adjustment mistaken for one) | 0 of 4 | 0 of 4 |
| Grounding check passed | 14/14 | n/a |

The 2 routes, as `results/report.md` lists them:

- S-001, a late claim: the baseline said `appeal`, the label says `write_off`. The baseline takes the first route its table allows for the class. The agent called `find_prior_claims`, found no earlier submission to appeal with, and proposed `write_off`.
- S-022, coverage that had ended: the baseline said `investigate`, the label says `bill_other_payer`. The agent called `get_coverage`, which shows another plan active on the service date.

Both are cases where the route depends on evidence that a code table does not hold (INFERENCE, recorded in `decisions/m3-close.md`).

### What this result does not show

- **Small and synthetic.** The corpus is 40 synthetic scenarios with fictional payers. One scenario moves a test-split rate by about 7 points. This is a demo, not a benchmark.
- **The test split is spent.** It was held out, run for the reference (1 recorded run per scenario), then 3 more times per scenario to see how far the answers move. Root cause, route, denial flag and grounding verdict were the same in all 4 runs for 14 of 14 test scenarios (`results/report.md`, Variance). The split has now been run and read, so any later change scored on it is not a held-out result.
- **Dev is saturated.** The prompt was tuned on the dev split (dev, n=26), where the agent now has every root cause and every route right. Those are not held-out figures. With the test split spent and dev saturated, no held-out data remains for future prompt changes.
- **The abstain example in the prompt.** The prompt's generic abstain example has the same structure as one dev scenario and one test scenario (`results/report.md`, Limits; noted by the reviewer of story #34). The prompt names no scenario, code or payer, but that test scenario is not a clean test of abstention.
- **One model, one day.** Every run of the test split was made on one day against one model version, and the runs are compared on those fields, not on their wording (`results/report.md`, Limits).

Every metric, the hard gates, the variance runs and the full list of limits are in [results/report.md](results/report.md).

## How it works

- **Code computes.** The simulator and the tools work out every amount, balance and dollars-at-stake figure. The agent copies amounts from tool results.
- **The agent proposes.** It reads one scenario through read-only tools and returns a root cause and a route, with a tool call cited for every statement. A grounding checker fails any proposal whose citations or numbers do not check out. The agent has no tool that can resubmit, appeal, write off or bill.
- **A person decides.** A billing specialist accepts, overrides or escalates each proposal. Only those decisions go into a hash-chained audit log.

```
scenario spec and label -> payer simulator (YAML rules) -> 837P, 277CA and 835 files
  -> read-only tools -> agent -> cited proposal -> human decision queue -> audit log
  -> scorer: agent and rule-based baseline against the labels
```

Explainer: [viewer/explainer.html](viewer/explainer.html), a short page for readers new to denials work (a page of the static viewer).

More: [viewer/how-it-works.html](viewer/how-it-works.html) (a page of the static viewer), `docs/SPEC.md` (the design), `docs/TOOLS.md` (the tools), `docs/X12_SUBSET.md` (the file subset), `docs/RCM_PRIMER.md` (the billing terms).

## Run it

Replay only: these commands call no model and need no key. They replay the recordings committed under `recordings/`.

```
uv sync
make demo      # each recorded proposal with its evidence, scripted decisions, the audit log check
make traces    # one line of JSON per recorded run
make viewer    # build the static pages and serve them on this machine
make score     # agent and baseline against the labels
uv run pytest -q
```

The walk-through, with what each command shows, is [docs/DEMO.md](docs/DEMO.md). How the labels were written and their known limits: [data/labels_card.md](data/labels_card.md).

## Who checked what

The checks here are tests and CI jobs, except where the table says a claim rests on someone's word; then it says whose. No record says that anyone with X12 or billing experience checked anything here (`docs/gate-2-packet.md`, `data/labels_card.md`).

| Claim | Checked by | Source |
|---|---|---|
| Every figure in the results report | A test works each one out again from the recordings and compares the page with it. No person re-derived them. | `tests/scoring/test_report.py`; `results/report.md` (How this page is made) |
| Every number in this README, in the walk-through and on the How it works page | A test works each one out from the files under `results/` and fails on any number it cannot. | `tests/test_readme.py` |
| The hard gates | The scorer decides gates 1, 3, 4 and 5 in CI job `score-replay`. Other CI jobs enforce gates 2 and 6. | `results/report.md` (Hard gates); `scoring/gates.yaml`; `.github/workflows/ci.yml` |
| X12 837P and 835 files | A pinned open-source parser (x12sdk) reads every generated file, and key values are compared, in CI job `oracle-conformance`. They were not checked against the X12 implementation guides, which were not available to this build. The contract also planned a spot-check by the architect at Gate 2 for every X12 file type. The Gate 2 packet put rendered 835 files and a list of X12 choices in front of the architect, and says that no person with billing or X12 experience had read any of it. STATED by the architect, with the date in the record: the packet's decisions were accepted as recommended, and line-level denials and a filing indicator were confirmed. The record of that gate does not mention a spot-check of a file. It does say that the changes accepted with the packet came from a check of all 40 labels against `data/scenarios/` and `data/x12/`, and it does not say who made that check: UNKNOWN. At Gate 3 the architect, with AI assistance, spot-checked one 837P, that of S-010, and recorded a known limit: it leaves the patient's birth date out, which is arguably a structural error for an earlier acknowledgment to report rather than a 277CA rejection; a wrong birth date would be the more realistic case (STATED by the architect, with the date in the record). No record says that anyone with X12 or billing experience checked these files. | `docs/X12_SUBSET.md`; `tests/x12/test_oracle.py`; `docs/gate-2-packet.md`; `decisions/gate-2.md`; `decisions/gate-3.md`; `data/labels_card.md` |
| X12 277CA files | That parser does not cover this file type, so no outside parser reads them. This project's own golden-file and structural tests check them. The contract also planned the architect's Gate 2 spot-check. The Gate 2 packet pointed the architect at the status lines of one 277CA file and noted that it has no oracle. The record of that gate holds the architect's acceptances and does not mention a spot-check of a 277CA file. It does say that the changes accepted with the packet came from a check of all 40 labels against `data/scenarios/` and `data/x12/`, the folder that holds the 277CA files, and it does not say who made that check: UNKNOWN. At Gate 3 the architect, with AI assistance, spot-checked one 277CA, the rejection of S-010, and recorded known limits: the rejection is for a missing birth date, which is arguably a structural error rather than a 277CA case (a wrong birth date would be more realistic); the status line carries no entity component; and the file has no summary of claim counts and amounts (STATED by the architect, with the date in the record). No record says that anyone with X12 or billing experience checked these files. | `decisions/M0.md`; `docs/SPEC.md`; `docs/gate-2-packet.md`; `decisions/gate-2.md`; `decisions/gate-3.md`; `data/labels_card.md`; `tests/x12/test_render_277ca.py` |
| The labels (root cause and route) | Written by a non-biller with AI help. Nobody with billing experience has certified them. STATED by the author and not independently verified: they were written without reading the agent, its tools or its prompts. | `data/labels_card.md`; `decisions/28.md` |
| The code-to-class mapping | Every row is an inference by a non-biller with AI help. | `data/labels_card.md`; `decisions/M0.md` |
| Code review | From the first dispatched run on, each story's pull request got a verdict from a separate AI reviewer agent, not from a person. The verdict is a comment on the pull request. The setup stories were delivered together in a pull request that the architect approved, with no reviewer verdict, and some gate and records pull requests also merged without a reviewer verdict. The harness report lists those pull requests. | `docs/HARNESS_DESIGN.md`; `docs/HARNESS.md` |
| Rulings on scope, gates and limits | STATED by the architect, a person, and recorded with their dates. | `decisions/gate-1.md`; `decisions/gate-2.md`; `decisions/gate-2b.md`; `decisions/m3-close.md`; `decisions/gate-3.md` |
| The list prices behind the cost estimate | STATED by the orchestrator of story #38, an AI agent. The report's builder did not open the pricing page. | `results/report.md` (Token usage) |

## Limits

- **The audit log.** `triage audit verify` checks the order and content of the entries that are in the log. It cannot tell that entries were cut from the end of the log, or that the whole log was rebuilt, unless a head hash noted earlier is passed with `--expect-head` (`decisions/33.md`). Nothing stores that head outside the log.
- **A run with no proposal never reaches the human queue.** When a run ends with no usable answer and no dollars-at-stake result, the review commands report it and stop; no person is shown it as a queue item (`decisions/33.md`). None occurred in the 108 logged dev and test runs (52 on dev, 56 on test; `results/dev-usage.json`, `results/test-usage.json`).
- **Grounded is not the same as true.** A grounded proposal is one whose citations and numbers check out. The checker's known false passes and false failures are listed in `results/report.md` (Limits) and `decisions/32.md`.
- **Labels and routes are judgement calls.** `data/labels_card.md` lists them and the corpus's other limits. The evidence each label expects is not scored.
- **Cost.** An estimated $0.0403 per scenario (test, n=14), from list prices: an estimate, not a billed amount.
- **Patient detail in tool results.** The tools return patient IDs and never names. `get_claim` does return the synthetic patient's birth date, sex and address, and `make demo` prints tool results as the tools gave them (`docs/TOOLS.md`, `decisions/39.md`). The viewer pages leave those fields of a patient out and say so on each call; a provider's address stays (`decisions/100.md`).

## What not to claim

From `docs/SPEC.md` §12 and `decisions/M0.md`:

- **No conformance with the X12 implementation guides (TR3).** The files are a teaching subset; the guides were not available to this build (`docs/X12_SUBSET.md`).
- **No accuracy on real-world remits.** Everything is synthetic: the provider (TeleHealthSH), the payers (SH Plan A, B and C), their rules, the patients and the claims are invented. There are no real payer rules, claims, remits or PHI here.
- **No operational savings.** Dollars at stake is not a forecast of what an appeal recovers (`data/labels_card.md`).
- **Not for production or real claims.** The agent takes no action. There is no live payer or clearinghouse here, and no real codes beyond the public code sets.
- **Nothing beyond triage.** No appeal letters, and no eligibility, payment posting, underpayment detection or prior auth workflows.
- **No endorsement by X12.** The code descriptions in `data/codes/` are this project's own short wording, not X12 text, and no CPT codes are used (`decisions/M0.md`, `decisions/gate-1.md`).
- **No result without its size.** Results are reported with the corpus size and split beside them.

## Credit

Prototyped by Sabbir Hossain with AI coding assistants (Claude) under an architect-defined harness. The code, tests and documents were built by AI coding agents (Claude Code subagents) under that architect-defined harness: `docs/HARNESS_DESIGN.md` is the harness and `docs/HARNESS.md` is its report.

MIT License.
