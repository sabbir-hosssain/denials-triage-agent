"""Story #38: the results report (results/report.json, results/report.md) and the usage log of its live runs.

Every figure of the JSON is worked out again here from replay, with this file's own code where it is short
(rows, variance, token totals) and with the scorer and `gates.evaluate` for scores and gates. The page is then
checked against the JSON: it is the JSON's rendering byte for byte, every fraction, rate and dollar amount on it
is a figure of the JSON, and every line with a figure states its split and size (SPEC §12).

Nothing here pins an agent score, a gate's status, a token count or a price. A report with other results passes
once its recordings and files exist; a report that disagrees with its recordings does not.
"""

from __future__ import annotations

import functools
import json
import re
import socket
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
import yaml

from scoring import cost, gates, report, usage
from scoring import run as scoring_run
from scoring.metrics import Answer, score
from triage.agent import grounding, loop, output
from triage.baseline import corpus

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results"
REPORT_JSON, REPORT_MD = RESULTS / "report.json", RESULTS / "report.md"
LEDGER, USAGE_MD = RESULTS / "test-usage.json", RESULTS / "test-usage.md"
LIVE = loop.DEFAULT_PROMPT_ID
SIZES = {split: len(corpus.scenario_ids(split)) for split in corpus.SPLITS}
TEST = corpus.scenario_ids("test")
VARIANCE_RUNS = 3  # the story's acceptance criterion: 3 further runs per test scenario
RUN_SETS = {"reference": ROOT / "recordings",
            **{f"variance-{k}": RESULTS / "variance" / f"run-{k}" for k in range(1, VARIANCE_RUNS + 1)}}  # fmt: skip
FIELDS = ("root_cause", "route", "is_denial", "grounded")
TOKEN_FIELDS = ("api_turns", "input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
FOUR = D("0.0001")


@pytest.fixture(autouse=True)
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the report reached for the model or the network")

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("TRIAGE_MODE", "replay")
    monkeypatch.setattr(loop, "live_transport", blocked)
    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, blocked)


@functools.cache
def stored() -> dict[str, Any]:
    return json.loads(REPORT_JSON.read_text())


@functools.cache
def ledger() -> dict[str, Any]:
    return json.loads(LEDGER.read_text())


@functools.cache
def scored() -> tuple[Any, ...]:
    return scoring_run.run(agent=scoring_run.load_agent_answers)


def by(system: str, split: str) -> dict[str, Any]:
    return next(s for s in stored()["scores"] if (s["system"], s["split"]) == (system, split))


def tag(split: str) -> str:
    return f"{split}, n={SIZES[split]}"


# ---------------------------------------------------------------- the recorded run is complete


@pytest.mark.parametrize("split", corpus.SPLITS)
def test_every_scenario_has_a_recording_of_the_live_prompt_that_replays(split: str) -> None:
    found = scoring_run.replay_split(split)
    assert found.prompt_id == LIVE
    assert [gap.scenario_id for gap in found.unanswered] == []
    assert [a.scenario_id for a in found.answers] == list(corpus.scenario_ids(split))


def test_the_report_is_about_the_live_prompt_the_model_and_the_whole_corpus() -> None:
    found = stored()
    assert (found["prompt_id"], found["model"]) == (LIVE, loop.MODEL)
    assert found["corpus"] == {"scenarios": sum(SIZES.values()), **SIZES}
    assert found["runs"] == {"recorded_per_scenario": 1, "variance_per_test_scenario": VARIANCE_RUNS}
    assert set(found["splits"]) == set(SIZES)
    assert all(found["splits"][split]["n"] == n for split, n in SIZES.items())


# ---------------------------------------------------------------- scores and gates, from the scorer


def test_the_scores_are_the_scorers_for_both_systems_on_both_splits() -> None:
    assert stored()["scores"] == json.loads(scoring_run.to_json(scored()))["scores"]
    assert sorted((s["system"], s["split"]) for s in stored()["scores"]) == sorted(
        (system, split) for system in ("agent", "baseline") for split in SIZES
    )


