"""The results report (story #38; docs/SPEC.md §11 and §12): results/report.json, results/report.md and
results/test-usage.md, written from replay. Nothing here calls a model.

    uv run python -m scoring.report            # write the three files
    uv run python -m scoring.report --check    # exit 1 when a committed file differs from a fresh build

`build()` works everything out again from the recordings: the scorer's scores for the baseline and the agent on
both splits, the hard gates as `scoring.gates.evaluate` decides them (they are not decided again here), one row
per scenario, the run-to-run variance of the test split (the recorded reference run plus the further live runs
kept under results/variance/), and the token usage of the story's live runs with a cost estimated from list
prices (scoring/cost.py). `render()` turns that JSON, and nothing else, into the page: every figure on the page
is a figure of the JSON, and every line with a figure states its split and size.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from scoring import cost, gates, usage
from scoring import run as scoring_run
from scoring.metrics import Ratio, Scores, score
from triage.baseline import corpus

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
REPORT_JSON, REPORT_MD, USAGE_MD = RESULTS / "report.json", RESULTS / "report.md", RESULTS / "test-usage.md"
SPLITS = ("test", "dev")  # the order of the page: the held-out split first
FIELDS = ("root_cause", "route", "is_denial", "grounded")  # what the variance run compares between runs
TOKEN_FIELDS = usage.TOKEN_FIELDS
FOUR = Decimal("0.0001")
AGENT, BASELINE = "agent", "baseline"


# ---------------------------------------------------------------- build: everything from replay


def _pair(ratio: Ratio) -> list[str]:
    return [str(ratio.numerator), str(ratio.denominator)]


def _run_row(scenario_id: str, prompt_id: str, replay: scoring_run.ReplayFn, facts: scoring_run.FactsFn) -> dict[str, Any]:
    """One recorded run as the report shows it; `{"answered": False}` when the recording gives no proposal."""
    try:
        proposal, grounded = replay(scenario_id, prompt_id)
    except Exception:  # noqa: BLE001  (as the scorer: whatever stops this replay is no answer for this scenario)
        return {"answered": False}
    found = facts(scenario_id, prompt_id)
    spent = cost.estimate_usd(found, scoring_run.agent_model())
    return {"answered": True, "root_cause": proposal.root_cause, "route": proposal.route,
            "is_denial": proposal.is_denial, "abstain": proposal.abstain, "confidence": proposal.confidence,
            "dollars_at_stake": proposal.model_dump(mode="json")["dollars_at_stake"], "grounded": grounded,
            "source": found["source"], "tool_calls": found["tool_calls"],
            **{field: found[field] for field in TOKEN_FIELDS}, "cost_usd_estimate": str(spent)}  # fmt: skip


def _split_block(split: str, prompt_id: str, by: dict[tuple[str, str], Scores]) -> dict[str, Any]:
    replay, facts = scoring_run.entry_points(usage.pass_dir(usage.REFERENCE))
    marks = {system: {r.scenario_id: r for r in by[system, split].per_scenario} for system in (AGENT, BASELINE)}
    baseline = {r.scenario_id: r for r in corpus.run_split(split)}
    rows = []
    for truth in scoring_run.load_truths(split):
        sid = truth.scenario_id
        mine, theirs, b = marks[AGENT][sid], marks[BASELINE][sid], baseline[sid]
        rows.append({
            "scenario_id": sid,
            "label": {"root_cause": truth.root_cause, "route": truth.route, "is_ambiguous": truth.is_ambiguous},
            "dollars_at_stake": str(truth.dollars_at_stake),
            "agent": {**_run_row(sid, prompt_id, replay, facts), "root_cause_ok": mine.root_cause_ok,
                      "route_ok": mine.route_ok, "trap_false_positive": mine.trap_false_positive},
            "baseline": {"root_cause": b.root_cause, "route": b.route, "is_denial": b.is_denial, "abstain": b.abstain,
                         "root_cause_ok": theirs.root_cause_ok, "route_ok": theirs.route_ok},
        })  # fmt: skip
    answered = [row["agent"] for row in rows if row["agent"]["answered"]]
    return {
        "n": len(rows),
        "tokens": {field: sum(a[field] for a in answered) for field in TOKEN_FIELDS},
        "cost_usd_estimate": str(sum((Decimal(a["cost_usd_estimate"]) for a in answered), Decimal(0))),
        "tool_calls": sum(a["tool_calls"] for a in answered),
        "abstentions": {AGENT: sum(a["abstain"] for a in answered),
                        BASELINE: sum(row["baseline"]["abstain"] for row in rows)},
        "fallbacks": sum(a["source"] == "fallback" for a in answered),
        "not_grounded": [row["scenario_id"] for row in rows if row["agent"].get("grounded") is False],
        "rows": rows,
    }  # fmt: skip


def _variance(prompt_id: str, results: Sequence[Scores]) -> dict[str, Any]:
    """The test split run several times: the recorded reference run and the further live runs, set by set."""
    split = usage.SPLIT
    scenario_ids = corpus.scenario_ids(split)
    truths = scoring_run.load_truths(split)
    others = [s for s in results if (s.system, s.split) != (AGENT, split)]
    tree, hard = gates.inspect_tree(ROOT), gates.load_hard()
    runs: dict[str, list[dict[str, Any]]] = {sid: [] for sid in scenario_ids}
    per_set = []
    for name in usage.PASSES:
        replay, facts = scoring_run.entry_points(usage.pass_dir(name))
        for sid in scenario_ids:
            runs[sid].append(_run_row(sid, prompt_id, replay, facts))
        # A scenario that does not replay in this set has no answer here, and the scorer counts it as missing.
        answers = scoring_run.replay_split(split, prompt_id=prompt_id, replay=replay).answers
        s = score(AGENT, split, truths, answers)
        found = gates.evaluate(hard, tree=tree, scores=[*others, s], first="", second="")
        per_set.append({
            "run_set": name,
            "answered": [len(answers), len(scenario_ids)],
            "root_cause_top1": _pair(s.root_cause_top1),
            "route_accuracy": _pair(s.route_accuracy),
            "dollar_weighted_route_accuracy": _pair(s.dollar_weighted_route_accuracy),
            "grounding_passed": [sum(a.grounding_passed for a in answers), len(scenario_ids)],
            "trap_false_positives": s.trap_false_positives,
            "trap_scenarios": s.trap_scenarios,
            "fallbacks": sum(runs[sid][-1].get("source") == "fallback" for sid in scenario_ids),
            "gates_failed": [r.key for r in found if r.status == "fail"],
        })  # fmt: skip
    rows = [_variance_row(sid, runs[sid]) for sid in scenario_ids]
    further = usage.VARIANCE_RUNS * len(scenario_ids)
    return {
        "split": split,
        "n": len(scenario_ids),
        "run_sets": list(usage.PASSES),
        "runs_per_scenario": len(usage.PASSES),
        "fields": list(FIELDS),
        "runs_answered": [sum(r["answered"] for sid in scenario_ids for r in runs[sid]),
                          len(usage.PASSES) * len(scenario_ids)],
        "scenarios_stable": {**{f: [sum(r["distinct"][f] == 1 for r in rows), len(rows)] for f in FIELDS},
                             "all": [sum(r["stable"] for r in rows), len(rows)]},
        "variance_runs_differing": {f: [sum(r["differs_from_reference"][f] for r in rows), further] for f in FIELDS},
        "per_run_set": per_set,
        "per_scenario": rows,
    }  # fmt: skip


def _variance_row(scenario_id: str, runs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """A run with no answer has the value None, which differs from every answer."""
    values = {f: [run.get(f) for run in runs] for f in FIELDS}
    distinct = {f: len(set(values[f])) for f in FIELDS}
    return {
        "scenario_id": scenario_id,
        "values": values,
        "sources": [run.get("source") for run in runs],
        "distinct": distinct,
        "differs_from_reference": {f: sum(v != values[f][0] for v in values[f][1:]) for f in FIELDS},
        "stable": all(count == 1 for count in distinct.values()),
    }


def _usage_block(ledger: dict[str, Any], model: str) -> dict[str, Any]:
    runs = ledger["runs"]
    groups = {"reference": [r for r in runs if r["pass"] == usage.REFERENCE],
              "variance": [r for r in runs if r["pass"] != usage.REFERENCE], "total": runs}  # fmt: skip
    passes = []
    for name, rows in groups.items():
        tokens = {field: sum(r[field] for r in rows) for field in TOKEN_FIELDS}
        passes.append({"pass": name, "runs": len(rows), "recordings": sum(r["recording"] is not None for r in rows),
                       **tokens, "cost_usd_estimate": str(cost.estimate_usd(tokens, model))})  # fmt: skip
    totals = ledger["totals"]
    return {
        "cap": ledger["cap"],
        "runs_used": len(runs),
        "passes": passes,
        "tripwires": {
            "output_tokens": {"used": totals["output_tokens"], "limit": ledger["tripwires"]["output_tokens"]},
            "input_plus_cache_write_tokens": {
                "used": totals["input_tokens"] + totals["cache_creation_input_tokens"],
                "limit": ledger["tripwires"]["input_plus_cache_write_tokens"],
            },
        },
    }


def _soft(by: dict[tuple[str, str], Scores]) -> dict[str, Any]:
    """The one soft target of the gate file. Reported, never gating."""
    minimum = Decimal(str(yaml.safe_load(gates.GATES_FILE.read_text())["soft"]["abstention_recall_min"]))
    met = {}
    for split in SPLITS:
        recall = by[AGENT, split].abstention_recall
        met[split] = bool(recall.denominator) and recall.numerator >= minimum * recall.denominator
    return {"abstention_recall_min": str(minimum), "met": met}


def _margin(block: dict[str, Any], by: dict[tuple[str, str], Scores]) -> dict[str, Any]:
    """Where agent and baseline differ on route on the test split, and the dollars at stake on those scenarios.
    This is the whole difference in dollar-weighted route accuracy that gate 4 compares."""
    total = str(by[BASELINE, usage.SPLIT].dollar_weighted_route_accuracy.denominator)
    gained = [r for r in block["rows"] if r[AGENT]["route_ok"] and not r[BASELINE]["route_ok"]]
    lost = [r for r in block["rows"] if r[BASELINE]["route_ok"] and not r[AGENT]["route_ok"]]

    def dollars(rows: Sequence[dict[str, Any]]) -> list[str]:
        return [str(sum((Decimal(r["dollars_at_stake"]) for r in rows), Decimal(0))), total]

    return {"split": usage.SPLIT, "n": block["n"],
            "agent_right_baseline_wrong": [r["scenario_id"] for r in gained], "dollars_gained": dollars(gained),
            "baseline_right_agent_wrong": [r["scenario_id"] for r in lost], "dollars_lost": dollars(lost)}  # fmt: skip


def build(*, rescore: Callable[[], str] | None = None) -> dict[str, Any]:
    """The whole report as JSON-ready builtins, from this checkout's recordings, labels and usage log."""
    prompt_id, model = scoring_run.agent_prompt_id(), scoring_run.agent_model()
    results = scoring_run.run(agent=scoring_run.load_agent_answers)
    by = {(s.system, s.split): s for s in results}
    first = scoring_run.to_json(results)
    found = gates.evaluate(gates.load_hard(), tree=gates.inspect_tree(ROOT), scores=results, first=first,
                           second=(rescore or scoring_run.rescore_in_fresh_process)())  # fmt: skip
    sizes = {split: by[BASELINE, split].scenarios for split in scoring_run.SPLITS}
    splits = {split: _split_block(split, prompt_id, by) for split in SPLITS}
    return {
        "story": usage.STORY,
        "prompt_id": prompt_id,
        "model": model,
        "corpus": {"scenarios": sum(sizes.values()), **sizes},
        "runs": {"recorded_per_scenario": 1, "variance_per_test_scenario": usage.VARIANCE_RUNS},
        "pricing": {"model": model, "source": cost.PRICE_SOURCE, "read": cost.PRICE_READ, "label": cost.LABEL,
                    "supplied_by": cost.PRICE_SUPPLIED_BY, "verified_by_builder": False,
                    "usd_per_million_tokens": {k: str(v) for k, v in cost.USD_PER_MILLION_TOKENS[model].items()}},
        "scores": json.loads(first)["scores"],
        "gates": [r.model_dump(mode="json") for r in found],
        "gates_failed": gates.failed(found),
        "soft": _soft(by),
        "margin": _margin(splits[usage.SPLIT], by),
        "splits": splits,
        "variance": _variance(prompt_id, results),
        "usage": _usage_block(usage.load(), model),
    }  # fmt: skip


