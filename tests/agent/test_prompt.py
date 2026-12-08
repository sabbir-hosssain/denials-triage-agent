"""Story #34: the triage prompt, its dev-split recordings and the dev results written from them.

Nothing here pins a prompt's wording, a score, a token count or which version is live. The tests pin what must stay
true after the next prompt version: a triage prompt holds no answer key, the live prompt has a recording for every
dev scenario that replays without a model, and the committed results and usage files say what a replay says.
"""

from __future__ import annotations

import json
import re
import socket
import sys
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # the scorer is a top-level package of the checkout (as in tests/scoring/conftest.py)
    sys.path.insert(0, str(ROOT))

from scoring import run as scoring_run
from scoring.metrics import Answer, score
from triage.agent import grounding, loop, output
from triage.baseline import corpus
from triage.schema import RootCause, Route
from triage.tools import tool_definitions

PROMPTS = ROOT / "prompts"
RESULTS = ROOT / "results"
DEV = corpus.scenario_ids("dev")
LIVE = loop.DEFAULT_PROMPT_ID
TRIAGE_PROMPTS = sorted(p.stem for p in PROMPTS.glob("triage_v*.md"))
RESULT_FILES = sorted(RESULTS.glob("dev-triage_v*.json"))
USAGE_LOG = RESULTS / "dev-usage.json"
TOKEN_FIELDS = ("api_turns", "input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def _no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a replay reached for the model or the network")

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("TRIAGE_MODE", "replay")
    monkeypatch.setattr(loop, "live_transport", blocked)
    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, blocked)


def _universe_names() -> list[str]:
    patients = yaml.safe_load((ROOT / "data" / "universe" / "patients.yaml").read_text())["patients"]
    people = [p["name"] for p in patients]
    parts = {part for name in people for part in name.replace("-", " ").split() if len(part) >= 4}
    return sorted(n.lower() for n in {*people, *parts})


# ---------------------------------------------------------------- the prompt files


def test_the_live_prompt_is_a_triage_prompt_file() -> None:
    assert re.fullmatch(r"triage_v[0-9]+", LIVE), f"the live prompt is {LIVE}, not a triage prompt"
    assert LIVE in TRIAGE_PROMPTS
    assert "prompts/triage_v1.md" in (ROOT / "docs" / "SPEC.md").read_text()  # the first version's name is the SPEC's
    assert "triage_v1" in TRIAGE_PROMPTS


@pytest.mark.parametrize("prompt_id", TRIAGE_PROMPTS)
def test_a_triage_prompt_holds_no_answer_key(prompt_id: str) -> None:
    text = loop.load_prompt(prompt_id)
    shapes = {
        "a scenario ID": r"\bS-[0-9]{3}\b",
        "a claim ID": r"\bTH-[A-Z]?[0-9]+\b",
        "a patient ID": r"\bPT-[0-9]+\b",
        "a payer rule ID": r"\b[ABC]-[0-9]{2}\b",
        "a five-digit code (the shape of a CPT code)": r"(?<![0-9.])[0-9]{5}(?![0-9])",
        "a date": r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b",
    }
    for what, shape in shapes.items():
        assert not re.findall(shape, text), f"{prompt_id} holds {what}"
    lowered = text.lower()
    assert not [name for name in _universe_names() if re.search(rf"\b{re.escape(name)}\b", lowered)]
    assert loop.KEY_MARKER not in text


@pytest.mark.parametrize("prompt_id", TRIAGE_PROMPTS)
def test_a_triage_prompt_names_the_whole_taxonomy_and_every_tool(prompt_id: str) -> None:
    text = loop.load_prompt(prompt_id)
    wanted = [*get_args(RootCause), *get_args(Route), *(d["name"] for d in tool_definitions())]
    assert not [name for name in wanted if f"`{name}`" not in text]


# ---------------------------------------------------------------- the live prompt's dev recordings


