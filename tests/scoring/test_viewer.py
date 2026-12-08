"""The replay viewer (issue #39): a static site built by `viewer/build.py` from the corpus, the baseline and the scorer.

What is pinned here is what the pages must show and must never show, not their wording or layout:
  scenario -> 835 view -> proposal with cited evidence -> label -> baseline, in that order, on every scenario page;
  no agent run today, said plainly; no patient or provider name anywhere; no script and no network address;
  every amount equal to the string code already computed (meta.json, the parsed 835, the scorer).
Expected values are read from the corpus at test time, so no label, amount or score is typed in here.

No agent exists yet, so the proposal panel is tested with fixture runs built from the dev labels in memory and
written only under pytest's temp folder (as the scorer's tests do, decisions/36.md). None is committed.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import shlex
import shutil
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

import pytest
import yaml

from scoring import run as scoring_run
from triage import schema
from triage.baseline import corpus
from triage.schema import ProposalClaim, ToolCallRecord, TriageProposal
from viewer import build as viewer_build
from viewer.build import AgentRun

ROOT = Path(__file__).resolve().parents[2]
COMMITTED = ROOT / "viewer"
SECTIONS = ("scenario", "remit", "proposal", "label", "baseline")  # the order the issue gives
ALL_IDS = tuple(sid for split in corpus.SPLITS for sid in corpus.scenario_ids(split))
WITH_REMIT = tuple(sid for sid in ALL_IDS if (corpus.X12_DIR / sid / "835.edi").exists())
WITHOUT_REMIT = tuple(sid for sid in ALL_IDS if sid not in WITH_REMIT)


# ---------------------------------------------------------------- reading the built pages


class _Page(HTMLParser):
    """Element ids in document order, the text under each <section id>, every href, and every tag name."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.hrefs: list[str] = []
        self.tags: set[str] = set()
        self.attributes: set[str] = set()
        self.text: dict[str, list[str]] = {}
        self._section: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        for name, value in attrs:
            self.attributes.add(name)
            if name == "id" and value:
                self.ids.append(value)
                if tag == "section":
                    self._section = value
            if name == "href" and value is not None:
                self.hrefs.append(value)

    def handle_endtag(self, tag: str) -> None:
        if tag == "section":
            self._section = None

    def handle_data(self, data: str) -> None:
        if self._section is not None:
            self.text.setdefault(self._section, []).append(data)

    def section(self, name: str) -> str:
        return " ".join(" ".join(self.text.get(name, [])).split())


def page(path: Path) -> _Page:
    parsed = _Page()
    parsed.feed(path.read_text())
    return parsed


def scenario_page(site: Path, scenario_id: str) -> _Page:
    return page(site / "scenarios" / f"{scenario_id}.html")


def site_files(site: Path) -> list[Path]:
    return sorted(p for p in site.rglob("*") if p.is_file() and "__pycache__" not in p.parts)


def generated_files(site: Path) -> dict[str, str]:
    """What the build writes: the HTML and CSS under `site` (the committed folder also holds build.py)."""
    return {p.relative_to(site).as_posix(): p.read_text() for p in site_files(site) if p.suffix in (".html", ".css")}


def meta(scenario_id: str) -> dict:
    return json.loads((corpus.X12_DIR / scenario_id / "meta.json").read_text())


def remit_claim(scenario_id: str) -> schema.ClaimAdjudication:
    claim = corpus.load_inputs(scenario_id)[1]
    assert claim is not None
    return claim


# ---------------------------------------------------------------- names (invariant 4)

TITLES = {"dr.", "dr"}


def universe_names() -> list[str]:
    """Every patient and provider name in data/universe, read here and not through the viewer's own code."""
    patients = yaml.safe_load((corpus.UNIVERSE_DIR / "patients.yaml").read_text())["patients"]
    providers = yaml.safe_load((corpus.UNIVERSE_DIR / "providers.yaml").read_text())
    people = [providers["billing_provider"], *providers["rendering_providers"], *patients]
    return [party["name"] for party in people]


def name_parts() -> list[str]:
    """Each full name and each word of it (given name, family name), without titles."""
    parts = set()
    for name in universe_names():
        parts.add(name)
        parts.update(word for word in name.split() if word.lower() not in TITLES)
    return sorted(parts)


