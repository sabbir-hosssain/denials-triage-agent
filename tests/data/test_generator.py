"""Generator (E3.3): scenario spec -> claim -> simulator -> 837P, 277CA (+ 277ca.json), 835 and meta.json in
data/x12/<scenario_id>/. These tests pin outcomes: every scenario gets its files, rebuilds are byte-identical,
every remit balances (invariant 6), dollars_at_stake is computed by code from the simulator output (invariant 1),
and the generated 835 reads back into the canonical remit.

Labels are never edited to make a test pass (invariant 9): where a label and the generated output disagree, a test
here fails and the disagreement is reported.
"""

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from data.generator import build
from data.generator import universe as uni
from triage import codes
from triage.schema import (
    NON_DENIAL_ADJUSTMENTS,
    TAXONOMY,
    ZERO,
    Adjustment,
    ClaimAdjudication,
    LineAdjudication,
    Remit,
    ScenarioLabel,
)
from triage.x12 import envelope as env
from triage.x12.parse_835 import parse_835

ROOT = Path(__file__).resolve().parents[2]
SCEN_DIR = ROOT / "data" / "scenarios"
COMMITTED = ROOT / "data" / "x12"
SPECS = {p.stem: yaml.safe_load(p.read_text()) for p in sorted(SCEN_DIR.glob("S-*.yaml"))}
ALL = sorted(SPECS)
EDI = ("837p.edi", "277ca.edi", "835.edi")
D = Decimal


@pytest.fixture(scope="module")
def corpus() -> dict[str, build.ScenarioOutput]:
    return build.build_corpus()


@pytest.fixture(scope="module")
def universe() -> uni.Universe:
    return uni.load_universe()


# ------------------------------------------------------------------ the payer address and tax ID source


def test_payer_parties_are_synthetic_fictional_and_match_the_rule_files(universe: uni.Universe) -> None:
    assert set(universe.payer_parties) == {"SH-PLAN-A", "SH-PLAN-B", "SH-PLAN-C"}
    for payer_id, party in universe.payer_parties.items():
        assert party.synthetic is True and party.role == "payer"
        assert party.address is not None and party.tax_id_like is not None and party.tax_id_like.startswith("9")
        assert party.name == universe.payers[payer_id].name
    tax_ids = [p.tax_id_like for p in universe.payer_parties.values()] + [universe.billing_provider.tax_id_like]
    assert len(set(tax_ids)) == 4


def test_parse_lookups_cover_every_member_and_the_payee(universe: uni.Universe) -> None:
    members = universe.patient_ids_by_member()
    expected = {c["member_id"] for p in universe.patients.values() for c in p["coverages"]}
    assert set(members) == expected
    assert universe.payee_ids() == {universe.billing_provider.npi_like: universe.billing_provider.id}


# ------------------------------------------------------------------ spec -> claim


@pytest.mark.parametrize("scenario_id", ALL)
def test_each_spec_becomes_a_valid_claim_that_carries_the_spec_values(scenario_id: str, corpus: dict) -> None:
    spec, claim = SPECS[scenario_id], corpus[scenario_id].claim
    assert claim.billing_provider.name == "TeleHealthSH"
    assert claim.patient.id == spec["claim"]["patient_id"]
    assert claim.coverage.payer_id == spec["payer_id"] and claim.coverage.member_id == spec["claim"]["member_id"]
    assert claim.total_charge == sum((D(ln["charge"]) for ln in spec["claim"]["lines"]), ZERO)
    assert [ln.procedure_code for ln in claim.lines] == [ln["procedure_code"] for ln in spec["claim"]["lines"]]
    assert claim.submitted_on.isoformat() == spec["claim"]["submitted_on"]


def test_claim_ids_are_unique_and_follow_the_scenario_number(corpus: dict) -> None:
    ids = {sid: out.claim.claim_id for sid, out in corpus.items()}
    assert len(set(ids.values())) == len(ids)
    assert all(ids[sid] == f"TH-{env.scenario_number(sid):04d}" for sid in ids)