def test_the_gates_are_what_gates_evaluate_says_for_every_hard_key_of_the_gate_file() -> None:
    first = scoring_run.to_json(scored())
    found = gates.evaluate(gates.load_hard(), tree=gates.inspect_tree(ROOT), scores=scored(), first=first,
                           second=scoring_run.rescore_in_fresh_process())  # fmt: skip
    assert stored()["gates"] == [r.model_dump(mode="json") for r in found]
    assert stored()["gates_failed"] is gates.failed(found)
    keys = {r["key"].split(".")[0] for r in stored()["gates"]}
    assert set(gates.load_hard()) <= keys and gates.COMPLETE in keys
    assert "not_evaluated" not in {r["status"] for r in stored()["gates"]}


def test_the_soft_target_is_read_from_the_gate_file_and_compared_per_split() -> None:
    minimum = D(str(yaml.safe_load(gates.GATES_FILE.read_text())["soft"]["abstention_recall_min"]))
    soft = stored()["soft"]
    assert D(soft["abstention_recall_min"]) == minimum
    for split in SIZES:
        recall = by("agent", split)["abstention_recall"]
        met = D(recall["denominator"]) > 0 and D(recall["numerator"]) >= minimum * D(recall["denominator"])
        assert soft["met"][split] is met


def test_the_prices_in_the_report_are_the_cost_tables() -> None:
    pricing = stored()["pricing"]
    table = cost.USD_PER_MILLION_TOKENS[loop.MODEL]
    assert {k: D(v) for k, v in pricing["usd_per_million_tokens"].items()} == table
    assert (pricing["model"], pricing["source"], pricing["read"]) == (loop.MODEL, cost.PRICE_SOURCE, cost.PRICE_READ)
    assert pricing["label"] == cost.LABEL
    assert (pricing["supplied_by"], pricing["verified_by_builder"]) == (cost.PRICE_SUPPLIED_BY, False)


def test_the_page_says_who_supplied_the_prices_and_that_the_builder_did_not_verify_them() -> None:
    page = " ".join(REPORT_MD.read_text().split())
    assert cost.PRICE_SUPPLIED_BY in page and cost.PRICE_SOURCE in page and cost.PRICE_READ in page
    assert "did not open the page" in page and "not verified" in page
    assert "orchestrator" in cost.PRICE_SUPPLIED_BY


# ---------------------------------------------------------------- the margin over the baseline (test split)


def margin_from_rows() -> dict[str, Any]:
    rows = stored()["splits"]["test"]["rows"]
    total = by("baseline", "test")["dollar_weighted_route_accuracy"]["denominator"]
    gained = [r for r in rows if r["agent"]["route_ok"] and not r["baseline"]["route_ok"]]
    lost = [r for r in rows if r["baseline"]["route_ok"] and not r["agent"]["route_ok"]]
    dollars = lambda found: [str(sum((D(r["dollars_at_stake"]) for r in found), D(0))), total]
    return {"split": "test", "n": SIZES["test"],
            "agent_right_baseline_wrong": [r["scenario_id"] for r in gained], "dollars_gained": dollars(gained),
            "baseline_right_agent_wrong": [r["scenario_id"] for r in lost], "dollars_lost": dollars(lost)}  # fmt: skip


def test_the_margin_block_is_the_routes_where_the_two_systems_differ_and_their_dollars() -> None:
    margin = stored()["margin"]
    assert margin == margin_from_rows()
    agent, baseline = (by(system, "test")["dollar_weighted_route_accuracy"] for system in ("agent", "baseline"))
    assert D(agent["numerator"]) - D(baseline["numerator"]) == D(margin["dollars_gained"][0]) - D(margin["dollars_lost"][0])


