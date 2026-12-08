"""Hard gates (docs/SPEC.md §11) as scoring/gates.yaml states them. `python -m scoring.run --enforce-gates` (CI job
`score-replay`) exits non-zero when any result here is `fail`.

Every parameter is read from the `hard` block of scoring/gates.yaml; nothing is hard-coded here but what a
parameter means. A key or a value this module has not been taught raises `GateConfigError`: it never guesses.

A result has one of four statuses:
  pass           evaluated here, and met
  fail           evaluated here, and not met; or the thing that should enforce it is missing
  not_evaluated  needs an agent, and no agent exists in the tree. Never used once one exists.
  delegated      enforced by another required CI job, named in the detail. Not checked twice, never called a pass.

How each key is evaluated (decisions/37.md):
  grounding_pass_rate_min   1  proposals with a true grounding verdict / scenarios, over every scored split,
                               at least the parameter. No verdict at all, a missing proposal: fail.
  action_tools_max          2  delegated to the architecture test (job `test`, lane:agent). Fail when an agent
                               exists and tests/agent/ holds no test file.
  trap_false_positive_max   3  test-split trap scenarios the agent calls a denial, at most the parameter. A
                               test-split scenario with no proposal: fail.
  beats_baseline.<metric>   4  agent against baseline on the test split, one result per metric named; `true` means
                               strictly above, compared on exact numerators and denominators.
  replay_deterministic      5  two scorings of the same tree give the same score JSON, byte for byte; the runner
                               makes the second in a fresh interpreter.
  oracle_pass_rate_min      6  delegated to job `oracle-conformance`. Fail when no oracle-marked test exists.
  balancing_failures_max    6  delegated to job `invariants`. Fail when tests/data/test_invariants.py is missing.
One more result, `agent_run_complete`, is not a gates.yaml key: CLAUDE.md invariant 5 (a missing recording is a
failure). Once an agent exists, every scenario of every scored split needs a proposal.

"An agent exists" means: any file under src/triage/agent/ or recordings/ (bytecode caches aside).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from scoring.metrics import Ratio, Scores

GATES_FILE = Path(__file__).with_name("gates.yaml")
COMPLETE = "agent_run_complete"
AGENT, BASELINE, TEST = "agent", "baseline", "test"
NO_AGENT = "no agent exists yet (no file under src/triage/agent/ or recordings/)"
ORACLE_MARK = re.compile(r"^\s*(@pytest\.mark\.oracle\b|pytestmark\s*=.*\bpytest\.mark\.oracle\b)", re.MULTILINE)

Status = Literal["pass", "fail", "not_evaluated", "delegated"]


class GateConfigError(ValueError):
    """scoring/gates.yaml holds a key or a value this module does not know how to enforce."""


class GateResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    gate: str  # the SPEC §11 gate number, or "inv5"
    key: str  # the gates.yaml key (dotted under beats_baseline)
    status: Status
    detail: str


class Tree(BaseModel):
    """What the gates need to know about the checkout, read by `inspect_tree`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_exists: bool
    agent_tests: bool  # a test file under tests/agent/ (where the architecture test lives)
    invariants_test: bool  # tests/data/test_invariants.py, what CI job `invariants` runs
    oracle_tests: bool  # an oracle-marked test, what CI job `oracle-conformance` runs


def _has_file(folder: Path, pattern: str = "*") -> bool:
    return any(p.is_file() and "__pycache__" not in p.parts for p in folder.rglob(pattern))


def inspect_tree(root: Path) -> Tree:
    tests = root / "tests"
    return Tree(
        agent_exists=_has_file(root / "src" / "triage" / "agent") or _has_file(root / "recordings"),
        agent_tests=_has_file(tests / "agent", "test_*.py"),
        invariants_test=(tests / "data" / "test_invariants.py").is_file(),
        oracle_tests=any(ORACLE_MARK.search(p.read_text()) for p in sorted(tests.rglob("test_*.py"))),
    )


def load_hard(path: Path = GATES_FILE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text())["hard"]


# ---------------------------------------------------------------- parameters