@pytest.mark.parametrize("scenario_id", [s for s in ALL if SPECS[s]["claim"].get("omit_fields")])
def test_omitted_fields_are_missing_from_the_submitted_claim(scenario_id: str, corpus: dict) -> None:
    claim = corpus[scenario_id].claim
    omitted = SPECS[scenario_id]["claim"]["omit_fields"]
    if "rendering_provider" in omitted:
        assert claim.rendering_provider is None
    if "patient.birth_date" in omitted:
        assert claim.patient.birth_date is None


def test_a_member_id_that_belongs_to_nobody_keeps_the_spec_value_on_the_payers_coverage(
    corpus: dict, universe: uni.Universe
) -> None:
    owned = universe.patient_ids_by_member()
    bad = [s for s in ALL if SPECS[s]["claim"]["member_id"] not in owned]
    assert bad, "the corpus has a member-ID format scenario (S-020)"
    for scenario_id in bad:
        assert corpus[scenario_id].claim.coverage.member_id == SPECS[scenario_id]["claim"]["member_id"]
        assert corpus[scenario_id].claim.coverage.payer_id == SPECS[scenario_id]["payer_id"]


# ------------------------------------------------------------------ files


def _has_835(scenario_id: str, corpus: dict) -> bool:
    return corpus[scenario_id].remit is not None


@pytest.mark.parametrize("scenario_id", ALL)
def test_every_scenario_has_837p_277ca_json_and_meta_and_an_835_unless_rejected(scenario_id: str, corpus: dict) -> None:
    out = corpus[scenario_id]
    names = set(out.files)
    assert {"837p.edi", "277ca.edi", "277ca.json", "meta.json"} <= names
    assert ("835.edi" in names) == out.ack.accepted
    assert names <= {"837p.edi", "277ca.edi", "277ca.json", "835.edi", "meta.json"}


def test_a_scenario_has_no_835_exactly_when_the_payer_rejected_it_at_the_front_end(corpus: dict) -> None:
    rejected = {s for s, out in corpus.items() if not out.ack.accepted}
    assert rejected == {s for s in ALL if SPECS[s]["label"]["root_cause"] == "frontend_rejection"}
    assert all(corpus[s].remit is None for s in rejected)
    assert all(corpus[s].remit is not None for s in set(ALL) - rejected)


@pytest.mark.parametrize("scenario_id", ALL)
def test_every_edi_file_is_test_data_in_the_right_transaction_set(scenario_id: str, corpus: dict) -> None:
    for name, text in corpus[scenario_id].files.items():
        if not name.endswith(".edi"):
            continue
        isa = text.split("~")[0].split("*")
        assert len(isa) == 17 and isa[15] == "T", name  # ISA15 (CLAUDE.md invariant 7)
        set_id = {"837p.edi": "837", "277ca.edi": "277", "835.edi": "835"}[name]
        assert f"~ST*{set_id}*" in text, name
        assert text.endswith("~\n") and text.count("\n") == 1, name


@pytest.mark.parametrize("scenario_id", ALL)
def test_277ca_json_is_the_canonical_acknowledgment(scenario_id: str, corpus: dict) -> None:
    out = corpus[scenario_id]
    ack = json.loads(out.files["277ca.json"])
    assert ack == out.ack.model_dump(mode="json")
    assert ack["synthetic"] is True and ack["claim_id"] == out.claim.claim_id


def test_277ca_json_has_the_bytes_the_renderers_own_helper_writes(corpus: dict, tmp_path: Path) -> None:
    from triage.x12.render_277ca import write_277ca_json

    out = corpus["S-001"]
    assert write_277ca_json(out.ack, tmp_path).read_text() == out.files["277ca.json"]


