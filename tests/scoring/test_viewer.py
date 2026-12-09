"""The replay viewer (issue #39): a static site built by `viewer/build.py` from the corpus, the baseline and the scorer.

What is pinned here is what the pages must show and must never show, not their wording or layout:
  scenario -> 835 view -> proposal with cited evidence -> label -> baseline, in that order, on every scenario page;
  the agent's replayed proposal with the tool calls it cites, its grounding verdict and whose proposal it is;
  no patient or provider name anywhere; no script and no network address; no key material;
  no patient birth date, sex or street address anywhere (issue #100): the display leaves them out of the tool
  results it shows, and the runs, recordings and tool outputs stay as they are;
  every amount equal to the string code already computed (meta.json, the parsed 835, the scorer);
  every score with its split and size beside it, and the results report one relative link away.
Expected values are read from the corpus, the scorer and the agent's replay at test time, so no label, amount,
score, prompt or model is typed in here.

Three builds are looked at: the agent's replayed runs (what is committed and published), no run at all, and
fixture runs built from the dev labels in memory and written only under pytest's temp folder (as the scorer's
tests do, decisions/36.md). No fixture is committed.
"""

from __future__ import annotations

import argparse
import copy
import html
import ipaddress
import json
import re
import shlex
import shutil
import socket
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

import pytest
import yaml

from scoring import report as scoring_report
from scoring import run as scoring_run
from scoring.metrics import Ratio, Scores
from triage import cli as triage_cli
from triage import schema
from triage.agent import grounding as agent_grounding
from triage.agent import loop as agent_loop
from triage.agent import output as agent_output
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

    def prose(self, name: str) -> str:
        """As `section`, but with no space added where an inline element starts or ends (`code`, then a comma)."""
        return " ".join("".join(self.text.get(name, [])).split())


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
        "source": None,
    }  # fmt: skip
    for key, value in changes.items():
        (run_fields if key in run_fields else fields)[key] = value
    return AgentRun(proposal=TriageProposal(**fields), **run_fields)


DEV_IDS = corpus.scenario_ids("dev")


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A fresh build with no agent run: the state before any recording existed."""
    out = tmp_path_factory.mktemp("viewer-empty")
    viewer_build.build(out)
    return out


def _no_network(*args: object, **kwargs: object) -> None:
    raise AssertionError("the viewer opened a network connection")


@pytest.fixture(scope="module")
def agent_runs() -> tuple[AgentRun, ...]:
    """The agent's runs as the viewer loads them, with no key in the environment and no way to connect."""
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("ANTHROPIC_API_KEY", raising=False)
        patch.setattr(socket.socket, "connect", _no_network)
        patch.setattr(socket, "create_connection", _no_network)
        return viewer_build.load_agent_runs()


@pytest.fixture(scope="module")
def agent_site(tmp_path_factory: pytest.TempPathFactory, agent_runs: tuple[AgentRun, ...]) -> Path:
    """A fresh build with the agent's replayed runs: what is committed and published."""
    out = tmp_path_factory.mktemp("viewer-agent")
    viewer_build.build(out, runs=agent_runs)
    return out


@pytest.fixture(scope="module")
def scorer_results() -> tuple[Scores, ...]:
    """The scorer's own figures for the baseline and the agent, as `make score` prints them."""
    return scoring_run.run(agent=scoring_run.load_agent_answers)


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


def test_the_committed_viewer_is_a_fresh_build_of_the_agent_s_replayed_runs(agent_site: Path) -> None:
    """Pages publishes viewer/ as it is committed (no build step in the workflow), so it must equal a build."""
    assert generated_files(COMMITTED) == generated_files(agent_site)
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


@pytest.mark.parametrize("which", ["site", "fixture_site", "agent_site"])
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


@pytest.mark.parametrize("which", ["site", "fixture_site", "agent_site"])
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


# ---------------------------------------------------------------- no patient birth date, sex or address (issue #100)

PATIENT_ROLES = ("patient", "subscriber")  # a patient is always the subscriber (docs/X12_SUBSET.md)
HIDDEN = ("birth_date", "sex", "address")
DETAILS = {"birth date", "sex", "street address"}
PRE = re.compile(r"<pre>(.*?)</pre>", re.DOTALL)


def patients() -> list[dict]:
    """The patients of data/universe/patients.yaml, read here and not through the viewer's own code."""
    return yaml.safe_load((corpus.UNIVERSE_DIR / "patients.yaml").read_text())["patients"]


