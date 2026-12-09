"""`python -m viewer.build`: write the static replay viewer (issue #39) into viewer/.

One page per scenario, in the order the story gives: scenario -> 835 view -> proposal with cited evidence ->
label -> baseline; and an index with the scorer's figures. Plain HTML and one stylesheet: no script, no request at
view time. The pages workflow publishes viewer/ as committed and runs no build, so the built pages are committed
and a test compares them with a fresh build. Rebuild after any change to the corpus, the baseline or the scorer.

Where each thing comes from (the viewer computes no amount and decides nothing):
  scenario, label, dollars at stake   data/x12/<id>/meta.json, as the generator wrote them
  277CA and 835 view                  `triage.baseline.corpus.load_inputs`: the canonical acknowledgment and the
                                      claim parsed by `parse_835`, which drops every party and patient name
  baseline answer                     `triage.baseline.corpus.run_split`
  right or wrong, and the scores      `scoring.metrics.score`
  proposal and grounding verdict      `triage.agent.grounding.replay_grounded` (replay of the recording; no model)
  whose proposal, token counts        `triage.agent.output.replay_run_facts`; the cost estimate is `scoring.cost`'s
  the run's tool calls                the JSON that `triage trace` prints (`make traces`), read as `ToolCallRecord`s
  the results report, gate 4 wording  results/report.md and results/report.json, as `scoring.report` wrote them

`load_agent_runs` replays the recordings of the agent lane's default prompt for every scenario of the corpus. It
never calls a model and needs no key; a scenario that cannot be replayed stops the build (invariant 5).
`--runs FILE` builds fixture runs (a JSON list of `AgentRun`) for looking at the proposal panel; it labels them as
fixtures and refuses to write them into the published folder.

The pages workflow publishes viewer/ only, so the results report is rendered into it as report.html. It is shown
only beside the agent's own runs, and only when its scores are the ones this build shows.

No names (invariant 4): nothing here reads a name to show it. As a second check the build reads the patient and
provider names of data/universe only to refuse to write any page that would contain one: tool inputs and results,
rationale, statements and the report included.

Minimum necessary (issue #100; decisions/m3-close.md, decision 1): where a tool input or result is shown, the
birth date, sex and address of a patient are left out, and the page says so. Patient, member and provider IDs
stay. Only the display filters: runs, recordings, results and tool outputs are untouched. As for names, the
build then refuses to write any page that holds a patient's birth date or street line, or a sex value.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import io
import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, TypeAdapter

from scoring import cost
from scoring import report as scoring_report
from scoring import run as scoring_run
from scoring.metrics import FALLBACK, Answer, Ratio, ScenarioScore, Scores, Source, score
from triage import codes
from triage.baseline import BaselineResult, corpus
from triage.schema import Acknowledgment, Adjustment, ClaimAdjudication, ToolCallRecord, TriageProposal
from viewer import explainer, how_it_works

VIEWER_DIR = Path(__file__).resolve().parent
REPORT_MD = scoring_report.REPORT_MD
REPORT_JSON = scoring_report.REPORT_JSON
STYLE = "style.css"
REPORT_PAGE = "report.html"
AGENT = "agent"
FIXTURE = "fixture"
NO_AGENT_RUN = "No agent run exists yet"
NOT_THE_MODEL = "NOT A MODEL PROPOSAL"
TITLES = frozenset({"dr", "dr."})
PATIENT_ROLES = frozenset({"patient", "subscriber"})  # a patient is always the subscriber (docs/X12_SUBSET.md)
PATIENT_FIELDS_HIDDEN = frozenset({"birth_date", "sex", "address"})  # decisions/m3-close.md, decision 1
HIDDEN_NOTE = ('<p class="note">Not shown: the patient\'s birth date, sex and address. The tool returned them; '
               "this page leaves them out, because the triage decision does not need them.</p>\n")  # fmt: skip


class AgentRun(BaseModel):
    """One scenario's run as the viewer reads it: the proposal, the tool calls it may cite, and three run facts.

    Schema types and builtins only (src/triage/schema.py): `load_agent_runs` is the one adapter to the agent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal: TriageProposal
    trajectory: tuple[ToolCallRecord, ...] = ()
    grounding_passed: bool | None = None
    cost_usd: Decimal | None = None
    source: Source | None = None  # the model's own proposal, or the escalation code built from an unusable answer

    def answer(self) -> Answer:
        return Answer.from_proposal(self.proposal, grounding_passed=self.grounding_passed,
                                    tool_calls=len(self.trajectory), cost_usd=self.cost_usd, source=self.source)  # fmt: skip


class NameLeak(ValueError):
    """A page would contain a patient or provider name. The message names the page, never the person."""


class PatientDetailLeak(ValueError):
    """A page would contain a patient's birth date, sex or street address. The message names the page only."""


class StaleReport(ValueError):
    """results/report.json is not about the runs this build shows. Run `python -m scoring.report` first."""


class ReplayDisagrees(ValueError):
    """The trace of a run and the agent lane's entry points do not describe the same run."""