def test_no_file_carries_a_cpt_shaped_code_or_a_personal_path(corpus: dict) -> None:
    for scenario_id, out in corpus.items():
        for name, text in out.files.items():
            assert "/Users/" not in text and "/home/" not in text, (scenario_id, name)
            if name.endswith(".edi"):
                for segment in text.split("~"):
                    elements = segment.split("*")
                    if elements[0] in ("SV1", "SVC"):
                        assert not elements[1].split(":")[1][0].isdigit(), (scenario_id, name, segment)


def test_every_procedure_and_diagnosis_code_on_every_claim_is_from_data_codes(corpus: dict) -> None:
    for out in corpus.values():
        assert not codes.missing("procedure", [ln.procedure_code for ln in out.claim.lines])
        assert not codes.missing("icd10cm", out.claim.diagnoses)


# ------------------------------------------------------------------ determinism: `make corpus`


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_two_builds_write_identical_bytes(tmp_path: Path) -> None:
    first, second = tmp_path / "one", tmp_path / "two"
    build.write_corpus(build.build_corpus(), first)
    build.write_corpus(build.build_corpus(), second)
    assert _tree(first) == _tree(second)
    assert len(list(first.iterdir())) == len(ALL)


def test_the_committed_corpus_equals_a_fresh_build(corpus: dict, tmp_path: Path) -> None:
    """If a spec, rule, renderer or the generator changes, `make corpus` must be re-run and the files committed."""
    build.write_corpus(corpus, tmp_path)
    fresh = _tree(tmp_path)
    committed = _tree(COMMITTED)
    committed.pop("README.md", None)
    assert committed == fresh


def test_writing_a_corpus_removes_stale_scenario_folders(corpus: dict, tmp_path: Path) -> None:
    (tmp_path / "S-999").mkdir()
    (tmp_path / "S-999" / "old.edi").write_text("x")
    build.write_corpus(corpus, tmp_path)
    assert not (tmp_path / "S-999").exists()


def test_the_build_reads_no_clock_and_no_randomness() -> None:
    text = "".join(p.read_text() for p in (ROOT / "data" / "generator").glob("*.py"))
    assert not re.search(r"\b(datetime\.now|date\.today|time\.time|random\.|uuid\.|os\.urandom)", text)


# ------------------------------------------------------------------ invariant 6: every remit balances


def _remit_from_file(out: build.ScenarioOutput, universe: uni.Universe) -> Remit:
    return parse_835(out.files["835.edi"], patient_ids=universe.patient_ids_by_member(), payee_ids=universe.payee_ids())


@pytest.mark.parametrize("scenario_id", [s for s in ALL if SPECS[s]["label"]["root_cause"] != "frontend_rejection"])
def test_every_generated_835_balances_per_line_per_claim_and_in_total(
    scenario_id: str, corpus: dict, universe: uni.Universe
) -> None:
    """Recomputed here from the parsed file, not taken from the validators' word."""
    remit = _remit_from_file(corpus[scenario_id], universe)
    assert remit.payment_amount == sum((c.paid for c in remit.claims), ZERO)
    assert (remit.payment_amount == ZERO) == (remit.payment_method == "NON")
    for claim in remit.claims:
        assert claim.charge - claim.paid == sum((a.amount for a in claim.all_adjustments()), ZERO)
        assert claim.patient_responsibility == sum((a.amount for a in claim.all_adjustments() if a.group == "PR"), ZERO)
        assert claim.charge == sum((ln.charge for ln in claim.lines), ZERO)
        assert claim.paid == sum((ln.paid for ln in claim.lines), ZERO)
        for line in claim.lines:
            assert line.charge - line.paid == sum((a.amount for a in line.adjustments), ZERO)


@pytest.mark.parametrize("scenario_id", [s for s in ALL if SPECS[s]["label"]["root_cause"] != "frontend_rejection"])
def test_the_835_reads_back_into_the_remit_the_simulator_produced(
    scenario_id: str, corpus: dict, universe: uni.Universe
) -> None:
    out = corpus[scenario_id]
    parsed = _remit_from_file(out, universe)
    blank = lambda r: r.model_copy(update={
        "payer": r.payer.model_copy(update={"name": "", "address": None}),
        "payee": r.payee.model_copy(update={"name": "", "address": None})})
    assert blank(parsed) == blank(out.remit)


