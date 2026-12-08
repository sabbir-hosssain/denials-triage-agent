"""Labels card (E3.5): the card's coverage table must match the scenario specs, and the required honesty sections
must be present. Tests pin outcomes (counts derived from the specs), not prose wording beyond key claims."""

import json
import re
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CARD = (ROOT / "data" / "labels_card.md").read_text()
SPECS = [yaml.safe_load(p.read_text()) for p in sorted((ROOT / "data" / "scenarios").glob("S-*.yaml"))]


def _table() -> dict[str, tuple[int, int, int]]:
    m = re.search(r"<!-- coverage:start -->(.*?)<!-- coverage:end -->", CARD, re.DOTALL)
    assert m, "coverage table markers missing"
    rows = {}
    for line in m.group(1).splitlines():
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[1].isdigit():
            rows[cells[0]] = (int(cells[1]), int(cells[2]), int(cells[3]))
    return rows


def test_coverage_table_matches_specs() -> None:
    counts = Counter((s["label"]["root_cause"], s["split"]) for s in SPECS)
    classes = {c for c, _ in counts}
    expected = {c: (counts[(c, "dev")], counts[(c, "test")], counts[(c, "dev")] + counts[(c, "test")]) for c in classes}
    rows = _table()
    total = rows.pop("Total")
    assert rows == expected
    assert total == tuple(sum(v[i] for v in expected.values()) for i in range(3))
    assert total[2] == len(SPECS)


def test_card_states_required_sections() -> None:
    low = CARD.lower()
    assert "synthetic: true" in low
    assert "non-biller" in low and "ai help" in low
    assert "not a biller's or a coder's judgement" in low
    assert "## known limits" in low
    assert "## how the labels were written" in low


def test_card_ambiguous_numbers_match_specs() -> None:
    amb = Counter(s["split"] for s in SPECS if s["label"]["is_ambiguous"])
    n = sum(amb.values())
    pct = f"{100 * n / len(SPECS):.1f}"
    assert f"- {n} scenarios are ambiguous ({pct}%)" in CARD
    assert f"Ambiguous scenarios: {amb['dev']} in dev, {amb['test']} in test." in CARD
    assert f"{len(SPECS)} scenarios" in CARD


def _emitted() -> tuple[set[tuple[str, str]], set[tuple[str, str, str]]]:
    """Every (group, carc) and (group, carc, rarc) found in an `emit*` block of any payer rule."""
    pairs: set[tuple[str, str]] = set()
    triples: set[tuple[str, str, str]] = set()

    def walk(o: object) -> None:
        if isinstance(o, dict):
            if "group" in o and "carc" in o and "primary" not in o:
                pairs.add((o["group"], str(o["carc"])))
                triples.update((o["group"], str(o["carc"]), r) for r in o.get("rarcs", []))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for f in sorted((ROOT / "data" / "universe" / "payers").glob("*.yaml")):
        walk(yaml.safe_load(f.read_text()))
    return pairs, triples


def _mapping_rows() -> list[dict]:
    return yaml.safe_load((ROOT / "data" / "codes" / "mapping.yaml").read_text())["rows"]


def _label(r: dict) -> str:
    base = f"{r['group']}-{r['carc']}"
    return f"{base} ({r['rarc']})" if "rarc" in r else base


def _unemittable() -> list[dict]:
    pairs, triples = _emitted()
    return [
        r for r in _mapping_rows()
        if ((r["group"], str(r["carc"]), r["rarc"]) not in triples if "rarc" in r else (r["group"], str(r["carc"])) not in pairs)
    ]


def test_card_lists_every_unemittable_mapping_row() -> None:
    gone = _unemittable()
    m = re.search(r"\*\*Not covered\.\*\*(.*?)\n5\. ", CARD, re.DOTALL)
    assert m, "Known limit 4 not found"
    text = m.group(1)
    assert f"{len(gone)} rows" in text
    for r in gone:
        token = f"{r['group']}-{r['carc']}" if "rarc" not in r else r["rarc"]
        assert token in text, f"{_label(r)} missing from the not-covered limit"
    # nothing listed that is actually emitted
    pairs, _ = _emitted()
    by_rarc = {(r["group"], str(r["carc"])) for r in gone if "rarc" in r}  # emitted with other remark codes
    for g, c in pairs - by_rarc:
        listed = re.search(rf"(?<![A-Z0-9]){g}-{re.escape(c)}(?![A-Z0-9])", text)
        assert not listed, f"{g}-{c} is emitted by a payer rule but the card lists it as not covered"


