"""README.md, docs/DEMO.md and the viewer's "How it works" page (issue #40).

What is pinned here is what the three pages may and must say, not their wording:
  every number on them is worked out again here from files under results/ (the report's JSON and the two usage
  logs); a number that is not inside a figure built below fails the test, so nothing unchecked can be added;
  every identifier that carries digits (a scenario, a file, an issue or pull request, a SPEC section, a CI job,
  a make target) is looked up in the tree, and an issue or pull request must be named by a committed record;
  the lead is the narrow result (the agent's whole margin over the baseline), never a perfect score;
  wherever hard gate 4 is quoted, the page says why the baseline is perfect on root cause;
  every claim about who checked what names a file that exists, and a STATED claim names who stated it;
  the stated limits, the credit line and "What not to claim" are there.
No score, count, amount or scenario is typed in below: they are read from results/ when the test runs, so a new
report passes once the pages are brought in line with it, and pages that drift from the report fail.
"""

from __future__ import annotations

import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from pathlib import Path
from typing import get_args

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # `viewer` is a folder of the repo root, not an installed package (as tests/scoring does)
    sys.path.insert(0, str(ROOT))
README = ROOT / "README.md"
DEMO = ROOT / "docs" / "DEMO.md"
PAGE = ROOT / "viewer" / "how-it-works.html"
CARD = ROOT / "data" / "labels_card.md"
DOCS = ("README.md", "docs/DEMO.md", "viewer/how-it-works.html")
MARKDOWN = ("README.md", "docs/DEMO.md")

REPORT = json.loads((ROOT / "results" / "report.json").read_text())
TEST_USAGE = json.loads((ROOT / "results" / "test-usage.json").read_text())
DEV_USAGE = json.loads((ROOT / "results" / "dev-usage.json").read_text())


# ---------------------------------------------------------------- reading the pages


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.hrefs += [value for name, value in attrs if name == "href" and value]
        if tag in ("p", "li", "h1", "h2", "h3", "tr", "section", "footer", "dt", "dd"):
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def text_of(name: str) -> str:
    """A page as its reader sees it. For the HTML page: its text, one block per element."""
    raw = (ROOT / name).read_text()
    if not name.endswith(".html"):
        return raw
    parser = _Text()
    parser.feed(raw)
    return "".join(parser.parts)


def blocks(text: str) -> list[str]:
    """Paragraphs, and each list item, table row and heading on its own."""
    found: list[str] = []
    for chunk in re.split(r"\n\s*\n", text):
        lines = [line.strip() for line in chunk.splitlines() if line.strip()]
        if any(line.startswith(("- ", "|", "#")) for line in lines):
            found.extend(lines)
        elif lines:
            found.append(" ".join(lines))
    return found


def section(text: str, heading: str) -> str:
    """The text under the markdown heading that contains `heading`, up to the next heading of that level."""
    match = re.search(rf"^(#+) [^\n]*{re.escape(heading)}[^\n]*\n", text, re.MULTILINE | re.IGNORECASE)
    assert match, f"no heading with {heading!r}"
    rest = text[match.end() :]
    end = re.search(rf"^#{{1,{len(match.group(1))}}} ", rest, re.MULTILINE)
    return rest[: end.start()] if end else rest


# ---------------------------------------------------------------- the figures, worked out from results/


def scores(system: str, split: str) -> dict:
    (found,) = [s for s in REPORT["scores"] if (s["system"], s["split"]) == (system, split)]
    return found


def fraction(ratio: dict) -> str:
    return f"{ratio['numerator']}/{ratio['denominator']}"


def listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def gates(status: str) -> list[str]:
    """Hard gate numbers with this status in the report, in order, each once."""
    return list(dict.fromkeys(g["gate"] for g in REPORT["gates"] if g["status"] == status and g["gate"].isdigit()))


def gate4() -> str:
    (number,) = {g["gate"] for g in REPORT["gates"] if g["key"].startswith("beats_baseline")}
    return number


def margin_ids() -> list[str]:
    """Test scenarios whose route the agent has right and the baseline wrong, from the report's own rows."""
    rows = REPORT["splits"]["test"]["rows"]
    return sorted(r["scenario_id"] for r in rows if r["agent"]["route_ok"] and not r["baseline"]["route_ok"])


def lost_ids() -> list[str]:
    rows = REPORT["splits"]["test"]["rows"]
    return sorted(r["scenario_id"] for r in rows if r["baseline"]["route_ok"] and not r["agent"]["route_ok"])


def margin_dollars() -> tuple[Decimal, Decimal]:
    rows = REPORT["splits"]["test"]["rows"]
    gained = sum((Decimal(r["dollars_at_stake"]) for r in rows if r["scenario_id"] in margin_ids()), Decimal(0))
    return gained, sum((Decimal(r["dollars_at_stake"]) for r in rows), Decimal(0))


def cost_per_test_scenario() -> str:
    """As the report prints it: the split's estimate over its size, to four places."""
    split = REPORT["splits"]["test"]
    return str((Decimal(split["cost_usd_estimate"]) / split["n"]).quantize(Decimal("0.0001"), ROUND_HALF_UP))


def logged_runs() -> tuple[int, int]:
    return len(DEV_USAGE["runs"]), len(TEST_USAGE["runs"])