def _traced(scenario_id: str, prompt_id: str) -> Mapping[str, Any]:
    """One recorded run as `triage trace` prints it: one JSON object, builtins only. Replay; no model call.

    This is the one place the viewer gets a run's tool calls. The agent lane's two entry points give the proposal,
    the verdict and the counts, but not the calls; its run object is lane-local. The command line is the shared
    surface (src/triage/cli.py), so its printed JSON is read here and no lane-local object is touched."""
    from triage import cli

    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        code = cli.main(["trace", "--prompt", prompt_id, scenario_id])
    if code != 0:
        raise ReplayDisagrees(f"{scenario_id}: `triage trace` exited {code} for prompt {prompt_id}")
    (line,) = printed.getvalue().splitlines()
    return json.loads(line)


def _load_run(scenario_id: str, prompt_id: str, model: str) -> AgentRun:
    from triage.agent import grounding, output

    proposal, grounded = grounding.replay_grounded(scenario_id, prompt_id)
    facts = output.replay_run_facts(scenario_id, prompt_id)
    traced = _traced(scenario_id, prompt_id)
    calls = TypeAdapter(tuple[ToolCallRecord, ...]).validate_python(traced["tool_calls"])
    same = (traced["proposal"] == proposal.model_dump(mode="json") and traced["origin"] == facts["source"]
            and len(calls) == facts["tool_calls"] and traced["model"] == model)  # fmt: skip
    if not same:
        raise ReplayDisagrees(f"{scenario_id}: the trace and the replay entry points differ for prompt {prompt_id}")
    return AgentRun(proposal=proposal, trajectory=calls, grounding_passed=grounded, source=facts["source"],
                    cost_usd=cost.estimate_usd(facts, model))  # fmt: skip


def load_agent_runs() -> tuple[AgentRun, ...]:
    """The agent's recorded run for every scenario of the corpus, for the agent lane's default prompt.

    Replay only: no model call, no key, no network. Anything that stops one replay stops the build: a published
    page never stands in for a run that could not be read."""
    prompt_id, model = scoring_run.agent_prompt_id(), scoring_run.agent_model()
    return tuple(_load_run(sid, prompt_id, model) for split in corpus.SPLITS for sid in corpus.scenario_ids(split))


# ---------------------------------------------------------------- HTML pieces


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _table(headers: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """`rows` hold HTML that is already escaped."""
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>\n" for row in rows)
    return f"<table>\n<thead><tr>{head}</tr></thead>\n<tbody>\n{body}</tbody>\n</table>\n"


def _facts(pairs: Iterable[tuple[str, str]]) -> str:
    """A definition list; the values are HTML that is already escaped."""
    return "<dl>\n" + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>\n" for k, v in pairs) + "</dl>\n"


def _code(value: object) -> str:
    return f"<code>{esc(value)}</code>"


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def _mark(what: str, ok: bool) -> str:
    word = "right" if ok else "wrong"
    return f'<span class="{word}">{esc(what)}: {word}</span>'


def _marks(row: ScenarioScore) -> str:
    return f"{_mark('root cause', row.root_cause_ok)} {_mark('route', row.route_ok)}"


def _document(title: str, body: str, *, depth: int, styles: Sequence[str] = (), credit: str = "") -> str:
    up = "../" * depth
    links = "".join(f'<link rel="stylesheet" href="{up}{name}">\n' for name in (STYLE, *styles))
    credit_line = f"<p>{esc(credit)}</p>" if credit else ""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f"{links}</head>\n<body>\n"
        f"{body}"
        "<footer>Synthetic data only: invented payers, patients and claims. Not for production or real claims. "
        f"The agent proposes; a billing specialist decides.{credit_line}</footer>\n"
        "</body>\n</html>\n"
    )


# ---------------------------------------------------------------- code gists (data/codes, this project's words)


def _gist(code_set: str, code: str, table: str = "codes") -> str:
    row = {str(k): v for k, v in codes.load(code_set)[table].items()}.get(code)
    if isinstance(row, Mapping):
        row = row.get("gist")
    return str(row) if row else ""


def _with_gist(shown: str, gist: str) -> str:
    return f"{_code(shown)} <span class=\"gist\">{esc(gist)}</span>" if gist else _code(shown)


def _adjustment(adjustment: Adjustment) -> str:
    label = _with_gist(f"{adjustment.group}-{adjustment.carc}", _gist("carc", adjustment.carc))
    return f'<div class="adj">{label} <span class="money">{esc(adjustment.amount)}</span></div>'


def _remarks(rarcs: Sequence[str]) -> str:
    return "".join(f'<div class="adj">{_with_gist(r, _gist("rarc", r))}</div>' for r in rarcs) or "none"


# ---------------------------------------------------------------- the five panels


def _scenario_panel(meta: Mapping[str, Any]) -> str:
    facts = _facts([
        ("Scenario", _code(meta["scenario_id"])),
        ("Split", esc(meta["split"])),
        ("Payer ID", _code(meta["payer_id"])),
        ("Claim ID", _code(meta["claim_id"])),
        ("What happened", esc(meta["narrative"])),
    ])  # fmt: skip
    return f'<section id="scenario">\n<h2>1. Scenario</h2>\n{facts}</section>\n'


