"""The viewer's explainer page, "Denial triage in 5 minutes" (issue #108).

Fixed text, written here, plus figures this module works out when the build runs. The page is plain HTML and one
stylesheet (viewer/explainer.css): no script, no style element, no style attribute, no external address. The
animations are CSS keyframes on inline SVG; the worked-example stepper is radio inputs and CSS.

Where each figure comes from (nothing is typed in below; tests/scoring/test_explainer.py works each one out again):
  corpus counts, scenario narrative   data/scenarios/S-*.yaml
  scores, margin, variance            results/report.json
  milestone dates, merged pull requests, reviewer verdicts
                                      results/harness-records.json (a snapshot; this story does not refresh it)
  gate dates, architect minutes, spend
                                      the tables of decisions/gate-1.md, gate-2.md and gate-3.md (stated by the architect)
  tool names                          `triage.tools.TOOL_NAMES`
  the worked example                  the recorded run of S-022, handed in by viewer/build.py (see `Example`)
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
PAGE = "explainer.html"
CSS = "explainer.css"
TITLE = "Denial triage in 5 minutes"
LINK = "Explainer"
CREDIT = "Prototyped by Sabbir Hossain with AI coding assistants (Claude) under an architect-defined harness."
EXAMPLE_ID = "S-022"
OTHER_ID = "S-001"
SECTIONS = (
    ("problem", "The problem"),
    ("what-it-does", "What the demo does"),
    ("worked-example", f"Worked example: {EXAMPLE_ID}"),
    ("corpus", "The corpus"),
    ("result", "The result, stated narrowly"),
    ("reading", "How to read the score"),
    ("how-built", "How it was built"),
    ("limits", "Limits and what not to claim"),
)
GATES = ("1", "2", "3")  # decisions/gate-<n>.md: the three architect gates (the "b" files are mid-milestone rulings)
BAR_WIDTH = 340  # result chart: the full width of a bar, in SVG units
COUNT_UNIT = 40  # corpus chart: SVG units per scenario


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


# ---------------------------------------------------------------- figures


@dataclass(frozen=True)
class Ratio:
    numerator: str
    denominator: str

    def __str__(self) -> str:
        return f"{self.numerator}/{self.denominator}"

    @property
    def share(self) -> Decimal:
        return Decimal(self.numerator) / Decimal(self.denominator)


@dataclass(frozen=True)
class Result:
    """What results/report.json says about the test and dev splits and the agent's margin."""

    test_n: int
    dev_n: int
    margin_ids: tuple[str, ...]
    margin_dollars: str
    test_dollars: str
    route: Mapping[tuple[str, str], Ratio]  # (system, split) -> route accuracy
    weighted: Mapping[tuple[str, str], Ratio]  # (system, split) -> dollar-weighted route accuracy
    root_cause: Mapping[tuple[str, str], Ratio]
    runs_per_scenario: int
    stable: int
    other_row: Mapping[str, str]  # S-001 as the report's rows give it: label, baseline and agent route


def _ratio(raw: Mapping[str, Any]) -> Ratio:
    return Ratio(raw["numerator"], raw["denominator"])


def load_result(root: Path = ROOT) -> Result:
    report = json.loads((root / "results" / "report.json").read_text())
    by = {(s["system"], s["split"]): s for s in report["scores"]}
    margin = report["margin"]
    rows = {r["scenario_id"]: r for r in report["splits"]["test"]["rows"]}
    other = rows[OTHER_ID]
    return Result(
        test_n=report["splits"]["test"]["n"],
        dev_n=report["splits"]["dev"]["n"],
        margin_ids=tuple(sorted(margin["agent_right_baseline_wrong"])),
        margin_dollars=margin["dollars_gained"][0],
        test_dollars=margin["dollars_gained"][1],
        route={k: _ratio(v["route_accuracy"]) for k, v in by.items()},
        weighted={k: _ratio(v["dollar_weighted_route_accuracy"]) for k, v in by.items()},
        root_cause={k: _ratio(v["root_cause_top1"]) for k, v in by.items()},
        runs_per_scenario=report["variance"]["runs_per_scenario"],
        stable=report["variance"]["scenarios_stable"]["all"][0],
        other_row={"label": other["label"]["route"], "baseline": other["baseline"]["route"],
                   "agent": other["agent"]["route"], "dollars": other["dollars_at_stake"]},
    )  # fmt: skip


def load_corpus(root: Path = ROOT) -> tuple[dict[str, dict[str, int]], str]:
    """Scenarios per label class and split, in the order the classes first appear; and S-022's narrative."""
    counts: dict[str, dict[str, int]] = {}
    narrative = ""
    for path in sorted((root / "data" / "scenarios").glob("S-*.yaml")):
        spec = yaml.safe_load(path.read_text())
        row = counts.setdefault(spec["label"]["root_cause"], {"dev": 0, "test": 0})
        row[spec["split"]] += 1
        if spec["scenario_id"] == EXAMPLE_ID:
            narrative = spec["narrative"]
    return counts, narrative