def figures() -> dict[str, str]:
    """Every figure the pages may carry: a number with the words that say what it counts."""
    n_test, n_dev = REPORT["splits"]["test"]["n"], REPORT["splits"]["dev"]["n"]
    gained, total = margin_dollars()
    dev_runs, test_runs = logged_runs()
    variance = REPORT["variance"]
    stable, of = variance["scenarios_stable"]["all"]
    agent_test = scores("agent", "test")
    found = {
        "test size": f"n={n_test}",
        "dev size": f"n={n_dev}",
        "corpus": f"{n_test + n_dev} synthetic scenarios",
        "corpus, in the walk-through": f"all {n_test + n_dev} scenarios",
        "labels, one per scenario": f"all {n_test + n_dev} labels",
        "margin routes": f"{len(margin_ids())} routes",
        "margin dollars": f"{gained} of the {total} dollars at stake",
        "traps": f"{agent_test['trap_false_positives']} of {agent_test['trap_scenarios']}",
        "one scenario's weight": f"about {round(100 / n_test)} points",
        "recorded runs": f"{REPORT['runs']['recorded_per_scenario']} recorded run",
        "variance runs": f"{REPORT['runs']['variance_per_test_scenario']} more times",
        "runs per scenario": f"all {variance['runs_per_scenario']} runs",
        "stable scenarios": f"{stable} of {of} test scenarios",
        "cost": f"{cost_per_test_scenario()} per scenario",
        "logged runs": f"{dev_runs + test_runs} logged",
        "logged dev runs": f"{dev_runs} on dev",
        "logged test runs": f"{test_runs} on test",
        "gate 4": f"gate {gate4()}",
        "gates scored": f"gates {listed(gates('pass'))}",
        "gates delegated": f"gates {listed(gates('delegated'))}",
    }
    for system in ("agent", "baseline"):
        for split in ("test", "dev"):
            s = scores(system, split)
            for key in ("root_cause_top1", "route_accuracy", "dollar_weighted_route_accuracy", "grounding_pass_rate"):
                if s[key] is not None:
                    found[f"{system} {split} {key}"] = fraction(s[key])
    return found


def test_the_figures_are_worked_out_from_the_results_files_and_agree_with_the_report_s_own_summary() -> None:
    """The margin is re-derived from the rows; the report's `margin` block is a second copy, not the source."""
    margin = REPORT["margin"]
    gained, total = margin_dollars()
    assert margin_ids() == sorted(margin["agent_right_baseline_wrong"])
    assert lost_ids() == sorted(margin["baseline_right_agent_wrong"])
    assert [gained, total] == [Decimal(x) for x in margin["dollars_gained"]]
    agent, baseline = scores("agent", "test"), scores("baseline", "test")
    assert Decimal(agent["dollar_weighted_route_accuracy"]["numerator"]) - gained == Decimal(
        baseline["dollar_weighted_route_accuracy"]["numerator"]
    )
    assert REPORT["splits"]["test"]["n"] == agent["scenarios"] == len(REPORT["splits"]["test"]["rows"])
    assert logged_runs() == (DEV_USAGE["runs_used"], TEST_USAGE["runs_used"])
    assert gate4() in gates("pass")


# ---------------------------------------------------------------- identifiers with digits, each looked up

NAMES = ("X12", "x12sdk", "837P", "277CA", "835", "TR3")  # the standard, its guides, the parser, the file types
PATH = re.compile(r"(?<![\w/.<>-])[A-Za-z.][\w.-]*/(?:[\w.-]+/)*[\w.-]*")
FILE = re.compile(r"(?<![\w/.<>-])[A-Za-z][\w-]*\.(?:md|json|jsonl|py|yaml|yml|html|css|txt)\b")
TOKEN = re.compile(r"[A-Za-z_]*\d\w*(?:\.\d+)*")
_CARDINALS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty",
    "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion", "dozen",
)  # fmt: skip
_ORDINALS = (
    "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth", "eleventh",
    "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth", "eighteenth", "nineteenth",
    "twentieth", "thirtieth", "fortieth", "fiftieth", "sixtieth", "seventieth", "eightieth", "ninetieth",
    "hundredth", "thousandth", "millionth", "billionth",
)  # fmt: skip
# One word each: `spelled_counts` reads every part of a hyphenated word, so "twenty-one", "three-quarters",
# "ten-fold" and "triple-digit" are found through their parts.
QUANTITY_WORDS = (
    *_CARDINALS, *_ORDINALS,
    *(f"{word}s" for word in (*_CARDINALS[-5:], *_ORDINALS[1:])),  # hundreds, dozens; thirds, eighths (fractions)
    *(f"{word}fold" for word in _CARDINALS), "fold", "manifold",
    "once", "twice", "thrice", "half", "halves", "quarter", "quarters", "double", "doubled", "triple", "tripled",
    "quadruple", "quadrupled",
    "both", "couple", "pair", "several", "few", "most", "majority", "percent", "percentage",
)  # fmt: skip
# Quantity words the pages may use, each with the reason it is not an unchecked count.
ALLOWED_QUANTITY_WORDS = {
    "one": "also an ordinary word (\"one recorded run per scenario\", \"one day\"); where it counts scenarios "
           "(\"one dev scenario and one test scenario\") another test compares it with the report's own sentence",
    "first": "an order, not a count (\"the first route its table allows\")",
    "both": "points back at things the page has just named (the margin routes, the dev and test splits)",
}  # fmt: skip
REFUSED_WORDS = frozenset(QUANTITY_WORDS) - frozenset(ALLOWED_QUANTITY_WORDS)
WORD = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*")  # a word with its hyphenated parts
SHARE = re.compile(r"%|\bper cent\b", re.IGNORECASE)
SPELLED_OUT = ("The agent is ninety percent accurate.", "It was right in seventy cases.", "It is twice as fast.",
               "It runs at half the cost.", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
               "a hundred runs", "a thousand claims", "a dozen payers", "once", "twice", "thrice", "half", "a third",
               "a quarter", "double the margin", "triple the margin", "90 percent", "90%", "ninety-nine",
               "two", "most of them",
               "one-in-three", "three-quarters of runs", "a ten-fold gain", "three-way tie", "triple-digit",
               "seven-eighths", "sixteenth", "a few", "seventeenth", "eighteenth", "nineteenth", "twentieth",
               "a hundredth", "two-thirds", "tenfold", "eighths", "a twenty-first run")  # fmt: skip