def names_in(text: str) -> list[str]:
    """The name parts that occur in `text` as whole words, in any letter case."""
    return [part for part in name_parts()
            if re.search(rf"(?<![A-Za-z]){re.escape(part)}(?![A-Za-z])", text, re.IGNORECASE)]  # fmt: skip


def names_in_folder(folder: Path) -> dict[str, list[str]]:
    found = {p.relative_to(folder).as_posix(): names_in(p.read_text()) for p in site_files(folder)}
    return {name: parts for name, parts in found.items() if parts}


# ---------------------------------------------------------------- fixture runs (temp only; never committed)


def fixture_run(scenario_id: str, **changes: object) -> AgentRun:
    """A run that repeats one scenario's label and cites two invented tool calls."""
    m = meta(scenario_id)
    label = m["label"]
    escalates = label["route"] == "escalate"
    fields: dict[str, object] = {
        "scenario_id": scenario_id,
        "is_denial": schema.TAXONOMY[label["root_cause"]][0],
        "root_cause": label["root_cause"],
        "route": label["route"],
        "confidence": "low" if escalates else "high",
        "abstain": escalates,
        "rationale": f"Fixture rationale for {scenario_id}.",
        "claims": (
            ProposalClaim(statement=f"Fixture statement one for {scenario_id}.", tool_call_id="tc-001"),
            ProposalClaim(statement=f"Fixture statement two for {scenario_id}.", tool_call_id="tc-002"),
        ),
        "dollars_at_stake": Decimal(m["dollars_at_stake"]),
    }
    run_fields: dict[str, object] = {
        "trajectory": (
            ToolCallRecord(tool_call_id="tc-001", tool="get_remit_claim", input={"scenario_id": scenario_id},
                           output={"claim_id": m["claim_id"], "fixture_marker": "output-one"}),
            ToolCallRecord(tool_call_id="tc-002", tool="compute_dollars_at_stake", input={"scenario_id": scenario_id},
                           output={"dollars_at_stake": m["dollars_at_stake"]}),
            ToolCallRecord(tool_call_id="tc-003", tool="get_payer_rules", input={"payer_id": m["payer_id"]},
                           output={"error": "fixture-error-text"}, is_error=True),
        ),
        "grounding_passed": True,
        "cost_usd": Decimal("0.0125"),
    }  # fmt: skip
    for key, value in changes.items():
        (run_fields if key in run_fields else fields)[key] = value
    return AgentRun(proposal=TriageProposal(**fields), **run_fields)


DEV_IDS = corpus.scenario_ids("dev")


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A fresh build with no agent run: what is committed and published today."""
    out = tmp_path_factory.mktemp("viewer-empty")
    viewer_build.build(out)
    return out


@pytest.fixture(scope="module")
def fixture_site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A build with a fixture run for every dev scenario and none for the test split."""
    out = tmp_path_factory.mktemp("viewer-fixture")
    viewer_build.build(out, runs=[fixture_run(sid) for sid in DEV_IDS], system="fixture")
    return out


# ---------------------------------------------------------------- task 1: scenario → 835 → proposal → label → baseline


def test_the_index_links_every_scenario_of_the_corpus_to_its_page(site: Path) -> None:
    hrefs = page(site / "index.html").hrefs
    assert len(ALL_IDS) == len(list(corpus.X12_DIR.glob("S-*/meta.json"))) > 0
    for sid in ALL_IDS:
        assert f"scenarios/{sid}.html" in hrefs
        assert (site / "scenarios" / f"{sid}.html").is_file()
    assert sorted(p.stem for p in (site / "scenarios").glob("*.html")) == sorted(ALL_IDS)


@pytest.mark.parametrize("scenario_id", ALL_IDS)
def test_every_scenario_page_has_the_five_panels_in_the_order_the_issue_gives(site: Path, scenario_id: str) -> None:
    ids = scenario_page(site, scenario_id).ids
    assert [i for i in ids if i in SECTIONS] == list(SECTIONS)


@pytest.mark.parametrize("scenario_id", ALL_IDS)
def test_the_scenario_panel_shows_the_scenario_as_meta_json_states_it(site: Path, scenario_id: str) -> None:
    m = meta(scenario_id)
    text = scenario_page(site, scenario_id).section("scenario")
    for value in (m["scenario_id"], m["split"], m["payer_id"], m["claim_id"], " ".join(m["narrative"].split())):
        assert value in text