@dataclass(frozen=True)
class Gate:
    number: str
    date: str
    minutes: int
    spend: Decimal


_SPEND_ROW = re.compile(r"\*\*Architect time and spend[^*]*?:\s*(\d+) minutes[^,]*,\s*\$(\d+(?:\.\d+)?)")


def load_gates(root: Path = ROOT) -> tuple[Gate, ...]:
    """Architect minutes and Console spend of each gate, from the one table row of each decisions/gate-<n>.md that
    states them. Minutes and spend are the architect's own statement; the gate's date is that row's date."""
    found = []
    for number in GATES:
        rows = [ln for ln in (root / "decisions" / f"gate-{number}.md").read_text().splitlines() if _SPEND_ROW.search(ln)]
        (row,) = rows
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        spent = _SPEND_ROW.search(row)
        assert spent is not None
        found.append(Gate(number, cells[0], int(spent.group(1)), Decimal(spent.group(2))))
    return tuple(found)


@dataclass(frozen=True)
class Milestone:
    name: str
    first: str  # ISO timestamp of the first merge
    last: str
    merged: int


@dataclass(frozen=True)
class Records:
    milestones: tuple[Milestone, ...]
    merged: int  # pull requests merged in the snapshot
    verdicts: int  # reviewer verdicts on them
    changes: int  # of which "changes-requested"


def load_records(root: Path = ROOT) -> Records:
    """Milestone spans (first and last merge of the pull requests whose story is in the milestone), from the
    committed snapshot results/harness-records.json."""
    data = json.loads((root / "results" / "harness-records.json").read_text())
    milestone = {i["number"]: i["milestone"] for i in data["issues"]}
    merges: dict[str, list[str]] = {}
    for pull in data["pulls"]:
        if pull["merged_at"]:
            for number in pull["part_of"]:
                if milestone.get(number):
                    merges.setdefault(milestone[number], []).append(pull["merged_at"])
    spans = tuple(Milestone(name, min(v), max(v), len(v)) for name, v in sorted(merges.items()))
    verdicts = [v["verdict"] for pull in data["pulls"] for v in pull["verdicts"]]
    return Records(spans, sum(1 for p in data["pulls"] if p["merged_at"]), len(verdicts),
                   verdicts.count("changes-requested"))  # fmt: skip


def _day(stamp: str) -> str:
    return stamp[:10]


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp).astimezone(UTC)


# ---------------------------------------------------------------- the worked example, handed in by viewer/build.py


@dataclass(frozen=True)
class Step:
    """One tool call of the recorded run. The two blocks are HTML (already escaped) of the input and the result
    as the viewer's scenario page shows them, with a patient's birth date, sex and address left out."""

    tool: str
    call_id: str
    input_html: str
    output_html: str
    cited_by: tuple[str, ...]  # the proposal's statements that cite this call
    errored: bool
    note_html: str  # the page's note that a patient's birth date, sex and address are left out; "" if none was


@dataclass(frozen=True)
class Example:
    narrative: str
    steps: tuple[Step, ...]
    root_cause: str
    route: str
    confidence: str
    rationale: str
    dollars: str
    grounded: bool | None
    label_root_cause: str
    label_route: str
    baseline_root_cause: str
    baseline_route: str
    baseline_route_ok: bool
    route_ok: bool


# ---------------------------------------------------------------- small HTML pieces


def _code(value: object) -> str:
    return f"<code>{esc(value)}</code>"