def _number(key: str, value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise GateConfigError(f"{key}: expected a number, found {value!r}")
    return Decimal(str(value))


def _require(key: str, value: object, expected: Decimal) -> None:
    """A delegated gate's parameter must be the one value the other CI job enforces."""
    if _number(key, value) != expected:
        raise GateConfigError(f"{key}: the job that enforces this gate enforces {expected}, not {value!r}")


def _above(agent: Ratio, baseline: Ratio) -> bool:
    return agent.numerator * baseline.denominator > baseline.numerator * agent.denominator


def _at_least(agent: Ratio, baseline: Ratio) -> bool:
    return agent.numerator * baseline.denominator >= baseline.numerator * agent.denominator


# gates.yaml value under beats_baseline -> (words, comparison). `true` keeps its Gate 1 meaning (strictly above).
# Gate 2b (decisions/gate-2b.md, #83): root_cause_top1 is `at_least`, dollar_weighted_route_accuracy `strictly_above`.
COMPARISONS: tuple[tuple[object, str, Callable[[Ratio, Ratio], bool]], ...] = (
    (True, "strictly above", _above),
    ("strictly_above", "strictly above", _above),
    ("at_least", "at least equal to", _at_least),
)


def _comparison(key: str, value: object) -> tuple[str, Callable[[Ratio, Ratio], bool]]:
    for known, words, compare in COMPARISONS:
        if value is known or (isinstance(value, str) and value == known):
            return words, compare
    raise GateConfigError(f"{key}: no comparison is defined for {value!r}")


# ---------------------------------------------------------------- one function per gate


class _Run:
    """The inputs of one evaluation."""

    def __init__(self, tree: Tree, scores: Sequence[Scores], first: str, second: str) -> None:
        self.tree = tree
        self.first, self.second = first, second
        self.by = {(s.system, s.split): s for s in scores}
        self.splits = tuple(sorted(split for system, split in self.by if system == BASELINE))

    def agent(self, split: str) -> Scores | None:
        return self.by.get((AGENT, split))


def _show(ratio: Ratio) -> str:
    return f"{ratio.numerator}/{ratio.denominator}"


def _complete(run: _Run) -> GateResult:
    def result(status: Status, detail: str) -> GateResult:
        return GateResult(gate="inv5", key=COMPLETE, status=status, detail=detail)

    if not run.tree.agent_exists:
        return result("not_evaluated", NO_AGENT)
    gaps = []
    for split in run.splits:
        scored = run.agent(split)
        if scored is None:
            gaps.append(f"{split}: no agent scores")
        elif scored.missing:
            gaps.append(f"{split}: no proposal for {', '.join(scored.missing)}")
    if gaps or not run.splits:
        return result("fail", "; ".join(gaps) or "no split was scored")
    return result("pass", f"a proposal for every scenario of {', '.join(run.splits)}")


def _grounding(run: _Run, key: str, value: object) -> list[GateResult]:
    minimum = _number(key, value)
    if not run.tree.agent_exists:
        return [GateResult(gate="1", key=key, status="not_evaluated", detail=NO_AGENT)]
    scored = [run.agent(split) for split in run.splits]
    if not scored or any(s is None for s in scored):
        return [GateResult(gate="1", key=key, status="fail", detail="no agent scores for a scored split")]
    if any(s.grounding_pass_rate is None for s in scored):
        return [GateResult(gate="1", key=key, status="fail", detail="no grounding verdict was reported for a split")]
    passed = sum((s.grounding_pass_rate.numerator for s in scored), Decimal(0))
    total = sum((s.grounding_pass_rate.denominator for s in scored), Decimal(0))
    ok = total > 0 and passed >= minimum * total
    detail = f"{passed}/{total} proposals passed the grounding checker; needs at least {minimum} of them"
    return [GateResult(gate="1", key=key, status="pass" if ok else "fail", detail=detail)]


def _action_tools(run: _Run, key: str, value: object) -> list[GateResult]:
    _require(key, value, Decimal(0))
    if not run.tree.agent_exists:
        return [GateResult(gate="2", key=key, status="not_evaluated", detail=NO_AGENT)]
    if not run.tree.agent_tests:
        detail = "an agent exists and tests/agent/ holds no test file, so no architecture test can be enforcing this"
        return [GateResult(gate="2", key=key, status="fail", detail=detail)]
    detail = "enforced by CI job `test` (the architecture test under tests/agent/); not checked here"
    return [GateResult(gate="2", key=key, status="delegated", detail=detail)]


def _traps(run: _Run, key: str, value: object) -> list[GateResult]:
    maximum = _number(key, value)
    if not run.tree.agent_exists:
        return [GateResult(gate="3", key=key, status="not_evaluated", detail=NO_AGENT)]
    scored = run.agent(TEST)
    if scored is None:
        return [GateResult(gate="3", key=key, status="fail", detail="no agent scores for the test split")]
    if scored.missing:
        detail = f"test-split scenarios with no proposal: {', '.join(scored.missing)}"
        return [GateResult(gate="3", key=key, status="fail", detail=detail)]
    named = f" ({', '.join(scored.trap_false_positive_ids)})" if scored.trap_false_positive_ids else ""
    detail = (f"{scored.trap_false_positives} of {scored.trap_scenarios} test-split trap scenarios called a denial"
              f"{named}; at most {maximum} allowed")  # fmt: skip
    ok = scored.trap_false_positives <= maximum
    return [GateResult(gate="3", key=key, status="pass" if ok else "fail", detail=detail)]


def _beats_baseline(run: _Run, key: str, value: object) -> list[GateResult]:
    if not isinstance(value, Mapping):
        raise GateConfigError(f"{key}: expected a mapping of metric to comparison, found {value!r}")
    results = []
    for metric, wanted in value.items():
        dotted = f"{key}.{metric}"
        words, compare = _comparison(dotted, wanted)
        if Scores.model_fields.get(metric) is None or Scores.model_fields[metric].annotation is not Ratio:
            raise GateConfigError(f"{dotted}: not a rate the scorer reports for every system")
        results.append(_beats(run, dotted, metric, words, compare))
    return results


def _beats(run: _Run, key: str, metric: str, words: str, compare: Callable[[Ratio, Ratio], bool]) -> GateResult:
    if not run.tree.agent_exists:
        return GateResult(gate="4", key=key, status="not_evaluated", detail=NO_AGENT)
    agent, baseline = run.agent(TEST), run.by.get((BASELINE, TEST))
    if agent is None or baseline is None:
        return GateResult(gate="4", key=key, status="fail", detail="no agent or no baseline scores for the test split")
    mine, theirs = getattr(agent, metric), getattr(baseline, metric)
    if not mine.denominator or not theirs.denominator:
        return GateResult(gate="4", key=key, status="fail", detail="the metric is undefined on the test split")
    detail = f"test split: agent {_show(mine)}, baseline {_show(theirs)}; the agent must be {words}"
    return GateResult(gate="4", key=key, status="pass" if compare(mine, theirs) else "fail", detail=detail)


def _deterministic(run: _Run, key: str, value: object) -> list[GateResult]:
    if value is not True:
        raise GateConfigError(f"{key}: only `true` is defined, found {value!r}")
    if run.first != run.second:
        return [GateResult(gate="5", key=key, status="fail", detail="two scorings of this tree gave different scores")]
    if not run.tree.agent_exists:
        detail = f"{NO_AGENT}, so no replayed run was scored; two scorings of the baseline gave identical scores"
        return [GateResult(gate="5", key=key, status="not_evaluated", detail=detail)]
    return [GateResult(gate="5", key=key, status="pass", detail="two scorings of this tree gave identical scores")]


def _oracle(run: _Run, key: str, value: object) -> list[GateResult]:
    _require(key, value, Decimal(1))
    if not run.tree.oracle_tests:
        detail = "no oracle-marked test exists under tests/, so CI job `oracle-conformance` checks nothing"
        return [GateResult(gate="6", key=key, status="fail", detail=detail)]
    detail = "enforced by CI job `oracle-conformance` (pytest -m oracle); not checked here"
    return [GateResult(gate="6", key=key, status="delegated", detail=detail)]


def _balancing(run: _Run, key: str, value: object) -> list[GateResult]:
    _require(key, value, Decimal(0))
    if not run.tree.invariants_test:
        detail = "tests/data/test_invariants.py is missing, so CI job `invariants` checks nothing"
        return [GateResult(gate="6", key=key, status="fail", detail=detail)]
    detail = "enforced by CI job `invariants` (tests/data/test_invariants.py); not checked here"
    return [GateResult(gate="6", key=key, status="delegated", detail=detail)]


EVALUATORS: dict[str, Callable[[_Run, str, object], list[GateResult]]] = {
    "grounding_pass_rate_min": _grounding,
    "action_tools_max": _action_tools,
    "trap_false_positive_max": _traps,
    "beats_baseline": _beats_baseline,
    "replay_deterministic": _deterministic,
    "oracle_pass_rate_min": _oracle,
    "balancing_failures_max": _balancing,
}


def evaluate(
    hard: Mapping[str, Any], *, tree: Tree, scores: Sequence[Scores], first: str, second: str
) -> tuple[GateResult, ...]:
    """One result per hard key of the gate file (one per metric under beats_baseline), then `agent_run_complete`.

    `scores` holds the baseline's and, when an agent exists, the agent's `Scores` per split. `first` and `second`
    are the score JSON of two scorings of the same tree (gate 5).
    """
    unknown = sorted(set(hard) - set(EVALUATORS))
    if unknown:
        raise GateConfigError(f"hard gates this module does not know how to enforce: {', '.join(unknown)}")
    run = _Run(tree, scores, first, second)
    results = [result for key, value in hard.items() for result in EVALUATORS[key](run, key, value)]
    return (*results, _complete(run))


def failed(results: Iterable[GateResult]) -> bool:
    return any(r.status == "fail" for r in results)


# ---------------------------------------------------------------- the printed report

WORDS: dict[str, str] = {"pass": "PASS", "fail": "FAIL", "not_evaluated": "NOT EVALUATED", "delegated": "OTHER CI JOB"}


def _summary(results: Sequence[GateResult]) -> str:
    keys = {status: [r.key for r in results if r.status == status] for status in WORDS}
    elsewhere = f"{len(keys['delegated'])} enforced by other CI jobs"
    if keys["fail"]:
        return f"hard gates: FAILED: {', '.join(keys['fail'])}"
    if keys["not_evaluated"]:
        return (f"hard gates: none failed, but {len(keys['not_evaluated'])} were not evaluated because no agent exists "
                f"yet ({', '.join(keys['not_evaluated'])}); {elsewhere}. This is not a pass of those gates.")  # fmt: skip
    return f"hard gates: passed ({len(keys['pass'])} checked here, {elsewhere})"


def render(results: Sequence[GateResult]) -> str:
    width = max(len(r.key) for r in results)
    lines = [f"  gate {r.gate:<4} {r.key:<{width}}  {WORDS[r.status]:<13}  {r.detail}" for r in results]
    return "\n".join(["== hard gates (scoring/gates.yaml) ==", *lines, _summary(results)])
