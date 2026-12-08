"""Label validation (E3.4): the labels against the generated corpus.

  - splits and coverage are read from the gates.yaml `corpus` block (D12), so a change to the numbers there is
    followed here, and counted over the committed data/x12/*/meta.json files, not over the specs;
  - every rule a scenario expects to fire left its mark in the committed simulator output: the 277CA for a front-end
    rule, the 835 adjustments (and remark codes) for an adjudication rule. This is read from the files, independent
    of the generator's own `rules_fired` list (tests/data/test_generator.py checks that one).

Labels, scenarios and gates.yaml are never edited to make a test pass (invariant 9).
"""

import json
from collections import Counter
from pathlib import Path

import pytest
import yaml

from data.generator import universe as uni
from triage.schema import TAXONOMY, Acknowledgment, ScenarioLabel
from triage.x12.parse_835 import parse_835

ROOT = Path(__file__).resolve().parents[2]
COMMITTED = ROOT / "data" / "x12"
CORPUS = yaml.safe_load((ROOT / "scoring" / "gates.yaml").read_text())["corpus"]
SPECS = {p.stem: yaml.safe_load(p.read_text()) for p in sorted((ROOT / "data" / "scenarios").glob("S-*.yaml"))}
ALL = sorted(SPECS)
CLASSES = set(TAXONOMY) - {"abstain"}
TRAPS = {c for c in CLASSES if c.startswith("trap_")}
RULES = {
    rule["id"]: rule
    for path in sorted((ROOT / "data" / "universe" / "payers").glob("*.yaml"))
    for rule in yaml.safe_load(path.read_text())["rules"]
}


def _metas() -> dict[str, dict]:
    return {p.parent.name: json.loads(p.read_text()) for p in sorted(COMMITTED.glob("S-*/meta.json"))}


# ------------------------------------------------------------------ splits and coverage (D12, gates.yaml corpus)


def counts(metas: dict[str, dict]) -> dict:
    return {
        "scenarios": len(metas),
        "dev": sum(m["split"] == "dev" for m in metas.values()),
        "test": sum(m["split"] == "test" for m in metas.values()),
        "test_classes": Counter(m["label"]["root_cause"] for m in metas.values() if m["split"] == "test"),
    }


def corpus_failures(metas: dict[str, dict]) -> list[str]:
    seen, bad = counts(metas), []
    for key in ("scenarios", "dev", "test"):
        if seen[key] != CORPUS[key]:
            bad.append(f"{key}: {seen[key]} != {CORPUS[key]}")
    bad += [f"test split has no {c}" for c in sorted(CLASSES) if seen["test_classes"][c] < CORPUS["min_test_per_class"]]
    bad += [f"test split has fewer than {CORPUS['min_test_per_trap']} of {t}" for t in sorted(TRAPS)
            if seen["test_classes"][t] < CORPUS["min_test_per_trap"]]
    return bad


def test_splits_and_per_class_coverage_of_the_generated_corpus_meet_the_gates_corpus_block() -> None:
    assert corpus_failures(_metas()) == []


def test_the_corpus_check_can_fail_on_a_missing_test_class_a_thin_trap_and_a_wrong_split() -> None:
    metas = _metas()
    assert corpus_failures(metas) == []
    no_class = {k: dict(v, split="dev") if v["label"]["root_cause"] == "timely_filing" else v for k, v in metas.items()}
    assert any("no timely_filing" in f for f in corpus_failures(no_class))
    one_trap = {k: v for k, v in metas.items()}
    trap_in_test = [k for k, v in metas.items() if v["split"] == "test" and v["label"]["root_cause"] == "trap_contractual_adjustment"]
    one_trap[trap_in_test[0]] = dict(metas[trap_in_test[0]], split="dev")
    assert any("fewer than" in f for f in corpus_failures(one_trap))
    assert any("scenarios" in f for f in corpus_failures({k: v for k, v in metas.items() if k != "S-001"}))


def test_the_split_in_each_meta_is_the_split_in_its_spec_and_every_label_validates() -> None:
    metas = _metas()
    assert sorted(metas) == ALL
    for sid, meta in metas.items():
        assert meta["split"] == SPECS[sid]["split"]
        ScenarioLabel.model_validate(meta["label"])  # raises on a root cause or route outside the taxonomy


# ------------------------------------------------------------------ rules_expected fired in the simulator output


# A coverage-window rule emits one of two codes, by which side of the window the service date falls on. The side each
# scenario has is its design (the narrative), pinned here so the check is not satisfied by the wrong one.
COVERAGE_SIDE = {  # S-025 is before coverage began; S-015 and S-022 are after it ended
    "S-025": ("CO", "26"), "S-022": ("CO", "27"), "S-015": ("CO", "27")}