def _ack_block(ack: Acknowledgment) -> str:
    category = _with_gist(ack.status_category, _gist("claim_status", ack.status_category, "categories"))
    return "<h3>277CA acknowledgment</h3>\n" + _facts([
        ("Front end", "accepted" if ack.accepted else "rejected"),
        ("Status category", category),
        ("Status code", _with_gist(ack.status_code, _gist("claim_status", ack.status_code))),
        ("Message", esc(ack.message)),
        ("Total charge", f'<span class="money">{esc(ack.total_charge)}</span>'),
        ("Payer claim reference", _code(ack.payer_claim_ref) if ack.payer_claim_ref else "none"),
    ])  # fmt: skip


def _claim_block(claim: ClaimAdjudication) -> str:
    money = '<span class="money">{}</span>'
    facts = _facts([
        ("Claim ID", _code(claim.claim_id)),
        ("Payer claim reference", _code(claim.payer_claim_ref)),
        ("Patient ID", _code(claim.patient_id)),
        ("Member ID", _code(claim.member_id)),
        ("Plan type", esc(claim.plan_type)),
        ("Status", esc(claim.status)),
        ("Charge", money.format(esc(claim.charge))),
        ("Paid", money.format(esc(claim.paid))),
        ("Patient responsibility", money.format(esc(claim.patient_responsibility))),
        ("Claim-level adjustments", "".join(_adjustment(a) for a in claim.claim_adjustments) or "none"),
        ("Claim-level remarks", _remarks(claim.claim_rarcs)),
    ])  # fmt: skip
    lines = _table(
        ["Line", "Procedure", "Modifiers", "Units", "Service date", "Charge", "Allowed", "Paid", "Adjustments",
         "Remarks"],
        [
            [esc(ln.line_no), _code(ln.procedure_code), esc(" ".join(ln.modifiers) or "none"), esc(ln.units),
             esc(ln.service_date.isoformat()), money.format(esc(ln.charge)), money.format(esc(ln.allowed)),
             money.format(esc(ln.paid)), "".join(_adjustment(a) for a in ln.adjustments) or "none",
             _remarks(ln.rarcs)]
            for ln in claim.lines
        ],
    )  # fmt: skip
    note = ('<p class="note">Parsed from the 835 by the project\'s parser. Parties and the patient are shown by ID; '
            "the parser drops their names. Amounts are copied from the file.</p>\n")  # fmt: skip
    return f"<h3>835 remittance</h3>\n{note}{facts}<h3>Service lines</h3>\n{lines}"


def _remit_panel(ack: Acknowledgment, claim: ClaimAdjudication | None) -> str:
    if claim is None:
        remit = ('<h3>835 remittance</h3>\n<p class="notice">No 835 exists for this scenario: the 277CA did not '
                 "accept the claim, so the payer never processed it.</p>\n")  # fmt: skip
    else:
        remit = _claim_block(claim)
    return f'<section id="remit">\n<h2>2. The payer\'s answer: 835 view</h2>\n{_ack_block(ack)}{remit}</section>\n'


def _json_block(value: Any) -> str:
    return f"<pre>{esc(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False))}</pre>\n"


def _minimum_necessary(value: Any) -> Any:
    """A copy of a tool input or result for display, without the birth date, sex and address of any patient.

    A patient is a party object whose role is the patient's. Everything else is kept as the tool gave it: the
    patient's ID, the member ID, the providers and their address. The run itself is not changed (issue #100)."""
    if isinstance(value, Mapping):
        hide = value.get("role") in PATIENT_ROLES
        return {k: _minimum_necessary(v) for k, v in value.items() if not (hide and k in PATIENT_FIELDS_HIDDEN)}
    if isinstance(value, list | tuple):
        return [_minimum_necessary(inner) for inner in value]
    return value


def _call(call: ToolCallRecord, cited: bool) -> str:
    flags = ("cited" if cited else "not cited") + (", returned an error" if call.is_error else "")
    shown, whole = _json_block(_minimum_necessary(call.input)), _json_block(call.input)
    result, whole_result = _json_block(_minimum_necessary(call.output)), _json_block(call.output)
    hidden = HIDDEN_NOTE if (shown, result) != (whole, whole_result) else ""
    return (
        f'<div class="call" id="{esc(call.tool_call_id)}">\n'
        f"<h4>{_code(call.tool_call_id)} {_code(call.tool)} <span class=\"gist\">({esc(flags)})</span></h4>\n"
        f"<p>Input</p>\n{shown}<p>Result</p>\n{result}{hidden}</div>\n"
    )


def _citation(tool_call_id: str, made: frozenset[str]) -> str:
    if tool_call_id in made:
        return f'<a href="#{esc(tool_call_id)}">{esc(tool_call_id)}</a>'
    return f'{_code(tool_call_id)} <span class="wrong">not in this run\'s tool calls</span>'


def _grounding(verdict: bool | None) -> str:
    if verdict is None:
        return '<span class="gist">grounding check: not reported</span>'
    return f'<span class="{"right" if verdict else "wrong"}">grounding check: {"passed" if verdict else "failed"}</span>'


