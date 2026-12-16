"""The explainer page, "Denial triage in 5 minutes" (issue #108), modelled on tests/test_readme.py.

What is pinned is what the page may and must say, and that every figure on it can be worked out again here from
the files under results/, data/scenarios/, results/harness-records.json and decisions/gate-*.md, read directly and
not through viewer/explainer.py. A number this test cannot derive fails it. No score, count or date is typed
below: change the report and the page and the test follow it; a page that drifts from the report fails.

The existing viewer tests (tests/scoring/test_viewer.py) cover the new page too, unchanged: no script, style
element, style attribute, event attribute or external address; no patient name, birth date, sex or address; and
the committed pages are a fresh build.
"""

from __future__ import annotations

import json
import re
import socket
import sys
from collections import Counter
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # `viewer` is a folder of the repo root, not an installed package
    sys.path.insert(0, str(ROOT))

from scoring import run as scoring_run
from triage import tools
from viewer import build as viewer_build

SITE = ROOT / "viewer"
PAGE = SITE / "explainer.html"
CSS = SITE / "explainer.css"
REPORT = json.loads((ROOT / "results" / "report.json").read_text())
RECORDS = json.loads((ROOT / "results" / "harness-records.json").read_text())
SPECS = {p.stem: yaml.safe_load(p.read_text()) for p in sorted((ROOT / "data" / "scenarios").glob("S-*.yaml"))}

CREDIT = "Prototyped by Sabbir Hossain with AI coding assistants (Claude) under an architect-defined harness."
SECTION_IDS = ["problem", "what-it-does", "worked-example", "corpus", "result", "reading", "how-built", "limits"]
EXAMPLE, OTHER = "S-022", "S-001"
VOID = {"input", "meta", "link", "br", "hr", "img"}


# ---------------------------------------------------------------- reading the page


def words(text: str) -> str:
    """Whitespace collapsed, and no space before a closing mark or after an opening bracket (an element's edge)."""
    return re.sub(r"\( ", "(", re.sub(r" ([,.;:)])", r"\1", re.sub(r"\s+", " ", text))).strip()


class Section:
    def __init__(self, sid: str) -> None:
        self.id = sid
        self.paragraphs: list[str] = []
        self.visible: list[str] = []  # text a reader sees outside the images (and outside `pre`)
        self.pre: list[str] = []
        self.svg_text: list[str] = []  # the images' text, title and description
        self.headings: list[str] = []

    @property
    def text(self) -> str:
        return words(" ".join(self.visible))

    @property
    def everything(self) -> str:
        return words(" ".join([*self.visible, *self.pre, *self.svg_text]))


class Svg:
    def __init__(self, attrs: dict[str, str], section: str | None, figure: int | None) -> None:
        self.attrs, self.section, self.figure = attrs, section, figure
        self.title = self.desc = ""
        self.texts: list[tuple[str, str]] = []  # (class, text)
        self.rects: list[dict[str, str]] = []


class Doc(HTMLParser):
    def __init__(self, raw: str) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict[str, str]]] = []
        self.sections: dict[str, Section] = {}
        self.svgs: list[Svg] = []
        self.figures: list[dict[str, bool]] = []
        self.hrefs: list[str] = []
        self.ids: list[str] = []
        self.tags: Counter[str] = Counter()
        self.attr_names: set[str] = set()
        self.headings: list[tuple[str, str, str | None]] = []
        self.footer: list[str] = []
        self.toc: list[str] = []
        self.inputs: list[dict[str, str]] = []
        self.labels: list[dict[str, str]] = []
        self.body: list[str] = []
        self.feed(raw)

    def _in(self, tag: str) -> bool:
        return any(t == tag for t, _ in self.stack)

    @property
    def section(self) -> Section | None:
        ids = [a["id"] for t, a in self.stack if t == "section"]
        return self.sections[ids[-1]] if ids else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        self.tags[tag] += 1
        self.attr_names.update(a)
        if "href" in a:
            self.hrefs.append(a["href"])
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "section":
            self.sections[a["id"]] = Section(a["id"])
        if tag == "figure":
            self.figures.append({"svg": False, "table": False})
        if tag == "svg":
            section = self.section.id if self.section else None
            self.svgs.append(Svg(a, section, len(self.figures) - 1 if self._in("figure") else None))
            if self._in("figure"):
                self.figures[-1]["svg"] = True
        if tag == "table" and self._in("figure"):
            self.figures[-1]["table"] = True
        if tag == "rect" and self._in("svg"):
            self.svgs[-1].rects.append(a)
        if tag == "input":
            self.inputs.append(a)
        if tag == "label":
            self.labels.append(a)
        if tag == "p" and self.section and not self._in("figure"):
            self.section.paragraphs.append("")
        if tag == "text" and self._in("svg"):
            self.svgs[-1].texts.append((a.get("class", ""), ""))
        if tag not in VOID:
            self.stack.append((tag, a))

    def handle_endtag(self, tag: str) -> None:
        for at in range(len(self.stack) - 1, -1, -1):
            if self.stack[at][0] == tag:
                del self.stack[at:]
                return

    def handle_data(self, data: str) -> None:
        tags = [t for t, _ in self.stack]
        sec = self.section
        if "svg" in tags:
            svg = self.svgs[-1]
            if "title" in tags:
                svg.title += data
            elif "desc" in tags:
                svg.desc += data
            elif "text" in tags:
                cls, so_far = svg.texts[-1]
                svg.texts[-1] = (cls, so_far + data)
            if sec:
                sec.svg_text.append(data)
            return
        if "footer" in tags:
            self.footer.append(data)
        if "pre" in tags:
            if sec:
                sec.pre.append(data)
            return
        if sec:
            sec.visible.append(data)
            if "p" in tags and not self._in("figure") and sec.paragraphs:
                sec.paragraphs[-1] += data
            if "h2" in tags:
                sec.headings.append(data)
        self.body.append(data)
        for level in ("h1", "h2", "h3"):
            if level in tags:
                self.headings.append((level, words(data), sec.id if sec else None))
        if "nav" in tags and any(a.get("class") == "toc" for t, a in self.stack if t == "nav") and "a" in tags:
            self.toc.append(words(data))