NOT_QUANTITIES = ("hash-chained", "read-only", "dollar-weighted", "held-out", "rule-based", "how-it-works",
                  "one-line", "first-party", "dollars-at-stake", "one recorded run", "the first route", "on both splits",
                  "often", "tension", "fewer")  # fmt: skip


def spelled_counts(text: str) -> list[str]:
    """Quantities written as words, or as a share, that the digit check cannot read.

    A hyphenated word is refused when any of its parts is a refused word, so joining words with hyphens hides
    nothing; a term none of whose parts is refused ("hash-chained", "read-only") passes."""
    words = [m.group(0) for m in WORD.finditer(text)]
    found = [word for word in words if REFUSED_WORDS & set(word.lower().split("-"))]
    return found + SHARE.findall(text)


@pytest.mark.parametrize("phrase", SPELLED_OUT)
def test_a_quantity_written_in_words_is_refused(phrase: str) -> None:
    """The reviewer's sentence, and each word on its own: appended to a real page, the check must find it."""
    clean = text_of("README.md")
    assert spelled_counts(clean) == []
    assert spelled_counts(f"{clean}\n{phrase}\n") != []
    assert spelled_counts(f"{clean}\n{phrase.upper()}\n") != []


@pytest.mark.parametrize("phrase", NOT_QUANTITIES)
def test_a_hyphenated_term_or_an_allowed_word_is_not_taken_for_a_quantity(phrase: str) -> None:
    """The check reads each part of a hyphenated word; a term with no refused part passes."""
    assert spelled_counts(phrase) == []


def test_every_allowed_quantity_word_has_a_reason() -> None:
    assert set(ALLOWED_QUANTITY_WORDS) <= set(QUANTITY_WORDS)
    assert all(len(reason) > 20 for reason in ALLOWED_QUANTITY_WORDS.values())
    for word in ALLOWED_QUANTITY_WORDS:
        assert spelled_counts(f"{word} thing") == []


def scenario_ids() -> set[str]:
    return {r["scenario_id"] for split in REPORT["splits"].values() for r in split["rows"]}


def serve_address() -> str:
    """Where `make viewer` serves, read from the Makefile."""
    (line,) = [ln for ln in (ROOT / "Makefile").read_text().splitlines() if ln.startswith("viewer:")]
    words = line.split()
    return f"{words[words.index('-b') + 1]}:{words[words.index('http.server') + 1]}"


def records() -> str:
    """The committed records that may name an issue or a pull request for these pages."""
    files = [*sorted((ROOT / "decisions").glob("*.md")), *sorted((ROOT / "results").glob("*.md"))]
    return "\n".join(path.read_text() for path in files)


def paths_in(text: str) -> list[str]:
    """Repo paths named in the text. A placeholder path (`<repo-root>/...`) is not one."""
    found = [m.group(0).rstrip(".") for m in PATH.finditer(text)] + [m.group(0) for m in FILE.finditer(text)]
    return [p for p in found if p not in ("n/a", "and/or")]


def without_identifiers(name: str) -> str:
    """The page with every digit-carrying identifier removed, after each was found in the tree."""
    text = text_of(name)
    for exact in (REPORT["model"], REPORT["prompt_id"], serve_address()):
        text = text.replace(exact, " ")
    for sid in set(re.findall(r"S-\d{3}", text)):
        assert sid in scenario_ids(), f"{name}: {sid} is not a scenario of the report"
    text = re.sub(r"S-\d{3}", " ", text)
    for path in paths_in(text):
        assert (ROOT / path).exists(), f"{name}: {path} does not exist"
    text = FILE.sub(" ", PATH.sub(" ", text))
    for ref in set(re.findall(r"#\d+", text)):
        assert re.search(rf"{ref}(?!\d)", records()), f"{name}: no file under decisions/ or results/ names {ref}"
    text = re.sub(r"#\d+", " ", text)
    spec = (ROOT / "docs" / "SPEC.md").read_text()
    for number in set(re.findall(r"§(\d+)", text)):
        assert re.search(rf"^## {number}\. ", spec, re.MULTILINE), f"{name}: SPEC has no section {number}"
    text = re.sub(r"§\d+", " ", text)
    for gate in set(re.findall(r"\bGate (\d\w?)\b", text)):  # a project gate (capital G) is named by its record
        assert (ROOT / "decisions" / f"gate-{gate}.md").exists(), f"{name}: no decisions/gate-{gate}.md"
    text = re.sub(r"\bGate \d\w?\b", " ", text)
    return re.sub(rf"(?<![\w.])(?:{'|'.join(NAMES)})(?!\w|\.\d)", " ", text)