def test_the_page_states_the_whole_margin_beside_the_gate_4_statement() -> None:
    margin = margin_from_rows()
    lines = [ln for ln in REPORT_MD.read_text().splitlines() if "whole margin" in ln]
    assert len(lines) == 1
    line = lines[0]
    assert "gate 4" in line and "by construction" in line and tag("test") in line
    assert f"{len(margin['agent_right_baseline_wrong'])} route" in line
    assert all(sid in line for sid in margin["agent_right_baseline_wrong"] + margin["baseline_right_agent_wrong"])
    assert f"{margin['dollars_gained'][0]}/{margin['dollars_gained'][1]}" in line
    assert f"{margin['dollars_lost'][0]}/{margin['dollars_lost'][1]}" in line
    rc = [by(system, "test")["root_cause_top1"] for system in ("agent", "baseline")]
    assert all(f"{r['numerator']}/{r['denominator']}" in line for r in rc)


# ---------------------------------------------------------------- the rows, from replay


def expected_agent(scenario_id: str, folder: Path) -> dict[str, Any]:
    """One run as the report must show it, read again from its recording."""
    try:
        proposal, grounded = grounding.replay_grounded(scenario_id, LIVE, recordings_dir=folder)
    except (loop.LoopError, OSError, ValueError, KeyError):
        return {"answered": False}
    facts = output.replay_run_facts(scenario_id, LIVE, recordings_dir=folder)
    spent = cost.estimate_usd({f: facts[f] for f in cost.TOKEN_FIELDS}, loop.MODEL)
    return {"answered": True, "root_cause": proposal.root_cause, "route": proposal.route,
            "is_denial": proposal.is_denial, "abstain": proposal.abstain, "confidence": proposal.confidence,
            "dollars_at_stake": proposal.model_dump(mode="json")["dollars_at_stake"], "grounded": grounded,
            "source": facts["source"], "tool_calls": facts["tool_calls"],
            **{f: facts[f] for f in TOKEN_FIELDS}, "cost_usd_estimate": str(spent)}  # fmt: skip


@pytest.mark.parametrize("split", corpus.SPLITS)
def test_every_row_says_what_the_replay_the_label_and_the_baseline_say(split: str) -> None:
    rows = stored()["splits"][split]["rows"]
    truths = {t.scenario_id: t for t in scoring_run.load_truths(split)}
    baseline = {r.scenario_id: r for r in corpus.run_split(split)}
    marks = {system: {r["scenario_id"]: r for r in by(system, split)["per_scenario"]}
             for system in ("agent", "baseline")}  # fmt: skip
    assert [row["scenario_id"] for row in rows] == list(corpus.scenario_ids(split))
    for row in rows:
        sid, truth = row["scenario_id"], truths[row["scenario_id"]]
        assert row["label"] == {"root_cause": truth.root_cause, "route": truth.route,
                                "is_ambiguous": truth.is_ambiguous}  # fmt: skip
        assert D(row["dollars_at_stake"]) == truth.dollars_at_stake
        agent = dict(row["agent"])
        checks = {k: agent.pop(k) for k in ("root_cause_ok", "route_ok", "trap_false_positive")}
        assert agent == expected_agent(sid, ROOT / "recordings"), sid
        assert checks == {k: marks["agent"][sid][k] for k in checks}, sid
        b = baseline[sid]
        assert row["baseline"] == {"root_cause": b.root_cause, "route": b.route, "is_denial": b.is_denial,
                                   "abstain": b.abstain, "root_cause_ok": marks["baseline"][sid]["root_cause_ok"],
                                   "route_ok": marks["baseline"][sid]["route_ok"]}, sid  # fmt: skip


@pytest.mark.parametrize("split", corpus.SPLITS)
def test_the_split_totals_are_the_sums_of_its_rows(split: str) -> None:
    block = stored()["splits"][split]
    agents = [row["agent"] for row in block["rows"] if row["agent"]["answered"]]
    assert block["tokens"] == {f: sum(a[f] for a in agents) for f in TOKEN_FIELDS}
    assert D(block["cost_usd_estimate"]) == sum((D(a["cost_usd_estimate"]) for a in agents), D(0))
    assert block["tool_calls"] == sum(a["tool_calls"] for a in agents)
    assert block["abstentions"] == {"agent": sum(a["abstain"] for a in agents),
                                    "baseline": sum(row["baseline"]["abstain"] for row in block["rows"])}  # fmt: skip
    assert block["fallbacks"] == sum(a["source"] == "fallback" for a in agents) == by("agent", split)["fallbacks"]
    assert block["not_grounded"] == [r["scenario_id"] for r in block["rows"] if r["agent"].get("grounded") is False]


