"""Hard gates (SPEC §11, scoring/gates.yaml): each gate's pass and fail case, then the runner (`--enforce-gates`).

The gate tests use an invented corpus of six scenarios and their own copy of the gate parameters (`HARD`), so they
pin what a parameter *means*, not what scoring/gates.yaml holds today or what any system scores on the real corpus.
The runner tests use the committed corpus but pin no exit code that depends on how good an agent is: they pin the
two states of the tree (no agent: nothing is passed silently; an agent: nothing is left unevaluated) in temp trees.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from scoring import gates
from scoring import run as scoring_run
from scoring.gates import GateConfigError, GateResult, Tree
from scoring.metrics import Answer, Scores, Truth, score
from triage import schema
from triage.baseline import corpus

ROOT = Path(__file__).resolve().parents[2]
D = Decimal

# The parameters as SPEC §11 states the gates. A copy on purpose: these tests must not change when the file does.
HARD: dict = {
    "grounding_pass_rate_min": 1.0,
    "action_tools_max": 0,
    "trap_false_positive_max": 0,
    "beats_baseline": {"root_cause_top1": True, "dollar_weighted_route_accuracy": True},
    "replay_deterministic": True,
    "oracle_pass_rate_min": 1.0,
    "balancing_failures_max": 0,
}
NEEDS_AGENT = (
    "grounding_pass_rate_min", "action_tools_max", "trap_false_positive_max", "beats_baseline.root_cause_top1",
    "beats_baseline.dollar_weighted_route_accuracy", "replay_deterministic",
)  # fmt: skip
ELSEWHERE = ("oracle_pass_rate_min", "balancing_failures_max")

WITH_AGENT = Tree(agent_exists=True, agent_tests=True, invariants_test=True, oracle_tests=True)
NO_AGENT = Tree(agent_exists=False, agent_tests=False, invariants_test=True, oracle_tests=True)


def truth(sid: str, root_cause: str, route: str, dollars: str) -> Truth:
    return Truth(scenario_id=sid, root_cause=root_cause, route=route, is_ambiguous=False, dollars_at_stake=D(dollars))


def ans(sid: str, root_cause: str, route: str, *, grounded: bool | None = True, is_denial: bool | None = None) -> Answer:
    denial = schema.TAXONOMY[root_cause][0] if is_denial is None else is_denial
    return Answer(scenario_id=sid, is_denial=denial, root_cause=root_cause, route=route, abstain=False,
                  grounding_passed=grounded)  # fmt: skip


# Invented corpus. Test split: 500.00 at stake, two traps (X-2, X-3). Dev split: 200.00 at stake, one trap (D-1).
TEST_TRUTHS = (
    truth("X-1", "timely_filing", "write_off", "100.00"),
    truth("X-2", "trap_contractual_adjustment", "no_action", "40.00"),
    truth("X-3", "trap_patient_responsibility", "bill_patient", "60.00"),
    truth("X-4", "coding_bundling", "appeal", "300.00"),
)
DEV_TRUTHS = (
    truth("D-1", "trap_contractual_adjustment", "no_action", "50.00"),
    truth("D-2", "missing_information", "correct_and_resubmit", "150.00"),
)
# The baseline on the test split: root cause 3 of 4 (X-1 wrong), routes right on 200.00 of 500.00 (X-4 wrong).
BASELINE_TEST = (
    ans("X-1", "prior_auth_missing", "write_off", grounded=None),
    ans("X-2", "trap_contractual_adjustment", "no_action", grounded=None),
    ans("X-3", "trap_patient_responsibility", "bill_patient", grounded=None),
    ans("X-4", "coding_bundling", "correct_and_resubmit", grounded=None),
)
BASELINE_DEV = tuple(ans(t.scenario_id, t.root_cause, t.route, grounded=None) for t in DEV_TRUTHS)
# An agent that repeats every label and grounds every proposal: root cause 4 of 4, routes right on 500.00 of 500.00.
AGENT_TEST = tuple(ans(t.scenario_id, t.root_cause, t.route) for t in TEST_TRUTHS)
AGENT_DEV = tuple(ans(t.scenario_id, t.root_cause, t.route) for t in DEV_TRUTHS)


def swap(answers: Sequence[Answer], replacement: Answer) -> tuple[Answer, ...]:
    return tuple(replacement if a.scenario_id == replacement.scenario_id else a for a in answers)


def drop(answers: Sequence[Answer], scenario_id: str) -> tuple[Answer, ...]:
    return tuple(a for a in answers if a.scenario_id != scenario_id)


def scores(
    agent_test: Sequence[Answer] | None = AGENT_TEST, agent_dev: Sequence[Answer] | None = AGENT_DEV
) -> tuple[Scores, ...]:
    """Baseline scores for both splits, and agent scores for each split that is given answers (None: no entry)."""
    out = [score("baseline", "dev", DEV_TRUTHS, BASELINE_DEV), score("baseline", "test", TEST_TRUTHS, BASELINE_TEST)]
    if agent_dev is not None:
        out.append(score("agent", "dev", DEV_TRUTHS, agent_dev))
    if agent_test is not None:
        out.append(score("agent", "test", TEST_TRUTHS, agent_test))
    return tuple(out)


def evaluate(
    results: Sequence[Scores] | None = None,
    *,
    hard: dict | None = None,
    tree: Tree = WITH_AGENT,
    first: str = "same",
    second: str = "same",
) -> dict[str, GateResult]:
    found = gates.evaluate(HARD if hard is None else hard, tree=tree, scores=scores() if results is None else results,
                           first=first, second=second)  # fmt: skip
    return {r.key: r for r in found}


def status(key: str, results: Sequence[Scores] | None = None, **kwargs: object) -> str:
    return evaluate(results, **kwargs)[key].status


# ---------------------------------------------------------------- the whole picture, in both states of the tree


def test_an_agent_that_meets_every_gate_passes_and_nothing_is_left_unevaluated() -> None:
    found = evaluate()
    assert {r.status for r in found.values()} == {"pass", "delegated"}
    assert all(found[key].status == "pass" for key in NEEDS_AGENT if key != "action_tools_max")
    assert not gates.failed(found.values())


def test_while_no_agent_exists_the_gates_that_need_one_are_not_evaluated_and_none_is_passed() -> None:
    found = evaluate(scores(None, None), tree=NO_AGENT)
    for key in NEEDS_AGENT:
        assert found[key].status == "not_evaluated", key
        assert "no agent" in found[key].detail, key
    assert "pass" not in {r.status for r in found.values()}
    assert not gates.failed(found.values())


def test_every_result_names_its_gates_yaml_key_and_spec_gate_number() -> None:
    found = evaluate()
    assert set(found) == {*NEEDS_AGENT, *ELSEWHERE, gates.COMPLETE}
    numbers = {key: r.gate for key, r in found.items() if key != gates.COMPLETE}
    assert numbers == {
        "grounding_pass_rate_min": "1", "action_tools_max": "2", "trap_false_positive_max": "3",
        "beats_baseline.root_cause_top1": "4", "beats_baseline.dollar_weighted_route_accuracy": "4",
        "replay_deterministic": "5", "oracle_pass_rate_min": "6", "balancing_failures_max": "6",
    }  # fmt: skip


# ---------------------------------------------------------------- an agent's run must be complete (invariant 5)


def test_a_complete_agent_run_passes_the_completeness_check() -> None:
    assert status(gates.COMPLETE) == "pass"


def test_a_scenario_with_no_proposal_fails_the_run_and_is_named() -> None:
    found = evaluate(scores(agent_dev=drop(AGENT_DEV, "D-2")))
    assert found[gates.COMPLETE].status == "fail"
    assert "D-2" in found[gates.COMPLETE].detail
    assert gates.failed(found.values())


def test_an_agent_with_no_scores_for_a_split_fails_the_run() -> None:
    found = evaluate(scores(agent_dev=None))
    assert found[gates.COMPLETE].status == "fail"
    assert "dev" in found[gates.COMPLETE].detail


def test_an_agent_that_exists_but_has_no_proposals_at_all_fails_every_gate_that_reads_them() -> None:
    found = evaluate(scores(agent_test=(), agent_dev=()))
    for key in (gates.COMPLETE, "grounding_pass_rate_min", "trap_false_positive_max",
                "beats_baseline.root_cause_top1", "beats_baseline.dollar_weighted_route_accuracy"):  # fmt: skip
        assert found[key].status == "fail", key


def test_there_is_no_completeness_check_to_fail_while_no_agent_exists() -> None:
    assert status(gates.COMPLETE, scores(None, None), tree=NO_AGENT) == "not_evaluated"


# ---------------------------------------------------------------- gate 1: grounding


def test_gate_1_passes_when_every_proposal_passed_the_grounding_checker() -> None:
    assert status("grounding_pass_rate_min") == "pass"


@pytest.mark.parametrize("split", ["dev", "test"])
def test_gate_1_fails_when_one_proposal_failed_the_grounding_checker(split: str) -> None:
    dev = swap(AGENT_DEV, ans("D-2", "missing_information", "correct_and_resubmit", grounded=False))
    test = swap(AGENT_TEST, ans("X-4", "coding_bundling", "appeal", grounded=False))
    results = scores(agent_dev=dev) if split == "dev" else scores(agent_test=test)
    assert status("grounding_pass_rate_min", results) == "fail"


def test_gate_1_fails_when_one_proposal_has_no_grounding_verdict() -> None:
    test = swap(AGENT_TEST, ans("X-4", "coding_bundling", "appeal", grounded=None))
    assert status("grounding_pass_rate_min", scores(agent_test=test)) == "fail"


def test_gate_1_fails_when_the_agent_reports_no_grounding_verdict_at_all() -> None:
    bare_test = tuple(a.model_copy(update={"grounding_passed": None}) for a in AGENT_TEST)
    bare_dev = tuple(a.model_copy(update={"grounding_passed": None}) for a in AGENT_DEV)
    found = evaluate(scores(bare_test, bare_dev))
    assert found["grounding_pass_rate_min"].status == "fail"
    assert "no grounding verdict" in found["grounding_pass_rate_min"].detail


def test_gate_1_fails_when_a_scenario_has_no_proposal() -> None:
    assert status("grounding_pass_rate_min", scores(agent_test=drop(AGENT_TEST, "X-1"))) == "fail"


def test_gate_1_reads_its_threshold_from_the_gate_parameters() -> None:
    test = swap(AGENT_TEST, ans("X-4", "coding_bundling", "appeal", grounded=False))  # 5 of 6 proposals pass
    assert status("grounding_pass_rate_min", scores(agent_test=test), hard={**HARD, "grounding_pass_rate_min": 0.5}) == "pass"
    assert status("grounding_pass_rate_min", scores(agent_test=test), hard={**HARD, "grounding_pass_rate_min": 0.9}) == "fail"


# ---------------------------------------------------------------- gate 2: no action tools (enforced by job `test`)


def test_gate_2_is_left_to_the_architecture_test_once_the_agent_and_its_tests_exist() -> None:
    found = evaluate()
    assert found["action_tools_max"].status == "delegated"
    assert "test" in found["action_tools_max"].detail


def test_gate_2_fails_when_an_agent_exists_and_tests_agent_holds_no_test() -> None:
    tree = WITH_AGENT.model_copy(update={"agent_tests": False})
    assert status("action_tools_max", tree=tree) == "fail"


def test_gate_2_is_not_evaluated_while_no_agent_exists() -> None:
    assert status("action_tools_max", scores(None, None), tree=NO_AGENT) == "not_evaluated"


# ---------------------------------------------------------------- gate 3: traps on the test split


def test_gate_3_passes_when_no_test_split_trap_is_called_a_denial() -> None:
    assert status("trap_false_positive_max") == "pass"


def test_gate_3_fails_when_a_test_split_trap_is_called_a_denial_and_names_it() -> None:
    test = swap(AGENT_TEST, ans("X-2", "trap_contractual_adjustment", "no_action", is_denial=True))
    found = evaluate(scores(agent_test=test))
    assert found["trap_false_positive_max"].status == "fail"
    assert "X-2" in found["trap_false_positive_max"].detail


def test_gate_3_counts_the_test_split_only() -> None:
    dev = swap(AGENT_DEV, ans("D-1", "trap_contractual_adjustment", "no_action", is_denial=True))
    assert status("trap_false_positive_max", scores(agent_dev=dev)) == "pass"  # SPEC §11: "test-split trap scenarios"


def test_gate_3_fails_when_a_test_split_scenario_has_no_proposal() -> None:
    assert status("trap_false_positive_max", scores(agent_test=drop(AGENT_TEST, "X-3"))) == "fail"


def test_gate_3_reads_its_maximum_from_the_gate_parameters() -> None:
    test = swap(AGENT_TEST, ans("X-2", "trap_contractual_adjustment", "no_action", is_denial=True))
    assert status("trap_false_positive_max", scores(agent_test=test), hard={**HARD, "trap_false_positive_max": 1}) == "pass"


# ---------------------------------------------------------------- gate 4: beats the baseline on the test split

ROOT_CAUSE = "beats_baseline.root_cause_top1"
DOLLARS = "beats_baseline.dollar_weighted_route_accuracy"
SAME_CAUSES_AS_BASELINE = swap(AGENT_TEST, ans("X-1", "prior_auth_missing", "write_off"))  # 3 of 4, 500.00 of 500.00
SAME_ROUTES_AS_BASELINE = swap(AGENT_TEST, ans("X-4", "coding_bundling", "correct_and_resubmit"))  # 4 of 4, 200.00


def test_gate_4_passes_when_the_agent_is_above_the_baseline_on_both_metrics() -> None:
    found = evaluate()
    assert (found[ROOT_CAUSE].status, found[DOLLARS].status) == ("pass", "pass")


def test_gate_4_fails_on_root_cause_when_the_agent_only_ties_the_baseline() -> None:
    found = evaluate(scores(agent_test=SAME_CAUSES_AS_BASELINE))
    assert (found[ROOT_CAUSE].status, found[DOLLARS].status) == ("fail", "pass")
    assert gates.failed(found.values())


def test_gate_4_fails_on_dollar_weighted_route_accuracy_when_the_agent_only_ties_the_baseline() -> None:
    found = evaluate(scores(agent_test=SAME_ROUTES_AS_BASELINE))
    assert (found[ROOT_CAUSE].status, found[DOLLARS].status) == ("pass", "fail")
    assert gates.failed(found.values())


def test_gate_4_fails_when_the_agent_is_below_the_baseline() -> None:
    worse = swap(SAME_CAUSES_AS_BASELINE, ans("X-4", "timely_filing", "write_off"))  # 2 of 4, 200.00 of 500.00
    found = evaluate(scores(agent_test=worse))
    assert (found[ROOT_CAUSE].status, found[DOLLARS].status) == ("fail", "fail")


GATE_2B = {"beats_baseline": {"root_cause_top1": "at_least", "dollar_weighted_route_accuracy": "strictly_above"}}


def test_gate_4_as_ruled_at_gate_2b_lets_the_agent_tie_the_baseline_on_root_cause() -> None:
    """#83: the baseline is perfect on test-split root cause by construction, so a tie must pass; dollars stay strict."""
    found = evaluate(scores(agent_test=SAME_CAUSES_AS_BASELINE), hard=GATE_2B)
    assert (found[ROOT_CAUSE].status, found[DOLLARS].status) == ("pass", "pass")
    assert "at least equal to" in found[ROOT_CAUSE].detail