@pytest.mark.parametrize("scenario_id", WITH_REMIT)
def test_the_835_view_shows_the_parsed_claim_with_ids_codes_and_amounts(site: Path, scenario_id: str) -> None:
    claim = remit_claim(scenario_id)
    text = scenario_page(site, scenario_id).section("remit")
    for value in (claim.claim_id, claim.payer_claim_ref, claim.patient_id, claim.member_id, claim.status):
        assert value in text
    for amount in (claim.charge, claim.paid, claim.patient_responsibility):
        assert str(amount) in text
    for line in claim.lines:
        assert line.procedure_code in text
        for amount in (line.charge, line.allowed, line.paid):
            assert str(amount) in text
        for rarc in line.rarcs:
            assert rarc in text
    for adjustment in claim.all_adjustments():
        assert f"{adjustment.group}-{adjustment.carc}" in text
        assert str(adjustment.amount) in text
    for rarc in claim.claim_rarcs:
        assert rarc in text


def test_the_corpus_has_scenarios_with_and_without_an_835() -> None:
    assert WITH_REMIT and WITHOUT_REMIT  # both branches of the 835 view are exercised below


@pytest.mark.parametrize("scenario_id", WITHOUT_REMIT)
def test_a_rejected_claim_shows_its_277ca_and_says_that_no_835_exists(site: Path, scenario_id: str) -> None:
    ack = corpus.load_inputs(scenario_id)[0]
    text = scenario_page(site, scenario_id).section("remit")
    assert "No 835 exists" in text
    assert ack.status_category in text and ack.status_code in text
    assert " ".join(ack.message.split()) in text


@pytest.mark.parametrize("scenario_id", ALL_IDS)
def test_the_label_panel_shows_the_label_and_its_code_computed_dollars(site: Path, scenario_id: str) -> None:
    m = meta(scenario_id)
    label = m["label"]
    text = scenario_page(site, scenario_id).section("label")
    assert label["root_cause"] in text and label["route"] in text
    assert m["dollars_at_stake"] in text  # the string the generator wrote, not a re-formatted number
    assert " ".join(label["label_rationale"].split()) in text
    for evidence in label["evidence_expected"]:
        assert evidence in text
    if label["is_ambiguous"]:
        assert " ".join(label["ambiguity_note"].split()) in text


@pytest.mark.parametrize("split", corpus.SPLITS)
def test_the_baseline_panel_shows_the_baseline_s_own_answer(site: Path, split: str) -> None:
    for result in corpus.run_split(split):
        text = scenario_page(site, result.scenario_id).section("baseline")
        assert result.root_cause in text and result.route in text and result.reason in text


def test_the_baseline_panel_marks_right_and_wrong_as_the_scorer_does(site: Path) -> None:
    rows = [r for s in scoring_run.run() if s.system == "baseline" for r in s.per_scenario]
    assert {r.route_ok for r in rows} == {True, False}  # otherwise this test could not tell the two marks apart
    for row in rows:
        text = scenario_page(site, row.scenario_id).section("baseline")
        assert ("route: right" in text) == row.route_ok
        assert ("route: wrong" in text) != row.route_ok
        assert ("root cause: right" in text) == row.root_cause_ok


def test_the_index_shows_the_scorer_s_figures_for_the_baseline(site: Path) -> None:
    text = page(site / "index.html").section("scores")
    for scores in scoring_run.run():
        for ratio in (scores.root_cause_top1, scores.route_accuracy, scores.dollar_weighted_route_accuracy):
            assert f"{ratio.numerator}/{ratio.denominator}" in text


# ---------------------------------------------------------------- task 2: static, from replay data, no agent run yet


@pytest.mark.parametrize("scenario_id", ALL_IDS)
def test_with_no_agent_run_every_proposal_panel_says_so_plainly(site: Path, scenario_id: str) -> None:
    text = scenario_page(site, scenario_id).section("proposal")
    assert "No agent run exists yet" in text
    assert "tc-0" not in text  # no evidence is shown where there is no proposal


def test_with_no_agent_run_the_index_says_so_and_scores_no_agent(site: Path) -> None:
    index = page(site / "index.html")
    assert "No agent run exists yet" in index.section("status")
    assert "agent" not in {cell.strip() for cell in index.text.get("scores", [])}  # no agent column or row