# ---------------------------------------------------------------- the variance run, from its own recordings


def observed(scenario_id: str, folder: Path) -> dict[str, Any] | None:
    found = expected_agent(scenario_id, folder)
    return {f: found[f] for f in (*FIELDS, "source")} if found["answered"] else None


@functools.cache
def all_runs() -> dict[str, list[dict[str, Any] | None]]:
    return {sid: [observed(sid, folder) for folder in RUN_SETS.values()] for sid in TEST}


def value(run: dict[str, Any] | None, field: str) -> Any:
    return None if run is None else run[field]


def test_the_variance_block_names_its_split_its_run_sets_and_what_it_compares() -> None:
    v = stored()["variance"]
    assert (v["split"], v["n"]) == ("test", SIZES["test"])
    assert v["run_sets"] == list(RUN_SETS) and v["runs_per_scenario"] == 1 + VARIANCE_RUNS
    assert v["fields"] == list(FIELDS)
    assert [row["scenario_id"] for row in v["per_scenario"]] == list(TEST)


def test_every_variance_row_is_what_the_four_recordings_of_that_scenario_say() -> None:
    for row in stored()["variance"]["per_scenario"]:
        runs = all_runs()[row["scenario_id"]]
        assert row["sources"] == [value(r, "source") for r in runs]
        for field in FIELDS:
            values = [value(r, field) for r in runs]
            assert row["values"][field] == values, (row["scenario_id"], field)
            assert row["distinct"][field] == len(set(values))
            assert row["differs_from_reference"][field] == sum(v != values[0] for v in values[1:])
        assert row["stable"] is all(row["distinct"][f] == 1 for f in FIELDS)


def test_the_overall_stability_counts_are_the_counts_over_the_rows() -> None:
    v = stored()["variance"]
    rows = v["per_scenario"]
    further = VARIANCE_RUNS * len(TEST)
    for field in FIELDS:
        assert v["scenarios_stable"][field] == [sum(r["distinct"][field] == 1 for r in rows), len(TEST)]
        assert v["variance_runs_differing"][field] == [sum(r["differs_from_reference"][field] for r in rows), further]
    assert v["scenarios_stable"]["all"] == [sum(r["stable"] for r in rows), len(TEST)]
    assert v["runs_answered"] == [sum(r is not None for runs in all_runs().values() for r in runs),
                                  (1 + VARIANCE_RUNS) * len(TEST)]  # fmt: skip


def test_each_run_set_is_scored_by_the_scorer_and_gated_by_the_evaluator() -> None:
    truths = scoring_run.load_truths("test")
    reference = [s for s in scored() if (s.system, s.split) != ("agent", "test")]
    sets = stored()["variance"]["per_run_set"]
    assert [s["run_set"] for s in sets] == list(RUN_SETS)
    for position, (entry, folder) in enumerate(zip(sets, RUN_SETS.values(), strict=True)):
        answers = []
        for sid in TEST:
            try:
                proposal, grounded = grounding.replay_grounded(sid, LIVE, recordings_dir=folder)
            except (loop.LoopError, OSError, ValueError, KeyError):
                continue
            answers.append(Answer.from_proposal(proposal, grounding_passed=grounded))
        s = score("agent", "test", truths, answers)
        pair = lambda ratio: [str(ratio.numerator), str(ratio.denominator)]
        assert entry["answered"] == [len(answers), len(TEST)]
        assert entry["root_cause_top1"] == pair(s.root_cause_top1)
        assert entry["route_accuracy"] == pair(s.route_accuracy)
        assert entry["dollar_weighted_route_accuracy"] == pair(s.dollar_weighted_route_accuracy)
        assert entry["grounding_passed"] == [sum(a.grounding_passed for a in answers), len(TEST)]
        assert (entry["trap_false_positives"], entry["trap_scenarios"]) == (s.trap_false_positives, s.trap_scenarios)
        assert entry["fallbacks"] == sum(value(runs[position], "source") == "fallback" for runs in all_runs().values())
        found = gates.evaluate(gates.load_hard(), tree=gates.inspect_tree(ROOT), scores=[*reference, s], first="",
                               second="")  # fmt: skip
        assert entry["gates_failed"] == [r.key for r in found if r.status == "fail"]