def test_gate_4_as_ruled_at_gate_2b_still_fails_below_the_baseline_and_on_a_dollar_tie() -> None:
    worse = swap(SAME_CAUSES_AS_BASELINE, ans("X-4", "timely_filing", "write_off"))  # 2 of 4, 200.00 of 500.00
    found = evaluate(scores(agent_test=worse), hard=GATE_2B)
    assert (found[ROOT_CAUSE].status, found[DOLLARS].status) == ("fail", "fail")
    tie = evaluate(scores(agent_test=SAME_ROUTES_AS_BASELINE), hard=GATE_2B)
    assert tie[DOLLARS].status == "fail"


def test_the_repo_gate_file_is_the_gate_2b_ruling() -> None:
    hard = yaml.safe_load((ROOT / "scoring/gates.yaml").read_text())["hard"]
    assert hard["beats_baseline"] == GATE_2B["beats_baseline"]


def test_gate_4_is_measured_on_the_test_split_not_on_dev() -> None:
    dev = swap(AGENT_DEV, ans("D-2", "timely_filing", "write_off"))  # worse than the baseline on dev only
    found = evaluate(scores(agent_dev=dev))
    assert (found[ROOT_CAUSE].status, found[DOLLARS].status) == ("pass", "pass")


def test_gate_4_compares_exact_figures_so_a_difference_smaller_than_the_printed_places_still_counts() -> None:
    truths = (truth("X-1", "timely_filing", "write_off", "999999.99"), truth("X-2", "coding_bundling", "appeal", "0.01"))
    baseline = (ans("X-1", "timely_filing", "write_off", grounded=None), ans("X-2", "timely_filing", "write_off", grounded=None))
    agent = (ans("X-1", "timely_filing", "write_off"), ans("X-2", "coding_bundling", "appeal"))
    results = (score("baseline", "test", truths, baseline), score("agent", "test", truths, agent))
    hard = {"beats_baseline": {"dollar_weighted_route_accuracy": True}}
    assert results[0].dollar_weighted_route_accuracy.rate.quantize(D("0.0001")) == D("1.0000")  # prints as a tie
    assert status(DOLLARS, results, hard=hard) == "pass"