def rule_failures(rule: dict, ack: Acknowledgment, remit, sid: str | None = None) -> list[str]:
    """Why the output does not show the rule having fired. A front-end rule shows in the 277CA status. An adjudication
    rule shows as EVERY code it emits (each `emit*` block's (group, CARC) on the remit, with its remark codes), except a
    coverage-window rule, which shows as exactly the one side the scenario is designed for and not the other."""
    emits = [v for k, v in rule.items() if k == "emit" or k.startswith("emit_")]
    if rule["type"].startswith("frontend_"):
        (emit,) = emits
        if ack.accepted or (ack.status_category, ack.status_code) != (emit["status_category"], emit["status_code"]):
            return [f"{rule['id']}: 277CA says {ack.status_category}/{ack.status_code} (accepted={ack.accepted})"]
        return []
    if remit is None:
        return [f"{rule['id']}: an adjudication rule but the claim has no 835"]
    (claim,) = remit.claims
    on_remit = {(a.group, a.carc) for a in claim.all_adjustments()}
    have = set(claim.claim_rarcs) | {r for ln in claim.lines for r in ln.rarcs}
    if rule["type"] == "coverage_window":
        side = COVERAGE_SIDE.get(sid)
        if side is None:
            return [f"{rule['id']}: {sid} has no pinned coverage side"]
        both = {(e["group"], e["carc"]) for e in emits}
        if side not in both or on_remit & both != {side}:
            return [f"{rule['id']}: expected exactly {side} of {sorted(both)}, the remit has {sorted(on_remit & both)}"]
        return []
    failures = []
    for emit in emits:
        pair = (emit["group"], emit["carc"])
        if pair not in on_remit:
            failures.append(f"{rule['id']}: {pair} is not on the remit")
        if set(emit.get("rarcs", [])) - have:
            failures.append(f"{rule['id']}: missing remark codes {sorted(set(emit.get('rarcs', [])) - have)}")
    return failures


@pytest.fixture(scope="module")
def universe() -> uni.Universe:
    return uni.load_universe()


@pytest.mark.parametrize("sid", ALL)
def test_every_rule_a_scenario_expects_shows_in_its_277ca_or_835(sid: str, universe: uni.Universe) -> None:
    files = {p.name: p.read_text() for p in (COMMITTED / sid).iterdir()}
    ack = Acknowledgment.model_validate_json(files["277ca.json"])
    remit = None
    if "835.edi" in files:
        remit = parse_835(files["835.edi"], patient_ids=universe.patient_ids_by_member(), payee_ids=universe.payee_ids())
    expected = SPECS[sid]["rules_expected"]
    assert expected, sid
    for rule_id in expected:
        assert rule_id in RULES, f"{sid}: unknown rule {rule_id}"
        assert rule_failures(RULES[rule_id], ack, remit, sid) == [], sid


@pytest.mark.parametrize("sid", ["S-019", "S-026", "S-022", "S-025"])
def test_the_rule_check_pins_every_code_a_rule_emits_not_any_one_of_them(sid: str, universe: uni.Universe) -> None:
    """Gate 2 packet decision 13. A cost-share rule emits two codes (both must be on the remit); a coverage-window rule
    emits one of two (the one the scenario is designed for, and not the other)."""
    files = {p.name: p.read_text() for p in (COMMITTED / sid).iterdir()}
    ack = Acknowledgment.model_validate_json(files["277ca.json"])
    remit = parse_835(files["835.edi"], patient_ids=universe.patient_ids_by_member(), payee_ids=universe.payee_ids())
    (claim,) = remit.claims
    (rule_id,) = [r for r in SPECS[sid]["rules_expected"] if RULES[r]["type"] in ("cost_share", "coverage_window")]
    rule = RULES[rule_id]
    assert rule_failures(rule, ack, remit, sid) == []
    if rule["type"] == "cost_share":
        keep = lambda adjustments, carc: tuple(a for a in adjustments if a.carc != carc)  # drop one of the two codes
        line = claim.lines[0].model_copy(update={"adjustments": keep(claim.lines[0].adjustments, "2")})
        cut = remit.model_copy(update={"claims": (claim.model_copy(update={"lines": (line,)}),)})
        assert rule_failures(rule, ack, cut, sid) != []
    else:
        other = next(k for k in ("emit_before", "emit_after") if COVERAGE_SIDE[sid] != (rule[k]["group"], rule[k]["carc"]))
        assert rule_failures(rule, ack, remit, "S-025" if sid == "S-022" else "S-022") != []  # the other side is pinned elsewhere
        assert (rule[other]["group"], rule[other]["carc"]) not in {(a.group, a.carc) for a in claim.all_adjustments()}


def test_the_rule_check_can_fail(universe: uni.Universe) -> None:
    """Counter-examples: a rule that did not fire, taken from two real scenarios of the corpus."""
    rejected = next(s for s in ALL if "835.edi" not in {p.name for p in (COMMITTED / s).iterdir()})
    ack = Acknowledgment.model_validate_json((COMMITTED / rejected / "277ca.json").read_text())
    (rule_id,) = SPECS[rejected]["rules_expected"][:1]
    assert rule_failures(RULES[rule_id], ack, None) == []
    other_frontend = next(r for r in RULES.values() if r["type"].startswith("frontend_") and r["id"] != rule_id
                          and r["emit"] != RULES[rule_id]["emit"])
    assert rule_failures(other_frontend, ack, None) != []
    assert rule_failures(RULES[next(r for r in RULES if RULES[r]["type"] == "timely_filing_days")], ack, None) != []
    assert rule_failures(RULES[next(r for r in RULES if RULES[r]["type"] == "timely_filing_days")], ack, None, rejected) != []