def test_the_committed_viewer_is_a_fresh_build_with_no_agent_run(site: Path) -> None:
    """Pages publishes viewer/ as it is committed (no build step in the workflow), so it must equal a build."""
    assert viewer_build.load_agent_runs() == ()  # nothing is recorded yet; the committed pages show no proposal
    assert generated_files(COMMITTED) == generated_files(site)
    assert (COMMITTED / "index.html").is_file()  # the path the pages workflow publishes


def test_two_builds_are_byte_identical(site: Path, tmp_path: Path) -> None:
    viewer_build.build(tmp_path)
    assert generated_files(tmp_path) == generated_files(site)


def test_a_rebuild_removes_the_page_of_a_scenario_that_is_gone(tmp_path: Path) -> None:
    stale = tmp_path / "scenarios" / "S-999.html"
    stale.parent.mkdir()
    stale.write_text("stale")
    viewer_build.build(tmp_path)
    assert not stale.exists()


@pytest.mark.parametrize("which", ["site", "fixture_site"])
def test_the_pages_are_static_no_script_and_no_network_address(which: str, request: pytest.FixtureRequest) -> None:
    folder: Path = request.getfixturevalue(which)
    for name, text in generated_files(folder).items():
        if name.endswith(".css"):  # a stylesheet can fetch only through these two
            assert "@import" not in text and "url(" not in text, name
        if name.endswith(".html"):
            parsed = page(folder / name)
            assert not parsed.tags & {"script", "style", "iframe", "img", "object", "embed", "form", "video",
                                      "audio", "base"}, name  # fmt: skip
            assert not parsed.attributes & {"src", "srcset", "action", "style"}, name
            assert not {a for a in parsed.attributes if a.startswith("on")}, name
            for href in parsed.hrefs:  # every link is a file of the site or an anchor on the page
                assert ":" not in href and not href.startswith("/"), (name, href)
                target = href.split("#")[0]
                assert not target or (folder / name).parent.joinpath(target).resolve().is_file(), (name, href)


def test_the_build_makes_no_model_or_network_import() -> None:
    source = (COMMITTED / "build.py").read_text()
    for module in ("anthropic", "urllib", "http", "socket", "requests", "httpx", "subprocess"):
        assert not re.search(rf"^\s*(import|from)\s+{module}\b", source, re.MULTILINE), module


def test_amounts_are_never_floats_in_the_build() -> None:
    """Money is copied as Decimal or string; `float(` or a float literal in the build would be a computation."""
    source = (COMMITTED / "build.py").read_text()
    assert "float" not in source
    assert not re.search(r"(?<![\w.\"'])\d+\.\d+(?![\w.\"'])", source)


# ---------------------------------------------------------------- `make viewer` (decisions/gate-2b.md)


def viewer_recipe() -> list[list[str]]:
    """The commands of the Makefile's `viewer` target, in order, each split into words."""
    lines = [line for line in (ROOT / "Makefile").read_text().splitlines() if line.startswith("viewer:")]
    assert len(lines) == 1, lines
    recipe = lines[0].split(";", 1)[1]
    return [shlex.split(command) for command in recipe.split("&&")]


def test_make_viewer_builds_with_the_viewer_s_own_build_script_before_it_serves() -> None:
    build, serve = viewer_recipe()
    assert build[-2:] == ["-m", "viewer.build"]  # no --out and no --runs: the published folder, no fixture
    assert "http.server" in serve


def test_make_viewer_serves_the_folder_the_build_writes_on_this_machine_only() -> None:
    serve = viewer_recipe()[1]
    options = argparse.ArgumentParser()
    options.add_argument("port", type=int)
    options.add_argument("-d", "--directory", required=True)
    options.add_argument("-b", "--bind", required=True)
    parsed = options.parse_args(serve[serve.index("http.server") + 1 :])  # http.server's own option names
    assert (ROOT / parsed.directory).resolve() == viewer_build.VIEWER_DIR
    assert ipaddress.ip_address(parsed.bind).is_loopback  # a preview, not a listener on every interface