def test_gate_4_compares_the_metrics_the_gate_parameters_name_and_no_others() -> None:
    found = evaluate(scores(agent_test=SAME_CAUSES_AS_BASELINE), hard={"beats_baseline": {"dollar_weighted_route_accuracy": True}})
    assert set(found) == {DOLLARS, gates.COMPLETE}
    assert not gates.failed(found.values())


def test_gate_4_refuses_a_metric_it_cannot_compare() -> None:
    with pytest.raises(GateConfigError, match="trap_false_positives"):
        evaluate(hard={"beats_baseline": {"trap_false_positives": True}})


@pytest.mark.parametrize("value", [False, "above", "at least", 1, None])
def test_gate_4_refuses_a_comparison_it_has_not_been_taught(value: object) -> None:
    with pytest.raises(GateConfigError, match="root_cause_top1"):
        evaluate(hard={"beats_baseline": {"root_cause_top1": value}})


# ---------------------------------------------------------------- gate 5: determinism


def test_gate_5_passes_when_two_scorings_of_the_agent_give_identical_scores() -> None:
    assert status("replay_deterministic", first='{"scores": 1}', second='{"scores": 1}') == "pass"


def test_gate_5_fails_when_two_scorings_differ() -> None:
    assert status("replay_deterministic", first='{"scores": 1}', second='{"scores": 2}') == "fail"