def doc() -> Doc:
    return Doc(PAGE.read_text())


def first_sentence(paragraph: str) -> str:
    return re.split(r"(?<=[.!?])\s", words(paragraph), maxsplit=1)[0]


# ---------------------------------------------------------------- the figures, worked out from the files


def scores(system: str, split: str) -> dict:
    (found,) = [s for s in REPORT["scores"] if (s["system"], s["split"]) == (system, split)]
    return found


def fraction(ratio: dict) -> str:
    return f"{ratio['numerator']}/{ratio['denominator']}"


def n_of(split: str) -> int:
    return REPORT["splits"][split]["n"]


def margin_ids() -> list[str]:
    """Test scenarios whose route the agent has right and the baseline wrong, from the report's own rows."""
    rows = REPORT["splits"]["test"]["rows"]
    return sorted(r["scenario_id"] for r in rows if r["agent"]["route_ok"] and not r["baseline"]["route_ok"])


def margin_dollars() -> tuple[Decimal, Decimal]:
    rows = REPORT["splits"]["test"]["rows"]
    gained = sum((Decimal(r["dollars_at_stake"]) for r in rows if r["scenario_id"] in margin_ids()), Decimal(0))
    return gained, sum((Decimal(r["dollars_at_stake"]) for r in rows), Decimal(0))


def class_counts() -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for spec in SPECS.values():
        counts.setdefault(spec["label"]["root_cause"], {"dev": 0, "test": 0})[spec["split"]] += 1
    return counts


def gate_rows() -> list[tuple[str, str, int, Decimal]]:
    """(gate, date, minutes, spend) from the one row of each decisions/gate-<n>.md that states the architect's time."""
    found = []
    for number in ("1", "2", "3"):
        (row,) = [
            ln for ln in (ROOT / "decisions" / f"gate-{number}.md").read_text().splitlines()
            if "Architect time and spend" in ln
        ]  # fmt: skip
        date, decision = [c.strip() for c in row.strip().strip("|").split("|")][:2]
        minutes, spend = re.search(r"(\d+) minutes.*?\$(\d+(?:\.\d+)?)", decision).groups()  # type: ignore[union-attr]
        found.append((number, date, int(minutes), Decimal(spend)))
    return found


def milestone_rows() -> list[list[str]]:
    """Milestone, first and last merge day, merged pull requests: from the committed records snapshot."""
    milestone = {i["number"]: i["milestone"] for i in RECORDS["issues"]}
    merges: dict[str, list[str]] = {}
    for pull in RECORDS["pulls"]:
        if pull["merged_at"]:
            for number in pull["part_of"]:
                if milestone.get(number):
                    merges.setdefault(milestone[number], []).append(pull["merged_at"])
    return [[m, min(v)[:10], max(v)[:10], str(len(v))] for m, v in sorted(merges.items())]


def trace() -> dict:
    return viewer_build._traced(EXAMPLE, scoring_run.agent_prompt_id())


TOKEN = re.compile(r"[A-Za-z_]*\d\w*(?:\.\d+)*")


def tokens(text: str) -> set[str]:
    return set(TOKEN.findall(text))