def unchecked_numbers(name: str) -> list[str]:
    text = without_identifiers(name)
    for figure in sorted(figures().values(), key=len, reverse=True):
        text = text.replace(figure, " ")
    return TOKEN.findall(text)


@pytest.mark.parametrize("name", DOCS)
def test_every_number_on_the_page_is_a_figure_worked_out_from_the_results_files(name: str) -> None:
    """Task 2. Anything left over is a number no test re-derives, and it does not go in."""
    assert unchecked_numbers(name) == []


@pytest.mark.parametrize("name", DOCS)
def test_no_count_is_spelled_out_to_get_past_the_number_check(name: str) -> None:
    """Counts are digits, so the check above reads them. The words let through are ALLOWED_QUANTITY_WORDS."""
    assert spelled_counts(text_of(name)) == []


def test_the_number_check_can_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A figure of the report passes; the same text with one digit changed, or a number with no figure, does not."""
    gained, total = margin_dollars()
    good = f"The margin is {gained} of the {total} dollars at stake (test, n={REPORT['splits']['test']['n']})."
    (tmp_path / "ok.md").write_text(good)
    (tmp_path / "off.md").write_text(good.replace(str(gained), str(gained + 1)))
    (tmp_path / "bare.md").write_text(good + " It was right 99.9 percent of the time in 3000 runs.")
    monkeypatch.setitem(globals(), "text_of", lambda name: (tmp_path / name).read_text())
    assert unchecked_numbers("ok.md") == []
    assert unchecked_numbers("off.md") != []
    assert unchecked_numbers("bare.md") == ["99.9", "3000"]


def test_the_names_let_through_by_the_number_check_are_the_contract_s_own_names() -> None:
    contract = (ROOT / "docs" / "X12_SUBSET.md").read_text()
    assert [name for name in NAMES if name not in contract] == []


@pytest.mark.parametrize("name", DOCS)
def test_every_file_the_page_names_exists(name: str) -> None:
    named = paths_in(text_of(name))
    assert named, name
    assert [path for path in named if not (ROOT / path).exists()] == []


@pytest.mark.parametrize("name", MARKDOWN)
def test_every_make_target_and_ci_job_the_page_names_exists(name: str) -> None:
    text = text_of(name)
    makefile = (ROOT / "Makefile").read_text()
    for target in set(re.findall(r"make ([a-z]+)\b", text)):
        assert re.search(rf"^{target}:", makefile, re.MULTILINE), target
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]
    for job in set(re.findall(r"CI job `([\w-]+)`", text)):
        assert job in jobs, job


# ---------------------------------------------------------------- the lead: the narrow result, no perfect headline


def lead(name: str) -> str:
    """The first block of the page that carries any figure."""
    values = figures().values()
    return next(block for block in blocks(text_of(name)) if any(v in block for v in values))


@pytest.mark.parametrize("name", MARKDOWN)
def test_the_first_figures_a_reader_meets_are_the_whole_margin_over_the_baseline(name: str) -> None:
    """decisions/m3-close.md, framing: the margin is the routes the agent has right and the baseline wrong."""
    f = figures()
    first = lead(name)
    assert f["margin routes"] in first and f["margin dollars"] in first
    for sid in margin_ids():
        assert sid in first
    assert "test" in first and f["test size"] in first and "baseline" in first
    assert not first.startswith(("|", "#"))


@pytest.mark.parametrize("name", MARKDOWN)
def test_the_lead_says_the_agent_made_no_route_error_of_its_own_only_while_that_is_so(name: str) -> None:
    says_so = "no route error" in lead(name)
    assert says_so == (lost_ids() == [])


@pytest.mark.parametrize("name", DOCS)
def test_no_perfect_score_is_a_headline(name: str) -> None:
    """No "100%"; no figure in a heading; a score where every scenario is right appears only as a table cell."""
    text = text_of(name)
    assert "100%" not in text and "100 percent" not in text.lower()
    perfect = {fraction(s[key]) for s in REPORT["scores"] for key in ("root_cause_top1", "route_accuracy",
               "dollar_weighted_route_accuracy", "grounding_pass_rate")
               if s[key] is not None and s[key]["numerator"] == s[key]["denominator"]}  # fmt: skip
    assert perfect  # otherwise this test says nothing
    for block in blocks(text) if not name.endswith(".html") else []:
        if block.startswith("#"):
            assert not re.search(r"\d", block), block
        if not block.startswith("|"):
            assert not [p for p in perfect if p in block], block
    if name.endswith(".html"):
        assert not [p for p in perfect if p in text]


def test_the_readme_s_score_table_is_the_report_s_figures_cell_by_cell() -> None:
    """Each row of the agent-against-baseline table, looked up in the scores of the test split."""
    lines = [line.strip() for line in text_of("README.md").splitlines()]
    rows = [[c.strip() for c in line.strip("|").split("|")] if line.startswith("|") else None for line in lines]
    at = next(i for i, row in enumerate(rows) if row and row[1:] == ["Agent", "Baseline"])
    assert f"test, {figures()['test size']}" in rows[at][0]
    table = []
    for row in rows[at + 2 :]:  # the rows under the header and its rule, to the end of this table
        if row is None:
            break
        table.append(row)
    agent, baseline = scores("agent", "test"), scores("baseline", "test")
    traps = "{trap_false_positives} of {trap_scenarios}"
    expected = {
        "root cause": (fraction(agent["root_cause_top1"]), fraction(baseline["root_cause_top1"])),
        "route": (fraction(agent["route_accuracy"]), fraction(baseline["route_accuracy"])),
        "dollar": (fraction(agent["dollar_weighted_route_accuracy"]),
                   fraction(baseline["dollar_weighted_route_accuracy"])),
        "trap": (traps.format(**agent), traps.format(**baseline)),
        "grounding": (fraction(agent["grounding_pass_rate"]), "n/a"),
    }  # fmt: skip
    assert len(table) >= 3
    for label, *cells in table:
        (key,) = [k for k in expected if label.lower().startswith(k)]  # a row this test cannot look up fails
        assert tuple(cells) == expected.pop(key), label


def test_the_readme_names_the_wrong_route_the_baseline_gave_on_each_margin_scenario() -> None:
    rows = {r["scenario_id"]: r for r in REPORT["splits"]["test"]["rows"]}
    readme = blocks(text_of("README.md"))
    for sid in margin_ids():
        said, label = rows[sid]["baseline"]["route"], rows[sid]["label"]["route"]
        assert rows[sid]["agent"]["route"] == label != said
        assert [b for b in readme if sid in b and f"`{said}`" in b and f"`{label}`" in b], sid


def tools_called(scenario_id: str, capsys: pytest.CaptureFixture[str]) -> set[str]:
    """The tools the recorded run called, from the JSON `triage trace` prints. Replay; no model call."""
    from triage import cli

    capsys.readouterr()
    assert cli.main(["trace", "--prompt", REPORT["prompt_id"], scenario_id]) == 0
    (line,) = capsys.readouterr().out.splitlines()
    return {call["tool"] for call in json.loads(line)["tool_calls"]}


@pytest.mark.parametrize("name", MARKDOWN)
def test_what_a_page_says_about_one_scenario_is_what_the_report_and_the_recording_say(
    name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """A list item about one scenario: each route it names is one the report gives for that scenario, each tool it
    names is one the recorded run called, and a scenario it calls a trap is labelled one and was not called a denial."""
    from triage import schema
    from triage.tools import tool_definitions

    routes = set(get_args(schema.Route))
    tools = {definition["name"] for definition in tool_definitions()}
    rows = {r["scenario_id"]: r for split in REPORT["splits"].values() for r in split["rows"]}
    items = [b for b in blocks(text_of(name)) if b.startswith("- ") and len(set(re.findall(r"S-\d{3}", b))) == 1]
    assert items
    for item in items:
        row = rows[re.search(r"S-\d{3}", item).group(0)]
        named = set(re.findall(r"`([a-z_]+)`", item))
        given = {row["agent"]["route"], row["baseline"]["route"], row["label"]["route"]}
        assert named & routes <= given, item
        if "the agent proposes" in item or "and proposed" in item:
            assert f"`{row['agent']['route']}`" in item, item
        if named & tools:
            assert named & tools <= tools_called(row["scenario_id"], capsys), item
        if "trap" in item.lower():
            assert row["label"]["root_cause"].startswith("trap_") and not row["agent"]["is_denial"], item


# ---------------------------------------------------------------- gate 4 and the baseline (Gate 2b condition)


@pytest.mark.parametrize("name", DOCS)
def test_wherever_gate_4_is_quoted_the_page_says_why_the_baseline_is_perfect_on_root_cause(name: str) -> None:
    """SPEC §11: "Results and the README say so wherever gate 4 is quoted"."""
    quoted = [b for b in blocks(text_of(name)) if figures()["gate 4"] in b.lower()]
    for block in quoted:
        assert "by construction" in block and "mapping.yaml" in block, block
    if name == "README.md":
        assert quoted
        assert [b for b in quoted if "at least" in b and "strictly above" in b and "gate-2b.md" in b]


def test_the_report_still_gives_the_reason_the_readme_repeats() -> None:
    report = (ROOT / "results" / "report.md").read_text()
    assert "perfect on root cause on this corpus by construction" in report and "mapping.yaml" in report


# ---------------------------------------------------------------- spent test split, saturated dev, prompt overlap


def test_the_readme_says_the_test_split_is_spent_and_how_many_times_it_was_run() -> None:
    f = figures()
    spent = [b for b in blocks(text_of("README.md")) if "spent" in b]
    assert [b for b in spent if f["recorded runs"] in b and f["variance runs"] in b]
    assert f["runs per scenario"] in text_of("README.md") and f["stable scenarios"] in text_of("README.md")


def test_the_variance_figures_are_those_of_the_committed_variance_runs() -> None:
    variance = REPORT["variance"]
    sets = sorted(p.name for p in (ROOT / "results" / "variance").iterdir() if p.is_dir())
    assert len(sets) == REPORT["runs"]["variance_per_test_scenario"] == variance["runs_per_scenario"] - 1
    assert sum(s["stable"] for s in variance["per_scenario"]) == variance["scenarios_stable"]["all"][0]
    for folder in sets:
        recorded = {p.stem for p in (ROOT / "results" / "variance" / folder / REPORT["prompt_id"]).glob("S-*.json")}
        assert recorded == {r["scenario_id"] for r in REPORT["splits"]["test"]["rows"]}


def test_the_readme_says_dev_is_saturated_and_that_no_held_out_data_remains() -> None:
    f = figures()
    saturated = [b for b in blocks(text_of("README.md")) if "saturated" in b]
    assert [b for b in saturated if "tuned" in b and f["dev size"] in b]
    assert "no held-out" in text_of("README.md").lower()
    agent = scores("agent", "dev")  # "saturated" is true only while nothing on dev is wrong
    assert agent["root_cause_top1"]["numerator"] == agent["root_cause_top1"]["denominator"]
    assert agent["route_accuracy"]["numerator"] == agent["route_accuracy"]["denominator"]


def test_the_readme_discloses_the_prompt_example_overlap_the_report_lists() -> None:
    report = (ROOT / "results" / "report.md").read_text()
    assert "abstain example" in report and "one dev scenario and one test scenario" in report
    overlap = [b for b in blocks(text_of("README.md")) if "abstain example" in b]
    assert [b for b in overlap if "dev" in b and "test" in b and "results/report.md" in b]


@pytest.mark.parametrize("name", MARKDOWN)
def test_both_pages_say_the_test_split_is_spent(name: str) -> None:
    assert "spent" in text_of(name)


# ---------------------------------------------------------------- stated limits


def test_the_readme_states_what_audit_verify_misses() -> None:
    limit = [b for b in blocks(text_of("README.md")) if "--expect-head" in b]
    assert [b for b in limit if "end" in b and "rebuilt" in b and "decisions/33.md" in b]
    recorded = (ROOT / "decisions" / "33.md").read_text()
    assert "cut from its end" in recorded and "rebuilt" in recorded and "--expect-head" in recorded


def test_the_readme_states_that_a_run_with_no_proposal_never_reaches_a_person_and_that_none_occurred() -> None:
    f = figures()
    limit = [b for b in blocks(text_of("README.md")) if "no proposal" in b]
    assert [b for b in limit if "queue" in b and f["logged runs"] in b and f["logged dev runs"] in b
            and f["logged test runs"] in b and "results/dev-usage.json" in b and "results/test-usage.json" in b]  # fmt: skip


def test_every_logged_run_gave_a_proposal_so_none_occurred_is_true() -> None:
    """Worked out from the two usage logs: each logged run ended with a proposal by the model."""
    runs = [*DEV_USAGE["runs"], *TEST_USAGE["runs"]]
    assert len(runs) == sum(logged_runs()) > 0
    assert [r for r in runs if "model proposal" not in r["outcome"]] == []
    assert {r["scenario_id"] for r in runs} <= scenario_ids()


# ---------------------------------------------------------------- credit line and "What not to claim"


@pytest.mark.parametrize("name", DOCS)
def test_the_page_carries_the_credit_line(name: str) -> None:
    """The wording of docs/HARNESS.md: built by AI coding agents under an architect-defined harness."""
    credit = [b for b in blocks(text_of(name)) if "AI coding agents" in b and "architect-defined harness" in b]
    assert credit, name
    assert "AI coding agents" in (ROOT / "docs" / "HARNESS.md").read_text().splitlines()[1]


@pytest.mark.parametrize("name", MARKDOWN)
def test_the_page_says_what_not_to_claim(name: str) -> None:
    """SPEC §12: no claims of TR3 conformance, accuracy on real-world remits, or operational savings."""
    spec = section((ROOT / "docs" / "SPEC.md").read_text(), "Non-goals and honesty")
    assert "TR3 conformance" in spec and "real-world remits" in spec and "operational savings" in spec
    said = section(text_of(name), "What not to claim")
    for words in ("TR3", "real-world", "savings", "synthetic", "docs/SPEC.md"):
        assert words in said, words


# SPEC §12, item by item: the words of the contract, and the words a page must carry for that item.
SPEC_12_ITEMS = {
    "No appeal letters": "appeal letters",
    "eligibility": "eligibility",
    "payment posting": "payment posting",
    "underpayment detection": "underpayment detection",
    "prior auth workflows": "prior auth workflows",
    "No live payer": "live payer",
    "clearinghouse": "clearinghouse",
    "real codes beyond the public code sets": "public code sets",
    "No CPT codes": "CPT",
    "TR3 conformance": "TR3",
    "accuracy on real-world remits": "real-world remits",
    "operational savings": "operational savings",
    "corpus size and split": "corpus size and split",
}


def test_the_items_walked_below_are_every_line_of_spec_section_12() -> None:
    spec = section((ROOT / "docs" / "SPEC.md").read_text(), "Non-goals and honesty")
    lines = [line for line in spec.splitlines() if line.startswith("- ")]
    assert lines
    for words in SPEC_12_ITEMS:
        assert words in spec, words
    for line in lines:  # a line added to §12 that no item covers fails here
        left = line.removeprefix("- ")
        for words in SPEC_12_ITEMS:
            left = left.replace(words, "")
        assert len(re.findall(r"[A-Za-z]{4,}", left)) <= 6, line


@pytest.mark.parametrize("name", MARKDOWN)
def test_what_not_to_claim_covers_every_item_of_spec_section_12(name: str) -> None:
    said = section(text_of(name), "What not to claim")
    assert [words for words in SPEC_12_ITEMS.values() if words not in said] == []


def test_the_walk_through_carries_every_what_not_to_claim_entry_of_the_readme() -> None:
    """Each entry of the README's list starts with its claim in bold; the walk-through has the same entries."""
    entries = re.findall(r"^- \*\*(.+?)\*\*", section(text_of("README.md"), "What not to claim"), re.MULTILINE)
    assert len(entries) >= 5
    demo = section(text_of("docs/DEMO.md"), "What not to claim")
    assert [entry for entry in entries if f"**{entry}**" not in demo] == []