def test_every_amount_on_every_claim_and_remit_is_a_decimal_with_two_places(corpus: dict) -> None:
    for out in corpus.values():
        if out.remit is None:
            continue
        (adj,) = out.remit.claims
        for amount in (out.remit.payment_amount, adj.charge, adj.paid, adj.patient_responsibility):
            assert isinstance(amount, Decimal) and amount == amount.quantize(D("0.01"))


# ------------------------------------------------------------------ dollars_at_stake (SPEC §3)


@pytest.mark.parametrize("scenario_id", ALL)
def test_dollars_at_stake_is_charge_minus_paid_or_the_charge_of_a_rejected_claim(scenario_id: str, corpus: dict) -> None:
    out = corpus[scenario_id]
    meta = json.loads(out.files["meta.json"])
    if out.remit is None:
        expected = out.claim.total_charge
    else:
        (adj,) = out.remit.claims
        expected = adj.charge - adj.paid
    assert D(meta["dollars_at_stake"]) == expected
    assert D(meta["label"]["dollars_at_stake"]) == expected
    assert meta["dollars_at_stake"] == f"{expected:.2f}"


@pytest.mark.parametrize("scenario_id", ALL)
def test_meta_json_carries_the_spec_label_unchanged_plus_the_computed_dollars(scenario_id: str, corpus: dict) -> None:
    meta = json.loads(corpus[scenario_id].files["meta.json"])
    spec = SPECS[scenario_id]
    assert meta["synthetic"] is True
    assert (meta["scenario_id"], meta["split"], meta["payer_id"]) == (scenario_id, spec["split"], spec["payer_id"])
    label = ScenarioLabel.model_validate(meta["label"])
    for field in ("root_cause", "route", "is_ambiguous", "label_rationale"):
        assert getattr(label, field) == spec["label"][field]
    assert list(label.evidence_expected) == spec["label"]["evidence_expected"]
    assert meta["claim_id"] == corpus[scenario_id].claim.claim_id


def test_dollars_at_stake_is_computed_by_a_function_over_the_simulator_output_not_read_from_a_spec() -> None:
    assert not [s for s in SPECS.values() if "dollars_at_stake" in json.dumps(s)]
    source = (ROOT / "data" / "generator" / "build.py").read_text()
    assert "float(" not in source


def test_a_trap_that_pays_has_dollars_at_stake_equal_to_the_unpaid_part(corpus: dict) -> None:
    """Definition frozen at Gate 1: the contractual write-down and the patient share count too."""
    for scenario_id, spec in SPECS.items():
        if spec["label"]["root_cause"].startswith("trap_"):
            (adj,) = corpus[scenario_id].remit.claims
            assert adj.paid > ZERO
            assert D(json.loads(corpus[scenario_id].files["meta.json"])["dollars_at_stake"]) == adj.charge - adj.paid


# ------------------------------------------------------------------ the simulator did what the spec says


@pytest.mark.parametrize("scenario_id", ALL)
def test_the_rules_the_spec_expects_are_the_rules_that_fired(scenario_id: str, corpus: dict) -> None:
    fired = set(corpus[scenario_id].rules_fired)
    expected = set(SPECS[scenario_id]["rules_expected"])
    assert expected <= fired, {"expected": sorted(expected), "fired": sorted(fired)}


@pytest.mark.parametrize("scenario_id", ALL)
def test_the_remit_matches_the_label_on_denial_versus_not(scenario_id: str, corpus: dict) -> None:
    """A denial class has a denied line or claim; the two traps have none; a rejection has no remit."""
    root = SPECS[scenario_id]["label"]["root_cause"]
    remit = corpus[scenario_id].remit
    if root == "frontend_rejection":
        assert remit is None
        return
    (adj,) = remit.claims
    has_denial = any((a.group, a.carc) not in NON_DENIAL_ADJUSTMENTS for a in adj.all_adjustments())
    if root.startswith("trap_"):
        assert not has_denial and adj.status == "paid"
    elif root != "abstain":
        assert has_denial and TAXONOMY[root][0]