def _source(source: Source | None) -> str:
    """Whose proposal it is. A fallback is the code's escalation of an unusable answer, never the model's view."""
    if source is None:
        return '<span class="gist">source not reported</span>'
    if source == FALLBACK:
        return (f'<span class="wrong">{NOT_THE_MODEL}</span>. The model gave no usable answer; code escalated the run '
                "for a billing specialist. It passes the grounding check by construction.")  # fmt: skip
    return "the model's own proposal"


def _run_block(run: AgentRun, row: ScenarioScore | None) -> str:
    p = run.proposal
    made = frozenset(c.tool_call_id for c in run.trajectory)
    cited = frozenset(c.tool_call_id for c in p.claims)
    facts = _facts([
        ("Proposal by", _source(run.source)),
        ("Is a denial", _yes_no(p.is_denial)),
        ("Root cause", _code(p.root_cause)),
        ("Route", _code(p.route)),
        ("Confidence", esc(p.confidence)),
        ("Abstains", _yes_no(p.abstain)),
        ("Dollars at stake", f'<span class="money">{esc(p.dollars_at_stake)}</span> (copied from a tool result)'),
        ("Rationale", esc(p.rationale)),
        ("Checks", _grounding(run.grounding_passed) + (f" {_marks(row)}" if row is not None else "")),
    ])  # fmt: skip
    statements = _table(["Statement", "Cited tool call"],
                        [[esc(c.statement), _citation(c.tool_call_id, made)] for c in p.claims])  # fmt: skip
    calls = "".join(_call(c, c.tool_call_id in cited) for c in run.trajectory) or "<p>No tool call recorded.</p>\n"
    return f"{facts}<h3>Statements and their evidence</h3>\n{statements}<h3>Tool calls of this run</h3>\n{calls}"


def _proposal_panel(run: AgentRun | None, row: ScenarioScore | None, system: str, any_run: bool) -> str:
    if run is not None:
        warning = "" if system == AGENT else (
            f'<p class="notice">This is a {esc(system)} run made for testing the viewer. It is not agent output.</p>\n'
        )  # fmt: skip
        body = warning + _run_block(run, row)
    elif any_run:
        body = '<p class="notice">No run for this scenario. Nothing in this panel is agent output.</p>\n'
    else:
        body = (f'<p class="notice">{NO_AGENT_RUN}. The triage agent has not been run on this corpus, so there is no '
                "proposal and no evidence to show here. Nothing in this panel is agent output. The scenario, the "
                "payer's answer, the label and the baseline on this page do not depend on it.</p>\n")  # fmt: skip
    return f'<section id="proposal">\n<h2>3. Proposal with cited evidence</h2>\n{body}</section>\n'


def _label_panel(meta: Mapping[str, Any]) -> str:
    label = meta["label"]
    evidence = "".join(f"<li>{_code(e)}</li>" for e in label["evidence_expected"])
    facts = _facts([
        ("Root cause", _code(label["root_cause"])),
        ("Route", _code(label["route"])),
        ("Dollars at stake", f'<span class="money">{esc(meta["dollars_at_stake"])}</span> (computed by the generator)'),
        ("Ambiguous", esc(label["ambiguity_note"]) if label["is_ambiguous"] else "no"),
        ("Why", esc(label["label_rationale"])),
        ("Evidence expected", f"<ul>{evidence}</ul>"),
        ("Simulator rules that fired", esc(", ".join(meta["rules_fired"]) or "none")),
    ])  # fmt: skip
    return f'<section id="label">\n<h2>4. Label</h2>\n{facts}</section>\n'


def _baseline_panel(result: BaselineResult, row: ScenarioScore) -> str:
    facts = _facts([
        ("Is a denial", _yes_no(result.is_denial)),
        ("Root cause", _code(result.root_cause)),
        ("Route", _code(result.route)),
        ("Abstains", _yes_no(result.abstain)),
        ("Decided by", esc(result.reason)),
        ("Against the label", _marks(row)),
    ])  # fmt: skip
    note = '<p class="note">The rule-based baseline: codes in, class and route out. It calls no tools.</p>\n'
    return f'<section id="baseline">\n<h2>5. Baseline</h2>\n{note}{facts}</section>\n'


# ---------------------------------------------------------------- pages