def allowed_numbers() -> set[str]:
    """Every number the prose, the tables and the images may carry, each worked out from a source file."""
    gained, total = margin_dollars()
    found: set[str] = set()
    for text in (
        f"{n_of('test')} {n_of('dev')} {n_of('test') + n_of('dev')} {len(margin_ids())} {n_of('test') - len(margin_ids())}",
        f"{gained} {total} {round(100 / n_of('test'))}",
        f"{REPORT['variance']['runs_per_scenario']} {REPORT['variance']['scenarios_stable']['all'][0]}",
    ):
        found |= tokens(text)
    for system in ("agent", "baseline"):
        for split in ("test", "dev"):
            for key in ("root_cause_top1", "route_accuracy", "dollar_weighted_route_accuracy"):
                found |= tokens(fraction(scores(system, split)[key]))
    for row in class_counts().values():
        found |= tokens(f"{row['dev']} {row['test']} {row['dev'] + row['test']}")
    found |= tokens(" ".join(str(sum(r[s] for r in class_counts().values())) for s in ("dev", "test")))
    found |= tokens(str(len(SPECS)))
    minutes, spend = 0, Decimal(0)
    for number, _, m, s in gate_rows():
        minutes, spend = minutes + m, spend + s
        found |= tokens(f"{number} {m} {s} {minutes} {spend}")
    for row in milestone_rows():
        found |= tokens(" ".join(row))
    merged = sum(1 for p in RECORDS["pulls"] if p["merged_at"])
    verdicts = [v["verdict"] for p in RECORDS["pulls"] for v in p["verdicts"]]
    found |= tokens(f"{merged} {len(verdicts)} {verdicts.count('changes-requested')}")
    found |= {"5"}  # the title's reading time: a promise about the page, not a figure about the data
    return found


def known_dates() -> set[str]:
    return {d for row in milestone_rows() for d in row[1:3]} | {d for _, d, _, _ in gate_rows()}


NAMES = ("X12", "837P", "277CA", "835")
FILE = re.compile(r"(?<![\w/.<>-])[A-Za-z][\w-]*\.(?:md|json|jsonl|py|yaml|yml|html|css|txt)\b")
PATH = re.compile(r"(?<![\w/.<>-])[A-Za-z.][\w.-]*/(?:[\w.-]+/)*[\w.-]*")


def without_identifiers(text: str, *, dates: set[str]) -> str:
    for sid in set(re.findall(r"S-\d{3}", text)):
        assert sid in SPECS, f"{sid} is not a scenario"
    text = re.sub(r"S-\d{3}", " ", text)
    for path in (m.group(0).rstrip(".") for m in PATH.finditer(text)):
        assert (ROOT / path).exists(), f"{path} does not exist"
    text = FILE.sub(" ", PATH.sub(" ", text))
    for date in set(re.findall(r"\d{4}-\d{2}-\d{2}", text)):
        assert date in dates, f"{date} is not a date of the records"
    text = re.sub(r"\d{4}-\d{2}-\d{2}", " ", text)
    for gate in set(re.findall(r"\bGate (\d)\b", text)):
        assert (ROOT / "decisions" / f"gate-{gate}.md").exists(), gate
    text = re.sub(r"\bGate \d\b", " ", text)
    text = re.sub(rf"\bn={n_of('test')}\b", " ", text)
    text = re.sub(r"(?<![\w.])x12(?!\w)", " ", text)  # the lane's name (data, x12, sim, agent, scoring)
    milestones = {r[0] for r in milestone_rows()}
    for name in set(re.findall(r"\bM\d\b", text)):
        assert name in milestones, name
    text = re.sub(r"\bM\d\b", " ", text)
    return re.sub(rf"(?<![\w.])(?:{'|'.join(NAMES)})(?!\w|\.\d)", " ", text)


def unchecked(section_id: str) -> list[str]:
    page = doc()
    section = page.sections[section_id]
    if section_id == "worked-example":
        return unchecked_example(section)
    text = without_identifiers(section.everything, dates=known_dates())
    return sorted(tokens(text) - allowed_numbers())


def unchecked_example(section: Section) -> list[str]:
    """The worked example's numbers are the recording's: every token must be in the run's own JSON, the scenario's
    spec, or be a step number (1 to the number of calls, and the proposal after them)."""
    steps = {str(n) for n in range(1, len(trace()["tool_calls"]) + 2)}
    source = json.dumps(trace()) + yaml.safe_dump(SPECS[EXAMPLE])
    text = without_identifiers(section.everything, dates=set(re.findall(r"\d{4}-\d{2}-\d{2}", source)))
    return sorted(tokens(text) - tokens(source) - steps)


# ---------------------------------------------------------------- task 1: sections, order, wording


def test_the_page_is_committed_and_its_stylesheet_is_a_file_of_the_site() -> None:
    assert PAGE.is_file() and CSS.is_file()
    assert 'href="explainer.css"' in PAGE.read_text()


def test_the_sections_are_in_the_order_the_issue_gives() -> None:
    page = doc()
    assert list(page.sections) == SECTION_IDS
    assert [page.sections[s].headings[0] for s in SECTION_IDS][2] == f"Worked example: {EXAMPLE}"
    assert page.toc == [page.sections[s].headings[0] for s in SECTION_IDS]  # the contents list them, in order


def test_the_title_says_what_the_page_is() -> None:
    page = doc()
    assert [h for lvl, h, _ in page.headings if lvl == "h1"] == ["Denial triage in 5 minutes"]


@pytest.mark.parametrize("section_id", SECTION_IDS)
def test_every_number_in_a_section_is_worked_out_from_the_files(section_id: str) -> None:
    assert unchecked(section_id) == []