def test_make_viewer_does_not_need_the_agent_s_command_line() -> None:
    """`triage trace` is lane:agent (#33) and not built; the viewer is built from the corpus and the scorer."""
    for command in viewer_recipe():
        assert "triage" not in command


# ---------------------------------------------------------------- the proposal panel, on fixture runs


@pytest.mark.parametrize("scenario_id", DEV_IDS)
def test_a_run_s_proposal_is_shown_with_every_field_and_every_statement(fixture_site: Path, scenario_id: str) -> None:
    run = fixture_run(scenario_id)
    text = scenario_page(fixture_site, scenario_id).section("proposal")
    assert "No agent run exists yet" not in text
    proposal = run.proposal
    for value in (proposal.root_cause, proposal.route, proposal.confidence, proposal.rationale,
                  str(proposal.dollars_at_stake)):  # fmt: skip
        assert value in text
    for claim in proposal.claims:
        assert claim.statement in text and claim.tool_call_id in text


def test_each_statement_links_to_the_cited_tool_call_and_its_result(fixture_site: Path) -> None:
    sid = DEV_IDS[0]
    parsed = scenario_page(fixture_site, sid)
    text = parsed.section("proposal")
    for call in fixture_run(sid).trajectory:
        assert call.tool_call_id in parsed.ids  # an anchor a statement can point at
        assert call.tool in text
    assert "#tc-001" in parsed.hrefs and "#tc-002" in parsed.hrefs
    assert "#tc-003" not in parsed.hrefs  # called, never cited
    assert "output-one" in text and "fixture-error-text" in text


def test_a_statement_that_cites_a_call_outside_the_run_is_shown_as_such(tmp_path: Path) -> None:
    sid = DEV_IDS[0]
    claims = (ProposalClaim(statement="Cites a call that was never made.", tool_call_id="tc-009"),)
    viewer_build.build(tmp_path, runs=[fixture_run(sid, claims=claims)], system="fixture")
    parsed = scenario_page(tmp_path, sid)
    assert "#tc-009" not in parsed.hrefs  # no link to an anchor that does not exist
    assert "not in this run" in parsed.section("proposal")


@pytest.mark.parametrize("verdict, words", [(True, "grounding check: passed"), (False, "grounding check: failed"),
                                            (None, "grounding check: not reported")])  # fmt: skip
def test_the_grounding_verdict_is_shown_as_the_run_reports_it(tmp_path: Path, verdict: bool | None, words: str) -> None:
    sid = DEV_IDS[0]
    viewer_build.build(tmp_path, runs=[fixture_run(sid, grounding_passed=verdict)], system="fixture")
    assert words in scenario_page(tmp_path, sid).section("proposal")


def test_fixture_runs_are_never_presented_as_the_agent(fixture_site: Path) -> None:
    index = page(fixture_site / "index.html")
    assert "fixture" in index.section("status").lower()
    assert "not agent output" in index.section("status")
    assert "not agent output" in scenario_page(fixture_site, DEV_IDS[0]).section("proposal")


def test_a_scenario_without_a_run_still_says_so_when_other_scenarios_have_one(fixture_site: Path) -> None:
    for sid in corpus.scenario_ids("test"):
        assert "No run for this scenario" in scenario_page(fixture_site, sid).section("proposal")


def test_runs_are_scored_by_the_scorer_and_shown_beside_the_baseline(fixture_site: Path) -> None:
    text = page(fixture_site / "index.html").section("scores")
    dollars = sum((Decimal(meta(sid)["dollars_at_stake"]) for sid in DEV_IDS), Decimal(0))
    assert f"{dollars}/{dollars}" in text  # proposals that repeat the dev labels are right on every dev dollar
    assert "fixture" in text


def test_text_from_a_run_is_escaped_not_rendered(tmp_path: Path) -> None:
    sid = DEV_IDS[0]
    viewer_build.build(tmp_path, runs=[fixture_run(sid, rationale="<script>alert(1)</script> & more")],
                       system="fixture")  # fmt: skip
    raw = (tmp_path / "scenarios" / f"{sid}.html").read_text()
    assert "<script" not in raw
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in raw


def test_a_run_for_no_scenario_of_the_corpus_is_refused(tmp_path: Path) -> None:
    run = fixture_run(DEV_IDS[0])
    stray = AgentRun(proposal=run.proposal.model_copy(update={"scenario_id": "S-999"}), trajectory=run.trajectory)
    with pytest.raises(ValueError, match="S-999"):
        viewer_build.build(tmp_path, runs=[stray], system="fixture")