def details_in(text: str) -> set[str]:
    """Which kinds of patient detail occur in `text` (a page or JSON), for any patient of the universe.

    A birth date as an ISO date or as the eight digits X12 writes; a street line as a whole phrase; a sex value
    where it follows the word `sex`, as a key or in a sentence (the value alone is one letter)."""
    shown = html.unescape(text)
    found: set[str] = set()
    for patient in patients():
        born = patient["birth_date"]
        if any(re.search(rf"(?<!\d){form}(?!\d)", shown) for form in (born.isoformat(), born.strftime("%Y%m%d"))):
            found.add("birth date")
        street = re.escape(patient["address"]["line1"])
        if re.search(rf"(?<![0-9A-Za-z]){street}(?![0-9A-Za-z])", shown, re.IGNORECASE):
            found.add("street address")
        if re.search(rf"\bsex\b[\"'\s:=]*{re.escape(patient['sex'])}\b", shown, re.IGNORECASE):
            found.add("sex")
    return found


def details_in_folder(folder: Path) -> dict[str, set[str]]:
    found = {p.relative_to(folder).as_posix(): details_in(p.read_text()) for p in site_files(folder)
             if p.suffix in (".html", ".css")}  # fmt: skip
    return {name: kinds for name, kinds in found.items() if kinds}


def patient_objects(value: object) -> list[dict]:
    """Every object in a JSON value that stands for a patient: a party whose role is the patient's."""
    if isinstance(value, dict):
        mine = [value] if value.get("role") in PATIENT_ROLES else []
        return mine + [found for inner in value.values() for found in patient_objects(inner)]
    if isinstance(value, list | tuple):
        return [found for inner in value for found in patient_objects(inner)]
    return []


def without_patient_details(value: object) -> object:
    """A tool result as the pages must show it: everything, less three fields of each patient object.

    Written here and not through the viewer's own code."""
    if isinstance(value, dict):
        hide = value.get("role") in PATIENT_ROLES
        return {k: without_patient_details(v) for k, v in value.items() if not (hide and k in HIDDEN)}
    if isinstance(value, list | tuple):
        return [without_patient_details(inner) for inner in value]
    return value


def shown_json(folder: Path, name: str) -> list[object]:
    """Every block of JSON a page shows (tool inputs and results), parsed back."""
    return [json.loads(html.unescape(block)) for block in PRE.findall((folder / name).read_text())]


def leaves(value: object, keys: tuple[str, ...], under: str = "") -> list[str]:
    """The string values held under any of `keys`, anywhere in a JSON value."""
    if isinstance(value, dict):
        return [found for key, inner in value.items() for found in leaves(inner, keys, key)]
    if isinstance(value, list | tuple):
        return [found for inner in value for found in leaves(inner, keys, under)]
    return [value] if isinstance(value, str) and under in keys else []


def patient_party(at: int = 0) -> dict:
    """One patient of the universe as a tool gives a party: ID and details, no name."""
    patient = patients()[at]
    return {"id": patient["id"], "role": "patient", "birth_date": patient["birth_date"].isoformat(),
            "sex": patient["sex"], "address": dict(patient["address"]), "npi_like": None, "synthetic": True}  # fmt: skip


def billing_party() -> dict:
    provider = yaml.safe_load((corpus.UNIVERSE_DIR / "providers.yaml").read_text())["billing_provider"]
    return {key: value for key, value in provider.items() if key != "name"}


def claim_like_run(scenario_id: str) -> AgentRun:
    """A fixture run whose one tool result holds a patient and a provider, as `get_claim` gives them."""
    output = {"claim_id": meta(scenario_id)["claim_id"], "patient": patient_party(),
              "billing_provider": billing_party(), "coverage": {"member_id": "FIXTUREMEMBER01"}}  # fmt: skip
    call = ToolCallRecord(tool_call_id="tc-001", tool="get_claim", input={"scenario_id": scenario_id}, output=output)
    return fixture_run(scenario_id, claims=(ProposalClaim(statement="Fixture statement.", tool_call_id="tc-001"),),
                       trajectory=(call,))  # fmt: skip


def test_the_universe_has_patient_details_to_look_for() -> None:
    people = patients()
    assert len(people) > 10
    for patient in people:
        assert patient["birth_date"].year > 1900  # a date, not a string: `details_in` formats it two ways
        assert patient["sex"].strip() and patient["address"]["line1"].strip()
    assert len({p["birth_date"] for p in people}) > 10 and len({p["address"]["line1"] for p in people}) > 10