def test_the_number_check_can_fail() -> None:
    """A derived figure passes; the same figure with a digit changed does not."""
    page = doc()
    good = page.sections["result"].everything
    assert tokens(without_identifiers(good, dates=known_dates())) - allowed_numbers() == set()
    bad = good + " It was right in 99.9 of 3000 runs."
    assert tokens(without_identifiers(bad, dates=known_dates())) - allowed_numbers() == {"99.9", "3000"}


def test_the_result_section_opens_with_the_two_route_margin_and_names_both_scenarios() -> None:
    lead = first_sentence(doc().sections["result"].paragraphs[0])
    ids = margin_ids()
    assert ids == [OTHER, EXAMPLE]
    assert f"n={n_of('test')}" in lead and f"{len(ids)} routes" in lead
    assert all(sid in lead for sid in ids)
    assert "margin" in lead and "baseline" in lead


def test_no_perfect_score_leads_a_heading_or_a_section() -> None:
    page = doc()
    ties = re.compile(r"100\s*%|\b(\d+)/\1\b")
    for _, heading, _ in page.headings:
        assert not ties.search(heading), heading
    for section in page.sections.values():
        assert not ties.search(first_sentence(section.paragraphs[0])), section.id


def test_the_result_chart_says_test_and_n() -> None:
    page = doc()
    (chart,) = [s for s in page.svgs if s.section == "result"]
    shown = f"test, n={n_of('test')}"
    assert shown in words(" ".join(t for _, t in chart.texts)) and shown in chart.title


def test_why_the_baseline_is_perfect_on_root_cause_is_stated_wherever_it_is_compared() -> None:
    """Where gate 4, or root cause against the baseline, comes up, the same section says why the tie is no credit."""
    page = doc()
    found = []
    for section in page.sections.values():
        low = section.text.lower()
        if "gate 4" in low or ("root cause" in low and "baseline" in low):
            found.append(section.id)
            assert "perfect on root cause by construction" in low, section.id
            assert "data/codes/mapping.yaml" in low and "same mapping" in low, section.id
    assert {"result", "reading"} <= set(found)


def test_the_test_split_is_called_spent() -> None:
    assert "spent" in doc().sections["reading"].text.lower()
    assert "spent" in doc().sections["limits"].text.lower()


def test_the_dev_split_is_called_saturated_with_its_own_figures() -> None:
    text = doc().sections["reading"].text
    assert "saturated" in text
    for system in ("agent", "baseline"):
        assert fraction(scores(system, "dev")["route_accuracy"]) in text


def test_the_credit_line_is_in_the_footer_verbatim() -> None:
    assert words(" ".join(doc().footer)).count(CREDIT) == 1


def test_every_link_is_a_file_of_the_site_or_an_anchor_on_the_page() -> None:
    page = doc()
    for href in page.hrefs:
        assert ":" not in href and not href.startswith("/"), href
        target, _, anchor = href.partition("#")
        if target:
            assert (SITE / target).is_file(), href
        else:
            assert anchor in page.ids, href
    assert {f"scenarios/{EXAMPLE}.html", f"scenarios/{OTHER}.html"} <= set(page.hrefs)


def test_the_page_names_no_cpt_code_and_no_provider_or_patient_name() -> None:
    text = PAGE.read_text()
    assert not re.search(r"(?<![\w-])\d{5}(?![\w-])", doc().sections["worked-example"].text)
    assert "CPT" not in text
    parties = yaml.safe_load((ROOT / "data" / "universe" / "providers.yaml").read_text())
    assert parties["billing_provider"]["name"] not in text  # the name check of the build refuses it too


def test_a_patient_s_birth_date_sex_and_address_are_not_on_the_page() -> None:
    text = PAGE.read_text()
    for patient in yaml.safe_load((ROOT / "data" / "universe" / "patients.yaml").read_text())["patients"]:
        assert patient["birth_date"].isoformat() not in text
        assert patient["address"]["line1"] not in text


# ---------------------------------------------------------------- acronyms


EXPANSIONS = {
    "RCM": "revenue cycle management", "X12": "standard format", "837P": "professional claim",
    "277CA": "claim acknowledgment", "835": "remittance advice", "CARC": "claim adjustment reason code",
    "RARC": "remittance advice remark code",
}  # fmt: skip
ALLOWED_CAPS = {"SH", "AI", "RCM", "X12", "837P", "277CA", "835", "CARC", "RARC"}  # SH: the invented payers' name


def test_every_acronym_is_defined_where_it_first_appears() -> None:
    text = words(" ".join(doc().body)).replace("’", "'")
    for acronym, expansion in EXPANSIONS.items():
        at = re.search(rf"(?<![\w-]){re.escape(acronym)}(?![\w-])", text)
        assert at, acronym
        window = text[max(0, at.start() - 160) : at.end() + 160].lower()
        assert expansion in window, f"{acronym} is not defined at its first use"