def test_the_readme_has_a_limitations_section_with_the_corpus_size_beside_it() -> None:
    limits = section(text_of("README.md"), "Limits")
    assert figures()["corpus"] in text_of("README.md")
    assert "data/labels_card.md" in limits and "not a billed amount" in limits


@pytest.mark.parametrize("name", MARKDOWN)
def test_the_page_claims_no_live_site_and_no_public_repo(name: str) -> None:
    """The repo is private and the Pages site unpublished until Gate 3 (decisions/m3-close.md)."""
    text = text_of(name)
    assert "https://" not in text and "http://" not in text and "github.io" not in text
    assert "/Users/" not in text and "/home/" not in text


# ---------------------------------------------------------------- who checked what, with a source


def who_checked_what() -> list[list[str]]:
    part = section(text_of("README.md"), "Who checked what")
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in part.splitlines()
            if line.startswith("|") and not re.fullmatch(r"\|(\s*-+\s*\|)+", line.strip())]  # fmt: skip
    return rows[1:]


def test_every_claim_about_who_checked_what_names_a_source_that_exists() -> None:
    """Task 3. The last cell of each row is the source: a file of this tree, at least."""
    rows = who_checked_what()
    assert len(rows) >= 5
    for row in rows:
        assert len(row) == 3, row
        sources = [p for p in paths_in(row[-1]) if (ROOT / p).exists()]
        assert sources, row