def test_the_detail_check_fails_on_the_tool_results_the_pages_are_built_from(
    agent_site: Path, agent_runs: tuple[AgentRun, ...]
) -> None:
    """The check can fail, and the display is the only filter: after the build, the runs still hold all three."""
    assert agent_site.is_dir()  # the build has run
    outputs = [call.output for run in agent_runs for call in run.trajectory]
    assert set().union(*(details_in(json.dumps(output)) for output in outputs)) == DETAILS
    holders = [party for output in outputs for party in patient_objects(output)]
    for key in HIDDEN:  # a scenario may leave one out of its claim; each is held by some patient of some run
        assert any(party.get(key) for party in holders), key


def test_the_detail_check_finds_each_kind_in_a_sentence_and_in_x12() -> None:
    patient = patients()[0]
    born = patient["birth_date"]
    assert details_in(f"born {born.isoformat()}.") == {"birth date"}
    assert details_in(f"DMG*D8*{born.strftime('%Y%m%d')}*{patient['sex']}~") == {"birth date"}
    assert details_in(f"lives at {patient['address']['line1'].upper()}, somewhere") == {"street address"}
    assert details_in(html.escape(json.dumps({"sex": patient["sex"]}))) == {"sex"}
    assert details_in(f"sex: {patient['sex']}") == {"sex"}
    assert details_in("The claim was paid in full on 2026-11-20 for 110.00.") == set()


def test_no_patient_birth_date_sex_or_street_address_is_in_the_committed_viewer() -> None:
    assert (COMMITTED / "index.html").is_file()
    assert len(generated_files(COMMITTED)) > len(ALL_IDS)
    assert details_in_folder(COMMITTED) == {}


@pytest.mark.parametrize("which", ["site", "fixture_site", "agent_site"])
def test_no_patient_birth_date_sex_or_street_address_is_in_a_fresh_build(
    which: str, request: pytest.FixtureRequest
) -> None:
    assert details_in_folder(request.getfixturevalue(which)) == {}


@pytest.mark.parametrize("which", ["agent_site", "committed"])
def test_every_patient_a_page_shows_is_an_id_with_none_of_the_three_fields(
    which: str, request: pytest.FixtureRequest, agent_runs: tuple[AgentRun, ...]
) -> None:
    folder = COMMITTED if which == "committed" else request.getfixturevalue(which)
    seen = 0
    for run in agent_runs:
        name = f"scenarios/{run.proposal.scenario_id}.html"
        shown = [party for block in shown_json(folder, name) for party in patient_objects(block)]
        given = [party for call in run.trajectory for party in patient_objects([call.input, call.output])]
        assert [party["id"] for party in shown] == [party["id"] for party in given]  # none dropped, none added
        for party in shown:
            assert not set(HIDDEN) & set(party)
        seen += len(shown)
    assert seen > 0  # the pages do show patients, so the loop above looked at something


def test_the_ids_the_evidence_needs_stay_on_the_page(agent_site: Path, agent_runs: tuple[AgentRun, ...]) -> None:
    """Patient, member and provider IDs are what the coverage and duplicate evidence is read by; they stay."""
    kept = ("id", "patient_id", "member_id", "npi_like", "tax_id_like", "payer_id", "claim_id")
    members = 0
    for run in agent_runs:
        text = scenario_page(agent_site, run.proposal.scenario_id).section("proposal")
        for call in run.trajectory:
            for value in leaves(call.output, kept):
                assert value in text
            members += len(leaves(call.output, ("member_id",)))
    assert members > 0


def test_only_the_three_fields_of_a_patient_are_left_out_of_a_shown_result(tmp_path: Path) -> None:
    sid = DEV_IDS[0]
    run = claim_like_run(sid)
    before = copy.deepcopy(run.model_dump(mode="json"))
    viewer_build.build(tmp_path, runs=[run], system="fixture")
    assert run.model_dump(mode="json") == before  # the run is not changed: only what is displayed
    patient, provider = patient_party(), billing_party()
    (shown,) = [block for block in shown_json(tmp_path, f"scenarios/{sid}.html") if "patient" in block]
    assert shown["patient"] == {key: value for key, value in patient.items() if key not in HIDDEN}
    assert shown["billing_provider"] == provider and provider["address"]["line1"]  # a provider's address stays
    assert shown["coverage"] == {"member_id": "FIXTUREMEMBER01"}
    assert shown == without_patient_details(run.trajectory[0].output)
    assert details_in_folder(tmp_path) == {}