def test_the_page_uses_no_other_acronym_without_defining_it() -> None:
    """The worked example quotes the agent's own statements (member ID, CO); it is checked on its own below."""
    page = doc()
    text = words(" ".join(" ".join(s.visible) for sid, s in page.sections.items() if sid != "worked-example"))
    shown = set(re.findall(r"(?<![\w-])(?=[A-Z0-9]*[A-Z])[A-Z0-9]{2,}(?![\w-])", text))
    shown = {s for s in shown if not re.fullmatch(r"M\d|S\d+", s)}
    assert shown - ALLOWED_CAPS == set(), "an acronym the page does not define"
    example = page.sections["worked-example"].text
    assert "CO is the group code for a contractual obligation" in example  # the one jargon word the statements use


# ---------------------------------------------------------------- task 3: charts


def figures_in(section_id: str, kind: str | None = None) -> list[tuple[Svg, dict[str, bool]]]:
    """The images of a section that sit in a figure; `kind` is the image's own class (corpus, result, timeline)."""
    page = doc()
    kind = kind or section_id
    return [(s, page.figures[s.figure]) for s in page.svgs
            if s.section == section_id and s.figure is not None and kind in s.attrs["class"].split()]  # fmt: skip


def test_every_image_has_a_title_a_description_and_a_role() -> None:
    page = doc()
    assert len(page.svgs) == 6  # three diagrams, three charts
    for svg in page.svgs:
        assert svg.attrs.get("role") == "img" and svg.title.strip() and len(svg.desc.split()) > 8
        assert set(svg.attrs.get("aria-labelledby", "").split()) == {f"{svg.attrs['class'].split()[-1]}-t", f"{svg.attrs['class'].split()[-1]}-d"}
    assert len(page.ids) == len(set(page.ids))  # ids are unique, so each label points at its own title


@pytest.mark.parametrize(("section_id", "kind"), [("corpus", "corpus"), ("result", "result"), ("how-built", "timeline")])
def test_a_chart_has_a_data_table_and_labels_that_do_not_rely_on_colour(section_id: str, kind: str) -> None:
    ((svg, figure),) = figures_in(section_id, kind)
    assert figure["table"], "a chart carries its data table"
    bars = [r for r in svg.rects if "bar" in r.get("class", "").split()]
    assert bars
    shown = words(" ".join(t for _, t in svg.texts))
    for bar in bars:
        label = bar.get("data-value")
        if label:
            assert label in shown or bar.get("data-class") in shown, bar  # the value is written beside the bar


