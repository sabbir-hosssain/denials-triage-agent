# HARNESS DESIGN v3 — how the agents build denials-triage-agent

> Protected after Gate 1. v3 = harness v2 (FACT: recall-investigation-agent `docs/HARNESS_DESIGN.md` at 9abde60) plus the eight lessons in its `docs/HARNESS.md` "What I'd change" plus the v3 changes (H3–H5, H14). Changes from v2 are marked **[v3]**.
> Principle: **the gate goes where the irreversibility is.** The harness applies to itself the same rule the product applies to the agent.

## 1. Roles (Claude Code subagents, `.claude/agents/`)
| Role | Does | Never does | Model (start) |
|---|---|---|---|
| **orchestrator** | Picks the next `ready` story per lane, dispatches roles, verifies reports against GitHub and the tree, merges, closes stories and epics, writes STATE.md and HARNESS.md, stops at stop conditions | Writes product code; edits protected paths; merges on a report alone | sonnet |
| **builder** | One story, one branch, one worktree; tests first; PR with the task checklist and attempt log | Comments on or edits issues; touches files outside its lane without saying why; weakens tests; edits protected paths; uses a closing keyword | default (strongest available) |
| **reviewer** | Fresh context; runs the checks in the PR's own scratch worktree; checks tasks, invariants, test integrity, sources, scope; verdict as label + comment quoting the head SHA and test count | Writes code; reviews on `main` or in a lane worktree | sonnet |
| **data-author** | Universe, scenarios, labels, generator config, data-validation tests | Writes product code; reads the agent, tools or prompt to fit labels to behaviour | sonnet |

**[v3] Two reviewers (H4).** Up to two reviewer instances at once, each in `.claude/worktrees/review-<PR>`. The orchestrator logs each PR's review queue time in M1. If the M1 median is under one dispatch cycle, M3 runs one reviewer.

## 2. Lanes, worktrees and the loop
**[v3] Five lanes (H3).** At most five active stories at once, one per lane. Lanes never write each other's paths.

| Lane | Role | Worktree | Owns (write) |
|---|---|---|---|
| `lane:data` | data-author | `.claude/worktrees/data` | `data/universe/**`, `data/scenarios/**`, `data/generator/**`, `data/labels_card.md`, `tests/data/**` |
| `lane:x12` | builder | `.claude/worktrees/x12` | `src/triage/x12/**`, `tests/x12/**`, `tests/fixtures/x12/**` |
| `lane:sim` | builder | `.claude/worktrees/sim` | `src/triage/sim/**`, `src/triage/codes.py`, `tests/sim/**` |
| `lane:agent` | builder | `.claude/worktrees/agent` | `src/triage/tools/**`, `src/triage/agent/**`, `src/triage/review/**`, `src/triage/cli.py`, `prompts/**` (new files only), `recordings/**`, `tests/agent/**` |
| `lane:scoring` | builder | `.claude/worktrees/scoring` | `src/triage/baseline/**`, `scoring/*.py`, `results/**`, `viewer/**`, `tests/scoring/**` |

**Shared files created on main at bootstrap (lesson 4):** `src/triage/schema.py` (protected), `src/triage/codes.py` (stub; `lane:sim` owns it, everyone imports it), `src/triage/cli.py` (stub; `lane:agent` owns it; other lanes add subcommands, never redefine). Cross-lane constants live in one of these, never in two lanes.