def to_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2) + "\n"


# ---------------------------------------------------------------- render: the page, from the JSON alone

GATE4_WHY = (
    "The baseline is perfect on root cause on this corpus by construction: the scenarios are generated from payer "
    "rules whose codes `data/codes/mapping.yaml` classifies, and the baseline reads the same mapping, so the root "
    "cause is readable from the codes."
)
GATE4_SHORT = "the baseline is perfect on root cause by construction, so a tie there is the ceiling: see the top of the page"
MEASURED = {"1": "both", "3": "test", "4": "test", "5": "both", "inv5": "both"}  # gate -> the splits it reads
METRICS = (
    ("Root-cause top-1", "root_cause_top1"),
    ("Route accuracy", "route_accuracy"),
    ("Dollar-weighted route accuracy", "dollar_weighted_route_accuracy"),
    ("Abstention precision on ambiguous scenarios", "abstention_precision"),
    ("Abstention recall on ambiguous scenarios", "abstention_recall"),
    ("Grounding pass rate", "grounding_pass_rate"),
    ("Tool calls per scenario", "tool_calls_per_scenario"),
)
FIELD_WORDS = {"root_cause": "Root cause", "route": "Route", "is_denial": "Denial flag", "grounded": "Grounding verdict"}


def _q(amount: str | Decimal) -> str:
    return str(Decimal(amount).quantize(FOUR))