@pytest.mark.parametrize("name", MARKDOWN)
def test_a_claim_that_only_a_person_or_an_agent_stated_says_who_stated_it_and_where(name: str) -> None:
    stated = [b for b in blocks(text_of(name)) if "STATED" in b]
    for block in stated:
        assert re.search(r"STATED by the (architect|orchestrator|author|builder)", block), block
        assert [p for p in paths_in(block) if (ROOT / p).exists()], block
    if name == "README.md":
        assert stated


def test_the_readme_says_who_wrote_and_who_did_not_check_the_labels() -> None:
    card = CARD.read_text()
    assert "non-biller with AI help" in card and "nobody with billing experience has certified it" in card
    rows = [row for row in who_checked_what() if "label" in row[0].lower()]
    assert [r for r in rows if "non-biller" in r[1] and "data/labels_card.md" in r[2]]


def test_the_readme_says_which_x12_files_the_oracle_reads_and_which_it_does_not() -> None:
    bootstrap = (ROOT / "decisions" / "M0.md").read_text()
    assert "277CA (005010X214) is not covered by x12sdk" in bootstrap
    rows = [" ".join(row) for row in who_checked_what() if "X12" in row[0]]
    assert [r for r in rows if "oracle-conformance" in r and "837P" in r and "835" in r]
    assert [r for r in rows if "277CA" in r and "decisions/M0.md" in r and "not" in r]