class _Scenario(BaseModel):
    """Everything one scenario page shows."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    meta: dict[str, Any]
    ack: Acknowledgment
    claim: ClaimAdjudication | None
    baseline: BaselineResult
    baseline_row: ScenarioScore
    run: AgentRun | None
    run_row: ScenarioScore | None


def _scenario_page(s: _Scenario, system: str, any_run: bool, before: str | None, after: str | None) -> str:
    sid = s.meta["scenario_id"]
    links = ['<a href="../index.html">All scenarios</a>']
    links += [f'<a href="{esc(other)}.html">{word} ({esc(other)})</a>'
              for word, other in (("Previous", before), ("Next", after)) if other]  # fmt: skip
    body = (
        f"<nav>{' '.join(links)}</nav>\n<h1>{esc(sid)}</h1>\n"
        + _scenario_panel(s.meta)
        + _remit_panel(s.ack, s.claim)
        + _proposal_panel(s.run, s.run_row, system, any_run)
        + _label_panel(s.meta)
        + _baseline_panel(s.baseline, s.baseline_row)
    )
    return _document(f"{sid}: denials triage replay", body, depth=1)


def _show(ratio: Ratio | None) -> str:
    """As the scorer prints a rate: the exact numerator and denominator, and the rate to four places."""
    if ratio is None:
        return "n/a"
    rate = "undefined" if ratio.rate is None else str(ratio.rate.quantize(scoring_run.DISPLAY_PLACES))
    return f"{ratio.numerator}/{ratio.denominator} = {rate}"


def _fallbacks(s: Scores) -> str:
    return "n/a" if s.fallbacks is None else f"{s.fallbacks} of {s.scenarios} scenarios"


def _tag(s: Scores) -> str:
    """The split and its size, as the results report writes them beside every figure (SPEC §12)."""
    return f"{s.split}, n={s.scenarios}"


def _scores_panel(results: Sequence[Scores]) -> str:
    metrics = [
        ("Root cause, top 1", lambda s: _show(s.root_cause_top1)),
        ("Route accuracy", lambda s: _show(s.route_accuracy)),
        ("Dollar-weighted route accuracy", lambda s: _show(s.dollar_weighted_route_accuracy)),
        ("Trap false positives", lambda s: f"{s.trap_false_positives} of {s.trap_scenarios} trap scenarios"),
        ("Abstention precision", lambda s: _show(s.abstention_precision)),
        ("Abstention recall", lambda s: _show(s.abstention_recall)),
        ("Grounding pass rate", lambda s: _show(s.grounding_pass_rate)),
        ("Fallbacks: unusable answers that code escalated", _fallbacks),
        ("Tool calls per scenario", lambda s: _show(s.tool_calls_per_scenario)),
        (f"Cost per scenario, USD ({cost.LABEL})", lambda s: _show(s.cost_per_scenario_usd)),
        ("Scenarios with no answer", lambda s: str(len(s.missing))),
    ]
    headers = ["Metric"] + [f"{s.system}: {_tag(s)}" for s in results]
    rows = [[esc(name)] + [esc(show(s)) for s in results] for name, show in metrics]
    note = ('<p class="note">Figures are the scorer\'s (numerator/denominator, then the rate to four places), one '
            "column per system and split, with the number of scenarios in that split. A scenario with no answer "
            "counts as wrong. The grounding pass rate is read beside the fallbacks: a fallback passes the check by "
            "construction.</p>\n")  # fmt: skip
    return f'<section id="scores">\n<h2>Scores</h2>\n{note}{_table(headers, rows)}</section>\n'


class _Shown(BaseModel):
    """What the index says about the runs it shows, beyond the runs themselves."""

    model_config = ConfigDict(frozen=True)

    system: str
    runs: int
    prompt_id: str | None = None  # for the agent's own runs: the prompt and the model of the recordings
    model: str | None = None
    gate4: str | None = None  # the results report's gate 4 statement, when the report is about these runs


def _status_panel(shown: _Shown, results: Sequence[Scores]) -> str:
    sizes = "; ".join(dict.fromkeys(_tag(s) for s in results))
    scenarios = sum({s.split: s.scenarios for s in results}.values())
    if not shown.runs:
        text = (f"{NO_AGENT_RUN}. The triage agent has not been run on this corpus, so no page shows a proposal and "
                "no score below is the agent's. Each scenario page shows the scenario, the payer's answer (277CA and "
                "835), the label and the rule-based baseline.")  # fmt: skip
    elif shown.system == AGENT:
        text = (f"Agent runs replayed from recordings, with no model call: {shown.runs} of {scenarios} scenarios "
                f"({sizes}), one recorded run per scenario. Prompt {shown.prompt_id}, model {shown.model}. Each "
                "scenario page shows the proposal with the tool calls it cites, the grounding checker's verdict, "
                "the label and the rule-based baseline.")  # fmt: skip
    else:
        text = (f"This build shows {shown.runs} {shown.system} runs made for testing the viewer. They are not agent "
                "output and say nothing about the agent.")  # fmt: skip
    return f'<section id="status">\n<p class="notice">{esc(text)}</p>\n</section>\n'


def _gate4_panel(statement: str | None) -> str:
    """Beside any agent-against-baseline figure: why the baseline's root cause is perfect, and the whole margin."""
    if statement is None:
        return ""
    link = (f'<p>Every metric, the hard gates, the variance runs and the limits of this result are in the '
            f'<a href="{REPORT_PAGE}">results report</a>.</p>\n')  # fmt: skip
    return (f'<section id="gate4">\n<h2>Agent against baseline: how to read the scores</h2>\n'
            f"<p>{_inline(statement)}</p>\n{link}</section>\n")  # fmt: skip


def _proposal_cell(s: _Scenario) -> str:
    if s.run is None or s.run_row is None:
        return "no run"
    fallback = f' <span class="wrong">{NOT_THE_MODEL}</span>' if s.run.source == FALLBACK else ""
    return f"{_code(s.run.proposal.root_cause)} {_code(s.run.proposal.route)} {_marks(s.run_row)}{fallback}"


