"""Oracle conformance over the WHOLE generated corpus (docs/X12_SUBSET.md §5, SPEC §11 hard gate 6).

Every 837P and every 835 under data/x12/ is parsed by the pinned x12sdk and compared on the §5 key values with the
canonical object the generator built it from (and, for the 835, with our own parser's reading). The comparison
helpers are the ones tests/x12/test_oracle.py uses for the fixtures, so both suites reduce the two sides to the same
plain dictionary. 277CA files are never given to the oracle (no X214 support, SPEC §4).

A disagreement is never fixed here, in a scenario, a label or a renderer: stop and report both outputs
(CLAUDE.md invariant 7). Never commit a file x12sdk generated; it is used only to parse our files.
"""

import sys
from importlib.metadata import version
from pathlib import Path

import pytest

from data.generator import build
from data.generator import universe as uni
from triage.x12.parse_835 import parse_835

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "x12"))  # the fixture oracle suite is a plain module there
import test_oracle as fixture_oracle

pytestmark = pytest.mark.oracle

COMMITTED = ROOT / "data" / "x12"
SCENARIOS = sorted(p.name for p in COMMITTED.iterdir() if p.is_dir())


@pytest.fixture(scope="module")
def corpus() -> dict[str, build.ScenarioOutput]:
    return build.build_corpus()


@pytest.fixture(scope="module")
def universe() -> uni.Universe:
    return uni.load_universe()


def test_the_oracle_is_the_pinned_version() -> None:
    assert version("x12sdk") == "3.2.0"


def test_the_corpus_has_all_forty_scenarios_each_with_an_837p() -> None:
    assert len(SCENARIOS) == 40
    assert all((COMMITTED / s / "837p.edi").exists() for s in SCENARIOS)


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_oracle_agrees_with_the_canonical_claim_on_the_generated_837p(scenario_id: str, corpus: dict) -> None:
    text = (COMMITTED / scenario_id / "837p.edi").read_text()
    st = fixture_oracle._oracle(text)["header"]["st_segment"]
    assert st["transaction_set_identifier_code"] == "837"
    assert fixture_oracle.oracle_837p_key_values(text) == fixture_oracle.canonical_837p_key_values(
        corpus[scenario_id].claim
    )


def _with_835(corpus: dict) -> list[str]:
    return sorted(s for s, out in corpus.items() if out.remit is not None)


def test_every_scenario_that_was_adjudicated_has_an_835_on_disk(corpus: dict) -> None:
    assert _with_835(corpus) == [s for s in SCENARIOS if (COMMITTED / s / "835.edi").exists()]


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_oracle_agrees_with_the_canonical_remit_on_the_generated_835(scenario_id: str, corpus: dict) -> None:
    remit = corpus[scenario_id].remit
    path = COMMITTED / scenario_id / "835.edi"
    if remit is None:
        assert not path.exists()  # rejected at the front end: nothing was adjudicated, so no remit
        return
    text = path.read_text()
    st = fixture_oracle._oracle(text)["header"]["st_segment"]
    assert st["transaction_set_identifier_code"] == "835"
    oracle = fixture_oracle._any_adjustment_order(fixture_oracle.oracle_835_key_values(text))
    assert oracle == fixture_oracle._any_adjustment_order(fixture_oracle.canonical_835_key_values(remit))


@pytest.mark.parametrize("scenario_id", [s for s in SCENARIOS if (COMMITTED / s / "835.edi").exists()])
def test_oracle_and_our_parser_read_the_same_key_values_from_the_generated_835(
    scenario_id: str, universe: uni.Universe
) -> None:
    """Both read the same file, so here the adjustments must agree in order too."""
    text = (COMMITTED / scenario_id / "835.edi").read_text()
    ours = parse_835(text, patient_ids=universe.patient_ids_by_member(), payee_ids=universe.payee_ids())
    assert fixture_oracle.oracle_835_key_values(text) == fixture_oracle.canonical_835_key_values(ours)