def test_the_four_run_sets_are_four_separate_runs_and_the_extra_three_are_not_replay_recordings() -> None:
    for sid in TEST:
        message_ids = []
        for folder in RUN_SETS.values():
            path = folder / LIVE / f"{sid}.json"
            if path.is_file():
                message_ids.append({turn["response"]["id"] for turn in json.loads(path.read_text())["turns"]})
        assert sum(len(found) for found in message_ids) == len(set().union(*message_ids)), sid
    for name, folder in RUN_SETS.items():
        if name != "reference":
            assert ROOT / "recordings" not in folder.parents
            assert {p.stem for p in folder.rglob("*.json")} <= set(TEST), "a variance run outside the test split"
            assert {p.parent.name for p in folder.rglob("*.json")} <= {LIVE}


# ---------------------------------------------------------------- the usage log of the live runs


def recorded_tokens(row: dict[str, Any]) -> dict[str, int]:
    facts = output.replay_run_facts(row["scenario_id"], LIVE, recordings_dir=RUN_SETS[row["pass"]])
    return {f: facts[f] for f in TOKEN_FIELDS}


def test_the_usage_log_numbers_every_run_and_stays_inside_the_cap_and_the_tripwires() -> None:
    log = ledger()
    runs = log["runs"]
    assert (log["split"], log["model"], log["prompt_id"]) == ("test", loop.MODEL, LIVE)
    assert [r["run"] for r in runs] == list(range(1, len(runs) + 1))
    assert len(runs) == log["runs_used"] <= log["cap"]
    assert {r["scenario_id"] for r in runs} <= set(TEST), "a live run of this story outside the test split"
    assert {r["pass"] for r in runs} <= set(RUN_SETS)
    for field in TOKEN_FIELDS:
        assert log["totals"][field] == sum(r[field] for r in runs), field
    out, fresh = 0, 0
    for r in runs:
        out, fresh = out + r["output_tokens"], fresh + r["input_tokens"] + r["cache_creation_input_tokens"]
        assert r["running"] == {"runs": r["run"], "output_tokens": out, "input_plus_cache_write_tokens": fresh}
    assert out <= log["tripwires"]["output_tokens"]
    assert fresh <= log["tripwires"]["input_plus_cache_write_tokens"]


def test_the_reference_run_came_first_once_per_test_scenario_and_was_never_repeated_for_its_answer() -> None:
    runs = ledger()["runs"]
    reference = [r for r in runs if r["pass"] == "reference"]
    later = [r for r in runs if r["pass"] != "reference"]
    assert not later or max(r["run"] for r in reference) < min(r["run"] for r in later)
    kept = [r["scenario_id"] for r in reference if r["recording"] is not None]
    assert sorted(kept) == list(TEST), "one recorded reference run per test scenario, no more"
    for sid in TEST:
        attempts = [r for r in reference if r["scenario_id"] == sid]
        # the one permitted retry: after an attempt that left no recording at all
        assert len(attempts) <= 2 and all(r["recording"] is None for r in attempts[:-1]), sid


def test_every_recording_of_this_story_is_one_run_of_the_log_with_the_recordings_own_token_counts() -> None:
    kept = [r for r in ledger()["runs"] if r["recording"] is not None]
    on_disk = sorted(str((folder / LIVE / f"{sid}.json").relative_to(ROOT)) for folder in RUN_SETS.values()
                     for sid in TEST if (folder / LIVE / f"{sid}.json").is_file())  # fmt: skip
    assert sorted(r["recording"] for r in kept) == on_disk
    for r in kept:
        assert r["recording"] == str((RUN_SETS[r["pass"]] / LIVE / f"{r['scenario_id']}.json").relative_to(ROOT))
        assert {f: r[f] for f in TOKEN_FIELDS} == recorded_tokens(r), r["recording"]