def test_card_candidate_claim_matches_mapping() -> None:
    gone = {_label(r) for r in _unemittable()}
    emitted_candidates = [_label(r) for r in _mapping_rows() if r.get("ambiguity") == "candidate" and _label(r) not in gone]
    assert emitted_candidates == ["CO-119"]
    assert "only row marked `ambiguity: candidate`" in CARD


def _limits() -> str:
    return CARD[CARD.index("## Known limits"):]


def test_card_states_the_gate_2_limits() -> None:
    """Pre-lock additions (Gate 2, #76): each limit is named, in words a reader can find."""
    limits = _limits()
    assert "deductible applies per claim" in limits and "no yearly accumulator" in limits
    assert "appeal only with evidence of an earlier timely submission" in limits
    assert "30 days" not in limits  # the old cut-off is gone
    assert "Prior authorization always routes to `appeal`" in limits
    assert "#71" in limits and "pay 0.00" in limits and "raises an error" in limits and "No scenario hits it" in limits
    assert "counts only denial adjustments" in limits and "NON_DENIAL_ADJUSTMENTS" in limits
    assert "277CA rejection" in limits and "`total_charge`" in limits


def test_card_timely_filing_rule_matches_the_corpus_routes() -> None:
    routes = {s["scenario_id"]: s["label"]["route"] for s in SPECS if s["label"]["root_cause"] == "timely_filing"}
    assert routes["S-021"] == "appeal" and routes["S-001"] == routes["S-008"] == "write_off"
    assert {r for sid, r in routes.items() if sid not in ("S-021",)} <= {"write_off", "appeal"}


def test_card_prior_authorization_always_routes_to_appeal_in_the_corpus() -> None:
    routes = {s["label"]["route"] for s in SPECS if s["label"]["root_cause"] == "prior_auth_missing"}
    assert routes == {"appeal"}


def test_card_names_the_trap_convention() -> None:
    limits = CARD[CARD.index("## Known limits"):]
    assert "Plan B has no cost-share rule" in limits
    assert "decisions/25.md" in limits
    assert "trap_contractual_adjustment" in limits and "trap_patient_responsibility" in limits
    payers = ROOT / "data" / "universe" / "payers"
    types = {p.stem: {r["type"] for r in yaml.safe_load(p.read_text())["rules"]} for p in payers.glob("*.yaml")}
    assert "cost_share" not in types["plan_b"]
    assert "cost_share" in types["plan_a"] and "cost_share" in types["plan_c"]


def _corpus_835() -> tuple[set[tuple[str, str]], set[str]]:
    """(group, carc) from every CAS and every LQ*HE remark code in the committed data/x12/*/835.edi files."""
    pairs: set[tuple[str, str]] = set()
    rarcs: set[str] = set()
    files = sorted((ROOT / "data" / "x12").glob("S-*/835.edi"))
    assert files, "no committed 835 files under data/x12"
    for f in files:
        for seg in f.read_text().split("~"):
            parts = seg.split("*")
            if parts[0] == "CAS":
                pairs.update((parts[1], c) for c in parts[2::3])
            elif parts[0] == "LQ" and parts[1] == "HE":
                rarcs.add(parts[2])
    return pairs, rarcs


def test_generated_corpus_has_no_row_the_card_lists_as_not_covered() -> None:
    """Limit 4 comes from the payer rules; this checks it against what the generator actually wrote."""
    pairs, rarcs = _corpus_835()
    for r in _unemittable():
        if "rarc" in r:
            assert r["rarc"] not in rarcs, f"{_label(r)} appears in the generated 835s"
        else:
            assert (r["group"], str(r["carc"])) not in pairs, f"{_label(r)} appears in the generated 835s"


def test_card_rules_per_scenario_matches_generated_corpus() -> None:
    metas = sorted((ROOT / "data" / "x12").glob("S-*/meta.json"))
    counts = [len(json.loads(p.read_text())["rules_fired"]) for p in metas]
    assert len(counts) == len(SPECS)
    assert f"fires between {min(counts)} and {max(counts)} payer rules" in CARD