def _table(headers: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>\n" for row in rows)
    return f"<table>\n<thead><tr>{head}</tr></thead>\n<tbody>\n{body}</tbody>\n</table>\n"


def _svg(box: str, title: str, desc: str, body: str, css: str) -> str:
    """An inline image with a title and a description for assistive technology. No style attribute. `css` names
    the diagram and makes its two ids unique on the page."""
    return (f'<svg class="diagram {css}" viewBox="{box}" role="img" aria-labelledby="{css}-t {css}-d" focusable="false">\n'
            f'<title id="{css}-t">{esc(title)}</title>\n<desc id="{css}-d">{esc(desc)}</desc>\n{body}</svg>\n')  # fmt: skip


def _lines(x: int, y: int, lines: Sequence[str], css: str, step: int = 16) -> str:
    """One text element with each line in a tspan; every line but the last ends in a space, so the text reads whole."""
    spans = "".join(
        f'<tspan x="{x}" dy="{0 if i == 0 else step}">{esc(line)}{" " if i < len(lines) - 1 else ""}</tspan>'
        for i, line in enumerate(lines)
    )
    return f'<text class="{css}" x="{x}" y="{y}" text-anchor="middle">{spans}</text>\n'


def _box(x: int, y: int, w: int, h: int, lines: Sequence[str], css: str = "node") -> str:
    middle = y + h // 2 - (len(lines) - 1) * 8 + 5
    return f'<rect class="box" x="{x}" y="{y}" width="{w}" height="{h}" rx="8"/>\n' + _lines(x + w // 2, middle, lines, css)


def _arrow(x1: int, y1: int, x2: int, y2: int, css: str = "flow") -> str:
    return f'<line class="{css}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}"/>\n'


def _figure(svg: str, caption: str, extra: str = "") -> str:
    return f"<figure>\n{svg}<figcaption>{esc(caption)}</figcaption>\n{extra}</figure>\n"


# ---------------------------------------------------------------- the diagrams


JOURNEY_NODES = (
    "Claim (837P)",
    "Payer (SH Plan A, B or C)",
    "277CA: rejected, never processed",
    "835: processed, paid, denied or adjusted",
    "Triage agent proposes",
    "Billing specialist decides",
)


def journey() -> str:
    body = (
        _box(10, 10, 340, 52, ["Claim (837P)"])
        + _arrow(180, 62, 180, 92)
        + _box(10, 92, 340, 52, ["Payer (SH Plan A, B or C)"])
        + _arrow(180, 144, 95, 184) + _arrow(180, 144, 265, 184)
        + _box(10, 184, 170, 64, ["277CA: rejected,", "never processed"], "node reject")
        + _box(190, 184, 160, 64, ["835: processed, paid,", "denied or adjusted"], "node remit")
        + _arrow(95, 248, 180, 288) + _arrow(265, 248, 180, 288)
        + _box(10, 288, 340, 52, ["Triage agent proposes"])
        + _arrow(180, 340, 180, 370)
        + _box(10, 370, 340, 52, ["Billing specialist decides"])
        + '<circle class="token" cx="180" cy="36" r="7"/>\n'
    )  # fmt: skip
    desc = ("A claim goes from the provider to the payer. The payer either rejects it with a 277CA, and never "
            "processes it, or processes it and answers with an 835. The triage agent reads the answer and proposes; "
            "a billing specialist decides.")  # fmt: skip
    return _figure(_svg("0 0 360 432", "A claim's journey", desc, body, "journey"),
                   "A claim's journey, from the claim to the person who decides.")  # fmt: skip


def gate(tool_names: Sequence[str]) -> str:
    tools = "".join(f'<text class="tool" x="180" y="{44 + 17 * i}" text-anchor="middle">{esc(n)}</text>\n'
                    for i, n in enumerate(tool_names))  # fmt: skip
    top = 44 + 17 * len(tool_names)
    body = (
        f'<rect class="box" x="10" y="10" width="340" height="{top - 10}" rx="8"/>\n'
        '<text class="node" x="180" y="30" text-anchor="middle">Agent side: read-only tools</text>\n'
        + tools
        + f'<g class="proposal"><rect class="card" x="110" y="{top + 8}" width="140" height="34" rx="6"/>'
        f'<text class="node" x="180" y="{top + 30}" text-anchor="middle">Proposal</text></g>\n'
        + f'<line class="gate-line" x1="10" y1="{top + 78}" x2="350" y2="{top + 78}"/>\n'
        + f'<text class="node" x="180" y="{top + 72}" text-anchor="middle">The specialist\'s gate</text>\n'
        + _box(10, top + 90, 340, 70, ["Behind the specialist:", "resubmit, appeal, write off, bill"], "node locked")
    )  # fmt: skip
    height = top + 170
    desc = ("The agent can only read: it has the tools listed. It hands a proposal to a billing specialist. "
            "Resubmitting, appealing, writing off and billing are behind the specialist; the agent has no tool for any of them.")  # fmt: skip
    return _figure(_svg(f"0 0 360 {height}", "The agent proposes, the specialist decides", desc, body, "gate"),
                   "The agent proposes; a billing specialist decides.")  # fmt: skip


HARNESS_STEPS = ("Dispatch", "Build", "Review", "Merge")


def ring(gates: Sequence[Gate]) -> str:
    cx, cy, r = 180, 150, 100
    spots = ((180, 50), (280, 150), (180, 250), (80, 150))
    nodes = "".join(
        f'<circle class="stage" cx="{x}" cy="{y}" r="30"/>\n<text class="node" x="{x}" y="{y + 5}" text-anchor="middle">{esc(name)}</text>\n'
        for (x, y), name in zip(spots, HARNESS_STEPS, strict=True)
    )  # fmt: skip
    marks = ((250, 80), (250, 220), (110, 220))  # between merge and dispatch, and so on: where the gates sit
    gate_marks = "".join(
        f'<rect class="gate-mark" x="{x - 22}" y="{y - 11}" width="44" height="22" rx="4"/>\n'
        f'<text class="gate-text" x="{x}" y="{y + 5}" text-anchor="middle">Gate {esc(g.number)}</text>\n'
        for (x, y), g in zip(marks, gates, strict=True)
    )  # fmt: skip
    body = (f'<circle class="ring" cx="{cx}" cy="{cy}" r="{r}"/>\n' + nodes + gate_marks
            + f'<g class="orbit"><circle class="token" cx="{cx}" cy="{cy - r}" r="7"/></g>\n')  # fmt: skip
    desc = ("A loop of four stages: dispatch a story, build it, review it, merge it. The architect's gates sit on "
            "the loop: " + ", ".join(f"Gate {g.number}" for g in gates) + ".")  # fmt: skip
    return _figure(_svg("0 0 360 300", "The harness loop", desc, body, "ring"),
                   "The harness loop: dispatch, build, review, merge, with the architect's gates on the ring.")  # fmt: skip


# ---------------------------------------------------------------- charts, each with its data table


def result_chart(result: Result) -> str:
    tag = f"test, n={result.test_n}"
    groups = (("Route accuracy", result.route), ("Dollar-weighted route accuracy", result.weighted))
    body = f'<text class="chart-title" x="0" y="16">{esc(tag)}</text>\n'
    y = 36
    for name, table in groups:
        body += f'<text class="node strong" x="0" y="{y}">{esc(name)}</text>\n'
        y += 10
        for system in ("agent", "baseline"):
            ratio = table[(system, "test")]
            width = int((Decimal(BAR_WIDTH) * ratio.share).quantize(Decimal(1), ROUND_HALF_UP))
            body += (f'<text class="node" x="0" y="{y + 16}">{esc(system.capitalize())}: {esc(ratio)}</text>\n'
                     f'<rect class="track" x="0" y="{y + 22}" width="{BAR_WIDTH}" height="14"/>\n'
                     f'<rect class="bar {system}" data-chart="{esc(name)}" data-system="{system}" '
                     f'data-value="{esc(ratio)}" x="0" y="{y + 22}" width="{width}" height="14"/>\n')  # fmt: skip
            y += 46
        y += 12
    desc = (f"Bars from 0 to the whole. On the {tag} split, agent against baseline: "
            + "; ".join(f"{name}: " + ", ".join(f"{s} {table[(s, 'test')]}" for s in ("agent", "baseline"))
                        for name, table in groups) + ".")  # fmt: skip
    rows = [[esc(name), esc(system), esc(table[(system, "test")])] for name, table in groups
            for system in ("agent", "baseline")]  # fmt: skip
    data = _table(["Measure", "System", f"Right out of all ({tag})"], rows)
    return _figure(_svg(f"0 0 360 {y}", f"Route accuracy, agent against baseline ({tag})", desc, body, "result"),
                   f"Agent against baseline on the test split ({tag}). Each bar is the share of the whole.", data)  # fmt: skip


def corpus_chart(counts: Mapping[str, Mapping[str, int]]) -> str:
    body = ""
    y = 4
    for name, row in counts.items():
        body += f'<text class="node strong" x="0" y="{y + 14}">{esc(name)}</text>\n'
        y += 20
        for split in ("dev", "test"):
            n = row[split]
            body += (f'<rect class="bar {split}" data-class="{esc(name)}" data-split="{split}" data-value="{n}" '
                     f'x="0" y="{y}" width="{n * COUNT_UNIT}" height="12"/>\n'
                     f'<text class="node" x="{n * COUNT_UNIT + 8}" y="{y + 11}">{split} {n}</text>\n')  # fmt: skip
            y += 18
        y += 10
    desc = "Scenarios per label class, dev split and test split: " + "; ".join(
        f"{name}: dev {row['dev']}, test {row['test']}" for name, row in counts.items()) + "."  # fmt: skip
    rows = [[_code(name), str(row["dev"]), str(row["test"]), str(row["dev"] + row["test"])]
            for name, row in counts.items()]  # fmt: skip
    total = [sum(row[s] for row in counts.values()) for s in ("dev", "test")]
    rows.append(["Total", str(total[0]), str(total[1]), str(sum(total))])
    return _figure(_svg(f"0 0 360 {y}", "Scenarios by root-cause class and split", desc, body, "corpus"),
                   "Scenarios by root-cause class, dev and test.", _table(["Class", "Dev", "Test", "Total"], rows))  # fmt: skip


def _x(stamp: datetime, start: datetime, end: datetime, width: int) -> int:
    span = (end - start).total_seconds() or 1
    return round(width * (stamp - start).total_seconds() / span)


def timeline_data(records: Records, gates: Sequence[Gate]) -> tuple[list[list[str]], list[list[str]]]:
    """The two tables under the timeline chart: milestones, then gates with the architect's minutes and spend."""
    miles = [[m.name, _day(m.first), _day(m.last), str(m.merged)] for m in records.milestones]
    spans, spent = [], Decimal(0)
    minutes = 0
    for g in gates:
        minutes += g.minutes
        spent += g.spend
        spans.append([f"Gate {g.number}", g.date, str(g.minutes), f"${g.spend}", str(minutes), f"${spent}"])
    return miles, spans


def timeline_chart(records: Records, gates: Sequence[Gate]) -> str:
    noon = {g.number: _when(f"{g.date}T12:00:00Z") for g in gates}
    stamps = [t for m in records.milestones for t in (_when(m.first), _when(m.last))] + list(noon.values())
    start, end = min(stamps), max(stamps)
    left, width = 0, 340
    body = ""
    y = 4
    for m in records.milestones:
        a, b = _x(_when(m.first), start, end, width), _x(_when(m.last), start, end, width)
        body += (f'<text class="node" x="0" y="{y + 13}">{esc(m.name)}: {_day(m.first)} to {_day(m.last)}</text>\n'
                 f'<rect class="bar milestone" x="{left + a}" y="{y + 18}" width="{max(b - a, 4)}" height="12"/>\n')  # fmt: skip
        y += 40
    minutes = 0
    for g in gates:
        minutes += g.minutes
        x = _x(noon[g.number], start, end, width)
        body += (f'<text class="node" x="0" y="{y + 13}">Gate {g.number}, {g.date}: {g.minutes} minutes, ${g.spend}</text>\n'
                 f'<polygon class="gate-mark" points="{x},{y + 16} {x + 9},{y + 25} {x},{y + 34} {x - 9},{y + 25}"/>\n')  # fmt: skip
        y += 42
    days, day = [], start.replace(hour=0, minute=0, second=0, microsecond=0)
    while day <= end:
        days.append(day)
        day += timedelta(days=1)
    for d in days:
        x = max(0, min(width, _x(d, start, end, width)))
        body += (f'<line class="tick" x1="{x}" y1="{y}" x2="{x}" y2="{y + 6}"/>\n'
                 f'<text class="node tick-text" x="{min(x, width - 70)}" y="{y + 20}">{d.date().isoformat()}</text>\n')  # fmt: skip
    y += 28
    desc = ("Time runs left to right. One bar per milestone from its first to its last merged pull request; one "
            "diamond per architect gate, placed at the gate's date (time of day not recorded). "
            + "; ".join(f"{m.name}: {_day(m.first)} to {_day(m.last)}" for m in records.milestones) + ". "
            + "; ".join(f"Gate {g.number}: {g.date}, {g.minutes} minutes, ${g.spend}" for g in gates) + ".")  # fmt: skip
    miles, spans = timeline_data(records, gates)
    data = (_table(["Milestone", "First merge", "Last merge", "Pull requests merged"], miles)
            + _table(["Gate", "Date", "Architect minutes", "Console spend", "Minutes so far", "Spend so far"], spans))  # fmt: skip
    return _figure(_svg(f"0 0 360 {y}", "Build timeline", desc, body, "timeline"),
                   "The build timeline: milestones, the architect's gates, minutes and spend.", data)  # fmt: skip


# ---------------------------------------------------------------- the stepper


def _statements(step: Step) -> str:
    if not step.cited_by:
        return "<p>The proposal does not cite this call.</p>\n"
    items = "".join(f"<li>{esc(s)}</li>\n" for s in step.cited_by)
    return f"<p>The proposal cites this call in:</p>\n<ul class=\"cites\">\n{items}</ul>\n"


def _step_panel(at: int, total: int, step: Step) -> str:
    flag = " It returned an error." if step.errored else ""
    return (
        f'<div class="step-panel" id="step-{at}-panel">\n'
        f"<h3>Step {at} of {total}: {_code(step.tool)} <span class=\"gist\">({_code(step.call_id)})</span></h3>\n"
        f"<p>Input</p>\n{step.input_html}"
        f"<details open><summary>Result{esc(flag)}</summary>\n{step.output_html}</details>\n"
        f"{step.note_html}{_statements(step)}</div>\n"
    )


def _proposal_panel(at: int, total: int, ex: Example) -> str:
    verdict = {True: "passed", False: "failed", None: "not reported"}[ex.grounded]
    ok = "right" if ex.route_ok else "wrong"
    base_ok = "right" if ex.baseline_route_ok else "wrong"
    table = _table(["", "Root cause", "Route"], [
        ["Label (the answer key)", _code(ex.label_root_cause), _code(ex.label_route)],
        ["Baseline (codes only)", _code(ex.baseline_root_cause), f'{_code(ex.baseline_route)} <span class="{base_ok}">route: {base_ok}</span>'],
        ["Agent", _code(ex.root_cause), f'{_code(ex.route)} <span class="{ok}">route: {ok}</span>'],
    ])  # fmt: skip
    return (
        f'<div class="step-panel" id="step-{at}-panel">\n<h3>Step {at} of {total}: the proposal</h3>\n'
        f"<p>Root cause {_code(ex.root_cause)}, route {_code(ex.route)}, confidence {esc(ex.confidence)}, dollars at "
        f'stake <span class="money">{esc(ex.dollars)}</span> (copied from a tool result). Grounding check: '
        f"{esc(verdict)}.</p>\n<p>{esc(ex.rationale)}</p>\n{table}"
        "<p>The baseline reads only the codes. The coverage record that separates bill the other payer from "
        "investigate is in a tool result it never reads.</p>\n</div>\n"
    )


def stepper(ex: Example) -> str:
    total = len(ex.steps) + 1
    items = []
    for at in range(1, total + 1):
        panel = _proposal_panel(at, total, ex) if at == total else _step_panel(at, total, ex.steps[at - 1])
        prev = f'<label class="nav back" for="step-{at - 1}">Back</label>' if at > 1 else ""
        nxt = f'<label class="nav next" for="step-{at + 1}">Next</label>' if at < total else ""
        items.append(
            f'<li class="step">\n<input class="step-radio" type="radio" name="step" id="step-{at}"{" checked" if at == 1 else ""}>\n'
            f'<label class="step-tab" for="step-{at}">Step {at}</label>\n'
            f'<div class="step-body">\n{panel}<div class="step-nav">{prev}{nxt}</div>\n</div>\n</li>\n'
        )
    return '<ol class="stepper">\n' + "".join(items) + "</ol>\n"


# ---------------------------------------------------------------- the sections (fixed text, with derived figures)


def _problem() -> str:
    return f"""<section id="problem">
<h2>{esc(SECTIONS[0][1])}</h2>
<p class="lead">A medical practice is paid when a payer, the insurer, accepts its claim and pays it, and a great many
claims do not go that way.</p>
<p>Revenue cycle management (RCM) is everything between the visit and the money: billing the payer, reading its
answer, fixing what went wrong, and collecting the rest from the patient. Claims travel as electronic files in X12,
the standard format for healthcare data exchange in the United States. The practice sends an 837P (the professional claim). The payer
answers with a 277CA (the claim acknowledgment) or, if it processed the claim, an 835 (the remittance advice: what
it paid, and why it did not pay the rest).</p>
<p><strong>Rejection and denial are different.</strong> A rejection comes on the 277CA: the claim failed a front-end
check, for example a missing field, and was never processed. A denial comes on the 835: the claim was processed and
not paid, in whole or in part.</p>
<p><strong>Why triage is costly and error-prone.</strong> Each adjustment on an 835 carries a claim adjustment reason
code (CARC), sometimes with a remittance advice remark code (RARC). The codes say what happened, not what to do. One
code says the service date is after coverage ended; whether to bill another payer, bill the patient, or write the
amount off depends on facts that are not in the code: the patient's other coverage, the payer's rules, earlier
claims. A specialist opens records in several systems for each claim, and denials that look alike can need opposite
actions.</p>
{journey()}<ol class="alt">
{"".join(f"<li>{esc(node)}</li>" for node in JOURNEY_NODES)}
</ol>
</section>
"""


def _what_it_does(tool_names: Sequence[str]) -> str:
    tools = ", ".join(_code(n) for n in tool_names)
    return f"""<section id="what-it-does">
<h2>{esc(SECTIONS[1][1])}</h2>
<p class="lead">The demo is a synthetic claims sandbox that makes the files and the answer key, and an agent that
reads a remit and proposes what to do about it.</p>
<p><strong>The sandbox.</strong> Everything is invented: the fictional payers (SH Plan A, SH Plan B and SH Plan C),
a fictional telehealth provider, and invented patients and claims. A simulator applies written payer rules and
writes the 837P, 277CA and 835 files. Each scenario carries a label that says why the claim was rejected, denied or
adjusted.</p>
<p><strong>The agent.</strong> It has read-only tools: {tools}. It reads one claim's remit and proposes a root cause
and a route (what to do next). Code computes every amount; the agent copies it from a tool result. Every statement in
the proposal cites a tool call from the same run, and a grounding check refuses a proposal whose citations or numbers
do not check out.</p>
<p><strong>The person.</strong> A billing specialist accepts, overrides or escalates each proposal. Resubmitting,
appealing, writing off and billing are not tools: they sit behind the specialist, and the agent cannot reach
them.</p>
{gate(tool_names)}</section>
"""


def _worked_example(ex: Example | None, result: Result) -> str:
    head = f'<section id="worked-example">\n<h2>{esc(SECTIONS[2][1])}</h2>\n'
    if ex is None:
        return (head + '<p class="notice">No agent run is in this build, so there is no recorded run to walk through. '
                f'The scenario page <a href="scenarios/{EXAMPLE_ID}.html">{EXAMPLE_ID}</a> shows the scenario.</p>\n</section>\n')
    return (
        head
        + f'<p class="lead">{esc(EXAMPLE_ID)}: {esc(ex.narrative)}</p>\n'
        "<p>Each step below is a real tool call of the recorded run, with the statement of the proposal that cites it. "
        "The last step is the proposal. Keyboard: Tab to the steps, then the arrow keys move between them. With "
        "reduced motion, or without styles, every step is listed in order.</p>\n"
        + stepper(ex)
        + f'<p>Label: root cause {_code(ex.label_root_cause)}, route {_code(ex.label_route)}. The baseline said '
        f"{_code(ex.baseline_route)}. The full page is <a href=\"scenarios/{EXAMPLE_ID}.html\">{EXAMPLE_ID}</a>.</p>\n"
        + "<p>The root cause ties here too, and the tie is no credit to the agent: the baseline is perfect on root cause "
        "by construction, because the corpus is generated from payer rules whose codes <code>data/codes/mapping.yaml</code> "
        "classifies, and the baseline reads the same mapping. The route is where they differ. In the statements, CO is "
        "the group code for a contractual obligation: an adjustment the provider absorbs and cannot bill to the "
        "patient.</p>\n"
        + _other_example(result)
        + "</section>\n"
    )


def _other_example(result: Result) -> str:
    row = result.other_row
    return (f'<p>The other scenario where the agent beats the baseline is <a href="scenarios/{OTHER_ID}.html">{OTHER_ID}</a>: '
            f"the label is {_code(row['label'])}, the baseline said {_code(row['baseline'])} and the agent said "
            f"{_code(row['agent'])}.</p>\n")  # fmt: skip


def _corpus(result: Result, counts: Mapping[str, Mapping[str, int]]) -> str:
    total = sum(sum(row.values()) for row in counts.values())
    return f"""<section id="corpus">
<h2>{esc(SECTIONS[3][1])}</h2>
<p class="lead">The corpus is {total} synthetic scenarios, {result.dev_n} in the dev split and {result.test_n} in the test split.</p>
<p>The dev split was used to write and tune the prompt. The test split was held out until the final run. Each
scenario is one claim and one answer key: a root cause (why it went wrong) and a route (what to do next).</p>
<p><strong>A trap scenario</strong> is a claim that was paid, with only routine adjustments: a contractual write-down or
the patient's cost share. It is not a denial, and calling it one is a false alarm that costs a specialist's time.
<strong>An abstain scenario</strong> holds unrelated denial reasons at once; the right answer is to say that it
cannot pick one and to escalate.</p>
{corpus_chart(counts)}</section>
"""


def _result(result: Result) -> str:
    ids = " and ".join(result.margin_ids)
    agent_rc, base_rc = result.root_cause[("agent", "test")], result.root_cause[("baseline", "test")]
    return f"""<section id="result">
<h2>{esc(SECTIONS[4][1])}</h2>
<p class="lead">On the test split (n={result.test_n}) the agent's whole margin over the baseline is {len(result.margin_ids)} routes, {ids}.</p>
<p>Here n is the number of scenarios in the split. On the other {result.test_n - len(result.margin_ids)} test scenarios
the two give routes that score the same. The margin is {result.margin_dollars} of the {result.test_dollars} dollars
at stake. Root cause is a tie ({agent_rc} for the agent, {base_rc} for the baseline), and the tie says nothing about
the agent: the baseline is perfect on root cause by construction, because the scenarios are generated from payer
rules whose codes <code>data/codes/mapping.yaml</code> classifies, and the baseline reads the same mapping.</p>
{result_chart(result)}<p>Hard gate 4 asks for a root-cause score at least equal to the baseline's and a dollar-weighted route accuracy
strictly above it. Both are met. The agent's recorded run was repeated until each test scenario had
{result.runs_per_scenario} runs, and its answers did not change on {result.stable} of {result.test_n} test scenarios. One test scenario
moves a rate by about {round(100 / result.test_n)} points.</p>
{_other_example(result)}</section>
"""


def _reading(result: Result) -> str:
    # "Spent", "tuned on dev" and "saturated" are results/report.md Limits (decisions/108.md names the sources).
    agent, base = result.route[("agent", "dev")], result.route[("baseline", "dev")]
    return f"""<section id="reading">
<h2>{esc(SECTIONS[5][1])}</h2>
<p class="lead">Read the score as a small, honest comparison on routes, not as a grade for the agent.</p>
<ul>
<li><strong>Root cause tells you little.</strong> The baseline is perfect on root cause by construction: the corpus is
generated from payer rules whose codes <code>data/codes/mapping.yaml</code> classifies, and the baseline reads the same
mapping. A tie on root cause is the ceiling, and comparing root causes (hard gate 4 included) cannot separate the two.</li>
<li><strong>The route carries the information.</strong> It is where the right choice can need evidence beyond the
codes, such as another payer's coverage or an earlier claim.</li>
<li><strong>The test split is spent.</strong> It was held out, then run and read. A later change scored on it is no
longer a held-out result.</li>
<li><strong>The dev split is saturated.</strong> The prompt was tuned on it, and the agent's route accuracy there is
{agent} against the baseline's {base}, so dev cannot tell a better agent from a worse one.</li>
<li><strong>Grounded is not true.</strong> A grounded proposal is one whose citations and numbers check out, not
one that is correct.</li>
</ul>
</section>
"""


def _how_built(records: Records, gates: Sequence[Gate]) -> str:
    # Sources of the prose below are named in decisions/108.md: the gate summaries are rows of decisions/gate-1.md,
    # gate-2.md and gate-3.md; the roles are .claude/agents/ and docs/HARNESS_DESIGN.md; lanes are CLAUDE.md.
    total = sum(g.minutes for g in gates)
    spend = sum((g.spend for g in gates), Decimal(0))
    return f"""<section id="how-built">
<h2>{esc(SECTIONS[6][1])}</h2>
<p class="lead">AI coding agents wrote and reviewed the code under a harness that a human architect designed and
gated.</p>
<ul>
<li><strong>The orchestrator</strong> picks up a story, dispatches it, and merges what passes.</li>
<li><strong>Builders</strong> each take one story in a worktree of their own and write only the paths of their lane
(data, x12, sim, agent or scoring). A file outside the lane, or a protected contract, needs the architect.</li>
<li><strong>The reviewer</strong> is a separate agent with fresh context. It runs the checks on the pull request's head
and posts a verdict.</li>
<li><strong>The data-author</strong> writes the scenario specs and labels.</li>
</ul>
{ring(gates)}<div class="columns">
<div>
<h3>What the architect decided</h3>
<ul>
<li>Gate 1: the X12 code-list reuse option, the code lists and mapping, and the schema defaults.</li>
<li>Gate 2: the label lock, after changes to some labels and to the definition of dollars at stake.</li>
<li>Gate 3: publishing the repository, after a scan of its history and records for leaks.</li>
<li>Time and money: {total} minutes and ${spend} of Console spend, across the gates (stated by the architect in
the gate records).</li>
</ul>
</div>
<div>
<h3>What the agents did</h3>
<ul>
<li>Wrote the code, the tests and the scenarios, and opened the pull requests: {records.merged} merged in the records snapshot.</li>
<li>Reviewed them: {records.verdicts} reviewer verdicts, {records.changes} of them asking for changes.</li>
<li>Prepared the packet for each gate, and recorded the architect's decisions in <code>decisions/</code>.</li>
</ul>
</div>
</div>
{timeline_chart(records, gates)}</section>
"""


def _limits(result: Result) -> str:
    return f"""<section id="limits">
<h2>{esc(SECTIONS[7][1])}</h2>
<p class="lead">This is a prototype on synthetic data, and what it shows is narrow.</p>
<ul>
<li>The data is invented: the payers, rules, patients and claims. No accuracy on real remittances follows from it.</li>
<li>The X12 files are a teaching subset and do not claim to conform to the official implementation guides.</li>
<li>The labels were written by a non-biller with AI help. Nobody with billing experience has certified them.</li>
<li>The margin is {len(result.margin_ids)} routes on a small test split that is now spent, with one model and one prompt. It is not
evidence of general accuracy.</li>
<li>No operational savings are claimed, and the demo is not fit for production or for real claims.</li>
<li>The agent proposes and a person decides. Nothing here acts on a claim.</li>
</ul>
</section>
"""


# ---------------------------------------------------------------- the page


def render_body(
    result: Result,
    counts: Mapping[str, Mapping[str, int]],
    gates: Sequence[Gate],
    records: Records,
    tool_names: Sequence[str],
    example: Example | None,
) -> str:
    toc = "".join(f'<li><a href="#{sid}">{esc(name)}</a></li>\n' for sid, name in SECTIONS)
    sections = [
        _problem(),
        _what_it_does(tool_names),
        _worked_example(example, result),
        _corpus(result, counts),
        _result(result),
        _reading(result),
        _how_built(records, gates),
        _limits(result),
    ]
    return (
        '<nav class="top"><a href="index.html">All scenarios</a> <a href="how-it-works.html">How it works</a></nav>\n'
        f"<h1>{esc(TITLE)}</h1>\n"
        '<div class="layout">\n'
        f'<nav class="toc" aria-label="Contents">\n<p class="toc-title">Contents</p>\n<ol>\n{toc}</ol>\n</nav>\n'
        '<main class="article">\n' + "".join(sections) + "</main>\n</div>\n"
    )