def _index_page(scenarios: Sequence[_Scenario], results: Sequence[Scores], shown: _Shown) -> str:
    rows = []
    for s in scenarios:
        sid, label = s.meta["scenario_id"], s.meta["label"]
        proposal = _proposal_cell(s)
        rows.append([
            f'<a href="scenarios/{esc(sid)}.html">{esc(sid)}</a>', esc(s.meta["split"]), _code(s.meta["payer_id"]),
            _code(label["root_cause"]), _code(label["route"]),
            f'<span class="money">{esc(s.meta["dollars_at_stake"])}</span>',
            f"{_code(s.baseline.root_cause)} {_code(s.baseline.route)} {_marks(s.baseline_row)}", proposal,
        ])  # fmt: skip
    table = _table(["Scenario", "Split", "Payer ID", "Label: root cause", "Label: route", "Dollars at stake",
                    "Baseline", "Proposal"], rows)  # fmt: skip
    body = (
        f'<nav><a href="{explainer.PAGE}">{esc(explainer.LINK)}</a> '
        f'<a href="{how_it_works.PAGE}">{esc(how_it_works.LINK)}</a></nav>\n'
        "<h1>Denials triage replay</h1>\n"
        '<p class="note">A synthetic claims sandbox: each scenario is a claim, the payer\'s answer and a label that '
        "says why it was rejected, denied or adjusted. Open a scenario to read it top to bottom.</p>\n"
        + _status_panel(shown, results)
        + _scores_panel(results)
        + _gate4_panel(shown.gate4)
        + f'<section id="scenarios">\n<h2>Scenarios</h2>\n{table}</section>\n'
    )
    return _document("Denials triage replay", body, depth=0)


# ---------------------------------------------------------------- the explainer page (issue #108)


def _example(s: _Scenario) -> explainer.Example | None:
    """The worked example: the recorded run of one scenario, each tool call as the scenario page shows it."""
    if s.run is None or s.run_row is None:
        return None
    proposal = s.run.proposal
    steps = []
    for call in s.run.trajectory:
        shown_in, shown_out = _json_block(_minimum_necessary(call.input)), _json_block(_minimum_necessary(call.output))
        left_out = (shown_in, shown_out) != (_json_block(call.input), _json_block(call.output))
        steps.append(explainer.Step(
            tool=call.tool, call_id=call.tool_call_id, input_html=shown_in, output_html=shown_out,
            cited_by=tuple(c.statement for c in proposal.claims if c.tool_call_id == call.tool_call_id),
            errored=call.is_error, note_html=HIDDEN_NOTE if left_out else "",
        ))  # fmt: skip
    label = s.meta["label"]
    return explainer.Example(
        narrative=s.meta["narrative"], steps=tuple(steps), root_cause=proposal.root_cause, route=proposal.route,
        confidence=proposal.confidence, rationale=proposal.rationale, dollars=str(proposal.dollars_at_stake),
        grounded=s.run.grounding_passed, label_root_cause=label["root_cause"], label_route=label["route"],
        baseline_root_cause=s.baseline.root_cause, baseline_route=s.baseline.route,
        baseline_route_ok=s.baseline_row.route_ok, route_ok=s.run_row.route_ok,
    )  # fmt: skip


def _explainer_page(scenarios: Sequence[_Scenario]) -> str:
    """The page. With no agent run (or fixture runs) its worked example says so, and shows nothing of a run."""
    from triage import tools

    chosen = next((s for s in scenarios if s.meta["scenario_id"] == explainer.EXAMPLE_ID), None)
    counts, _ = explainer.load_corpus()
    body = explainer.render_body(
        explainer.load_result(), counts, explainer.load_gates(), explainer.load_records(), tools.TOOL_NAMES,
        _example(chosen) if chosen else None,
    )  # fmt: skip
    return _document(explainer.TITLE, body, depth=0, styles=(explainer.CSS,), credit=explainer.CREDIT)


# ---------------------------------------------------------------- the results report, as a page of the site

_HEADING = re.compile(r"(#{1,3}) (.+)")
_RULE = re.compile(r"\|(-+\|)+")
_MARKS = ((re.compile(r"`([^`]+)`"), r"<code>\1</code>"), (re.compile(r"\*\*(.+?)\*\*"), r"<strong>\1</strong>"))


def _inline(text: str) -> str:
    """Escaped text with the report's two inline marks: `code` and **bold**. Nothing becomes a link."""
    shown = esc(text)
    for pattern, tag in _MARKS:
        shown = pattern.sub(tag, shown)
    return shown


def _row(line: str, cell: str) -> str:
    cells = " ".join(f"<{cell}>{_inline(c.strip())}</{cell}>" for c in line.strip().strip("|").split("|"))
    return f"<tr>{cells}</tr>\n"


def _block(lines: Sequence[str]) -> str:
    """One block of the report: a heading, a table, a list or a paragraph."""
    first = lines[0]
    heading = _HEADING.fullmatch(first)
    if heading:
        level = len(heading.group(1))
        return f"<h{level}>{_inline(heading.group(2))}</h{level}>\n"
    if first.startswith("|"):
        body = "".join(_row(line, "td") for line in lines[1:] if not _RULE.fullmatch(line))
        return f"<table>\n<thead>{_row(first, 'th')}</thead>\n<tbody>\n{body}</tbody>\n</table>\n"
    if first.startswith("- "):
        return "<ul>\n" + "".join(f"<li>{_inline(line.removeprefix('- '))}</li>\n" for line in lines) + "</ul>\n"
    return "".join(f"<p>{_inline(line)}</p>\n" for line in lines)


