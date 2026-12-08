"""The scorer (SPEC §11): every metric on a small hand-made corpus, then the runner on the generated corpus.

The hand-made corpus is six invented scenarios whose expected figures are worked out in the comments beside them,
so no test here depends on a label in data/. The runner tests use the committed corpus but pin no accuracy
figure for the baseline or for any agent: they check shape, the corpus counts scoring/gates.yaml names, and what
proposals built from the dev labels themselves must score. Fixture proposals stand in for the agent until it
exists (issue #36, task 2).
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from scoring import gates
from scoring import run as scoring_run
from scoring.metrics import Answer, Ratio, Scores, Truth, score
from triage import schema
from triage.baseline import corpus
from triage.schema import TriageProposal

ROOT = Path(__file__).resolve().parents[2]
D = Decimal


def truth(sid: str, root_cause: str, route: str, dollars: str, ambiguous: bool = False) -> Truth:
    return Truth(scenario_id=sid, root_cause=root_cause, route=route, is_ambiguous=ambiguous,
                 dollars_at_stake=D(dollars))  # fmt: skip


def answer(sid: str, root_cause: str, route: str, *, is_denial: bool | None = None, **extra: object) -> Answer:
    denial = schema.TAXONOMY[root_cause][0] if is_denial is None else is_denial
    return Answer(scenario_id=sid, is_denial=denial, root_cause=root_cause, route=route,
                  abstain=route == "escalate", **extra)  # fmt: skip


# Six invented scenarios, 1000.00 at stake in all. Two traps (T-2, T-3), two ambiguous (T-4, T-5).
TRUTHS = (
    truth("T-1", "timely_filing", "write_off", "100.00"),
    truth("T-2", "trap_contractual_adjustment", "no_action", "40.00"),
    truth("T-3", "trap_patient_responsibility", "bill_patient", "25.50"),
    truth("T-4", "missing_information", "escalate", "300.00", ambiguous=True),
    truth("T-5", "abstain", "escalate", "34.50", ambiguous=True),
    truth("T-6", "coding_bundling", "appeal", "500.00"),
)
ANSWERS = (
    answer("T-1", "timely_filing", "appeal"),  # cause right, route wrong
    answer("T-2", "abstain", "escalate", is_denial=True),  # a trap called a denial; abstains where nothing is ambiguous
    answer("T-3", "trap_patient_responsibility", "bill_patient"),  # both right
    answer("T-4", "missing_information", "escalate"),  # both right; abstains on an ambiguous scenario
    answer("T-5", "duplicate_claim", "no_action"),  # both wrong; an ambiguous scenario not abstained on
    answer("T-6", "coding_bundling", "appeal"),  # both right
)


def scored(answers: tuple[Answer, ...] = ANSWERS, truths: tuple[Truth, ...] = TRUTHS) -> Scores:
    return score("fixture", "dev", truths, answers)


def as_pair(ratio: Ratio) -> tuple[Decimal, Decimal]:
    return ratio.numerator, ratio.denominator


# ---------------------------------------------------------------- each §11 metric on the hand-made corpus


def test_root_cause_top1_counts_the_scenarios_whose_class_equals_the_label() -> None:
    assert as_pair(scored().root_cause_top1) == (D(4), D(6))  # T-1, T-3, T-4, T-6


def test_route_accuracy_counts_the_scenarios_whose_route_is_right() -> None:
    assert as_pair(scored().route_accuracy) == (D(3), D(6))  # T-3, T-4, T-6


def test_dollar_weighted_route_accuracy_weights_each_scenario_by_its_dollars_at_stake() -> None:
    result = scored().dollar_weighted_route_accuracy
    assert as_pair(result) == (D("825.50"), D("1000.00"))  # 25.50 + 300.00 + 500.00
    assert result.rate == D("0.8255")
    assert result.rate != scored().route_accuracy.rate  # the weights matter: 3 of 6 scenarios, 82.55% of the dollars


def test_trap_false_positives_count_the_trap_scenarios_called_a_denial() -> None:
    result = scored()
    assert (result.trap_false_positives, result.trap_scenarios) == (1, 2)
    assert result.trap_false_positive_ids == ("T-2",)


def test_a_denial_answer_on_a_scenario_that_is_not_a_trap_is_not_a_trap_false_positive() -> None:
    answers = tuple(a for a in ANSWERS if a.scenario_id != "T-2") + (
        answer("T-2", "trap_contractual_adjustment", "no_action"),
    )
    assert scored(answers).trap_false_positives == 0  # T-1, T-4, T-5, T-6 are still answered as denials


def test_abstention_precision_and_recall_are_measured_against_the_ambiguous_scenarios() -> None:
    result = scored()  # abstains on T-2 and T-4; T-4 and T-5 are ambiguous
    assert as_pair(result.abstention_precision) == (D(1), D(2))
    assert as_pair(result.abstention_recall) == (D(1), D(2))


def test_abstention_precision_is_undefined_when_nothing_abstains_and_recall_when_nothing_is_ambiguous() -> None:
    plain = (truth("T-1", "timely_filing", "write_off", "100.00"),)
    result = scored((answer("T-1", "timely_filing", "write_off"),), plain)
    assert result.abstention_precision.rate is None
    assert result.abstention_recall.rate is None


def test_grounding_tool_calls_and_cost_are_not_applicable_when_no_answer_carries_them() -> None:
    result = scored()  # the baseline's shape: no tool calls, nothing to ground
    assert result.grounding_pass_rate is None
    assert result.tool_calls_per_scenario is None
    assert result.cost_per_scenario_usd is None


def test_grounding_pass_rate_is_the_share_of_scenarios_whose_proposal_passed_the_checker() -> None:
    verdicts = dict(zip(("T-1", "T-2", "T-3", "T-4", "T-5", "T-6"), (True, True, False, True, True, True)))
    answers = tuple(a.model_copy(update={"grounding_passed": verdicts[a.scenario_id]}) for a in ANSWERS)
    assert as_pair(scored(answers).grounding_pass_rate) == (D(5), D(6))


def test_a_scenario_with_no_proposal_counts_against_the_grounding_pass_rate() -> None:
    answers = tuple(a.model_copy(update={"grounding_passed": True}) for a in ANSWERS[:5])
    assert as_pair(scored(answers).grounding_pass_rate) == (D(5), D(6))


def test_tool_call_count_is_reported_as_a_total_and_per_scenario() -> None:
    counts = dict(zip(("T-1", "T-2", "T-3", "T-4", "T-5", "T-6"), (3, 5, 4, 6, 2, 4)))
    answers = tuple(a.model_copy(update={"tool_calls": counts[a.scenario_id]}) for a in ANSWERS)
    result = scored(answers).tool_calls_per_scenario
    assert as_pair(result) == (D(24), D(6))
    assert result.rate == D(4)


def test_cost_per_scenario_is_the_mean_cost_of_the_scenarios_that_report_one() -> None:
    costs = dict(zip(("T-1", "T-2", "T-3", "T-4", "T-5", "T-6"), ("0.0100", "0.0200", "0.0300", "0.0100", "0.0200", "0.0300")))
    answers = tuple(a.model_copy(update={"cost_usd": D(costs[a.scenario_id])}) for a in ANSWERS)
    result = scored(answers).cost_per_scenario_usd
    assert as_pair(result) == (D("0.1200"), D(6))
    assert result.rate == D("0.02")


# ---------------------------------------------------------------- the route rule (SPEC §7)


@pytest.mark.parametrize(
    ("ambiguous", "route", "right"),
    [(True, "escalate", True), (True, "write_off", True), (True, "appeal", False), (False, "escalate", False)],
)
def test_escalate_is_a_right_route_only_on_a_scenario_labelled_ambiguous(ambiguous: bool, route: str, right: bool) -> None:
    truths = (truth("T-1", "timely_filing", "write_off", "100.00", ambiguous=ambiguous),)
    result = scored((answer("T-1", "timely_filing", route),), truths)
    assert as_pair(result.route_accuracy) == (D(1 if right else 0), D(1))


def test_a_right_route_counts_even_when_the_root_cause_is_wrong() -> None:
    truths = (truth("T-1", "timely_filing", "write_off", "100.00"),)
    result = scored((answer("T-1", "prior_auth_missing", "write_off"),), truths)
    assert as_pair(result.root_cause_top1) == (D(0), D(1))
    assert as_pair(result.route_accuracy) == (D(1), D(1))


# ---------------------------------------------------------------- missing, extra and repeated answers


def test_a_scenario_with_no_answer_is_wrong_on_every_accuracy_and_is_named() -> None:
    result = scored(ANSWERS[:5])  # T-6 (500.00, both right above) has no answer
    assert result.missing == ("T-6",)
    assert as_pair(result.root_cause_top1) == (D(3), D(6))
    assert as_pair(result.route_accuracy) == (D(2), D(6))
    assert as_pair(result.dollar_weighted_route_accuracy) == (D("325.50"), D("1000.00"))


def test_an_answer_for_a_scenario_outside_the_split_is_an_error() -> None:
    with pytest.raises(ValueError, match="T-9"):
        scored(ANSWERS + (answer("T-9", "timely_filing", "appeal"),))


def test_two_answers_for_one_scenario_are_an_error() -> None:
    with pytest.raises(ValueError, match="T-1"):
        scored(ANSWERS + (answer("T-1", "timely_filing", "write_off"),))


def test_the_order_of_truths_and_answers_does_not_change_the_scores() -> None:
    assert scored(ANSWERS[::-1], TRUTHS[::-1]) == scored()


# ---------------------------------------------------------------- money is Decimal, never float


def test_dollars_and_cost_reject_floats() -> None:
    with pytest.raises(ValidationError):
        Truth(scenario_id="T-1", root_cause="timely_filing", route="write_off", is_ambiguous=False,
              dollars_at_stake=100.0)  # fmt: skip
    with pytest.raises(ValidationError):
        answer("T-1", "timely_filing", "write_off", cost_usd=0.01)


def test_every_rate_is_a_decimal() -> None:
    result = scored()
    for ratio in (result.root_cause_top1, result.route_accuracy, result.dollar_weighted_route_accuracy,
                  result.abstention_precision, result.abstention_recall):  # fmt: skip
        assert isinstance(ratio.rate, Decimal)


def test_a_split_with_nothing_at_stake_has_no_dollar_weighted_rate() -> None:
    truths = (truth("T-1", "trap_contractual_adjustment", "no_action", "0.00"),)
    result = scored((answer("T-1", "trap_contractual_adjustment", "no_action"),), truths)
    assert result.dollar_weighted_route_accuracy.rate is None


# ---------------------------------------------------------------- properties

CLASSES = sorted(schema.TAXONOMY)
cents = st.integers(min_value=0, max_value=500_000).map(lambda c: (D(c) / 100).quantize(D("0.01")))


@st.composite
def truths_and_answers(draw: st.DrawFn) -> tuple[tuple[Truth, ...], tuple[Answer, ...]]:
    truths, answers = [], []
    for n in range(draw(st.integers(min_value=1, max_value=8))):
        sid = f"T-{n}"
        cause = draw(st.sampled_from(CLASSES))
        ambiguous = cause == "abstain" or draw(st.booleans())
        route = draw(st.sampled_from(sorted(schema.TAXONOMY[cause][1] | ({"escalate"} if ambiguous else set()))))
        truths.append(truth(sid, cause, route, str(draw(cents)), ambiguous=ambiguous))
        if draw(st.booleans()):
            guess = draw(st.sampled_from(CLASSES))
            answers.append(answer(sid, guess, draw(st.sampled_from(sorted(schema.TAXONOMY[guess][1] | {"escalate"}))),
                                  is_denial=draw(st.booleans())))  # fmt: skip
    return tuple(truths), tuple(answers)


@given(truths_and_answers())
def test_every_rate_lies_between_zero_and_one_and_counts_never_exceed_the_split(
    case: tuple[tuple[Truth, ...], tuple[Answer, ...]],
) -> None:
    truths, answers = case
    result = score("fixture", "dev", truths, answers)
    for ratio in (result.root_cause_top1, result.route_accuracy, result.dollar_weighted_route_accuracy,
                  result.abstention_precision, result.abstention_recall):  # fmt: skip
        assert ratio.rate is None or 0 <= ratio.rate <= 1
    assert result.root_cause_top1.denominator == result.route_accuracy.denominator == len(truths)
    assert result.dollar_weighted_route_accuracy.denominator == sum((t.dollars_at_stake for t in truths), D(0))
    assert result.trap_false_positives <= result.trap_scenarios <= len(truths)
    assert len(result.missing) == len(truths) - len(answers)


@given(truths_and_answers())
def test_answers_copied_from_the_labels_score_full_marks(case: tuple[tuple[Truth, ...], tuple[Answer, ...]]) -> None:
    truths, _ = case
    result = score("fixture", "dev", truths, tuple(answer(t.scenario_id, t.root_cause, t.route) for t in truths))
    assert result.root_cause_top1.numerator == result.route_accuracy.numerator == len(truths)
    assert result.dollar_weighted_route_accuracy.numerator == result.dollar_weighted_route_accuracy.denominator
    assert result.trap_false_positives == 0 and result.missing == ()


@given(truths_and_answers(), cents.filter(lambda c: c > 0))
def test_with_equal_weights_the_dollar_weighted_rate_is_the_route_accuracy(
    case: tuple[tuple[Truth, ...], tuple[Answer, ...]], weight: Decimal
) -> None:
    truths, answers = case
    level = tuple(t.model_copy(update={"dollars_at_stake": weight}) for t in truths)
    result = score("fixture", "dev", level, answers)
    weighted, plain = result.dollar_weighted_route_accuracy, result.route_accuracy
    assert weighted.numerator * plain.denominator == plain.numerator * weighted.denominator


# ---------------------------------------------------------------- the runner on the committed corpus


def test_the_runner_reads_the_split_sizes_the_gates_name() -> None:
    sizes = yaml.safe_load((ROOT / "scoring/gates.yaml").read_text())["corpus"]
    assert len(scoring_run.load_truths("dev")) == sizes["dev"]
    assert len(scoring_run.load_truths("test")) == sizes["test"]


def test_dollar_weights_are_the_generated_dollars_at_stake_of_each_scenario() -> None:
    for item in scoring_run.load_truths("dev"):
        meta = json.loads((corpus.X12_DIR / item.scenario_id / "meta.json").read_text())
        assert item.dollars_at_stake == D(meta["dollars_at_stake"])
        assert isinstance(item.dollars_at_stake, Decimal)


def test_a_meta_file_whose_two_dollar_figures_disagree_is_refused(tmp_path: Path) -> None:
    meta = json.loads((corpus.X12_DIR / corpus.scenario_ids("dev")[0] / "meta.json").read_text())
    meta["dollars_at_stake"] = str(D(meta["dollars_at_stake"]) + D("1.00"))
    folder = tmp_path / meta["scenario_id"]
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="dollars_at_stake"):
        scoring_run.load_truths("dev", tmp_path)


def test_the_baseline_is_scored_on_both_splits_with_an_answer_for_every_scenario() -> None:
    results = scoring_run.run(("dev", "test"))
    assert [(s.system, s.split) for s in results] == [("baseline", "dev"), ("baseline", "test")]
    for result in results:
        assert result.missing == ()
        assert result.root_cause_top1.denominator == result.scenarios == len(scoring_run.load_truths(result.split))
        assert result.grounding_pass_rate is None  # the baseline calls no tools and cites nothing


def test_scoring_twice_gives_identical_scores_and_identical_text() -> None:
    first, second = scoring_run.run(("dev", "test")), scoring_run.run(("dev", "test"))
    assert first == second
    assert scoring_run.render(first) == scoring_run.render(second)
    assert scoring_run.to_json(first) == scoring_run.to_json(second)


METRIC_NAMES = (
    "root_cause_top1", "route_accuracy", "dollar_weighted_route_accuracy", "trap_false_positives",
    "abstention_precision", "abstention_recall", "grounding_pass_rate", "tool_calls_per_scenario",
    "cost_per_scenario_usd",
)  # fmt: skip


def test_the_report_names_every_spec_metric_for_each_system_and_split() -> None:
    results = scoring_run.run(("dev", "test"))
    first_words = [line.split()[0] for line in scoring_run.render(results).splitlines() if line.strip()]
    for name in METRIC_NAMES:
        assert first_words.count(name) == len(results), name
    dumped = json.loads(scoring_run.to_json(results))
    assert all(name in entry for entry in dumped["scores"] for name in METRIC_NAMES)


# ---------------------------------------------------------------- fixture proposals stand in for the agent


def proposal_from_label(scenario_id: str, label: dict, dollars: str) -> dict:
    """A fixture `TriageProposal` that repeats one dev label, with the run facts the scorer reads beside it."""
    escalates = label["route"] == "escalate"
    proposal = TriageProposal(
        scenario_id=scenario_id, is_denial=schema.TAXONOMY[label["root_cause"]][0], root_cause=label["root_cause"],
        route=label["route"], confidence="low" if escalates else "high", abstain=escalates,
        rationale="Fixture proposal copied from the label.",
        claims=(schema.ProposalClaim(statement="Fixture statement.", tool_call_id="tc-001"),),
        dollars_at_stake=D(dollars),
    )  # fmt: skip
    return {"proposal": proposal.model_dump(mode="json"), "grounding_passed": True, "tool_calls": 4,
            "cost_usd": "0.0125"}  # fmt: skip


@pytest.fixture
def dev_fixture_file(tmp_path: Path) -> Path:
    runs = []
    for sid in corpus.scenario_ids("dev"):
        meta = json.loads((corpus.X12_DIR / sid / "meta.json").read_text())
        runs.append(proposal_from_label(sid, meta["label"], meta["dollars_at_stake"]))
    path = tmp_path / "proposals.json"
    path.write_text(json.dumps(runs))
    return path


def test_fixture_proposals_copied_from_the_dev_labels_score_full_marks(dev_fixture_file: Path) -> None:
    results = scoring_run.run(("dev",), proposals=dev_fixture_file)
    assert [s.system for s in results] == ["baseline", "fixture"]
    fixture = results[1]
    total = D(fixture.scenarios)
    assert as_pair(fixture.root_cause_top1) == as_pair(fixture.route_accuracy) == (total, total)
    assert fixture.dollar_weighted_route_accuracy.rate == 1
    assert fixture.trap_false_positives == 0 and fixture.trap_scenarios > 0
    assert fixture.abstention_precision.rate == 1
    assert as_pair(fixture.grounding_pass_rate) == (total, total)
    assert fixture.tool_calls_per_scenario.rate == 4
    assert fixture.cost_per_scenario_usd.rate == D("0.0125")


def test_a_fixture_proposal_for_an_unknown_scenario_is_refused(dev_fixture_file: Path) -> None:
    runs = json.loads(dev_fixture_file.read_text())
    runs[0]["proposal"]["scenario_id"] = "S-999"
    dev_fixture_file.write_text(json.dumps(runs))
    with pytest.raises(ValueError, match="S-999"):
        scoring_run.run(("dev",), proposals=dev_fixture_file)


# ---------------------------------------------------------------- the command line (`make score`, CI score-replay)


def test_make_score_invocation_prints_the_baseline_on_both_splits(capsys: pytest.CaptureFixture[str]) -> None:
    assert scoring_run.main(["--mode", "replay"]) == 0
    out = capsys.readouterr().out
    assert "baseline, dev split" in out and "baseline, test split" in out


# The CI invocation (`--enforce-gates`) is pinned in tests/scoring/test_gates.py, in both states of the tree.


def test_enforce_gates_never_passes_proposals_it_did_not_check(dev_fixture_file: Path) -> None:
    assert scoring_run.main(["--mode", "replay", "--enforce-gates", "--proposals", str(dev_fixture_file)]) != 0


def test_live_mode_runs_nothing_and_fails(capsys: pytest.CaptureFixture[str]) -> None:
    # The scorer has no live path, with or without an agent in the tree; the story that builds one changes this test.
    assert scoring_run.main(["--mode", "live", "--runs", "3", "--split", "test", "--max-calls", "400"]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "nothing was run" in captured.err


# `--out` in both states of the tree (decisions/37.md: an agent exists once any file is under src/triage/agent/ or
# recordings/). Each state is pinned in a temp tree, so neither test depends on what this checkout holds; the last
# test runs on the checkout itself with nothing injected and asserts in both states.

OUT_ARGS = ["--mode", "replay", "--split", "dev", "--out"]
AGENT_MARKERS = ("src/triage/agent/loop.py", "recordings/triage_v1/S-001.json")


def dev_label_copies(split: str) -> tuple[Answer, ...]:
    """An invented agent for the committed corpus: it repeats each label and grounds every proposal."""
    return tuple(
        answer(t.scenario_id, t.root_cause, t.route, grounding_passed=True, tool_calls=4, cost_usd=D("0.0125"))
        for t in scoring_run.load_truths(split)
    )


def systems_written(target: Path) -> list[tuple[str, str]]:
    return [(s["system"], s["split"]) for s in json.loads(target.read_text())["scores"]]


def test_out_writes_the_baseline_scores_alone_while_no_agent_exists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree, target = tmp_path / "tree", tmp_path / "scores.json"
    tree.mkdir()
    assert scoring_run.main([*OUT_ARGS, str(target)], root=tree, agent_source=dev_label_copies) == 0
    assert systems_written(target) == [("baseline", "dev")]  # the source is never asked while no agent exists
    assert target.read_text() == scoring_run.to_json(scoring_run.run(("dev",)))
    assert "agent: not scored" in capsys.readouterr().out


@pytest.mark.parametrize("marker", AGENT_MARKERS)
def test_out_writes_the_agents_scores_after_the_baselines_once_an_agent_exists(
    marker: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree, target = tmp_path / "tree", tmp_path / "scores.json"
    (tree / marker).parent.mkdir(parents=True)
    (tree / marker).write_text("")
    assert scoring_run.main([*OUT_ARGS, str(target)], root=tree, agent_source=dev_label_copies) == 0
    assert systems_written(target) == [("baseline", "dev"), ("agent", "dev")]
    assert target.read_text() == scoring_run.to_json(scoring_run.run(("dev",), agent=dev_label_copies))
    out = capsys.readouterr().out
    assert "agent, dev split" in out and "agent: not scored" not in out


def test_out_writes_an_agent_with_no_answers_as_scored_and_missing_every_scenario(tmp_path: Path) -> None:
    tree, target = tmp_path / "tree", tmp_path / "scores.json"
    (tree / AGENT_MARKERS[0]).parent.mkdir(parents=True)
    (tree / AGENT_MARKERS[0]).write_text("")
    assert scoring_run.main([*OUT_ARGS, str(target)], root=tree, agent_source=lambda split: ()) == 0
    assert systems_written(target) == [("baseline", "dev"), ("agent", "dev")]
    agent = json.loads(target.read_text())["scores"][1]
    assert agent["missing"] == list(corpus.scenario_ids("dev"))  # an agent that exists is never left out of the file


def test_out_on_this_checkout_writes_the_systems_its_tree_holds(tmp_path: Path) -> None:
    """The real command on this checkout, nothing injected: the baseline, and the agent exactly when one exists."""
    target = tmp_path / "scores.json"
    assert scoring_run.main([*OUT_ARGS, str(target)]) == 0
    agent_exists = gates.inspect_tree(ROOT).agent_exists
    assert systems_written(target) == [("baseline", "dev")] + ([("agent", "dev")] if agent_exists else [])
    source = scoring_run.agent_source_for(ROOT)
    assert (source is not None) == agent_exists
    assert target.read_text() == scoring_run.to_json(scoring_run.run(("dev",), agent=source))