def test_gate_5_fails_on_differing_scores_even_while_no_agent_exists() -> None:
    found = evaluate(scores(None, None), tree=NO_AGENT, first="a", second="b")
    assert found["replay_deterministic"].status == "fail"
    assert gates.failed(found.values())


def test_gate_5_refuses_a_value_other_than_true() -> None:
    with pytest.raises(GateConfigError, match="replay_deterministic"):
        evaluate(hard={"replay_deterministic": False})


# ---------------------------------------------------------------- gate 6: oracle and balancing (other CI jobs)


def test_gate_6_is_left_to_the_oracle_and_invariants_jobs_and_is_never_reported_as_passed_here() -> None:
    for tree, results in ((WITH_AGENT, scores()), (NO_AGENT, scores(None, None))):
        found = evaluate(results, tree=tree)
        assert found["oracle_pass_rate_min"].status == "delegated"
        assert "oracle-conformance" in found["oracle_pass_rate_min"].detail
        assert found["balancing_failures_max"].status == "delegated"
        assert "invariants" in found["balancing_failures_max"].detail


def test_gate_6_fails_when_no_oracle_marked_test_exists_for_the_oracle_job_to_run() -> None:
    tree = NO_AGENT.model_copy(update={"oracle_tests": False})
    found = evaluate(scores(None, None), tree=tree)
    assert found["oracle_pass_rate_min"].status == "fail"
    assert found["balancing_failures_max"].status == "delegated"