def _kind(line: str) -> str:
    return "table" if line.startswith("|") else "list" if line.startswith("- ") else "text"


def _markdown(text: str) -> str:
    """The subset of markdown that `scoring.report` writes, as HTML. Unknown markup stays as the text it is."""
    blocks: list[list[str]] = []
    for line in text.splitlines():
        if not line.strip():
            blocks.append([])
        elif blocks and blocks[-1] and _kind(blocks[-1][0]) == _kind(line) != "text":
            blocks[-1].append(line)
        else:
            blocks.append([line])
    return "".join(_block(block) for block in blocks if block)


def _report(results: Sequence[Scores], prompt_id: str, model: str) -> dict[str, Any]:
    """results/report.json, refused unless it is about the prompt, the model and the scores this build shows."""
    report = json.loads(REPORT_JSON.read_text())
    mine = json.loads(scoring_run.to_json(results))["scores"]
    if (report["prompt_id"], report["model"]) != (prompt_id, model) or report["scores"] != mine:
        raise StaleReport(f"{REPORT_JSON.name} does not hold the scores of this build ({prompt_id}, {model}); run "
                          "`python -m scoring.report`, then build the viewer again. Nothing was written.")  # fmt: skip
    return report


def _report_page() -> str:
    note = ('<p class="note">This page is results/report.md as committed, shown as a page of the viewer. '
            "No figure is worked out here.</p>\n")  # fmt: skip
    body = (f'<nav><a href="index.html">All scenarios</a></nav>\n{note}'
            f'<section id="report">\n{_markdown(REPORT_MD.read_text())}</section>\n')  # fmt: skip
    return _document("Results report: denials triage replay", body, depth=0)


# ---------------------------------------------------------------- no names


def _name_patterns(universe_dir: Path) -> tuple[re.Pattern[str], ...]:
    """One whole-word pattern per patient and provider name of the universe, and per word of each name."""
    patients = yaml.safe_load((universe_dir / "patients.yaml").read_text())["patients"]
    providers = yaml.safe_load((universe_dir / "providers.yaml").read_text())
    parties = [providers["billing_provider"], *providers["rendering_providers"], *patients]
    parts: set[str] = set()
    for party in parties:
        parts.add(party["name"])
        parts.update(word for word in party["name"].split() if word.lower() not in TITLES)
    return tuple(re.compile(rf"(?<![A-Za-z]){re.escape(p)}(?![A-Za-z])", re.IGNORECASE) for p in sorted(parts))


def _refuse_names(pages: Mapping[str, str], universe_dir: Path) -> None:
    patterns = _name_patterns(universe_dir)
    leaky = sorted(name for name, text in pages.items() if any(p.search(text) for p in patterns))
    if leaky:
        raise NameLeak(f"a patient or provider name from data/universe would be written to {', '.join(leaky)}; "
                       "nothing was written")  # fmt: skip


# ---------------------------------------------------------------- no patient birth date, sex or street address

_SEX_SHOWN = re.compile(r"\bsex\b[\"'\s:=]*[A-Za-z]\b", re.IGNORECASE)  # the word, then a one-letter value


def _detail_patterns(universe_dir: Path) -> tuple[re.Pattern[str], ...]:
    """One pattern per patient birth date (as an ISO date and as X12's eight digits) and per street line."""
    patients = yaml.safe_load((universe_dir / "patients.yaml").read_text())["patients"]
    born = {form for p in patients for form in (p["birth_date"].isoformat(), p["birth_date"].strftime("%Y%m%d"))}
    streets = {p["address"]["line1"] for p in patients}
    return (*(re.compile(rf"(?<!\d){re.escape(b)}(?!\d)") for b in sorted(born)),
            *(re.compile(rf"(?<![0-9A-Za-z]){re.escape(s)}(?![0-9A-Za-z])", re.IGNORECASE) for s in sorted(streets)),
            _SEX_SHOWN)  # fmt: skip


def _refuse_patient_details(pages: Mapping[str, str], universe_dir: Path) -> None:
    """The second check behind `_minimum_necessary`: whatever its source (a result, an input, the rationale, a
    statement, the report), no page is written with a patient's birth date or street line, or with a sex value."""
    patterns = _detail_patterns(universe_dir)
    shown = {name: html.unescape(text) for name, text in pages.items()}
    leaky = sorted(name for name, text in shown.items() if any(p.search(text) for p in patterns))
    if leaky:
        raise PatientDetailLeak("a patient's birth date, sex or street address from data/universe would be written "
                                f"to {', '.join(leaky)}; nothing was written")  # fmt: skip


# ---------------------------------------------------------------- build