```
orchestrator: read STATE.md → for each lane with no active story:
  pick the lowest-numbered ready type:story with hard dependencies closed (inferred ones may be open)
  → label in-progress → dispatch (issue number + full body + worktree path + "read CLAUDE.md")
  → PR opened ("Part of #N") → CI → reviewer (PR number + optional "check also" list; ≤2 reviewers at once)
  → changes requested? → same role, fix round += 1 (max 2) → else blocked:architect with options
  → MERGE CHECK (all on GitHub, not from reports):
       CI green on the head SHA · label reviewer-approved · a verdict comment quoting that SHA and a test count
       · inferred dependencies merged and the affected tasks re-checked
       · branch up to date with main (strict branch protection enforces it [v3, lesson 1])
  → orchestrator rewrites STATE.md on the PR branch → squash merge → close the story explicitly
  → close the epic when all its sub-issues are closed → record metrics → next
```
- **Carrier for model-input changes:** a story that changes what the model sees (universe data, a tool output or description, the live prompt) invalidates every recording key. Such stories merge, after review, into a milestone carrier branch; approval in the carrier meets hard dependencies; the carrier merges to `main` with its re-recording, so `main` stays green.
- **Verify reports by rule.** Any ID, count or case an agent cites is checked against the file or GitHub before it goes into STATE.md, a packet or HARNESS.md.
- **Stop-and-ask inside a lane:** a builder that finds its tasks conflict with another rule stops, lists the knock-on effects and changes nothing; the orchestrator decides or escalates.
- **[v3] Oracle disagreements:** if our X12 output and x12sdk disagree, the builder stops and reports both outputs; the orchestrator files `blocked:architect`. Neither side is changed to match.

## 3. [v3] Epics, stories and tasks (H5)
| Level | GitHub form | Dispatched? | Closed by |
|---|---|---|---|
| **Epic** | Issue labelled `type:epic` with milestone `M<k>`; its stories are **sub-issues** | No | Orchestrator, when every sub-issue is closed |
| **Story** | Issue labelled `type:story` + `lane:*` + `M<k>` (+ `ready`); one builder, one branch, one worktree, one PR | Yes | Orchestrator, after merge (PRs say "Part of #N") |
| **Task** | A checklist item in the story body; it is the acceptance criteria | No | Builder ticks it in the PR; reviewer verifies it |

Story template (issue body):
```
Parent epic: #<epic>  (also linked as a sub-issue)
Depends on: hard #<n>[, #<n>] · inferred #<n> (re-check tasks at merge)
Context: 2–4 lines with links to SPEC/TOOLS/X12_SUBSET sections on main
Expected files: <paths>, tests/<...>, decisions/<this-issue>.md
Tasks (AC):
- [ ] ...
- [ ] Tests written first and passing
- [ ] decisions/<n>.md (date | decision | why | reversible?)
Out of scope: ...
```

## 4. Labels
`ready` · `in-progress` · `needs-review` · `reviewer-approved` · `changes-requested` · `blocked:architect` · `scope-question` · `architect-approved` (architect only) · `M0` … `M4` · **[v3]** `lane:data` · `lane:x12` · `lane:sim` · `lane:agent` · `lane:scoring` · `type:epic` · `type:story`

## 5. Stop conditions
1. The milestone's exit criteria pass on `main`.
2. A gate is reached (Gate 1 after M0, Gate 2 after M2, Gate 3 after M4).
3. The run cap is reached (~150 turns or 3 hours per milestone run).
4. Every remaining story in the milestone is blocked.
5. A hard-gate failure on `main`: fixing `main` comes first.