def test_the_reports_usage_block_is_the_logs_totals_per_pass_with_an_estimated_cost() -> None:
    block, runs = stored()["usage"], ledger()["runs"]
    assert (block["cap"], block["runs_used"]) == (ledger()["cap"], len(runs))
    groups = {"reference": [r for r in runs if r["pass"] == "reference"],
              "variance": [r for r in runs if r["pass"] != "reference"], "total": runs}  # fmt: skip
    assert [p["pass"] for p in block["passes"]] == list(groups)
    for entry in block["passes"]:
        rows = groups[entry["pass"]]
        tokens = {f: sum(r[f] for r in rows) for f in TOKEN_FIELDS}
        assert entry["runs"] == len(rows) and entry["recordings"] == sum(r["recording"] is not None for r in rows)
        assert {f: entry[f] for f in TOKEN_FIELDS} == tokens
        assert D(entry["cost_usd_estimate"]) == cost.estimate_usd({f: tokens[f] for f in cost.TOKEN_FIELDS}, loop.MODEL)
    assert block["tripwires"] == {
        "output_tokens": {"used": ledger()["totals"]["output_tokens"], "limit": ledger()["tripwires"]["output_tokens"]},
        "input_plus_cache_write_tokens": {
            "used": ledger()["totals"]["input_tokens"] + ledger()["totals"]["cache_creation_input_tokens"],
            "limit": ledger()["tripwires"]["input_plus_cache_write_tokens"],
        },
    }


# ---------------------------------------------------------------- the committed files are the generator's


def test_the_committed_json_is_what_the_generator_builds_from_this_checkout() -> None:
    assert REPORT_JSON.read_text() == report.to_json(report.build())


def test_the_pages_are_the_rendering_of_the_committed_json_and_log() -> None:
    assert REPORT_MD.read_text() == report.render(stored())
    assert USAGE_MD.read_text() == report.render_usage(ledger())


# ---------------------------------------------------------------- the page against the JSON

FRACTION = re.compile(r"(?<![\w.$])([0-9]+(?:\.[0-9]+)?)/([0-9]+(?:\.[0-9]+)?)(?![\w/])")
RATE = re.compile(r"= ([0-9]+\.[0-9]{4})\b")
DOLLARS = re.compile(r"\$([0-9]+\.[0-9]+)")


def walk(node: Any) -> Any:
    yield node
    for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from walk(child)


def figures_of(document: Any) -> tuple[set[str], set[str], set[str]]:
    """Every fraction, four-place rate and four-place dollar amount the JSON holds."""
    fractions, rates, dollars = set(), set(), set()
    for node in walk(document):
        if isinstance(node, dict) and {"numerator", "denominator"} <= set(node):
            fractions.add(f"{node['numerator']}/{node['denominator']}")
            if node.get("rate") is not None:
                rates.add(str(D(node["rate"]).quantize(FOUR)))
        elif isinstance(node, list) and len(node) == 2 and all(isinstance(x, str | int) for x in node):
            fractions.add(f"{node[0]}/{node[1]}")
        elif isinstance(node, str):
            fractions.update(f"{a}/{b}" for a, b in FRACTION.findall(node))
            if re.fullmatch(r"[0-9]+\.[0-9]+", node):
                dollars.add(str(D(node).quantize(FOUR)))
    return fractions, rates, dollars


def lines_with_figures(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if FRACTION.search(ln) or RATE.search(ln) or DOLLARS.search(ln)]