def _collect(
    runs: Sequence[AgentRun], system: str, x12_dir: Path, universe_dir: Path
) -> tuple[list[_Scenario], list[Scores]]:
    by_id = {r.proposal.scenario_id: r for r in runs}
    scenarios: list[_Scenario] = []
    results: list[Scores] = []
    seen: set[str] = set()
    for split in corpus.SPLITS:
        truths = scoring_run.load_truths(split, x12_dir)
        ids = [t.scenario_id for t in truths]
        seen.update(ids)
        baseline = {r.scenario_id: r for r in corpus.run_split(split, x12_dir, universe_dir)}
        scored = score("baseline", split, truths, [Answer.from_baseline(r) for r in baseline.values()])
        results.append(scored)
        run_rows: dict[str, ScenarioScore] = {}
        if runs:
            mine = score(system, split, truths, [r.answer() for r in runs if r.proposal.scenario_id in ids])
            results.append(mine)
            run_rows = {r.scenario_id: r for r in mine.per_scenario if r.answered}
        baseline_rows = {r.scenario_id: r for r in scored.per_scenario}
        for sid in ids:
            ack, claim = corpus.load_inputs(sid, x12_dir, universe_dir)
            scenarios.append(_Scenario(
                meta=json.loads((x12_dir / sid / "meta.json").read_text()), ack=ack, claim=claim,
                baseline=baseline[sid], baseline_row=baseline_rows[sid], run=by_id.get(sid), run_row=run_rows.get(sid),
            ))  # fmt: skip
    stray = sorted(set(by_id) - seen)
    if stray:
        raise ValueError(f"runs for scenarios that are not in the corpus: {', '.join(stray)}")
    return sorted(scenarios, key=lambda s: s.meta["scenario_id"]), results


def render(
    runs: Sequence[AgentRun] = (),
    *,
    system: str = AGENT,
    x12_dir: Path = corpus.X12_DIR,
    universe_dir: Path = corpus.UNIVERSE_DIR,
) -> dict[str, str]:
    """Every page of the site, by its path under the output folder. Nothing is written."""
    scenarios, results = _collect(runs, system, x12_dir, universe_dir)
    ids = [s.meta["scenario_id"] for s in scenarios]
    shown = _Shown(system=system, runs=len(runs))
    pages: dict[str, str] = {}
    if runs and system == AGENT:
        prompt_id, model = scoring_run.agent_prompt_id(), scoring_run.agent_model()
        statement = scoring_report.gate4_statement(_report(results, prompt_id, model))
        shown = _Shown(system=system, runs=len(runs), prompt_id=prompt_id, model=model, gate4=statement)
        pages[REPORT_PAGE] = _report_page()
    pages["index.html"] = _index_page(scenarios, results, shown)
    pages[how_it_works.PAGE] = _document(how_it_works.TITLE, how_it_works.BODY, depth=0)  # fixed text, no result
    pages[explainer.PAGE] = _explainer_page(scenarios if runs and system == AGENT else ())
    for at, s in enumerate(scenarios):
        before = ids[at - 1] if at else None
        after = ids[at + 1] if at + 1 < len(ids) else None
        pages[f"scenarios/{ids[at]}.html"] = _scenario_page(s, system, bool(runs), before, after)
    _refuse_names(pages, universe_dir)
    _refuse_patient_details(pages, universe_dir)
    return pages


def build(
    out_dir: Path = VIEWER_DIR,
    *,
    runs: Sequence[AgentRun] = (),
    system: str = AGENT,
    x12_dir: Path = corpus.X12_DIR,
    universe_dir: Path = corpus.UNIVERSE_DIR,
) -> tuple[Path, ...]:
    """Write the site into `out_dir` and return the files written. Every page is made before any is written."""
    pages = render(runs, system=system, x12_dir=x12_dir, universe_dir=universe_dir)
    pages[STYLE] = (VIEWER_DIR / STYLE).read_text()
    pages[explainer.CSS] = (VIEWER_DIR / explainer.CSS).read_text()
    (out_dir / "scenarios").mkdir(parents=True, exist_ok=True)
    for stale in (*(out_dir / "scenarios").glob("*.html"), out_dir / REPORT_PAGE):
        if stale.relative_to(out_dir).as_posix() not in pages and stale.exists():
            stale.unlink()
    written = []
    for name, text in sorted(pages.items()):
        path = out_dir / name
        if not (path.exists() and path.read_text() == text):
            path.write_text(text)
        written.append(path)
    return tuple(written)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m viewer.build", description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="folder to write (default: viewer/, the published folder)")
    parser.add_argument("--runs", type=Path, help="JSON list of fixture runs to show; needs --out elsewhere")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    out = VIEWER_DIR if args.out is None else args.out
    if args.runs is None:
        runs, system = load_agent_runs(), AGENT
    elif out.resolve() == VIEWER_DIR:
        print("viewer.build: --runs shows fixture runs, which are never written into the published folder; "
              "give --out another folder. Nothing was written.", file=sys.stderr)  # fmt: skip
        return 2
    else:
        runs, system = TypeAdapter(tuple[AgentRun, ...]).validate_json(args.runs.read_text()), FIXTURE
    written = build(out, runs=runs, system=system)
    shown = f"{len(runs)} {system} runs" if runs else "no agent run"
    print(f"viewer.build: wrote {len(written)} files to {out} ({shown}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
