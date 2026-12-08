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
  proposal and evidence               an `AgentRun`: a `TriageProposal` and its `ToolCallRecord` trajectory

No agent exists yet, so `load_agent_runs` returns nothing and every proposal panel says that no agent run exists.
`--runs FILE` builds fixture runs (a JSON list of `AgentRun`) for looking at the proposal panel; it labels them as
fixtures and refuses to write them into the published folder.

No names (invariant 4): nothing here reads a name to show it. As a second check the build reads the patient and
provider names of data/universe only to refuse to write any page that would contain one.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, TypeAdapter

from scoring import run as scoring_run
from scoring.metrics import Answer, Ratio, ScenarioScore, Scores, score
from triage import codes
from triage.baseline import BaselineResult, corpus
from triage.schema import Acknowledgment, Adjustment, ClaimAdjudication, ToolCallRecord, TriageProposal

VIEWER_DIR = Path(__file__).resolve().parent
STYLE = "style.css"
AGENT = "agent"
FIXTURE = "fixture"
NO_AGENT_RUN = "No agent run exists yet"
TITLES = frozenset({"dr", "dr."})


class AgentRun(BaseModel):
    """One scenario's run as the viewer reads it: the proposal, the tool calls it may cite, and two run facts.

    The agent's own run record has no shape yet (issues #30 to #32). Whatever it becomes, it holds a
    `TriageProposal` and `ToolCallRecord`s (src/triage/schema.py), so `load_agent_runs` is the one adapter."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal: TriageProposal
    trajectory: tuple[ToolCallRecord, ...] = ()
    grounding_passed: bool | None = None
    cost_usd: Decimal | None = None

    def answer(self) -> Answer:
        return Answer.from_proposal(self.proposal, grounding_passed=self.grounding_passed,
                                    tool_calls=len(self.trajectory), cost_usd=self.cost_usd)  # fmt: skip


class NameLeak(ValueError):
    """A page would contain a patient or provider name. The message names the page, never the person."""


def load_agent_runs() -> tuple[AgentRun, ...]:
    """The agent's replayed runs. Nothing to read yet, so: none (as `scoring.run.load_agent_answers`).

    When recordings exist, this replays them without a model call and returns one `AgentRun` per scenario."""
    return ()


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


def _document(title: str, body: str, *, depth: int) -> str:
    up = "../" * depth
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f'<link rel="stylesheet" href="{up}{STYLE}">\n</head>\n<body>\n'
        f"{body}"
        "<footer>Synthetic data only: invented payers, patients and claims. Not for production or real claims. "
        "The agent proposes; a billing specialist decides.</footer>\n"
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


def _call(call: ToolCallRecord, cited: bool) -> str:
    flags = ("cited" if cited else "not cited") + (", returned an error" if call.is_error else "")
    return (
        f'<div class="call" id="{esc(call.tool_call_id)}">\n'
        f"<h4>{_code(call.tool_call_id)} {_code(call.tool)} <span class=\"gist\">({esc(flags)})</span></h4>\n"
        f"<p>Input</p>\n{_json_block(call.input)}<p>Result</p>\n{_json_block(call.output)}</div>\n"
    )


def _citation(tool_call_id: str, made: frozenset[str]) -> str:
    if tool_call_id in made:
        return f'<a href="#{esc(tool_call_id)}">{esc(tool_call_id)}</a>'
    return f'{_code(tool_call_id)} <span class="wrong">not in this run\'s tool calls</span>'


def _grounding(verdict: bool | None) -> str:
    if verdict is None:
        return '<span class="gist">grounding check: not reported</span>'
    return f'<span class="{"right" if verdict else "wrong"}">grounding check: {"passed" if verdict else "failed"}</span>'


def _run_block(run: AgentRun, row: ScenarioScore | None) -> str:
    p = run.proposal
    made = frozenset(c.tool_call_id for c in run.trajectory)
    cited = frozenset(c.tool_call_id for c in p.claims)
    facts = _facts([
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


def _scores_panel(results: Sequence[Scores]) -> str:
    metrics = [
        ("Root cause, top 1", lambda s: _show(s.root_cause_top1)),
        ("Route accuracy", lambda s: _show(s.route_accuracy)),
        ("Dollar-weighted route accuracy", lambda s: _show(s.dollar_weighted_route_accuracy)),
        ("Trap false positives", lambda s: f"{s.trap_false_positives} of {s.trap_scenarios} trap scenarios"),
        ("Abstention precision", lambda s: _show(s.abstention_precision)),
        ("Abstention recall", lambda s: _show(s.abstention_recall)),
        ("Grounding pass rate", lambda s: _show(s.grounding_pass_rate)),
        ("Tool calls per scenario", lambda s: _show(s.tool_calls_per_scenario)),
        ("Cost per scenario, USD", lambda s: _show(s.cost_per_scenario_usd)),
        ("Scenarios with no answer", lambda s: str(len(s.missing))),
    ]
    headers = ["Metric"] + [f"{s.system}, {s.split} ({s.scenarios})" for s in results]
    rows = [[esc(name)] + [esc(show(s)) for s in results] for name, show in metrics]
    note = ('<p class="note">Figures are the scorer\'s (numerator/denominator, then the rate to four places). '
            "A scenario with no answer counts as wrong.</p>\n")  # fmt: skip
    return f'<section id="scores">\n<h2>Scores</h2>\n{note}{_table(headers, rows)}</section>\n'


def _status_panel(system: str, runs: int, scenarios: int) -> str:
    if not runs:
        text = (f"{NO_AGENT_RUN}. The triage agent has not been run on this corpus, so no page shows a proposal and "
                "no score below is the agent's. Each scenario page shows the scenario, the payer's answer (277CA and "
                "835), the label and the rule-based baseline.")  # fmt: skip
    elif system == AGENT:
        text = f"Agent runs replayed from recordings: {runs} of {scenarios} scenarios."
    else:
        text = (f"This build shows {runs} {system} runs made for testing the viewer. They are not agent output and "
                "say nothing about the agent.")  # fmt: skip
    return f'<section id="status">\n<p class="notice">{esc(text)}</p>\n</section>\n'


def _index_page(scenarios: Sequence[_Scenario], results: Sequence[Scores], system: str, runs: int) -> str:
    rows = []
    for s in scenarios:
        sid, label = s.meta["scenario_id"], s.meta["label"]
        if s.run is not None and s.run_row is not None:
            proposal = f"{_code(s.run.proposal.root_cause)} {_code(s.run.proposal.route)} {_marks(s.run_row)}"
        else:
            proposal = "no run"
        rows.append([
            f'<a href="scenarios/{esc(sid)}.html">{esc(sid)}</a>', esc(s.meta["split"]), _code(s.meta["payer_id"]),
            _code(label["root_cause"]), _code(label["route"]),
            f'<span class="money">{esc(s.meta["dollars_at_stake"])}</span>',
            f"{_code(s.baseline.root_cause)} {_code(s.baseline.route)} {_marks(s.baseline_row)}", proposal,
        ])  # fmt: skip
    table = _table(["Scenario", "Split", "Payer ID", "Label: root cause", "Label: route", "Dollars at stake",
                    "Baseline", "Proposal"], rows)  # fmt: skip
    body = (
        "<h1>Denials triage replay</h1>\n"
        '<p class="note">A synthetic claims sandbox: each scenario is a claim, the payer\'s answer and a label that '
        "says why it was rejected, denied or adjusted. Open a scenario to read it top to bottom.</p>\n"
        + _status_panel(system, runs, len(scenarios))
        + _scores_panel(results)
        + f'<section id="scenarios">\n<h2>Scenarios</h2>\n{table}</section>\n'
    )
    return _document("Denials triage replay", body, depth=0)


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
    pages = {"index.html": _index_page(scenarios, results, system, len(runs))}
    for at, s in enumerate(scenarios):
        before = ids[at - 1] if at else None
        after = ids[at + 1] if at + 1 < len(ids) else None
        pages[f"scenarios/{ids[at]}.html"] = _scenario_page(s, system, bool(runs), before, after)
    _refuse_names(pages, universe_dir)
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
    (out_dir / "scenarios").mkdir(parents=True, exist_ok=True)
    for stale in (out_dir / "scenarios").glob("*.html"):
        if f"scenarios/{stale.name}" not in pages:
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