## 6. Gates
**Deterministic:**
| Gate | Mechanism |
|---|---|
| Single commands | Hook `.claude/hooks/block_heredoc.py` blocks Bash commands containing a heredoc; use the Write tool or `--body-file` (v2 lesson: prose alone didn't stop heredocs; a hook did) |
| Protected paths | Hook `.claude/hooks/protect_paths.py` blocks Edit/Write on `.claude/protected-paths.txt` globs. Workflow `protected-paths.yml` fails PRs touching them unless labelled `architect-approved` |
| Locked scenarios | After Gate 2, `data/scenarios/LOCKED` exists; the hook and CI then protect `data/scenarios/**`, `data/universe/**` and `data/generator/**` |
| Redaction | `scripts/redaction_check.py` (whole-word, fail-closed in CI) with the `REDACTION_DENYLIST` secret, or the local gitignored `.redaction-denylist` |
| **[v3]** Oracle pin | `scripts/oracle_pin_check.py` (CI job `oracle-pin`): x12sdk must be exactly `3.2.0`, dev-only, in `pyproject.toml` and `uv.lock` |
| **[v3]** Oracle conformance | CI job `oracle-conformance`: x12sdk parses every generated 837P and 835; key values match (X12_SUBSET §5) |
| **[v3]** Invariants | CI job `invariants`: balancing checks on every generated remit (SPEC §3) |
| Product invariants | Architecture test, read-only proof, grounding checker, hard scoring gates (SPEC §11) |
| Context | SessionStart hook re-injects CLAUDE.md's invariants and STATE.md on startup, resume, clear, compact and fork |

**Protected paths:** `CLAUDE.md`, `docs/SPEC.md`, `docs/HARNESS_DESIGN.md`, `docs/TOOLS.md`, `docs/X12_SUBSET.md`, `docs/RCM_PRIMER.md`, `docs/adr/*`, `src/triage/schema.py`, `config/payer_rules.schema.json`, `data/labels.schema.json`, `data/codes/*`, `scoring/gates.yaml`, `.claude/settings.json`, `.claude/hooks/*`, `.claude/agents/*`, `.claude/protected-paths.txt`, `.github/workflows/*`, `scripts/redaction_check.py`, `scripts/protected_paths_check.py`, `scripts/oracle_pin_check.py`, plus the locked data after Gate 2.

**Human:** Gate 1, Gate 2, Gate 3, and `blocked:architect` items, batched at gates unless every lane is stopped.

## 7. Context engineering rules
1. No agent relies on chat history. Each starts with CLAUDE.md + its role brief + one story. Handoffs go through PRs, issue comments (orchestrator only), STATE.md and `decisions/`.
2. CLAUDE.md stays under ~60 lines; detail lives in `docs/` and is read on demand.
3. STATE.md is one screen, rewritten (never appended) by the orchestrator only, on the PR branch before merge.
4. Each story lists its expected files, always including `decisions/<n>.md` and the test file. No story's only files are protected.
5. ADRs are final once accepted; agents cite them and never re-argue them.
6. After a compaction, the SessionStart hook re-injects the invariants and STATE.md.
7. Decisions: one file per story, `decisions/<n>.md`: `date | decision | why | reversible`. Bootstrap uses `decisions/M0.md`; gates use `decisions/gate-<n>.md`.
8. Briefs ask for plain single commands: no chained commands, heredocs or wrapper scripts. A blocked command is reported, never worked around.
9. Issues cite only files on `main`.
10. **[v3, lesson 7]** Classifier-, scanner- and corpus-style stories are framed as a labelled corpus plus stated limits in their tasks from the start.
11. **[v3, lesson 5]** An escalation that rests on an unconfirmed inference waits for one clean retry later in the run.
12. **[v3, lesson 6]** Reviewers require a source for every claim about who checked what, not only for numbers.

## 8. Definition of done (per story)
Tasks checked in the PR · tests added and passing · CI green on the head SHA · reviewer verdict on GitHub (label + comment with SHA and test count) · decisions recorded · STATE.md rewritten by the orchestrator at merge.

## 9. Harness metrics (`docs/HARNESS.md`, per milestone)
Stories closed · median fix rounds · escalations · blocking reviewer catches by category · orchestrator catches · hard-gate failures on `main` · parallel-lane utilisation · **[v3]** review queue time (to evaluate H4) · **[v3]** oracle disagreements · test count · wall-clock · live model calls. **Per gate:** architect minutes and Console spend, asked for and logged by the orchestrator in `decisions/gate-<n>.md` and HARNESS.md at the gate (lesson 8).

## 10. Failure playbook
| Symptom | Response |
|---|---|
| Builder loops | Stop after 2 fix rounds; escalate with a diagnosis |
| A test passes only after weakening | Reviewer rejects; repeat offences logged as a harness defect |
| A scoring gate regresses | Fix code or prompt (a new prompt version file); never labels or gates |
| Oracle and our parser disagree | Stop; `blocked:architect` with both outputs; neither side changed |
| A report doesn't match GitHub or the tree | Orchestrator re-derives; logs an orchestrator catch |
| Merge conflict between lanes | The later PR merges main in; check whether the lane split needs fixing |
| Scope pressure | `scope-question` issue; continue with the in-scope minimum; cut order in docs/PLAN.md §2 |
| A live step needs the key | Use the invariant 10 prefix only; if the key is missing, `blocked:architect` |
| A command is blocked by the environment | Report it in the PR; never wrap or work around it |