def test_the_corpus_chart_is_the_counts_of_the_scenario_files() -> None:
    ((svg, _),) = figures_in("corpus")
    drawn = {(r["data-class"], r["data-split"]): (int(r["data-value"]), int(r["width"]))
             for r in svg.rects if "data-class" in r}  # fmt: skip
    expected = {(c, s): n for c, row in class_counts().items() for s, n in row.items()}
    assert {k: v[0] for k, v in drawn.items()} == expected
    widths = {w // v for v, w in drawn.values() if v}
    assert len(widths) == 1  # one scale: a bar is as long as its count
    for (cls, split), n in expected.items():
        assert f"{split} {n}" in words(" ".join(t for _, t in svg.texts))


def test_the_corpus_table_is_the_counts_of_the_scenario_files() -> None:
    page = doc()
    text = page.sections["corpus"].text
    for cls, row in class_counts().items():
        assert re.search(rf"{cls} {row['dev']} {row['test']} {row['dev'] + row['test']}\b", text), cls
    dev, test = (sum(r[s] for r in class_counts().values()) for s in ("dev", "test"))
    assert f"Total {dev} {test} {dev + test}" in text
    assert dev == n_of("dev") and test == n_of("test") and dev + test == len(SPECS)


def test_the_result_chart_draws_the_report_s_ratios_to_scale() -> None:
    ((svg, _),) = figures_in("result")
    track = max(int(r["width"]) for r in svg.rects if r.get("class") == "track")
    bars = [r for r in svg.rects if "bar" in r.get("class", "").split()]
    expected = {
        ("Route accuracy", s): fraction(scores(s, "test")["route_accuracy"]) for s in ("agent", "baseline")
    } | {
        ("Dollar-weighted route accuracy", s): fraction(scores(s, "test")["dollar_weighted_route_accuracy"])
        for s in ("agent", "baseline")
    }  # fmt: skip
    assert {(b["data-chart"], b["data-system"]): b["data-value"] for b in bars} == expected
    for bar in bars:
        num, den = (Decimal(x) for x in bar["data-value"].split("/"))
        exact = Decimal(track) * num / den
        assert abs(Decimal(bar["width"]) - exact) <= Decimal("0.5"), bar
        assert f"{bar['data-system'].capitalize()}: {bar['data-value']}" in words(" ".join(t for _, t in svg.texts))
    page = doc()
    table = page.sections["result"].text
    for (measure, system), value in expected.items():
        assert f"{measure} {system} {value}" in table


def test_the_timeline_tables_are_the_records_and_the_gate_statements() -> None:
    text = doc().sections["how-built"].text
    for milestone, first, last, merged in milestone_rows():
        assert f"{milestone} {first} {last} {merged}" in text
    minutes, spend = 0, Decimal(0)
    for number, date, m, s in gate_rows():
        minutes, spend = minutes + m, spend + s
        assert f"Gate {number} {date} {m} ${s} {minutes} ${spend}" in text


def test_the_build_timeline_marks_each_gate_and_milestone() -> None:
    ((svg, _),) = figures_in("how-built", "timeline")
    shown = words(" ".join(t for _, t in svg.texts))
    for milestone, first, last, _ in milestone_rows():
        assert f"{milestone}: {first} to {last}" in shown
    for number, date, m, s in gate_rows():
        assert f"Gate {number}, {date}: {m} minutes, ${s}" in shown


# ---------------------------------------------------------------- the three diagrams


DIAGRAMS = {"problem": "journey", "what-it-does": "gate", "how-built": "ring"}


def diagram(section_id: str) -> Svg:
    page = doc()
    (svg,) = [s for s in page.svgs if s.section == section_id and DIAGRAMS[section_id] in s.attrs["class"].split()]
    return svg


def test_the_journey_diagram_names_each_stop_and_the_text_says_them_too() -> None:
    svg = diagram("problem")
    labels = [words(t) for cls, t in svg.texts if "node" in cls.split()]
    assert labels == [
        "Claim (837P)", "Payer (SH Plan A, B or C)", "277CA: rejected, never processed",
        "835: processed, paid, denied or adjusted", "Triage agent proposes", "Billing specialist decides",
    ]  # fmt: skip
    assert all(label in doc().sections["problem"].text for label in labels)  # a list under the picture says each


def test_the_gate_diagram_lists_the_tools_the_build_lists_and_the_actions_behind_the_specialist() -> None:
    svg = diagram("what-it-does")
    drawn = [t for cls, t in svg.texts if cls == "tool"]
    assert drawn == list(tools.TOOL_NAMES)
    text = doc().sections["what-it-does"].text
    assert all(name in text for name in tools.TOOL_NAMES)
    shown = words(" ".join(t for _, t in svg.texts))
    assert "resubmit, appeal, write off, bill" in shown and "Behind the specialist" in shown
    for action in ("resubmit", "appeal", "write off", "bill"):
        assert action not in " ".join(tools.TOOL_NAMES)  # no tool does any of the four


def test_the_harness_ring_has_the_stages_and_the_three_gates() -> None:
    svg = diagram("how-built")
    shown = [words(t) for _, t in svg.texts]
    assert shown[:4] == ["Dispatch", "Build", "Review", "Merge"]
    assert [t for t in shown if t.startswith("Gate ")] == [f"Gate {n}" for n, *_ in gate_rows()]


# ---------------------------------------------------------------- the worked example


def test_the_worked_example_is_the_recorded_run_step_by_step() -> None:
    page = doc()
    run = trace()
    calls = run["tool_calls"]
    panels = re.findall(r"Step (\d+) of (\d+):", page.sections["worked-example"].text)
    assert [int(n) for n, _ in panels] == list(range(1, len(calls) + 2))
    assert {int(total) for _, total in panels} == {len(calls) + 1}
    text = page.sections["worked-example"].text
    for call in calls:
        assert f"{call['tool']} ( {call['tool_call_id']} )" in text or f"{call['tool']} ({call['tool_call_id']})" in text
    cited = {c["tool_call_id"]: [] for c in calls}
    for claim in run["proposal"]["claims"]:
        cited[claim["tool_call_id"]].append(claim["statement"])
    assert all(statement in text for statements in cited.values() for statement in statements)
    assert text.count("The proposal does not cite this call.") == sum(1 for v in cited.values() if not v)
    assert run["proposal"]["rationale"] in text


def test_the_worked_example_puts_each_statement_in_the_step_of_the_call_it_cites() -> None:
    raw = PAGE.read_text()
    run = trace()
    panels = re.split(r'<li class="step">', raw)[1:]
    assert len(panels) == len(run["tool_calls"]) + 1
    for panel, call in zip(panels, run["tool_calls"], strict=False):
        assert call["tool_call_id"] in panel
        for claim in run["proposal"]["claims"]:
            assert (words(claim["statement"]) in words(re.sub(r"<[^>]+>", " ", panel))) == (
                claim["tool_call_id"] == call["tool_call_id"]
            )


def test_the_worked_example_compares_the_baseline_with_the_label_and_links_both_scenarios() -> None:
    text = doc().sections["worked-example"].text
    label, baseline = SPECS[EXAMPLE]["label"], viewer_build.corpus.run_split("test")
    (mine,) = [r for r in baseline if r.scenario_id == EXAMPLE]
    assert (mine.route, label["route"]) == ("investigate", "bill_other_payer")
    assert f"Baseline (codes only) {label['root_cause']} {mine.route} route: wrong" in text
    assert f"Label (the answer key) {label['root_cause']} {label['route']}" in text
    assert f"Agent {label['root_cause']} {label['route']} route: right" in text
    assert SPECS[EXAMPLE]["narrative"] in text
    other = next(r for r in REPORT["splits"]["test"]["rows"] if r["scenario_id"] == OTHER)
    assert (other["label"]["route"], other["baseline"]["route"], other["agent"]["route"]) == (
        "write_off", "appeal", "write_off",
    )
    assert f"the label is {other['label']['route']}, the baseline said {other['baseline']['route']}" in text


def test_the_stepper_is_radio_inputs_that_a_keyboard_can_use() -> None:
    page = doc()
    radios = [i for i in page.inputs if i.get("type") == "radio"]
    n = len(trace()["tool_calls"]) + 1
    assert len(radios) == n and len({r["name"] for r in radios}) == 1  # one group: Tab enters it, arrows move in it
    assert sum("checked" in r for r in radios) == 1
    assert [r["id"] for r in radios] == [f"step-{k}" for k in range(1, n + 1)]
    targets = {lab["for"] for lab in page.labels if "for" in lab}
    assert {r["id"] for r in radios} <= targets  # each has a label to click, and Back and Next point at others
    assert page.tags["script"] == 0 and not any(a.startswith("on") for a in page.attr_names)
    assert "hidden" not in page.attr_names  # nothing is hidden by markup: without styles, every step shows
    assert "arrow keys" in page.sections["worked-example"].text


def test_the_stylesheet_shows_every_step_under_reduced_motion() -> None:
    css = CSS.read_text()
    reduced = re.search(r"@media \(prefers-reduced-motion: reduce\) \{(.*)\}\s*$", css, re.DOTALL)
    assert reduced, "the reduced-motion block is last in the file"
    block = reduced.group(1)
    assert re.search(r"\.step-body[^{]*\{\s*display:\s*block", block)
    assert "list-style: decimal" in block


def test_a_build_with_no_agent_run_shows_no_run_and_never_a_fixture(tmp_path: Path) -> None:
    viewer_build.build(tmp_path)
    page = Doc((tmp_path / "explainer.html").read_text())
    text = page.sections["worked-example"].text
    assert "No agent run is in this build" in text
    assert not page.inputs and "Step 1 of" not in text
    assert list(page.sections) == SECTION_IDS


# ---------------------------------------------------------------- task 4: motion, colour, keyboard, narrow screens


def blocks_of(css: str) -> list[tuple[str, str]]:
    """Top-level (prelude, body) pairs of a stylesheet; an at-rule's body is kept whole."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    found, depth, start, prelude = [], 0, 0, ""
    for at, ch in enumerate(css):
        if ch == "{":
            if depth == 0:
                prelude, start = css[start:at].strip(), at + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                found.append((prelude, css[start:at]))
                start = at + 1
    return found


def test_every_animation_stops_under_reduced_motion() -> None:
    css = CSS.read_text()
    top = blocks_of(css)
    reduced = next(body for prelude, body in top if prelude == "@media (prefers-reduced-motion: reduce)")
    animated = [p for p, body in top if not p.startswith("@") and "animation:" in body]
    assert animated, "the page animates"
    stopped = {sel.strip() for p, body in blocks_of(reduced) if "animation: none" in body for sel in p.split(",")}
    for prelude in animated:
        for selector in (s.strip() for s in prelude.split(",")):
            assert selector in stopped, f"{selector} still moves under reduced motion"
    assert "@keyframes" in css


def test_the_images_move_only_through_css_keyframes() -> None:
    raw = PAGE.read_text()
    assert "<animate" not in raw and "<set" not in raw and "requestAnimationFrame" not in raw


def test_the_stylesheet_serves_light_and_dark_keyboard_focus_and_a_narrow_screen() -> None:
    css = CSS.read_text()
    assert "@media (prefers-color-scheme: dark)" in css
    assert ":focus-visible" in css
    assert "position: sticky" in css and "@media (min-width" in css  # contents at the top, then at the side
    assert re.search(r"\.diagram\s*\{[^}]*max-width:[^}]*height:\s*auto", css)  # images scale down to 390 px
    assert 'name="viewport"' in PAGE.read_text()
    assert "@import" not in css and "url(" not in css
    for line in css.splitlines():  # a fixed colour is only ever the value of a custom property
        if re.search(r"#[0-9a-fA-F]{3,8}\b", line):
            assert line.strip().startswith("--"), line


def test_the_page_uses_the_stylesheet_s_colour_variables_not_fixed_colours() -> None:
    assert not re.search(r"(fill|stroke)=\"#", PAGE.read_text())


# ---------------------------------------------------------------- the build and the links


def test_the_explainer_is_built_by_the_build_and_the_committed_copy_is_that_build(tmp_path: Path) -> None:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket.socket, "connect", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
        viewer_build.build(tmp_path, runs=viewer_build.load_agent_runs())
    assert (tmp_path / "explainer.html").read_text() == PAGE.read_text()
    assert (tmp_path / "explainer.css").read_text() == CSS.read_text()


@pytest.mark.parametrize("name", ["index.html", "how-it-works.html"])
def test_the_index_and_the_how_it_works_page_link_to_the_explainer(name: str) -> None:
    page = Doc((SITE / name).read_text())
    assert "explainer.html" in page.hrefs


def test_the_explainer_links_back_to_the_index_and_how_it_works() -> None:
    assert {"index.html", "how-it-works.html"} <= set(doc().hrefs)


def test_the_readme_gains_one_line_with_one_link_to_the_explainer() -> None:
    lines = [ln for ln in (ROOT / "README.md").read_text().splitlines() if "viewer/explainer.html" in ln]
    assert len(lines) == 1


def test_the_decision_record_has_the_three_stated_rulings() -> None:
    record = (ROOT / "decisions" / "108.md").read_text()
    assert record.count("STATED") >= 3
    for ruling in ("No JavaScript", "Dispatched by the local Claude Code orchestrator", "README.md gets one link line"):
        assert ruling in record


# ---------------------------------------------------------------- issue #110: each figure tied to its own value


def agent_and_baseline(key: str, split: str) -> tuple[str, str]:
    return fraction(scores("agent", split)[key]), fraction(scores("baseline", split)[key])


def expected_sentences() -> dict[str, list[str]]:
    """Per section, the sentences of the prose that carry a figure, each with its own value worked out from the
    source files (the report, the scenario specs, the records snapshot, the gate records), not from the page."""
    gained, total = margin_dollars()
    k, test, dev = len(margin_ids()), n_of("test"), n_of("dev")
    root_agent, root_base = agent_and_baseline("root_cause_top1", "test")
    route_agent, route_base = agent_and_baseline("route_accuracy", "dev")
    variance = REPORT["variance"]
    gates = gate_rows()
    minutes, spend = sum(g[2] for g in gates), sum((g[3] for g in gates), Decimal(0))
    merged = sum(1 for p in RECORDS["pulls"] if p["merged_at"])
    verdicts = [v["verdict"] for p in RECORDS["pulls"] for v in p["verdicts"]]
    return {
        "corpus": [f"The corpus is {len(SPECS)} synthetic scenarios, {dev} in the dev split and {test} in the test split."],
        "result": [
            f"agent's whole margin over the baseline is {k} routes",
            f"On the other {test - k} test scenarios",
            f"The margin is {gained} of the {total} dollars at stake.",
            f"Root cause is a tie ({root_agent} for the agent, {root_base} for the baseline)",
            (f"each test scenario had {variance['runs_per_scenario']} runs, and its answers did not change on "
             f"{variance['scenarios_stable']['all'][0]} of {test} test scenarios."),
            f"moves a rate by about {round(100 / test)} points.",
        ],
        "reading": [f"route accuracy there is {route_agent} against the baseline's {route_base}"],
        "how-built": [
            f"Time and money: {minutes} minutes and ${spend} of Console spend",
            f"{merged} merged in the records snapshot",
            f"{len(verdicts)} reviewer verdicts, {verdicts.count('changes-requested')} of them asking for changes",
        ],
        "limits": [f"The margin is {k} routes on a small test split"],
    }  # fmt: skip


def missing_sentences(texts: dict[str, str]) -> list[str]:
    return [f"{sid}: {s}" for sid, found in expected_sentences().items() for s in found if s not in texts[sid]]


def section_texts() -> dict[str, str]:
    page = doc()
    return {sid: page.sections[sid].text for sid in expected_sentences()}


def test_each_figure_in_the_prose_is_its_own_value_worked_out_from_the_source_files() -> None:
    assert missing_sentences(section_texts()) == []


def test_a_sentence_with_another_figure_of_the_pool_is_found_missing() -> None:
    """Each wrong value is a figure the shared pool accepts, put in the sentence of another figure."""
    texts = section_texts()
    gained, total = margin_dollars()
    stable = REPORT["variance"]["scenarios_stable"]["all"][0]
    gates = gate_rows()
    cases = [  # (section, the sentence start, the right figure, a wrong figure the pool accepts)
        ("how-built", "Time and money: {} minutes", str(sum(g[2] for g in gates)), str(gates[0][2])),
        ("result", "The margin is {} of the", str(gained), str(total)),
        ("result", "did not change on {} of", str(stable), str(n_of("dev"))),
        ("corpus", "The corpus is {} synthetic", str(len(SPECS)), str(n_of("dev"))),
        ("limits", "The margin is {} routes on a small", str(len(margin_ids())), str(len(margin_ids()) + 1)),
    ]  # fmt: skip
    for sid, template, right, wrong in cases:
        good = template.format(right)
        assert good in texts[sid], good
        assert right != wrong
        edited = {**texts, sid: texts[sid].replace(good, template.format(wrong))}
        assert missing_sentences(edited), f"{sid}: {template} with {wrong} passes"


# ---------------------------------------------------------------- issue #110: the tool results start collapsed


def test_the_tool_results_are_collapsed_and_the_input_and_citations_stay_visible() -> None:
    raw = PAGE.read_text()
    panels = re.split(r'<li class="step">', raw)[1:-1]  # the last step is the proposal
    assert len(panels) == len(trace()["tool_calls"])
    for panel in panels:
        assert panel.count("<details") == 1 and "<details open" not in panel
        outside = re.sub(r"<details.*?</details>", " ", panel, flags=re.DOTALL)
        assert "<p>Input</p>" in outside
        assert "The proposal cites this call in:" in outside or "The proposal does not cite this call." in outside