# What each X12 row of "Who checked what" leans on: the file it cites, and the words in that file.
X12_SOURCES = {
    "docs/X12_SUBSET.md": ("for all three sets by the architect's Gate 2 spot-check",),
    "docs/SPEC.md": ("golden-file and structural tests", "and the Gate 2 spot-check"),
    "decisions/M0.md": ("golden-file tests and the Gate 2 spot-check",),
    "docs/gate-2-packet.md": ("## 3. Three rendered 835s", "## 4. X12_SUBSET §6 spot-check list",
                              "data/x12/S-020/277ca.edi", "No oracle for the 277CA",
                              "No person with billing or X12 experience has read any of this"),
    "decisions/gate-2.md": ("STATED by the architect", "all as recommended", "Packet decisions 1–16 accepted",
                            "line-level denials, filing indicator `12` for Plan A"),
}  # fmt: skip


def test_the_x12_rows_say_what_their_sources_say_about_the_gate_2_spot_check() -> None:
    """The contracts planned a spot-check by the architect; the packet put files in front of the architect; the
    record of the gate holds acceptances and no spot-check of a file. The rows must say all of that, with each file."""
    for path, phrases in X12_SOURCES.items():
        source = (ROOT / path).read_text()
        for phrase in phrases:
            assert phrase in source, (path, phrase)
    record = (ROOT / "decisions" / "gate-2.md").read_text().lower()
    assert "spot-check" not in record and "spot check" not in record  # so "no record says it was done" is true
    # The record does name one check that read the X12 files, and does not say who made it.
    label_check = f"from a check of {figures()['labels, one per scenario']} against data/scenarios/ and data/x12/"
    assert label_check in record
    rows = [" ".join(row) for row in who_checked_what() if "X12" in row[0]]
    assert len(rows) >= 2
    for row in rows:
        assert f"a check of {figures()['labels, one per scenario']} against" in row, row
        assert "`data/scenarios/` and `data/x12/`" in row and "does not say who made that check: UNKNOWN" in row, row
        assert "spot-check" in row and "planned" in row, row
        assert "docs/gate-2-packet.md" in row and "decisions/gate-2.md" in row, row
        assert "No record" in row and "X12 or billing experience" in row, row
        assert "only by" not in row and "checked only" not in row, row
    (remits,) = [r for r in rows if "oracle-conformance" in r]
    (acks,) = [r for r in rows if "oracle-conformance" not in r]
    assert "docs/X12_SUBSET.md" in remits and "rendered 835" in remits and "STATED by the architect" in remits
    assert "decisions/M0.md" in acks and "docs/SPEC.md" in acks and "UNKNOWN" in acks
    cited = {path for row in rows for path in paths_in(row)}
    assert set(X12_SOURCES) <= cited