def test_two_runs_for_one_scenario_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=DEV_IDS[0]):
        viewer_build.build(tmp_path, runs=[fixture_run(DEV_IDS[0]), fixture_run(DEV_IDS[0])], system="fixture")


def test_the_command_line_refuses_to_write_fixture_runs_into_the_published_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runs = tmp_path / "runs.json"
    runs.write_text(json.dumps([fixture_run(DEV_IDS[0]).model_dump(mode="json")]))
    before = generated_files(COMMITTED)
    assert viewer_build.main(["--runs", str(runs)]) == 2
    assert viewer_build.main(["--runs", str(runs), "--out", str(COMMITTED)]) == 2
    assert "fixture" in capsys.readouterr().err
    assert generated_files(COMMITTED) == before


def test_the_command_line_builds_fixture_runs_into_another_folder(tmp_path: Path) -> None:
    runs = tmp_path / "runs.json"
    runs.write_text(json.dumps([fixture_run(DEV_IDS[0]).model_dump(mode="json")]))
    out = tmp_path / "site"
    assert viewer_build.main(["--runs", str(runs), "--out", str(out)]) == 0
    assert "not agent output" in scenario_page(out, DEV_IDS[0]).section("proposal")


# ---------------------------------------------------------------- no names (invariant 4)


def test_the_universe_has_names_to_look_for() -> None:
    names = universe_names()
    assert len(names) > 10 and all(len(name.split()) >= 1 and name.strip() for name in names)
    assert len(name_parts()) > len(names)  # full names and their words


def test_no_patient_or_provider_name_is_in_the_committed_viewer() -> None:
    assert (COMMITTED / "index.html").is_file()
    assert names_in_folder(COMMITTED) == {}


@pytest.mark.parametrize("which", ["site", "fixture_site"])
def test_no_patient_or_provider_name_is_in_a_fresh_build(which: str, request: pytest.FixtureRequest) -> None:
    assert names_in_folder(request.getfixturevalue(which)) == {}


@pytest.mark.parametrize("scenario_id", WITH_REMIT)
def test_the_name_check_fails_on_the_raw_835_the_view_is_built_from(scenario_id: str) -> None:
    """The check can fail: every generated 835 carries the patient's and the provider's name (NM1, N1)."""
    found = names_in((corpus.X12_DIR / scenario_id / "835.edi").read_text())
    assert len(found) >= 3  # the patient's given and family name, and the payee


def test_the_name_check_fails_on_a_site_with_one_raw_835_copied_in(site: Path, tmp_path: Path) -> None:
    leaky = tmp_path / "leaky"
    shutil.copytree(site, leaky)
    target = leaky / "scenarios" / f"{WITH_REMIT[0]}.html"
    target.write_text(target.read_text() + (corpus.X12_DIR / WITH_REMIT[0] / "835.edi").read_text())
    assert list(names_in_folder(leaky)) == [f"scenarios/{WITH_REMIT[0]}.html"]


@pytest.mark.parametrize("where", ["rationale", "statement", "tool output", "tool input"])
def test_the_build_refuses_a_run_that_carries_a_name_and_writes_nothing(tmp_path: Path, where: str) -> None:
    """Belt and braces: the tools return no names, but a page is never written with one whatever its source."""
    sid = DEV_IDS[0]
    name = universe_names()[-1]  # a patient
    call = ToolCallRecord(tool_call_id="tc-001", tool="get_remit_claim",
                          input={"q": name if where == "tool input" else "x"},
                          output={"patient": name if where == "tool output" else "PT-0001"})  # fmt: skip
    statement = f"{name} owes it." if where == "statement" else "Fixture statement."
    run = fixture_run(
        sid,
        rationale=f"The patient is {name}." if where == "rationale" else "Fixture rationale.",
        claims=(ProposalClaim(statement=statement, tool_call_id="tc-001"),),
        trajectory=(call,),
    )
    with pytest.raises(viewer_build.NameLeak) as raised:
        viewer_build.build(tmp_path, runs=[run], system="fixture")
    assert name not in str(raised.value)  # the error names the page, never the person
    assert site_files(tmp_path) == []