def zero_payment_violations(adj) -> list[str]:
    """Gate 1b (decisions/gate-1b.md, "A processed claim may pay 0.00"; schema.NON_DENIAL_ADJUSTMENTS): a claim that
    pays 0.00 is EITHER `denied`, with a denial adjustment on every line, OR `paid`, with only cost-share and
    contractual adjustments. Returns what is wrong; empty means the claim obeys the rule. A claim that pays
    something is outside the rule."""
    if adj.paid != ZERO:
        return []
    if adj.status == "denied":
        return [f"line {ln.line_no} of a denied claim has no denial adjustment" for ln in adj.lines
                if all((a.group, a.carc) in NON_DENIAL_ADJUSTMENTS for a in ln.adjustments)]
    if adj.status == "paid":
        return [f"a paid 0.00 claim carries {a.group}-{a.carc}" for a in adj.all_adjustments()
                if (a.group, a.carc) not in NON_DENIAL_ADJUSTMENTS]
    return [f"status {adj.status} on a claim that pays 0.00"]


def test_every_generated_claim_that_pays_nothing_is_a_denial_on_every_line_or_a_cost_share_only_paid_claim(
    corpus: dict,
) -> None:
    for scenario_id, out in corpus.items():
        for adj in out.remit.claims if out.remit is not None else ():
            assert zero_payment_violations(adj) == [], scenario_id


def test_the_zero_payment_rule_can_fail() -> None:
    """Counter-examples built with model_construct, which skips the schema validators that would refuse some of them."""
    adjustment = lambda group, carc: Adjustment.model_construct(group=group, carc=carc, amount=D("10.00"))
    line = lambda *adjustments: LineAdjudication.model_construct(line_no=1, adjustments=adjustments)
    claim = lambda status, *lines: ClaimAdjudication.model_construct(status=status, paid=ZERO, lines=lines)
    denied_ok = claim("denied", line(adjustment("CO", "96")))
    assert zero_payment_violations(denied_ok) == []
    # a "denied" claim whose only adjustment is a write-down or cost share has no denial on its line
    assert zero_payment_violations(claim("denied", line(adjustment("CO", "45")))) != []
    assert zero_payment_violations(claim("denied", line(adjustment("CO", "96")), line(adjustment("PR", "1")))) != []
    # a "paid" 0.00 claim may not carry a denial adjustment; cost share alone is fine
    assert zero_payment_violations(claim("paid", line(adjustment("PR", "1")))) == []
    assert zero_payment_violations(claim("paid", line(adjustment("CO", "96")))) != []
    assert zero_payment_violations(claim("partially_paid", line(adjustment("CO", "96")))) != []


# ------------------------------------------------------------------ evidence_expected indexes (decisions/58.md)

_PART = re.compile(r"([a-z_]+)(?:\[([0-9]+)\])?")


def resolve(value, path: str):
    """Follow `lines[0].adjustments[1].group` through dumped canonical objects; KeyError/IndexError if absent."""
    for part in path.split("."):
        match = _PART.fullmatch(part)
        assert match, f"unreadable path part {part!r} in {path!r}"
        value = value[match.group(1)]
        if match.group(2) is not None:
            value = value[int(match.group(2))]
    return value


def _evidence(scenario_id: str, tool: str) -> list[str]:
    return [e.split(":", 1)[1] for e in SPECS[scenario_id]["label"]["evidence_expected"] if e.startswith(tool + ":")]


REMIT_EVIDENCE = [(s, p) for s in ALL for p in _evidence(s, "get_remit_claim")]