def test_gate_6_fails_when_the_invariants_test_file_is_missing() -> None:
    tree = NO_AGENT.model_copy(update={"invariants_test": False})
    found = evaluate(scores(None, None), tree=tree)
    assert found["balancing_failures_max"].status == "fail"
    assert found["oracle_pass_rate_min"].status == "delegated"


@pytest.mark.parametrize(
    ("key", "value"), [("action_tools_max", 1), ("oracle_pass_rate_min", 0.9), ("balancing_failures_max", 2)]
)
def test_a_gate_enforced_elsewhere_refuses_a_parameter_the_other_job_does_not_enforce(key: str, value: object) -> None:
    with pytest.raises(GateConfigError, match=key):
        evaluate(hard={**HARD, key: value})


# ---------------------------------------------------------------- the gate file


def test_a_hard_key_this_module_does_not_know_is_refused() -> None:
    with pytest.raises(GateConfigError, match="latency_max"):
        evaluate(hard={**HARD, "latency_max": 3})


@pytest.mark.parametrize("value", [True, "1.0", None])
def test_a_threshold_that_is_not_a_number_is_refused(value: object) -> None:
    with pytest.raises(GateConfigError, match="grounding_pass_rate_min"):
        evaluate(hard={**HARD, "grounding_pass_rate_min": value})