def test_a_result_with_fields_left_out_says_so_and_a_result_shown_whole_does_not(
    tmp_path: Path, fixture_site: Path
) -> None:
    sid = DEV_IDS[0]
    viewer_build.build(tmp_path, runs=[claim_like_run(sid)], system="fixture")
    text = scenario_page(tmp_path, sid).section("proposal")
    assert "Not shown" in text and "birth date" in text and "address" in text
    assert "Not shown" not in scenario_page(fixture_site, sid).section("proposal")  # no patient in those results


@pytest.mark.parametrize("what", ["birth date", "street address"])
@pytest.mark.parametrize("where", ["rationale", "statement", "tool output", "tool input"])
def test_the_build_refuses_a_run_that_carries_a_patient_detail_outside_a_patient_object(
    tmp_path: Path, where: str, what: str
) -> None:
    """Belt and braces, as for names: a page is never written with one, whatever its source."""
    sid = DEV_IDS[0]
    patient = patients()[-1]
    detail = patient["birth_date"].isoformat() if what == "birth date" else patient["address"]["line1"]
    call = ToolCallRecord(tool_call_id="tc-001", tool="get_remit_claim",
                          input={"q": detail if where == "tool input" else "x"},
                          output={"note": detail if where == "tool output" else "none"})  # fmt: skip
    statement = f"The record says {detail}." if where == "statement" else "Fixture statement."
    run = fixture_run(
        sid,
        rationale=f"The record says {detail}." if where == "rationale" else "Fixture rationale.",
        claims=(ProposalClaim(statement=statement, tool_call_id="tc-001"),),
        trajectory=(call,),
    )
    with pytest.raises(viewer_build.PatientDetailLeak) as raised:
        viewer_build.build(tmp_path, runs=[run], system="fixture")
    assert detail not in str(raised.value) and f"{sid}.html" in str(raised.value)  # the page, never the detail
    assert site_files(tmp_path) == []


def test_the_build_refuses_a_sex_value_shown_outside_a_patient_object(tmp_path: Path) -> None:
    sid = DEV_IDS[0]
    call = ToolCallRecord(tool_call_id="tc-001", tool="get_remit_claim", input={"scenario_id": sid},
                          output={"subject": {"sex": patients()[0]["sex"]}})  # fmt: skip
    run = fixture_run(sid, claims=(ProposalClaim(statement="Fixture statement.", tool_call_id="tc-001"),),
                      trajectory=(call,))  # fmt: skip
    with pytest.raises(viewer_build.PatientDetailLeak):
        viewer_build.build(tmp_path, runs=[run], system="fixture")
    assert site_files(tmp_path) == []


# ---------------------------------------------------------------- the agent's replayed runs (what is published)

RULE =re.compile(r"\|(-+\|)+")  # the line under a markdown table's header
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def figures(ratio: Ratio | None) -> str:
    assert ratio is not None
    return f"{ratio.numerator}/{ratio.denominator}"


def run_for(runs: tuple[AgentRun, ...], scenario_id: str) -> AgentRun:
    return next(run for run in runs if run.proposal.scenario_id == scenario_id)


def test_the_viewer_loads_one_run_per_scenario_for_the_agent_s_default_prompt(agent_runs: tuple[AgentRun, ...]) -> None:
    assert sorted(run.proposal.scenario_id for run in agent_runs) == sorted(ALL_IDS)


def test_each_loaded_run_is_what_the_agent_lane_s_entry_points_replay(agent_runs: tuple[AgentRun, ...]) -> None:
    """Proposal and verdict from `replay_grounded`, source and call count from `replay_run_facts`."""
    prompt = scoring_run.agent_prompt_id()
    for run in agent_runs:
        sid = run.proposal.scenario_id
        proposal, grounded = agent_grounding.replay_grounded(sid, prompt)
        facts = agent_output.replay_run_facts(sid, prompt)
        assert run.proposal == proposal
        assert run.grounding_passed is grounded
        assert run.source == facts["source"]
        assert len(run.trajectory) == facts["tool_calls"] > 0
        made = {call.tool_call_id for call in run.trajectory}
        assert {claim.tool_call_id for claim in proposal.claims} <= made  # the cited evidence is all there to show