@pytest.mark.parametrize(("scenario_id", "path"), REMIT_EVIDENCE, ids=lambda v: v if isinstance(v, str) else None)
def test_every_get_remit_claim_evidence_path_exists_in_the_generated_remit(scenario_id: str, path: str, corpus: dict) -> None:
    remit = corpus[scenario_id].remit
    assert remit is not None, f"{scenario_id} cites the remit but has none"
    resolve(remit.claims[0].model_dump(mode="json"), path)


@pytest.mark.parametrize(
    "scenario_id",
    [s for s in ALL if TAXONOMY[SPECS[s]["label"]["root_cause"]][0]],
)
def test_in_a_denial_scenario_adjustments_index_zero_of_a_cited_line_is_the_denial(scenario_id: str, corpus: dict) -> None:
    """decisions/58.md INFERENCE: on a denied line the engine writes exactly one adjustment, so [0] is the denial."""
    (adj,) = corpus[scenario_id].remit.claims
    cited = {int(m.group(1)) for p in _evidence(scenario_id, "get_remit_claim")
             if (m := re.match(r"lines\[([0-9]+)\]\.adjustments\[0\]", p))}  # fmt: skip
    assert cited, f"{scenario_id} cites no line adjustment"
    for index in cited:
        first = adj.lines[index].adjustments[0]
        assert (first.group, first.carc) not in NON_DENIAL_ADJUSTMENTS, (index, first)


@pytest.mark.parametrize(
    "scenario_id",
    [s for s in ALL if SPECS[s]["label"]["root_cause"] == "trap_patient_responsibility"],
)
def test_in_a_patient_responsibility_trap_the_cited_group_index_is_a_pr_adjustment(scenario_id: str, corpus: dict) -> None:
    (adj,) = corpus[scenario_id].remit.claims
    for path in _evidence(scenario_id, "get_remit_claim"):
        match = re.fullmatch(r"lines\[([0-9]+)\]\.adjustments\[([0-9]+)\]\.group", path)
        if match:
            assert adj.lines[int(match.group(1))].adjustments[int(match.group(2))].group == "PR", path


CLAIM_EVIDENCE = [(s, p) for s in ALL for p in _evidence(s, "get_claim")]


@pytest.mark.parametrize(("scenario_id", "path"), CLAIM_EVIDENCE, ids=lambda v: v if isinstance(v, str) else None)
def test_every_get_claim_evidence_path_exists_in_the_canonical_claim(scenario_id: str, path: str, corpus: dict) -> None:
    resolve(corpus[scenario_id].claim.model_dump(mode="json"), path)


# ------------------------------------------------------------------ duplicates see their earlier claim


@pytest.mark.parametrize("scenario_id", [s for s in ALL if SPECS[s]["claim"].get("prior_claims")])
def test_a_duplicate_scenario_is_adjudicated_against_the_earlier_scenarios_claim(scenario_id: str, corpus: dict) -> None:
    for prior in SPECS[scenario_id]["claim"]["prior_claims"]:
        assert prior in corpus and corpus[prior].claim.patient.id == corpus[scenario_id].claim.patient.id
    assert corpus[scenario_id].adjudication is not None and corpus[scenario_id].adjudication.rule_ids


# ------------------------------------------------------------------ the output folder


def test_the_output_folder_is_data_x12_and_make_corpus_calls_the_builder() -> None:
    assert build.OUT_DIR == ROOT / "data" / "x12"
    assert "python -m data.generator.build" in (ROOT / "Makefile").read_text()


def test_the_committed_folder_has_one_folder_per_scenario_and_a_readme() -> None:
    assert sorted(p.name for p in COMMITTED.iterdir() if p.is_dir()) == ALL
    assert "synthetic" in (COMMITTED / "README.md").read_text().lower()


def test_writing_twice_into_the_same_folder_leaves_the_same_files(corpus: dict, tmp_path: Path) -> None:
    build.write_corpus(corpus, tmp_path)
    once = _tree(tmp_path)
    build.write_corpus(corpus, tmp_path)
    assert _tree(tmp_path) == once