@pytest.mark.parametrize("scenario_id", DEV)
def test_every_dev_scenario_replays_under_the_live_prompt(scenario_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _no_model(monkeypatch)
    proposal, grounded = grounding.replay_grounded(scenario_id, LIVE)
    assert proposal.scenario_id == scenario_id and isinstance(grounded, bool)
    assert output.replay_run(scenario_id, LIVE).model == loop.MODEL


@pytest.mark.parametrize("scenario_id", DEV[:3])
def test_the_run_facts_are_builtins_and_match_the_replayed_run(scenario_id: str, monkeypatch: pytest.MonkeyPatch):
    _no_model(monkeypatch)
    facts = output.replay_run_facts(scenario_id, LIVE)
    run = output.replay_run(scenario_id, LIVE)
    assert set(facts) == {"tool_calls", "source", *TOKEN_FIELDS}
    assert all(type(facts[field]) is int for field in ("tool_calls", *TOKEN_FIELDS)) and type(facts["source"]) is str
    assert facts["tool_calls"] == len(run.tool_calls) and facts["source"] == output.parse(run).source
    assert {field: facts[field] for field in TOKEN_FIELDS} == run.usage.model_dump(mode="json")
    assert not [key for key in facts if "cost" in key or "usd" in key]


def test_the_run_facts_of_a_scenario_with_no_recording_are_an_error(tmp_path: Path) -> None:
    with pytest.raises(loop.MissingRecording):
        output.replay_run_facts(DEV[0], LIVE, recordings_dir=tmp_path)


# ---------------------------------------------------------------- the committed dev results


def _replayed_rows(prompt_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The rows and the summary a results file must hold, worked out again from replay and the scorer."""
    truths = scoring_run.load_truths("dev")
    rows, answers = [], []
    for scenario_id in DEV:
        run = output.replay_run(scenario_id, prompt_id)
        result = output.parse(run)
        p = result.proposal
        grounded = grounding.is_grounded(p, run)
        answers.append(Answer.from_proposal(p, grounding_passed=grounded, tool_calls=len(run.tool_calls)))
        rows.append({"scenario_id": scenario_id, "root_cause": p.root_cause, "route": p.route,
                     "is_denial": p.is_denial, "abstain": p.abstain, "confidence": p.confidence,
                     "dollars_at_stake": p.model_dump(mode="json")["dollars_at_stake"], "grounded": grounded,
                     "source": result.source, "tool_calls": len(run.tool_calls)})  # fmt: skip
    s = score("agent", "dev", truths, answers)
    for row, scored in zip(rows, s.per_scenario, strict=True):
        row.update(root_cause_ok=scored.root_cause_ok, route_ok=scored.route_ok,
                   trap_false_positive=scored.trap_false_positive)  # fmt: skip

    def pair(ratio: Any) -> list[str]:
        return [str(ratio.numerator), str(ratio.denominator)]

    summary = {
        "root_cause_top1": pair(s.root_cause_top1),
        "route_accuracy": pair(s.route_accuracy),
        "dollar_weighted_route_accuracy": pair(s.dollar_weighted_route_accuracy),
        "trap_false_positives": s.trap_false_positives,
        "trap_scenarios": s.trap_scenarios,
        "grounding_passed": pair(s.grounding_pass_rate),
        "fallbacks": sum(r["source"] == "fallback" for r in rows),
        "abstentions": sum(r["abstain"] for r in rows),
        "abstention_precision": pair(s.abstention_precision),
        "abstention_recall": pair(s.abstention_recall),
    }
    return rows, summary


def test_the_live_prompt_has_committed_dev_results() -> None:
    assert RESULTS / f"dev-{LIVE}.json" in RESULT_FILES
    assert (RESULTS / f"dev-{LIVE}.md").is_file()


@pytest.mark.parametrize("path", RESULT_FILES, ids=lambda p: p.stem)
def test_a_results_file_is_about_the_dev_split_and_nothing_else(path: Path) -> None:
    stored = json.loads(path.read_text())
    assert path.stem == f"dev-{stored['prompt_id']}" and stored["prompt_id"] in TRIAGE_PROMPTS
    assert (stored["split"], stored["scenarios"], stored["model"]) == ("dev", len(DEV), loop.MODEL)
    assert [row["scenario_id"] for row in stored["rows"]] == list(DEV)


@pytest.mark.parametrize("path", RESULT_FILES, ids=lambda p: p.stem)
def test_a_results_file_says_what_the_replay_says(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _no_model(monkeypatch)
    stored = json.loads(path.read_text())
    rows, summary = _replayed_rows(stored["prompt_id"])
    assert stored["rows"] == rows
    assert stored["summary"] == summary


@pytest.mark.parametrize("path", sorted(RESULTS.glob("dev-triage_v*.md")), ids=lambda p: p.stem)
def test_a_results_page_states_split_and_size_beside_every_figure(path: Path) -> None:
    """SPEC §12. A figure is a count over a count or a rate; scenario rows are not figures."""
    beside = f"dev, n={len(DEV)}"
    lines = [ln for ln in path.read_text().splitlines() if re.search(r"[0-9]+(\.[0-9]+)? ?/ ?[0-9]", ln)]
    assert lines, "the page reports no figure"
    assert not [ln for ln in lines if beside not in ln]
    assert (RESULTS / f"{path.stem}.json").is_file()


# ---------------------------------------------------------------- the usage log of the live runs


def _usage_log() -> dict[str, Any]:
    return json.loads(USAGE_LOG.read_text())


def test_the_usage_log_counts_every_run_and_stays_inside_the_cap() -> None:
    log = _usage_log()
    runs = log["runs"]
    assert [r["run"] for r in runs] == list(range(1, len(runs) + 1))
    assert len(runs) == log["runs_used"] <= log["cap"]
    assert {r["scenario_id"] for r in runs} <= set(DEV), "a live run outside the dev split"
    assert {r["prompt_id"] for r in runs} <= set(TRIAGE_PROMPTS)
    assert log["model"] == loop.MODEL
    for field in TOKEN_FIELDS:
        assert log["totals"][field] == sum(r[field] for r in runs), field
    assert "cost" not in json.dumps(log).lower() and "usd" not in json.dumps(log).lower()


def test_every_committed_dev_recording_is_a_run_of_the_usage_log(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_model(monkeypatch)
    kept = {(r["prompt_id"], r["scenario_id"]): r for r in _usage_log()["runs"] if r["recording"] == "kept"}
    committed = [(p.parent.name, p.stem) for p in sorted((ROOT / "recordings").glob("triage_v*/S-*.json"))
                 if p.stem in DEV]  # fmt: skip
    assert sorted(kept) == committed
    assert {(LIVE, scenario_id) for scenario_id in DEV} <= set(kept)
    for (prompt_id, scenario_id), row in kept.items():
        usage = output.replay_run(scenario_id, prompt_id).usage.model_dump(mode="json")
        assert {field: row[field] for field in TOKEN_FIELDS} == usage, f"{prompt_id}/{scenario_id}"