def test_the_viewer_scores_the_agent_exactly_as_the_scorer_does(agent_runs: tuple[AgentRun, ...]) -> None:
    mine = {answer.scenario_id: answer for answer in (run.answer() for run in agent_runs)}
    theirs = [answer for split in corpus.SPLITS for answer in scoring_run.load_agent_answers(split)]
    assert len(theirs) == len(mine)
    for answer in theirs:
        assert mine[answer.scenario_id] == answer


@pytest.mark.parametrize("scenario_id", ALL_IDS)
def test_an_agent_page_shows_the_proposal_and_the_result_of_every_call_of_its_run(
    agent_site: Path, agent_runs: tuple[AgentRun, ...], scenario_id: str
) -> None:
    run = run_for(agent_runs, scenario_id)
    parsed = scenario_page(agent_site, scenario_id)
    text = parsed.section("proposal")
    proposal = run.proposal
    for value in (proposal.root_cause, proposal.route, proposal.confidence, str(proposal.dollars_at_stake),
                  " ".join(proposal.rationale.split())):  # fmt: skip
        assert value in text
    tools = {call.tool_call_id: call.tool for call in run.trajectory}
    for claim in proposal.claims:
        assert " ".join(claim.statement.split()) in text
        assert f"#{claim.tool_call_id}" in parsed.hrefs  # the statement links to its evidence
        assert claim.tool_call_id in parsed.ids  # and the evidence is on the page
        assert tools[claim.tool_call_id] in text
    for call in run.trajectory:  # cited or not, with its result as the tool gave it, less the hidden fields (#100)
        shown = without_patient_details(call.output)
        assert " ".join(json.dumps(shown, indent=2, sort_keys=True, ensure_ascii=False).split()) in text
    assert "No agent run exists yet" not in text and "not agent output" not in text


@pytest.mark.parametrize("scenario_id", ALL_IDS)
def test_an_agent_page_shows_the_grounding_verdict_and_whose_proposal_it_is(
    agent_site: Path, agent_runs: tuple[AgentRun, ...], scenario_id: str
) -> None:
    run = run_for(agent_runs, scenario_id)
    text = scenario_page(agent_site, scenario_id).section("proposal")
    assert ("grounding check: passed" in text) == (run.grounding_passed is True)
    assert ("grounding check: failed" in text) == (run.grounding_passed is False)
    assert ("NOT A MODEL PROPOSAL" in text) == (run.source == "fallback")
    assert ("the model's own proposal" in text) == (run.source == "model")


@pytest.mark.parametrize("scenario_id", ALL_IDS)
def test_an_agent_page_still_shows_the_label_and_the_baseline_beside_the_proposal(
    agent_site: Path, site: Path, scenario_id: str
) -> None:
    """The four other panels do not depend on the agent: they read the same with and without its runs."""
    with_agent, without = scenario_page(agent_site, scenario_id), scenario_page(site, scenario_id)
    assert [i for i in with_agent.ids if i in SECTIONS] == list(SECTIONS)
    for panel in ("scenario", "remit", "label", "baseline"):
        assert with_agent.section(panel) == without.section(panel) != ""


def test_a_fallback_is_marked_as_not_a_model_proposal_on_its_page_and_on_the_index(tmp_path: Path) -> None:
    """No recorded run is a fallback today, so the mark is pinned on fixture runs: one of each source."""
    fallback, model = DEV_IDS[0], DEV_IDS[1]
    runs = [fixture_run(fallback, source="fallback"), fixture_run(model, source="model")]
    viewer_build.build(tmp_path, runs=runs, system="fixture")
    assert "NOT A MODEL PROPOSAL" in scenario_page(tmp_path, fallback).section("proposal")
    assert "NOT A MODEL PROPOSAL" not in scenario_page(tmp_path, model).section("proposal")
    rows = (tmp_path / "index.html").read_text().split("<tr>")
    assert ["NOT A MODEL PROPOSAL" in row for row in rows if f"scenarios/{fallback}.html" in row] == [True]
    assert ["NOT A MODEL PROPOSAL" in row for row in rows if f"scenarios/{model}.html" in row] == [False]
    fallbacks = [row for row in rows if row.startswith("<td>Fallbacks")]
    assert len(fallbacks) == 1 and f"1 of {len(DEV_IDS)}" in fallbacks[0]