def test_every_hard_key_of_the_committed_gate_file_is_evaluated() -> None:
    hard = gates.load_hard()
    assert hard == yaml.safe_load((ROOT / "scoring/gates.yaml").read_text())["hard"]
    found = gates.evaluate(hard, tree=WITH_AGENT, scores=scores(), first="same", second="same")
    top_level = {r.key.split(".")[0] for r in found if r.key != gates.COMPLETE}
    assert top_level == set(hard)


# ---------------------------------------------------------------- what the tree holds


def write(path: Path, text: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def bare_tree(root: Path) -> Path:
    """A temp tree with what the other CI jobs need (an invariants test, an oracle-marked test) and no agent."""
    write(root / "tests/data/test_invariants.py", "def test_balances() -> None: ...\n")
    write(root / "tests/x12/test_oracle.py", "import pytest\npytestmark = pytest.mark.oracle\n")
    return root


def agent_tree(root: Path) -> Path:
    bare_tree(root)
    write(root / "src/triage/agent/loop.py", "")
    write(root / "tests/agent/test_architecture.py", "def test_no_action_tools() -> None: ...\n")
    return root


def test_an_empty_tree_has_no_agent(tmp_path: Path) -> None:
    assert gates.inspect_tree(bare_tree(tmp_path)) == NO_AGENT


def test_the_agent_package_makes_the_agent_exist(tmp_path: Path) -> None:
    write(tmp_path / "src/triage/agent/__init__.py")
    assert gates.inspect_tree(tmp_path).agent_exists


def test_a_single_recording_makes_the_agent_exist(tmp_path: Path) -> None:
    write(tmp_path / "recordings/triage_v1/S-001.json", "{}")
    assert gates.inspect_tree(tmp_path).agent_exists


def test_empty_folders_and_bytecode_caches_are_not_an_agent(tmp_path: Path) -> None:
    (tmp_path / "recordings").mkdir()
    write(tmp_path / "src/triage/agent/__pycache__/loop.cpython-312.pyc")
    assert not gates.inspect_tree(tmp_path).agent_exists


def test_a_tree_with_an_agent_and_its_tests_is_seen_as_such(tmp_path: Path) -> None:
    assert gates.inspect_tree(agent_tree(tmp_path)) == WITH_AGENT


def test_an_oracle_marker_is_looked_for_in_test_files_only(tmp_path: Path) -> None:
    write(tmp_path / "tests/data/test_invariants.py")
    write(tmp_path / "tests/x12/notes.md", "pytest.mark.oracle")
    assert not gates.inspect_tree(tmp_path).oracle_tests


def test_the_jobs_that_enforce_gate_6_have_real_tests_to_run_in_this_repo() -> None:
    tree = gates.inspect_tree(ROOT)
    assert tree.invariants_test and tree.oracle_tests


# ---------------------------------------------------------------- the report


def test_the_report_says_in_plain_words_which_gates_were_not_evaluated_and_why() -> None:
    found = gates.evaluate(HARD, tree=NO_AGENT, scores=scores(None, None), first="same", second="same")
    text = gates.render(found)
    for key in NEEDS_AGENT:
        line = next(ln for ln in text.splitlines() if key in ln)
        assert "NOT EVALUATED" in line and "no agent" in line, key
    last = text.splitlines()[-1]
    assert "not evaluated" in last and "no agent exists" in last
    assert "passed" not in last


def test_the_report_names_the_failed_gates() -> None:
    found = gates.evaluate(HARD, tree=WITH_AGENT, scores=scores(agent_test=SAME_CAUSES_AS_BASELINE), first="same",
                           second="same")  # fmt: skip
    text = gates.render(found)
    assert "FAIL" in next(ln for ln in text.splitlines() if ROOT_CAUSE in ln)
    assert "FAILED" in text.splitlines()[-1] and ROOT_CAUSE in text.splitlines()[-1]


def test_the_report_of_a_passing_agent_leaves_nothing_unevaluated() -> None:
    text = gates.render(gates.evaluate(HARD, tree=WITH_AGENT, scores=scores(), first="same", second="same"))
    assert "NOT EVALUATED" not in text and "FAIL" not in text
    assert "passed" in text.splitlines()[-1]


# ---------------------------------------------------------------- the runner: `--enforce-gates` (CI job score-replay)

CI_ARGS = ["--mode", "replay", "--enforce-gates"]
AgentSource = Callable[[str], Sequence[Answer]]


def label_copies(split: str) -> tuple[Answer, ...]:
    """An invented agent for the committed corpus: it repeats each label and grounds every proposal."""
    return tuple(
        Answer(scenario_id=t.scenario_id, is_denial=schema.TAXONOMY[t.root_cause][0], root_cause=t.root_cause,
               route=t.route, abstain=False, grounding_passed=True, tool_calls=4, cost_usd=D("0.0125"))
        for t in scoring_run.load_truths(split)
    )  # fmt: skip


def no_answers(split: str) -> tuple[Answer, ...]:
    """An agent that exists in the tree and whose replay answers nothing. Injected, not read from this checkout's
    recordings: `load_agent_answers` replays them now, and these tests pin the state of the tree, not that run."""
    return ()


def rescored_with(source: AgentSource | None) -> Callable[[], str]:
    """A second scoring for temp-tree tests (the real one starts a fresh interpreter on the real tree)."""
    return lambda: scoring_run.to_json(scoring_run.run(agent=source))


def gate_lines(out: str) -> dict[str, str]:
    """Gate key -> its line of the printed report."""
    block = out[out.index("== hard gates") :].splitlines()
    return {ln.split()[2]: ln for ln in block if ln.startswith("  gate ")}


def test_without_an_agent_the_ci_invocation_exits_0_and_says_what_it_did_not_evaluate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = scoring_run.main(CI_ARGS, root=bare_tree(tmp_path), rescore=rescored_with(None))
    out = capsys.readouterr().out
    assert code == 0
    lines = gate_lines(out)
    for key in NEEDS_AGENT:
        assert "NOT EVALUATED" in lines[key], key
    assert "no agent exists" in out.splitlines()[-1]
    assert " PASS " not in out[out.index("== hard gates") :]


def test_once_the_agent_package_exists_the_ci_invocation_fails_until_every_scenario_has_a_proposal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = scoring_run.main(CI_ARGS, root=agent_tree(tmp_path), agent_source=no_answers,
                            rescore=rescored_with(no_answers))  # fmt: skip
    out = capsys.readouterr().out
    assert code != 0
    assert "NOT EVALUATED" not in out
    lines = gate_lines(out)
    assert "FAIL" in lines[gates.COMPLETE] and "FAIL" in lines["grounding_pass_rate_min"]
    assert all(sid in out for sid in corpus.scenario_ids("test"))  # every scenario without a proposal is named


def test_one_recording_alone_is_enough_to_make_the_ci_invocation_fail(tmp_path: Path) -> None:
    root = bare_tree(tmp_path)
    write(root / "recordings/triage_v1/S-001.json", "{}")
    assert scoring_run.main(CI_ARGS, root=root, agent_source=no_answers, rescore=rescored_with(no_answers)) != 0


def test_one_missing_proposal_fails_the_ci_invocation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gone = corpus.scenario_ids("dev")[0]

    def source(split: str) -> tuple[Answer, ...]:
        return drop(label_copies(split), gone)

    code = scoring_run.main(CI_ARGS, root=agent_tree(tmp_path), agent_source=source, rescore=rescored_with(source))
    assert code != 0
    assert gone in gate_lines(capsys.readouterr().out)[gates.COMPLETE]


def test_one_proposal_without_a_grounding_verdict_fails_the_ci_invocation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    unverified = corpus.scenario_ids("test")[0]

    def source(split: str) -> tuple[Answer, ...]:
        return tuple(a.model_copy(update={"grounding_passed": None}) if a.scenario_id == unverified else a
                     for a in label_copies(split))  # fmt: skip

    code = scoring_run.main(CI_ARGS, root=agent_tree(tmp_path), agent_source=source, rescore=rescored_with(source))
    assert code != 0
    assert "FAIL" in gate_lines(capsys.readouterr().out)["grounding_pass_rate_min"]


def test_with_an_agent_every_gate_is_evaluated_on_the_committed_corpus(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # No exit code is pinned: whether label copies beat the baseline is gate 4's answer under scoring/gates.yaml.
    scoring_run.main(CI_ARGS, root=agent_tree(tmp_path), agent_source=label_copies, rescore=rescored_with(label_copies))
    out = capsys.readouterr().out
    assert "agent, dev split" in out and "agent, test split" in out
    lines = gate_lines(out)
    assert "NOT EVALUATED" not in out
    for key in (gates.COMPLETE, "grounding_pass_rate_min", "trap_false_positive_max", "replay_deterministic"):
        assert " PASS " in lines[key], key
    assert all(" PASS " in lines[key] or " FAIL " in lines[key] for key in (ROOT_CAUSE, DOLLARS))


def test_an_agent_whose_second_scoring_differs_fails_the_ci_invocation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = scoring_run.main(CI_ARGS, root=agent_tree(tmp_path), agent_source=label_copies, rescore=rescored_with(None))
    assert code != 0
    assert "FAIL" in gate_lines(capsys.readouterr().out)["replay_deterministic"]


def test_the_real_ci_invocation_agrees_with_the_tree_it_runs_on(capsys: pytest.CaptureFixture[str]) -> None:
    """The command CI runs, on this checkout, with nothing injected. No agent: exit 0 and the gates that need one are
    named as not evaluated. An agent: nothing may be reported as not evaluated (the exit code is then the gates')."""
    code = scoring_run.main(CI_ARGS)
    out = capsys.readouterr().out
    lines = gate_lines(out)
    if gates.inspect_tree(ROOT).agent_exists:
        assert "NOT EVALUATED" not in out
        assert (code == 0) == ("FAIL" not in out[out.index("== hard gates") :])
    else:
        assert code == 0
        assert all("NOT EVALUATED" in lines[key] for key in NEEDS_AGENT)


def test_a_second_scoring_in_a_fresh_interpreter_gives_the_same_scores_byte_for_byte() -> None:
    first = scoring_run.to_json(scoring_run.run(agent=scoring_run.agent_source_for(ROOT)))
    assert scoring_run.rescore_in_fresh_process() == first
    assert json.loads(first)["scores"]


def test_gates_are_enforced_on_the_whole_corpus_only() -> None:
    assert scoring_run.main([*CI_ARGS, "--split", "dev"]) == 2


def test_without_enforce_gates_no_gate_report_is_printed_and_the_exit_code_is_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert scoring_run.main(["--mode", "replay"], root=agent_tree(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "== hard gates" not in out
    assert "no gate was checked" in out