def test_every_fraction_rate_and_dollar_amount_on_the_page_is_a_figure_of_the_json() -> None:
    fractions, rates, dollars = figures_of(stored())
    page = REPORT_MD.read_text()
    assert lines_with_figures(page), "the page reports no figure"
    assert not sorted({f"{a}/{b}" for a, b in FRACTION.findall(page)} - fractions)
    assert not sorted(set(RATE.findall(page)) - rates)
    assert not sorted(set(DOLLARS.findall(page)) - dollars)


def shown(ratio: dict[str, Any] | None) -> str:
    if ratio is None:
        return "n/a"
    rate = "undefined" if ratio["rate"] is None else str(D(ratio["rate"]).quantize(FOUR))
    return f"{ratio['numerator']}/{ratio['denominator']} = {rate}"


@pytest.mark.parametrize("split", corpus.SPLITS)
def test_the_comparison_table_shows_every_spec_metric_for_agent_and_baseline_as_the_json_has_them(split: str) -> None:
    agent, baseline = by("agent", split), by("baseline", split)
    page = REPORT_MD.read_text().splitlines()

    def cells(label: str) -> list[str]:
        rows = [ln for ln in page if ln.startswith(f"| {label} ({tag(split)})")]
        assert len(rows) == 1, (label, split, rows)
        return [cell.strip() for cell in rows[0].strip("|").split("|")][1:]

    for label, key in [("Root-cause top-1", "root_cause_top1"), ("Route accuracy", "route_accuracy"),
                       ("Dollar-weighted route accuracy", "dollar_weighted_route_accuracy"),
                       ("Abstention precision on ambiguous scenarios", "abstention_precision"),
                       ("Abstention recall on ambiguous scenarios", "abstention_recall"),
                       ("Grounding pass rate", "grounding_pass_rate"),
                       ("Tool calls per scenario", "tool_calls_per_scenario")]:  # fmt: skip
        assert cells(label) == [shown(agent[key]), shown(baseline[key])], label
    traps = [f"{s['trap_false_positives']} of {s['trap_scenarios']} trap scenarios" for s in (agent, baseline)]
    assert cells("Trap scenarios called a denial") == traps
    assert cells("Fallbacks") == [f"{agent['fallbacks']} of {agent['scenarios']} runs", "n/a"]
    block = stored()["splits"][split]["abstentions"]
    assert cells("Abstentions") == [str(block["agent"]), str(block["baseline"])]
    spent = cells("Estimated cost per scenario")
    assert spent[0].startswith(f"${D(agent['cost_per_scenario_usd']['rate']).quantize(FOUR)}") and spent[1] == "n/a"


def test_the_page_shows_every_gate_with_the_status_the_evaluator_gave_it() -> None:
    page = REPORT_MD.read_text().splitlines()
    for result in stored()["gates"]:
        rows = [ln for ln in page if ln.startswith(f"| {result['gate']} | `{result['key']}` |")]
        assert len(rows) == 1, result["key"]
        assert f"| {gates.WORDS[result['status']]} |" in rows[0] and result["detail"] in rows[0]


def test_the_page_shows_every_variance_row_and_run_set_as_the_json_has_them() -> None:
    page = REPORT_MD.read_text().splitlines()
    v = stored()["variance"]
    runs = f"{v['runs_per_scenario']} runs"
    for row in v["per_scenario"]:
        lines = [ln for ln in page if ln.startswith(f"| {row['scenario_id']} | {tag('test')}; {runs} |")]
        assert len(lines) == 1, row["scenario_id"]
        cells = [cell.strip() for cell in lines[0].strip("|").split("|")][2:]
        assert cells[: len(FIELDS)] == [f"{row['distinct'][f]} ({row['differs_from_reference'][f]} differ)"
                                        for f in FIELDS]  # fmt: skip
    for entry in v["per_run_set"]:
        lines = [ln for ln in page if ln.startswith(f"| {entry['run_set']} ({tag('test')}; 1 run per scenario) |")]
        assert len(lines) == 1, entry["run_set"]
        for key in ("root_cause_top1", "route_accuracy", "dollar_weighted_route_accuracy", "grounding_passed"):
            assert f"| {entry[key][0]}/{entry[key][1]} |" in lines[0], key