def test_a_run_whose_source_is_not_reported_says_so(fixture_site: Path) -> None:
    text = scenario_page(fixture_site, DEV_IDS[0]).section("proposal")
    assert "NOT A MODEL PROPOSAL" not in text and "the model's own proposal" not in text
    assert "source not reported" in text


def test_the_index_says_which_prompt_and_model_the_runs_are_and_that_they_are_replayed(agent_site: Path) -> None:
    status = page(agent_site / "index.html").section("status")
    assert scoring_run.agent_prompt_id() in status and scoring_run.agent_model() in status
    assert "replay" in status.lower()
    assert f"{len(ALL_IDS)} of {len(ALL_IDS)}" in status
    assert "No agent run exists yet" not in status


def test_the_index_score_table_has_the_scorer_s_agent_and_baseline_figures(
    agent_site: Path, scorer_results: tuple[Scores, ...]
) -> None:
    text = page(agent_site / "index.html").section("scores")
    assert {s.system for s in scorer_results} == {"baseline", "agent"}
    for scores in scorer_results:
        for ratio in (scores.root_cause_top1, scores.route_accuracy, scores.dollar_weighted_route_accuracy,
                      scores.abstention_precision, scores.abstention_recall):  # fmt: skip
            assert figures(ratio) in text
        if scores.system == "agent":
            assert figures(scores.grounding_pass_rate) in text
            assert figures(scores.tool_calls_per_scenario) in text
            assert f"{scores.fallbacks} of {scores.scenarios}" in text
    assert "not a billed amount" in text  # the cost is an estimate and says so


@pytest.mark.parametrize("which", ["site", "fixture_site", "agent_site"])
def test_every_score_column_names_its_system_split_and_size(which: str, request: pytest.FixtureRequest) -> None:
    """SPEC §12: results are reported with the corpus size and split stated next to them."""
    index = (request.getfixturevalue(which) / "index.html").read_text()
    scores = index[index.index('<section id="scores">') :].split("</section>")[0]
    headers = re.findall(r"<th>(.*?)</th>", scores)
    sizes = {split: len(corpus.scenario_ids(split)) for split in corpus.SPLITS}
    assert len(headers) > 1
    for header in headers[1:]:  # every column but the metric's name
        assert any(f"{split}, n={size}" in header for split, size in sizes.items()), header
    for split, size in sizes.items():
        assert any(f"baseline: {split}, n={size}" in header for header in headers)


def margin_ids(results: tuple[Scores, ...]) -> list[str]:
    """Test scenarios whose route the agent has right and the baseline wrong, from the scorer's own rows."""
    by = {(s.system, s.split): {r.scenario_id: r for r in s.per_scenario} for s in results}
    agent, baseline = by["agent", "test"], by["baseline", "test"]
    return sorted(sid for sid in agent if agent[sid].route_ok and not baseline[sid].route_ok)


def test_where_the_agent_is_set_against_the_baseline_the_index_says_why_and_by_how_little(
    agent_site: Path, scorer_results: tuple[Scores, ...]
) -> None:
    """Gate 2b condition: wherever gate 4 or "beats baseline" is shown, say why the baseline is perfect on root
    cause, and how small the margin is. The wording is the report's; the scenarios are worked out here."""
    text = page(agent_site / "index.html").prose("gate4")
    assert "perfect on root cause" in text and "by construction" in text and "mapping.yaml" in text
    ids = margin_ids(scorer_results)
    assert ids  # otherwise there is no margin to state
    assert f"is {len(ids)} route" in text
    for sid in ids:
        assert sid in text
    assert f"test, n={len(corpus.scenario_ids('test'))}" in text
    by = {(s.system, s.split): s for s in scorer_results}
    gained = sum((r.dollars_at_stake for r in by["agent", "test"].per_scenario if r.scenario_id in ids), Decimal(0))
    assert f"{gained}/{by['agent', 'test'].dollar_weighted_route_accuracy.denominator}" in text


def test_the_gate_statement_on_the_index_is_the_report_s_own_wording(agent_site: Path) -> None:
    report = json.loads((ROOT / "results" / "report.json").read_text())
    statement = plain(scoring_report.gate4_statement(report))
    assert statement in page(agent_site / "index.html").prose("gate4")
    assert statement in plain("\n".join(report_lines()))