# ---------------------------------------------------------------- the walk-through


def test_the_demo_page_walks_through_the_three_replay_commands() -> None:
    demo = text_of("docs/DEMO.md")
    for command in ("make demo", "make traces", "make viewer"):
        assert command in demo
    assert "replay" in demo.lower() and "no model" in demo.lower()
    assert serve_address() in demo
    for sid in margin_ids():
        assert sid in demo


def test_the_readme_links_the_walk_through_the_results_report_and_the_page() -> None:
    readme = text_of("README.md")
    for target in ("docs/DEMO.md", "results/report.md", "viewer/how-it-works.html", "data/labels_card.md"):
        assert f"]({target})" in readme, target


# ---------------------------------------------------------------- the viewer's "How it works" page


def test_the_how_it_works_page_is_what_the_viewer_build_writes() -> None:
    """With or without agent runs: the page carries no result, so every build writes the same one."""
    from viewer import build as viewer_build

    pages = viewer_build.render()
    assert pages[PAGE.name] == PAGE.read_text()
    index = _Text()
    index.feed(pages["index.html"])
    assert PAGE.name in index.hrefs
    back = _Text()
    back.feed(PAGE.read_text())
    assert "index.html" in back.hrefs


def test_the_how_it_works_page_shows_no_patient_detail() -> None:
    """No name, birth date, sex field or street address of a synthetic patient; the page shows no tool result."""
    raw = PAGE.read_text()
    patients = yaml.safe_load((ROOT / "data" / "universe" / "patients.yaml").read_text())["patients"]
    assert len(patients) > 10
    for patient in patients:
        for part in (patient["name"], *patient["name"].split(), str(patient["birth_date"]),
                     patient["address"]["line1"]):  # fmt: skip
            assert not re.search(rf"(?<![A-Za-z0-9]){re.escape(part)}(?![A-Za-z0-9])", raw, re.IGNORECASE), part
    for field in ("birth_date", '"sex"', '"address"', "PT-0"):
        assert field not in raw


def test_the_how_it_works_page_says_who_computes_who_proposes_and_who_decides() -> None:
    """SPEC §1, and the limits a reader of the site needs before reading a score."""
    text = " ".join(text_of("viewer/how-it-works.html").split())
    for words in ("Code computes", "The agent proposes", "A person decides", "replay", "Synthetic", "spent",
                  "What not to claim"):  # fmt: skip
        assert words in text, words


# ---------------------------------------------------------------- the labels card: S-020 and S-032


def coverage_not_found() -> list[str]:
    """Scenarios whose label expects `get_coverage` evidence and whose claim's member ID no patient holds.

    Worked out by calling the tool with the member ID and service date of the submitted claim."""
    from triage.tools import run_tool

    found = []
    for folder in sorted((ROOT / "data" / "x12").glob("S-*")):
        meta = json.loads((folder / "meta.json").read_text())
        if not any(e.startswith("get_coverage:") for e in meta["label"]["evidence_expected"]):
            continue
        claim = json.loads((folder / "claim.json").read_text())
        asked = {"member_id": claim["coverage"]["member_id"], "on_date": claim["lines"][0]["service_date"]}
        result = run_tool("get_coverage", asked, 1)
        if result.is_error and result.output["error"]["code"] == "NOT_FOUND":
            found.append(meta["scenario_id"])
    return found


def test_the_labels_card_says_whose_get_coverage_evidence_is_a_not_found_result() -> None:
    """decisions/m3-close.md ruling 5: for these scenarios "not found" is itself the evidence."""
    ids = coverage_not_found()
    assert ids  # otherwise the card has nothing to say
    notes = [b for b in blocks(CARD.read_text()) if "NOT_FOUND" in b]
    assert len(notes) == 1
    (note,) = notes
    assert sorted(set(re.findall(r"S-\d{3}", note))) == ids
    assert "get_coverage" in note and "no patient" in note and "itself the evidence" in note
