"""E3.8 (#87): the generator writes the canonical Claim as data/x12/<id>/claim.json, the source for `get_claim` and
`find_prior_claims`. These tests pin outcomes: the file is the claim the 837P was rendered from, it adds nothing else
to the corpus (meta.json included, byte for byte), and it carries no label."""

import json
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from data.generator import build
from triage.schema import Claim

ROOT = Path(__file__).resolve().parents[2]
COMMITTED = ROOT / "data" / "x12"
ALL = sorted(p.name for p in COMMITTED.glob("S-*") if p.is_dir())
BASE = "8776ebe"  # main before #87: the corpus without claim.json
LABEL_KEYS = {"label", "root_cause", "route", "dollars_at_stake", "is_denial", "split", "narrative", "scenario_id"}


@pytest.fixture(scope="module")
def corpus() -> dict[str, build.ScenarioOutput]:
    return build.build_corpus()


def _segments(text: str) -> list[list[str]]:
    return [seg.strip().split("*") for seg in text.replace("\n", "").split("~") if seg.strip()]


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def test_there_are_forty_scenarios() -> None:
    assert len(ALL) == 40


@pytest.mark.parametrize("sid", ALL)
def test_claim_json_is_the_exact_claim_in_the_committed_folder(sid: str, corpus: dict) -> None:
    text = (COMMITTED / sid / "claim.json").read_text()
    assert text == json.dumps(corpus[sid].claim.model_dump(mode="json"), indent=2) + "\n"
    assert Claim.model_validate_json(text) == corpus[sid].claim


@pytest.mark.parametrize("sid", ALL)
def test_claim_json_carries_no_label_field(sid: str) -> None:
    data = json.loads((COMMITTED / sid / "claim.json").read_text())
    assert LABEL_KEYS.isdisjoint(data)
    assert data["synthetic"] is True


@pytest.mark.parametrize("sid", ALL)
def test_claim_json_agrees_with_its_837p(sid: str) -> None:
    claim = Claim.model_validate_json((COMMITTED / sid / "claim.json").read_text())
    segs = _segments((COMMITTED / sid / "837p.edi").read_text())
    clm = next(s for s in segs if s[0] == "CLM")
    assert clm[1] == claim.claim_id
    assert Decimal(clm[2]) == claim.total_charge
    sv1 = [s for s in segs if s[0] == "SV1"]
    dates = [s[3] for s in segs if s[0] == "DTP" and s[1] == "472"]
    assert len(sv1) == len(dates) == len(claim.lines)
    for seg, date_, line in zip(sv1, dates, claim.lines, strict=True):
        assert seg[1].split(":")[1] == line.procedure_code
        assert Decimal(seg[2]) == line.charge
        assert Decimal(seg[4]) == line.units
        assert date_ == line.service_date.strftime("%Y%m%d")


def test_the_generator_writes_claim_json_for_every_scenario(corpus: dict) -> None:
    assert sorted(corpus) == ALL
    for sid, out in corpus.items():
        assert "claim.json" in out.files, sid


def test_only_claim_json_is_new_every_other_generated_file_is_byte_identical(corpus: dict, tmp_path: Path) -> None:
    """A fresh build against the corpus as it was on main before #87 (BASE, an ancestor of main for good): the same
    names plus 40 claim.json files, and the same bytes in every file that existed. Skipped where history is shallow."""
    base = BASE
    if subprocess.run(["git", "cat-file", "-e", f"{base}^{{commit}}"], cwd=ROOT, capture_output=True, check=False).returncode:
        pytest.skip("the pre-#87 commit is not in this checkout (shallow clone)")
    listed = _git("ls-tree", "-r", "--name-only", base, "data/x12/").decode().split()
    old = [p for p in listed if p.rsplit("/", 1)[-1] != "README.md"]
    assert len(old) >= 40 * 4
    build.write_corpus(corpus, tmp_path)
    fresh = {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()}
    assert fresh - {n.removeprefix("data/x12/") for n in old} == {f"{s}/claim.json" for s in ALL}
    for name in old:
        assert (tmp_path / name.removeprefix("data/x12/")).read_bytes() == _git("show", f"{base}:{name}"), name