def test_the_index_links_the_results_report_inside_the_published_folder(agent_site: Path) -> None:
    """pages.yml publishes viewer/ only, so the report has to be a page of the site to be reachable from it."""
    assert "report.html" in page(agent_site / "index.html").hrefs
    assert (agent_site / "report.html").is_file()
    assert "index.html" in page(agent_site / "report.html").hrefs  # and a way back


def report_lines() -> list[str]:
    return [line for line in (ROOT / "results" / "report.md").read_text().splitlines() if line.strip()]


def plain(markdown: str) -> str:
    """Report text as a reader sees it: no backticks, no bold marks, single spaces."""
    return " ".join(markdown.replace("`", "").replace("**", "").split())


def test_the_report_page_is_the_committed_results_report_and_nothing_else(agent_site: Path) -> None:
    """Every heading, paragraph, list item and table cell of results/report.md, in order, and no figure added."""
    text = page(agent_site / "report.html").prose("report")
    at = 0
    for line in report_lines():
        if RULE.fullmatch(line):
            continue
        pieces = line.strip("|").split("|") if line.startswith("|") else [line.lstrip("#").removeprefix("- ")]
        for piece in filter(None, map(plain, pieces)):
            found = text.find(piece, at)
            assert found >= 0, piece
            at = found
    rows = [line for line in report_lines() if line.startswith("|") and not RULE.fullmatch(line)]
    assert (agent_site / "report.html").read_text().count("<tr>") == len(rows) > 0
    assert set(NUMBER.findall(text)) <= set(NUMBER.findall(plain("\n".join(report_lines()))))


def test_the_report_page_keeps_the_split_and_size_beside_its_figures(agent_site: Path) -> None:
    """The report is checked line by line by tests/scoring/test_report.py; here: the tags survive the rendering."""
    text = page(agent_site / "report.html").prose("report")
    for split in corpus.SPLITS:
        tag = f"{split}, n={len(corpus.scenario_ids(split))}"
        assert text.count(tag) == plain("\n".join(report_lines())).count(tag) > 0


@pytest.mark.parametrize("which", ["site", "fixture_site"])
def test_without_the_agent_s_runs_no_page_sets_anything_beside_the_agent_s_report(
    which: str, request: pytest.FixtureRequest
) -> None:
    """Fixture figures, or none, never sit beside the agent's results."""
    folder: Path = request.getfixturevalue(which)
    index = page(folder / "index.html")
    assert "report.html" not in index.hrefs and "gate4" not in index.ids
    assert not (folder / "report.html").exists()