def _ratio(ratio: dict[str, Any] | None) -> str:
    if ratio is None:
        return "n/a"
    rate = "undefined" if ratio["rate"] is None else _q(ratio["rate"])
    return f"{ratio['numerator']}/{ratio['denominator']} = {rate}"


def _yes(flag: object) -> str:
    return "yes" if flag is True else "no" if flag is False else "-"


def _table(head: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return [*lines, *("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows), ""]


class _Page:
    """The report's JSON with the few lookups the page needs."""

    def __init__(self, report: dict[str, Any]) -> None:
        self.r = report
        self.sizes = {split: report["corpus"][split] for split in SPLITS}
        self.scores = {(s["system"], s["split"]): s for s in report["scores"]}

    def tag(self, split: str) -> str:
        return f"{split}, n={self.sizes[split]}"

    def both(self) -> str:
        return " and ".join(self.tag(split) for split in reversed(SPLITS))

    # ------------------------------------------------------------ sections

    def head(self) -> list[str]:
        r, c = self.r, self.r["corpus"]
        failed = [g["key"] for g in r["gates"] if g["status"] == "fail"]
        verdict = ("**At least one hard gate FAILED: " + ", ".join(f"`{key}`" for key in failed) + ".** That is the "
                   "result; nothing was changed or run again to alter it." if failed else
                   "**No hard gate evaluated here failed.**")  # fmt: skip
        return [
            "# Results: the triage agent against the rule-based baseline",
            "",
            (f"Prompt `{r['prompt_id']}`, model `{r['model']}`. The corpus is {c['scenarios']} synthetic scenarios "
            f"with fictional payers: a dev split ({self.tag('dev')}), on which the prompt was tuned, and a test "
            f"split ({self.tag('test')}), which was held out and run once for this report. There is one recorded "
            f"run per scenario; the test split was then run {r['runs']['variance_per_test_scenario']} more times "
            "live to see how much the answers move between runs. Nothing here is a claim about real-world "
            "remittances, payers or savings (see Limits). Every figure is written with its split and size."),
            "",
            f"{verdict} {self.gate4()}",
            "",
        ]  # fmt: skip

    def gate4(self) -> str:
        """Why a tie on root cause is the ceiling, what gate 4 therefore asks, and the whole margin."""
        return (f"{GATE4_WHY} So gate 4 asks only for a root-cause score at least equal to the baseline's, "
                f"and for a dollar-weighted route accuracy strictly above it. {self.margin()}")  # fmt: skip

    def margin(self) -> str:
        """How much separates the two systems on the test split: said beside the gate 4 statement, same line."""
        m, tag = self.r["margin"], self.tag(self.r["margin"]["split"])
        mine, theirs = (self.scores[system, m["split"]]["root_cause_top1"] for system in (AGENT, BASELINE))
        gained, lost = m["agent_right_baseline_wrong"], m["baseline_right_agent_wrong"]
        return (f"On root cause the agent scores {mine['numerator']}/{mine['denominator']} and the baseline "
                f"{theirs['numerator']}/{theirs['denominator']} ({tag}). The agent's whole margin over the baseline "
                f"on the test split is {len(gained)} route{'' if len(gained) == 1 else 's'}: the agent is right and "
                f"the baseline wrong on {', '.join(gained) or 'no scenario'}, {m['dollars_gained'][0]}/"
                f"{m['dollars_gained'][1]} of the dollars at stake ({tag}); the baseline is right and the agent wrong "
                f"on {', '.join(lost) or 'no scenario'}, {m['dollars_lost'][0]}/{m['dollars_lost'][1]} of the dollars "
                f"at stake ({tag}). On every other test scenario the two give routes that score the same.")  # fmt: skip

    def gate_table(self) -> list[str]:
        rows = []
        for g in self.r["gates"]:
            where = {"both": f"{self.both()}; one recorded run per scenario", "test": self.tag("test"),
                     None: "another CI job; not measured here"}[MEASURED.get(g["gate"])]  # fmt: skip
            note = f" ({GATE4_SHORT})" if g["gate"] == "4" else ""
            rows.append((g["gate"], f"`{g['key']}`", gates.WORDS[g["status"]], where, g["detail"] + note))
        return [
            "## Hard gates",
            "",
            ("As `scoring.gates.evaluate` decides them from `scoring/gates.yaml`, on the recorded run. `OTHER CI JOB` "
            "means the gate is enforced by another required CI job and is not counted as a pass here. `inv5` is not "
            "a key of the gate file: it is the rule that a scenario with no recorded proposal is a failure."),
            "",
            *_table(("Gate", "Key", "Result", "Measured on", "Detail"), rows),
            self.soft(),
            "",
        ]

    def soft(self) -> str:
        soft = self.r["soft"]
        parts = [f"{'met' if soft['met'][split] else 'not met'} on {split} "
                 f"({_ratio(self.scores[AGENT, split]['abstention_recall'])}; {self.tag(split)})" for split in SPLITS]  # fmt: skip
        return (f"Soft target (reported, never gating): abstention recall on ambiguous scenarios of at least "
                f"{soft['abstention_recall_min']} of them: " + "; ".join(parts) + ".")  # fmt: skip

    def comparison(self, split: str) -> list[str]:
        agent, baseline = self.scores[AGENT, split], self.scores[BASELINE, split]
        block, tag = self.r["splits"][split], self.tag(split)
        rows: list[tuple[str, str, str]] = [(f"{label} ({tag})", _ratio(agent[key]), _ratio(baseline[key]))
                                            for label, key in METRICS[:3]]  # fmt: skip
        rows.append((f"Trap scenarios called a denial ({tag})",
                     *(f"{s['trap_false_positives']} of {s['trap_scenarios']} trap scenarios" for s in (agent, baseline))))  # fmt: skip
        rows.append((f"Abstentions ({tag})", str(block["abstentions"][AGENT]), str(block["abstentions"][BASELINE])))
        rows += [(f"{label} ({tag})", _ratio(agent[key]), _ratio(baseline[key])) for label, key in METRICS[3:6]]
        fallbacks = "n/a" if agent["fallbacks"] is None else f"{agent['fallbacks']} of {agent['scenarios']} runs"
        rows.append((f"Fallbacks ({tag})", fallbacks, "n/a"))
        rows.append((f"{METRICS[6][0]} ({tag})", _ratio(agent[METRICS[6][1]]), _ratio(baseline[METRICS[6][1]])))
        spent = agent["cost_per_scenario_usd"]
        each = "n/a" if spent is None else (f"${_q(spent['rate'])} per scenario, ${_q(block['cost_usd_estimate'])} "
                                            f"for the split ({self.r['pricing']['label']})")  # fmt: skip
        rows.append((f"Estimated cost per scenario ({tag})", each, "n/a"))
        missing = agent["missing"]
        return [
            f"### {split.capitalize()} split ({tag}; one recorded run per scenario)",
            "",
            *_table(("Metric", "Agent", "Baseline"), rows),
            f"- No recorded proposal ({tag}): {', '.join(missing) or 'none'}",
            f"- Agent wrong on root cause ({tag}): {self.wrong(split, AGENT, 'root_cause')}",
            f"- Agent wrong on route ({tag}): {self.wrong(split, AGENT, 'route')}",
            f"- Agent proposals that failed the grounding checker ({tag}): {', '.join(block['not_grounded']) or 'none'}",
            f"- Agent fallbacks ({tag}): {', '.join(agent['fallback_ids']) or 'none'}",
            f"- Baseline wrong on root cause ({tag}): {self.wrong(split, BASELINE, 'root_cause')}",
            f"- Baseline wrong on route ({tag}): {self.wrong(split, BASELINE, 'route')}",
            "",
        ]

    def wrong(self, split: str, system: str, field: str) -> str:
        found = []
        for row in self.r["splits"][split]["rows"]:
            answer = row[system]
            if answer.get("answered", True) and not answer[f"{field}_ok"]:
                found.append(f"{row['scenario_id']} (said `{answer[field]}`, label `{row['label'][field]}`)")
        return "; ".join(found) or "none"

    def scenario_table(self, split: str) -> list[str]:
        tag = self.tag(split)
        rows = []
        for row in self.r["splits"][split]["rows"]:
            a, b, label = row["agent"], row["baseline"], row["label"]
            mine = (f"{a['root_cause']} → {a['route']}", _yes(a["is_denial"]), _yes(a["abstain"]), _yes(a["grounded"]),
                    a["source"], a["tool_calls"], f"${_q(a['cost_usd_estimate'])}") if a["answered"] else (
                    "no recorded proposal", "-", "-", "-", "-", "-", "-")  # fmt: skip
            rows.append((row["scenario_id"], tag,
                         f"{label['root_cause']} → {label['route']}" + (" (ambiguous)" if label["is_ambiguous"] else ""),
                         row["dollars_at_stake"], *mine, _yes(a["root_cause_ok"]), _yes(a["route_ok"]),
                         f"{b['root_cause']} → {b['route']}", _yes(b["root_cause_ok"]), _yes(b["route_ok"])))  # fmt: skip
        head = ("Scenario", "Split", "Label: root cause → route", "Dollars at stake", "Agent: root cause → route",
                "Denial", "Abstain", "Grounded", "Source", "Tool calls", "Estimated cost", "Root cause right",
                "Route right", "Baseline: root cause → route", "Baseline root cause right", "Baseline route right")  # fmt: skip
        return [f"### Every {split} scenario ({tag}; the recorded run)", "", *_table(head, rows)]

    def variance(self) -> list[str]:
        v = self.r["variance"]
        tag, n_runs = self.tag(v["split"]), v["runs_per_scenario"]
        further = n_runs - 1
        each = f"{tag}; {n_runs} runs"
        lines = [
            f"## Variance: the test split run {n_runs} times",
            "",
            (f"The model is not deterministic, and a recording is one sample. Each test scenario ({tag}) was run "
            f"{n_runs} times with the same prompt: the recorded reference run, which the scores and gates above "
            f"use, and {further} further live runs kept under `results/variance/` (never used for replay scoring). "
            f"Runs that gave a proposal: {v['runs_answered'][0]}/{v['runs_answered'][1]} ({each} per scenario); a run "
            "with no proposal counts as a value of its own (`None`). The gates are decided on the reference run "
            "only; the other run sets are shown so that a reader can see whether that one sample was typical."),
            "",
        ]  # fmt: skip
        for field in v["fields"]:
            stable, differing = v["scenarios_stable"][field], v["variance_runs_differing"][field]
            lines.append(f"- {FIELD_WORDS[field]}: the same in all {n_runs} runs for {stable[0]}/{stable[1]} "
                         f"scenarios ({each} per scenario); {differing[0]}/{differing[1]} further runs differ from "
                         f"the reference run ({tag}; {further} runs per scenario).")  # fmt: skip
        everything = v["scenarios_stable"]["all"]
        lines += [(f"- All four together: {everything[0]}/{everything[1]} scenarios gave the same root cause, route, "
                  f"denial flag and grounding verdict in all {n_runs} runs ({each} per scenario)."), ""]  # fmt: skip
        rows = []
        for entry in v["per_run_set"]:
            failed = ", ".join(f"`{key}`" for key in entry["gates_failed"]) or "none"
            if any(key.startswith("beats_baseline") for key in entry["gates_failed"]):
                failed += f" ({GATE4_SHORT})"
            rows.append((f"{entry['run_set']} ({tag}; 1 run per scenario)",
                         *(f"{entry[key][0]}/{entry[key][1]}" for key in
                           ("root_cause_top1", "route_accuracy", "dollar_weighted_route_accuracy", "grounding_passed")),
                         f"{entry['trap_false_positives']} of {entry['trap_scenarios']} trap scenarios",
                         entry["fallbacks"], failed))  # fmt: skip
        lines += [
            (f"Each run set scored on its own ({tag}; 1 run per scenario in each set). The last column lists the "
            "hard gates that would fail if that set stood in for the reference run on the test split, as "
            "`scoring.gates.evaluate` decides them with the dev recordings unchanged (gate 5 is not meaningful "
            f"there and is left out of the reading). {GATE4_WHY} That is why gate 4 can only be lost on root cause, "
            "never won there."),
            "",
            *_table(("Run set", "Root cause", "Route", "Dollar-weighted route", "Grounded", "Traps called a denial",
                     "Fallbacks", "Hard gates that would fail"), rows),
        ]  # fmt: skip
        rows = []
        for row in v["per_scenario"]:
            seen = "; ".join(f"{field}: {', '.join(str(x) for x in row['values'][field])}" for field in v["fields"]
                             if row["distinct"][field] > 1) or "-"  # fmt: skip
            rows.append((row["scenario_id"], each,
                         *(f"{row['distinct'][f]} ({row['differs_from_reference'][f]} differ)" for f in v["fields"]),
                         "yes" if row["stable"] else "no", ", ".join(s or "no answer" for s in row["sources"]),
                         seen))  # fmt: skip
        head = ("Scenario", "Split and runs", *(f"{FIELD_WORDS[f]}: distinct values (further runs that differ)"
                                                for f in v["fields"]), "Stable", "Source per run",
                "Values where the runs differ (reference first)")  # fmt: skip
        return [*lines, f"Per scenario ({each} per scenario):", "", *_table(head, rows)]

    def usage(self) -> list[str]:
        u, p, tag = self.r["usage"], self.r["pricing"], self.tag("test")
        prices = p["usd_per_million_tokens"]
        rows = [(f"{e['pass']} ({tag}; {e['runs']} runs)", e["recordings"], e["api_turns"], e["input_tokens"],
                 e["output_tokens"], e["cache_read_input_tokens"], e["cache_creation_input_tokens"],
                 f"${_q(e['cost_usd_estimate'])}") for e in u["passes"]]  # fmt: skip
        wires = u["tripwires"]
        return [
            "## Token usage and estimated cost of this story's live runs",
            "",
            (f"Token counts are the API's own, as each recording stores them. Every dollar figure in this report is "
            f"an {p['label']}: tokens times the list price of `{p['model']}` in USD per million tokens (input "
            f"{prices['input_tokens']}, output {prices['output_tokens']}, 5-minute cache write "
            f"{prices['cache_creation_input_tokens']}, cache read {prices['cache_read_input_tokens']}). "
            f"The four prices were supplied by {p['supplied_by']}, who had {p['source']} fetched on {p['read']}; that "
            "page carries no last-updated date and itself points to claude.com/pricing as the most current source. "
            "The builder of this report did not open the page, so the prices are not verified here against it. The "
            "estimate is computed by `scoring/cost.py`, never by the agent."),
            "",
            *_table(("Pass", "Recordings kept", "API turns", "Input", "Output", "Cache read", "Cache write",
                     "Estimated cost"), rows),
            (f"Scenario runs used: {u['runs_used']} of a cap of {u['cap']} ({tag}). Tripwires ({tag}): output tokens "
            f"{wires['output_tokens']['used']} of {wires['output_tokens']['limit']}; input plus cache-write tokens "
            f"{wires['input_plus_cache_write_tokens']['used']} of {wires['input_plus_cache_write_tokens']['limit']}. "
            "One row per run: `results/test-usage.md`."),
            "",
        ]  # fmt: skip

    def limits(self) -> list[str]:
        c = self.r["corpus"]
        dev = self.scores[AGENT, "dev"]
        perfect = all(dev[k]["numerator"] == dev[k]["denominator"] for k in ("root_cause_top1", "route_accuracy"))
        tuned = (f"The prompt was tuned on the dev split, where the agent scores {_ratio(dev['root_cause_top1'])} on "
                 f"root cause and {_ratio(dev['route_accuracy'])} on route ({self.tag('dev')})"
                 + (": dev is saturated, so" if perfect else ", so") + " the dev figures are not held-out figures and "
                 "say little about new scenarios. Only the test split was held out.")  # fmt: skip
        return [
            "## Limits",
            "",
            (f"- **Small and synthetic.** {c['scenarios']} synthetic scenarios with fictional payers (SH Plan A, B and "
            "C). The corpus's own card, data/labels_card.md, calls it \"small and hand-built\" and says its "
            f"providers, patients, payers and payer rules are invented. On the test split ({self.tag('test')}) one "
            "scenario moves an accuracy by about seven points. This is no claim about real-world remittances, about "
            "TR3 conformance, or about operational savings (SPEC §12)."),
            (f"- **The test split is spent.** It was held out until this report and has now been run and read. Any "
            f"later change to the prompt, the tools, the checker or the scorer that is scored on these {c['test']} "
            f"scenarios ({self.tag('test')}) is no longer a held-out result, and must be reported as such."),
            (f"- **Why the baseline's root cause is perfect.** {GATE4_WHY} A baseline tie on root cause is therefore "
            "the ceiling, and the comparison that carries information is the route: choosing it can need evidence "
            "beyond the codes (prior claims, coverage dates, the payer's rule), which the baseline does not read."),
            ("- **One sample.** There is one recorded run per scenario, and the scores and gates are that one run. "
            f"The variance section shows {self.r['runs']['variance_per_test_scenario']} more runs of the test split; "
            "that is still few. All of those runs were made on one day against one model version, so they say "
            "nothing about how the answers hold up when the model changes; and they compare four fields of the "
            "proposal, not its wording."),
            ("- **Few ambiguous scenarios.** Abstention precision and recall rest on the scenarios labelled "
            f"ambiguous: {self.scores[BASELINE, 'test']['abstention_recall']['denominator']} on the test split "
            f"({self.tag('test')}) and {self.scores[BASELINE, 'dev']['abstention_recall']['denominator']} on dev "
            f"({self.tag('dev')}). One answer decides the test figure."),
            f"- **Tuned on dev.** {tuned}",
            ("- **The abstain example in the prompt.** The prompt's generic abstain example (a missing authorization "
            "together with a non-covered service on one claim) has the same structure as one dev scenario and one "
            "test scenario (noted by the reviewer of story #34). The prompt names no scenario, code or payer, but "
            "that test scenario is not a clean test of abstention."),
            ("- **What the grounding checker does and does not show** (decisions/32.md). It checks that every cited "
            "call exists, that every number in a statement is in the result that statement cites, and that the "
            "amount is the tool's. Known false passes: numbers written as words; a number found without regard to "
            "what it measures; the sign of an amount; a statement with no number passes whatever it says. Known "
            "false failures: dates written in words, two codes joined by a comma, ordinals and glued units, a "
            "number the model sent as tool input, any number in a statement that cites a failed call. A grounded "
            "proposal is one whose citations and numbers check out, not one that is true."),
            ("- **Fallbacks.** A run whose final answer is unusable becomes an abstaining escalation built by code. "
            "It counts as the agent's answer and as an abstention, and it passes the grounding checker by "
            "construction (fixed words, the tool's amount). So the grounding pass rate is read beside the fallback "
            "count: only with no fallback is every grounded proposal the model's own."),
            ("- **The baseline.** SPEC §10 says the baseline is \"strengthened before the test run\" (traps by group "
            "code; multi-class claims and unmapped codes escalate). STATE.md records it as frozen after its own "
            "test run and gives its figures from the reviewer's verdict on PR #82; decisions/36.md lists the same "
            "figures, and decisions/37.md, written after them, records that no agent existed on main yet. This "
            "report did not re-derive that history; it ran the frozen baseline again, and its figures are the same."),
            f"- **Cost.** Every dollar figure is an {self.r['pricing']['label']}.",
            ("- **Evidence labels.** `expected_evidence` in the labels is not scored here; only root cause, route, "
            "the denial flag on trap scenarios, abstention and grounding are."),
            "",
        ]  # fmt: skip

    def making(self) -> list[str]:
        return [
            "## How this page is made",
            "",
            ("`uv run python -m scoring.report` replays the recordings (no model call) and writes "
            "`results/report.json`, this page and `results/test-usage.md`. `tests/scoring/test_report.py` works "
            "every figure of the JSON out again from replay and checks this page against the JSON. The hard gates "
            "are enforced in CI by `uv run python -m scoring.run --mode replay --enforce-gates`."),
            "",
        ]

    def text(self) -> str:
        lines = [*self.head(), *self.gate_table(), "## Agent and baseline, every SPEC §11 metric", ""]
        for split in SPLITS:
            lines += self.comparison(split)
        lines += [f"## Per scenario ({self.both()})", ""]
        for split in SPLITS:
            lines += self.scenario_table(split)
        lines += [*self.variance(), *self.usage(), *self.limits(), *self.making()]
        return "\n".join(lines).rstrip("\n") + "\n"


def gate4_statement(report: dict[str, Any]) -> str:
    """The page's gate 4 statement on its own, for the viewer: wherever agent and baseline are set side by side,
    the same words say why the baseline is perfect on root cause and how small the margin is (Gate 2b)."""
    return _Page(report).gate4()


def render(report: dict[str, Any]) -> str:
    """The page. A function of the JSON alone."""
    return _Page(report).text()


def render_usage(ledger: dict[str, Any]) -> str:
    """results/test-usage.md: one row per live scenario run of this story, with the running count."""
    n = len(corpus.scenario_ids(ledger["split"]))
    tag = f"{ledger['split']}, n={n}"
    rows = [(r["run"], tag, r["pass"], r["scenario_id"], r["outcome"], r["recording"] or "none", r["api_turns"],
             r["input_tokens"], r["output_tokens"], r["cache_read_input_tokens"], r["cache_creation_input_tokens"],
             r["running"]["output_tokens"], r["running"]["input_plus_cache_write_tokens"]) for r in ledger["runs"]]  # fmt: skip
    totals, wires = ledger["totals"], ledger["tripwires"]
    fresh = totals["input_tokens"] + totals["cache_creation_input_tokens"]
    return "\n".join([
        f"# Live-run usage log: story #{ledger['story']} ({ledger['split']} split)",
        "",
        (f"Model `{ledger['model']}`, prompt `{ledger['prompt_id']}`. A scenario run is one full agent loop on one "
        "scenario; a run that sent at least one request counts, kept or not. Token counts are the API's own, as each "
        "recording stores them. No dollar figure is in this file; the estimate is in `results/report.md`."),
        "",
        (f"**Runs used ({tag}): {ledger['runs_used']} of {ledger['cap']}.** Totals ({tag}): API turns "
        f"{totals['api_turns']}, input {totals['input_tokens']}, output {totals['output_tokens']}, cache read "
        f"{totals['cache_read_input_tokens']}, cache write {totals['cache_creation_input_tokens']}. Tripwires ({tag}): "
        f"output {totals['output_tokens']} of {wires['output_tokens']}; input plus cache write {fresh} of "
        f"{wires['input_plus_cache_write_tokens']}."),
        "",
        ("The `reference` pass is the one recorded run per test scenario (recordings/); the `variance` passes are the "
        "further runs (results/variance/), which are never used as replay recordings."),
        "",
        *_table(("Run", "Split", "Pass", "Scenario", "Outcome", "Recording", "API turns", "Input", "Output",
                 "Cache read", "Cache write", "Output so far", "Input plus cache write so far"), rows),
        "Machine-readable copy: `results/test-usage.json`.",
    ]) + "\n"  # fmt: skip


# ---------------------------------------------------------------- command line


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scoring.report", description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 when a committed file differs")
    args = parser.parse_args(argv)
    report = build()
    wanted = {REPORT_JSON: to_json(report), REPORT_MD: render(report), USAGE_MD: render_usage(usage.load())}
    if args.check:
        stale = [path.name for path, text in wanted.items() if not path.is_file() or path.read_text() != text]
        print("results: " + (f"out of date: {', '.join(stale)}" if stale else "up to date"))
        return 1 if stale else 0
    for path, text in wanted.items():
        path.write_text(text)
        print(f"wrote {path.relative_to(ROOT)}")
    failed = [g["key"] for g in report["gates"] if g["status"] == "fail"]
    print("hard gates: " + (f"FAILED: {', '.join(failed)}" if failed else "none failed"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