def test_every_line_with_a_figure_states_its_split_and_size_and_the_variance_lines_their_run_count() -> None:
    """SPEC §12 and the story's third task."""
    tags = [tag(split) for split in SIZES]
    for path in (REPORT_MD, USAGE_MD):
        text = path.read_text()
        # a table row needs the tag when it holds a digit anywhere after its first cell
        rows = [ln for ln in text.splitlines() if ln.startswith("| ") and re.search(r"[0-9]", ln.split("|", 2)[2])]
        assert rows, path.name
        assert not [ln for ln in {*lines_with_figures(text), *rows} if not any(t in ln for t in tags)], path.name
    section = REPORT_MD.read_text().split("\n## ")
    variance = next(part for part in section if part.lower().startswith("variance"))
    assert not [ln for ln in lines_with_figures(variance) if not re.search(r"[0-9]+ runs?\b", ln)]


def test_gate_4_is_never_quoted_without_saying_why_the_baseline_is_perfect_on_root_cause() -> None:
    page = REPORT_MD.read_text()
    quoting = [ln for ln in page.splitlines() if re.search(r"gate 4|beats_baseline|beats baseline", ln, re.IGNORECASE)]
    assert quoting
    assert not [ln for ln in quoting if "by construction" not in ln]
    assert "data/codes/mapping.yaml" in page and "at least" in page and "strictly above" in page


def test_the_page_states_its_limits() -> None:
    page = " ".join(REPORT_MD.read_text().lower().split())
    for words in ("synthetic", "fictional payers", "one recorded run per scenario", "tuned on the dev split",
                  "saturated", "real-world", "false passes", "false failures", "fallback", "abstain example",
                  "estimate", "list prices", "not a billed amount", "decisions/32.md"):  # fmt: skip
        assert words in page, words
    assert f"{sum(SIZES.values())} synthetic scenarios" in page


def limits_section() -> str:
    parts = REPORT_MD.read_text().split("\n## ")
    return " ".join(next(part for part in parts if part.startswith("Limits")).split())


def test_the_limits_say_the_test_split_is_spent() -> None:
    limits = limits_section()
    assert "the test split is spent" in limits.lower()
    assert f"these {SIZES['test']} scenarios" in limits and "no longer a held-out result" in limits


def test_the_claims_about_the_corpus_and_the_baseline_name_their_sources() -> None:
    limits = limits_section()
    for words, source in (("hand-built", "data/labels_card.md"), ("invented", "data/labels_card.md"),
                          ("frozen", "STATE.md"), ("strengthened before the test run", "SPEC §10")):  # fmt: skip
        lines = [part for part in limits.split(" - **") if words in part]
        assert lines, words
        assert all(source in part for part in lines), (words, source)
    card = (ROOT / "data" / "labels_card.md").read_text()
    assert "hand-built" in card and "invented" in card
    assert "strengthened before the test run" in (ROOT / "docs" / "SPEC.md").read_text()
    assert "fixed before any agent run" not in limits


# ---------------------------------------------------------------- nothing private in results/


def universe_names() -> list[str]:
    patients = yaml.safe_load((ROOT / "data" / "universe" / "patients.yaml").read_text())["patients"]
    people = [p["name"] for p in patients]
    people += [p["name"] for p in yaml.safe_load((ROOT / "data" / "universe" / "providers.yaml").read_text())
               .get("rendering_providers", [])]  # fmt: skip
    return sorted({name.lower() for name in people})


def test_no_key_material_and_no_patient_or_provider_name_anywhere_under_results() -> None:
    assert loop.find_key_material(ROOT / "recordings", RESULTS) == []
    names = universe_names()
    assert len(names) > 20
    for path in sorted(p for p in RESULTS.rglob("*") if p.is_file()):
        text = path.read_text().lower()
        assert not [name for name in names if name in text], path.name


def test_the_usage_module_knows_where_each_pass_is_recorded() -> None:
    assert {name: usage.pass_dir(name) for name in usage.PASSES} == RUN_SETS
    assert usage.LEDGER == LEDGER