def test_the_build_refuses_a_report_that_is_not_about_the_runs_it_shows(
    tmp_path: Path, agent_runs: tuple[AgentRun, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stale report beside fresh scores would be two sets of figures on one site."""
    stale = json.loads((ROOT / "results" / "report.json").read_text())
    stale["scores"][0]["scenarios"] += 1
    other = tmp_path / "report.json"
    other.write_text(json.dumps(stale))
    monkeypatch.setattr(viewer_build, "REPORT_JSON", other)
    with pytest.raises(viewer_build.StaleReport):
        viewer_build.build(tmp_path / "out", runs=agent_runs)
    assert site_files(tmp_path / "out") == []


def test_the_build_refuses_a_report_that_carries_a_name_and_writes_nothing(
    tmp_path: Path, agent_runs: tuple[AgentRun, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    name = universe_names()[-1]
    leaky = tmp_path / "report.md"
    leaky.write_text((ROOT / "results" / "report.md").read_text() + f"\nThe patient is {name}.\n")
    monkeypatch.setattr(viewer_build, "REPORT_MD", leaky)
    with pytest.raises(viewer_build.NameLeak) as raised:
        viewer_build.build(tmp_path / "out", runs=agent_runs)
    assert "report.html" in str(raised.value) and name not in str(raised.value)
    assert site_files(tmp_path / "out") == []


def test_the_name_check_reads_what_the_agent_pages_show(agent_site: Path, agent_runs: tuple[AgentRun, ...]) -> None:
    """The check can fail on the new content: a name in place of one shown statement is found."""
    run = agent_runs[0]
    raw = (agent_site / "scenarios" / f"{run.proposal.scenario_id}.html").read_text()
    leaky = raw.replace(viewer_build.esc(run.proposal.claims[0].statement), universe_names()[-1])
    assert leaky != raw and names_in(leaky) and not names_in(raw)


# ---------------------------------------------------------------- fail closed: no page for a run that cannot be read


def prompt_without_every_recording() -> str:
    """A prompt of this tree whose recordings do not cover the corpus, found here and not named."""
    for prompt in sorted(path.stem for path in (ROOT / "prompts").glob("*.md")):
        recorded = {path.stem for path in (ROOT / "recordings" / prompt).glob("S-*.json")}
        if recorded and not set(ALL_IDS) <= recorded:
            return prompt
    raise AssertionError("every prompt has a recording for every scenario; this test needs one that does not")


def test_a_scenario_with_no_recording_stops_the_build_and_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invariant 5: a missing recording is a failure, never a page that says "no run" or a page left out."""
    prompt = prompt_without_every_recording()
    missing = [sid for sid in ALL_IDS if not (ROOT / "recordings" / prompt / f"{sid}.json").exists()]
    monkeypatch.setattr(scoring_run, "agent_prompt_id", lambda: prompt)
    out = tmp_path / "out"
    with pytest.raises(agent_loop.MissingRecording) as raised:
        viewer_build.main(["--out", str(out)])
    assert any(sid in str(raised.value) for sid in missing)
    assert site_files(out) == []


def _other_proposal(trace: dict) -> dict:
    return trace | {"proposal": trace["proposal"] | {"rationale": "Another answer."}}


def _one_call_fewer(trace: dict) -> dict:
    return trace | {"tool_calls": trace["tool_calls"][:-1]}


TAMPERINGS = {
    "another proposal": _other_proposal,
    "another source": lambda trace: trace | {"origin": "fallback" if trace["origin"] == "model" else "model"},
    "a plain run": lambda trace: trace | {"origin": "plain_run"},
    "a call fewer": _one_call_fewer,
    "another model": lambda trace: trace | {"model": trace["model"] + "-other"},
}


@pytest.mark.parametrize("what", sorted(TAMPERINGS))
def test_a_trace_that_disagrees_with_the_entry_points_stops_the_build_and_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    """The evidence shown must belong to the answer shown: proposal, source, call count and model all agree."""
    real = viewer_build._traced
    monkeypatch.setattr(viewer_build, "_traced", lambda sid, prompt: TAMPERINGS[what](dict(real(sid, prompt))))
    out = tmp_path / "out"
    with pytest.raises(viewer_build.ReplayDisagrees) as raised:
        viewer_build.main(["--out", str(out)])
    assert re.search(r"S-\d{3}", str(raised.value))  # it names the scenario
    assert site_files(out) == []


def test_an_untouched_trace_agrees_so_the_disagreement_tests_fail_for_their_tampering_only(
    agent_runs: tuple[AgentRun, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = viewer_build._traced
    monkeypatch.setattr(viewer_build, "_traced", lambda sid, prompt: dict(real(sid, prompt)))
    assert viewer_build.load_agent_runs() == agent_runs


def test_a_trace_command_that_fails_stops_the_build_and_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(triage_cli, "main", lambda argv=None: 1)
    out = tmp_path / "out"
    with pytest.raises(viewer_build.ReplayDisagrees):
        viewer_build.main(["--out", str(out)])
    assert site_files(out) == []


def test_in_live_mode_with_no_key_the_build_still_replays_and_calls_nothing(
    tmp_path: Path, agent_site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invariant 5: the viewer has no live path. TRIAGE_MODE=live changes nothing; no key, no connection."""
    monkeypatch.setenv("TRIAGE_MODE", "live")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(socket.socket, "connect", _no_network)
    monkeypatch.setattr(socket, "create_connection", _no_network)
    assert agent_loop.mode() == "live"  # the agent's loop does see the setting
    with pytest.raises(AssertionError, match="network"):
        socket.create_connection(("127.0.0.1", 9))  # and a connection attempt would be caught
    out = tmp_path / "out"
    assert viewer_build.main(["--out", str(out)]) == 0
    assert generated_files(out) == generated_files(agent_site)


@pytest.mark.parametrize("which", ["agent_site", "committed"])
def test_no_key_material_is_in_the_pages(which: str, request: pytest.FixtureRequest) -> None:
    folder = COMMITTED if which == "committed" else request.getfixturevalue(which)
    marker = "sk-" + "ant"  # how a key starts; in two parts so that this file never matches a search for it
    files = generated_files(folder)
    assert len(files) > len(ALL_IDS)
    assert not [name for name, text in files.items() if marker in text or "api_key" in text.lower()]
