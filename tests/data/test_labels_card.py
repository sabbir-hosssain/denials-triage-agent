"""Labels card (E3.5): the card's coverage table must match the scenario specs, and the required honesty sections
must be present. Tests pin outcomes (counts derived from the specs), not prose wording beyond key claims."""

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


def test_card_ambiguous_count_matches() -> None:
    n = sum(1 for s in SPECS if s["label"]["is_ambiguous"])
    assert f"{n} scenarios are ambiguous" in CARD.replace("Five", "5")
