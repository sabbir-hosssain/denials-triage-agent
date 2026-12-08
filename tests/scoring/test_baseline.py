"""The strengthened rule-based baseline (SPEC §10; data/codes/mapping.yaml resolution order).

Unit tests build canonical objects by hand and read the expected class from the mapping itself, so they follow
the mapping if it changes. Corpus tests use the dev split only: nothing here reads a test-split file, and no test
pins an accuracy figure (the scorer, E5.2, reports those).
"""

from __future__ import annotations

import ast
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from triage import codes, schema
from triage.baseline import BaselineResult, classify, corpus
from triage.baseline.router import FIRST_ROUTE
from triage.schema import Acknowledgment, ClaimAdjudication

ROOT = Path(__file__).resolve().parents[2]
ROWS = codes.mapping()["rows"]
PLAIN_ROWS = [r for r in ROWS if "rarc" not in r]
RARC_ROWS = [r for r in ROWS if "rarc" in r]
TRAPS = {"trap_contractual_adjustment", "trap_patient_responsibility"}
Adj = tuple[str, str]  # (group, carc)


def _row_id(row: dict) -> str:
    return "-".join(str(row[k]) for k in ("group", "carc", "rarc") if k in row)


def ack(accepted: bool = True, category: str = "A2") -> Acknowledgment:
    return Acknowledgment(
        claim_id="TH-9001", accepted=accepted, status_category=category, status_code="20", message="synthetic",
        total_charge=Decimal("100.00"), payer_claim_ref="REF1" if accepted else None,
    )  # fmt: skip


def remit_claim(
    *lines: tuple[Adj, ...],
    line_rarcs: dict[int, tuple[str, ...]] | None = None,
    claim_rarcs: tuple[str, ...] = (),
    claim_adjustments: tuple[Adj, ...] = (),
    paid_per_line: str = "0.00",
) -> ClaimAdjudication:
    """A balanced claim: every adjustment is 10.00 and each line's charge is its adjustments plus what it paid."""
    ten, paid = Decimal("10.00"), Decimal(paid_per_line)
    built = []
    for no, adjustments in enumerate(lines, start=1):
        built.append({
            "line_no": no, "procedure_code": "ZZ001", "units": Decimal(1), "service_date": date(2026, 10, 1),
            "charge": ten * len(adjustments) + paid, "allowed": paid, "paid": paid,
            "adjustments": [{"group": g, "carc": c, "amount": ten} for g, c in adjustments],
            "rarcs": (line_rarcs or {}).get(no, ()),
        })  # fmt: skip
    everything = [a for line in lines for a in line] + list(claim_adjustments)
    total_paid = paid * len(lines)
    denial = any(a not in schema.NON_DENIAL_ADJUSTMENTS for a in everything)
    status = ("partially_paid" if denial else "paid") if total_paid > 0 or not denial else "denied"
    return ClaimAdjudication(
        claim_id="TH-9001", payer_claim_ref="REF1", patient_id="PT-001", member_id="A100000001",
        plan_type="commercial", status=status,
        charge=sum((ln["charge"] for ln in built), schema.ZERO) + ten * len(claim_adjustments), paid=total_paid,
        patient_responsibility=ten * sum(1 for g, _ in everything if g == "PR"),
        claim_adjustments=[{"group": g, "carc": c, "amount": ten} for g, c in claim_adjustments],
        claim_rarcs=claim_rarcs, lines=() if claim_adjustments else built,
    )  # fmt: skip


def run(adjudication: ClaimAdjudication | None, acknowledgment: Acknowledgment | None = None) -> BaselineResult:
    return classify("S-900", acknowledgment or ack(), adjudication)


def assert_abstains(result: BaselineResult) -> None:
    assert (result.root_cause, result.route, result.abstain) == ("abstain", "escalate", True)


# ---------------------------------------------------------------- 1. a 277CA rejection


@pytest.mark.parametrize("category", codes.mapping()["frontend"]["rejection_categories"])
def test_a_277ca_rejection_is_a_frontend_rejection_to_correct_and_resubmit(category: str) -> None:
    result = classify("S-900", ack(accepted=False, category=category), None)
    assert (result.root_cause, result.route) == ("frontend_rejection", "correct_and_resubmit")
    assert not result.is_denial and not result.abstain


def test_a_rejection_is_read_before_any_remit() -> None:
    result = classify("S-900", ack(accepted=False, category="A3"), remit_claim((("CO", "197"),)))
    assert result.root_cause == "frontend_rejection"


def test_an_accepted_claim_with_no_remit_abstains() -> None:
    assert_abstains(classify("S-900", ack(), None))
    assert_abstains(classify("S-900", None, None))


# ---------------------------------------------------------------- 2–3. mapping rows


@pytest.mark.parametrize("row", PLAIN_ROWS, ids=_row_id)
def test_a_group_carc_row_gives_its_class_and_an_allowed_route(row: dict) -> None:
    result = run(remit_claim(((row["group"], row["carc"]),)))
    is_denial, allowed = schema.TAXONOMY[row["root_cause"]]
    assert result.root_cause == row["root_cause"]
    assert result.is_denial is is_denial
    if row.get("ambiguity") == "candidate":  # strengthening: the class is kept, a human looks (decisions/35.md)
        assert (result.route, result.abstain) == ("escalate", True)
    else:
        assert result.route in allowed and not result.abstain


def test_a_candidate_row_escalates_only_when_it_decides_the_class() -> None:
    candidate = next(r for r in PLAIN_ROWS if r.get("ambiguity") == "candidate" and r["group"] == "CO")
    firm = next(r for r in PLAIN_ROWS if r["root_cause"] == candidate["root_cause"] and "ambiguity" not in r
                and r["group"] == "CO")  # fmt: skip
    both = run(remit_claim(((candidate["group"], candidate["carc"]),), ((firm["group"], firm["carc"]),)))
    assert (both.root_cause, both.abstain) == (candidate["root_cause"], True)
    beside_trap = run(remit_claim(((firm["group"], firm["carc"]),), (("CO", "45"),)))
    assert not beside_trap.abstain


def assert_valid(result: BaselineResult) -> None:
    """What `TriageProposal` requires of the same fields: an abstaining answer escalates, any other takes a route
    its class allows."""
    assert result.abstain == (result.route == "escalate")
    assert result.abstain or result.route in schema.TAXONOMY[result.root_cause][1]
    assert result.abstain or result.root_cause != "abstain"
    if result.root_cause != "abstain":
        assert result.is_denial == schema.TAXONOMY[result.root_cause][0]


@pytest.mark.parametrize("row", RARC_ROWS, ids=_row_id)
def test_a_group_carc_rarc_row_needs_its_remark(row: dict) -> None:
    pair = (row["group"], row["carc"])
    assert run(remit_claim((pair,), line_rarcs={1: (row["rarc"],)})).root_cause == row["root_cause"]
    assert run(remit_claim((pair,), claim_rarcs=(row["rarc"],))).root_cause == row["root_cause"]
    assert run(remit_claim(claim_adjustments=(pair,), claim_rarcs=(row["rarc"],))).root_cause == row["root_cause"]


def test_a_carc_that_only_has_remark_rows_abstains_without_a_listed_remark() -> None:
    listed = {r["rarc"] for r in RARC_ROWS if (r["group"], r["carc"]) == ("CO", "A1")}
    unlisted = sorted(codes.codes("rarc") - listed)
    assert_abstains(run(remit_claim((("CO", "A1"),))))
    if unlisted:
        assert_abstains(run(remit_claim((("CO", "A1"),), line_rarcs={1: (unlisted[0],)})))


def test_a_remark_on_another_line_does_not_explain_this_line() -> None:
    row = RARC_ROWS[0]
    claim = remit_claim(((row["group"], row["carc"]),), (("CO", "45"),), line_rarcs={2: (row["rarc"],)})
    assert_abstains(run(claim))


def test_a_remark_row_wins_over_the_plain_row_for_the_same_code() -> None:
    table = {
        "frontend": codes.mapping()["frontend"],
        "rows": [
            {"group": "CO", "carc": "16", "root_cause": "missing_information"},
            {"group": "CO", "carc": "16", "rarc": "N54", "root_cause": "prior_auth_missing"},
        ],
    }
    with_remark = classify("S-900", ack(), remit_claim((("CO", "16"),), line_rarcs={1: ("N54",)}), mapping=table)
    without = classify("S-900", ack(), remit_claim((("CO", "16"),)), mapping=table)
    assert (with_remark.root_cause, without.root_cause) == ("prior_auth_missing", "missing_information")


def test_two_remarks_that_point_at_different_classes_abstain() -> None:
    by_class = {r["root_cause"]: r["rarc"] for r in RARC_ROWS if (r["group"], r["carc"]) == ("CO", "A1")}
    assert len(by_class) >= 2
    first, second = sorted(by_class.values())[:2]
    assert_abstains(run(remit_claim((("CO", "A1"),), line_rarcs={1: (first, second)})))


# ---------------------------------------------------------------- traps


def test_a_contractual_write_down_alone_is_a_trap_and_not_a_denial() -> None:
    result = run(remit_claim((("CO", "45"),), paid_per_line="60.00"))
    assert (result.root_cause, result.route, result.is_denial) == ("trap_contractual_adjustment", "no_action", False)


def test_patient_cost_share_decides_the_trap_whatever_the_order() -> None:
    for adjustments in ((("CO", "45"), ("PR", "2")), (("PR", "2"), ("CO", "45")), (("PR", "1"),)):
        result = run(remit_claim(adjustments, paid_per_line="60.00"))
        assert (result.root_cause, result.route) == ("trap_patient_responsibility", "bill_patient"), adjustments
        assert not result.is_denial and not result.abstain


def test_trap_rows_do_not_decide_when_a_denial_row_matches() -> None:
    for claim in (
        remit_claim((("CO", "45"), ("PR", "2")), (("CO", "197"),), paid_per_line="60.00"),
        remit_claim((("CO", "197"),), (("PR", "1"), ("CO", "45"))),
    ):
        result = run(claim)
        assert (result.root_cause, result.is_denial) == ("prior_auth_missing", True)


# ---------------------------------------------------------------- abstain: multi-class and unmapped


def test_several_denial_classes_on_one_claim_abstain() -> None:
    result = run(remit_claim((("CO", "197"),), (("CO", "29"),)))
    assert_abstains(result)
    assert result.is_denial


def test_one_denial_class_from_two_codes_does_not_abstain() -> None:
    assert run(remit_claim((("CO", "197"),), (("CO", "39"),))).root_cause == "prior_auth_missing"


def test_an_unmapped_adjustment_abstains_alone_or_beside_a_mapped_one() -> None:
    assert ("PI", "45") not in {(r["group"], r["carc"]) for r in ROWS}
    for claim in (
        remit_claim((("PI", "45"),)),
        remit_claim((("CO", "197"),), (("PI", "45"),)),
        remit_claim((("CO", "45"), ("PI", "45")), paid_per_line="60.00"),
    ):
        result = run(claim)
        assert_abstains(result)
        assert result.is_denial  # an adjustment that is not cost share or contractual (schema.NON_DENIAL_ADJUSTMENTS)


def test_a_claim_with_no_adjustment_matches_nothing_and_abstains_as_not_a_denial() -> None:
    result = run(remit_claim((), paid_per_line="100.00"))
    assert_abstains(result)
    assert not result.is_denial


# ---------------------------------------------------------------- strengthening (decisions/35.md)


def test_non_covered_under_group_pr_bills_the_patient_and_under_co_is_written_off() -> None:
    """SPEC §7: bill the patient only if the patient agreed in advance; the mapping says group PR means that."""
    rows = [r for r in PLAIN_ROWS if r["root_cause"] == "non_covered_service" and "ambiguity" not in r]
    assert {r["group"] for r in rows} == {"CO", "PR"}
    for row in rows:
        expected = "bill_patient" if row["group"] == "PR" else "write_off"
        assert run(remit_claim(((row["group"], row["carc"]),))).route == expected, row


# ---------------------------------------------------------------- routes


def _spec_first_routes() -> dict[str, str]:
    """The first route SPEC §7 lists for each class."""
    section = (ROOT / "docs/SPEC.md").read_text().split("## 7.")[1].split("## 8.")[0]
    found = {}
    for line in section.splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) >= 5 and re.fullmatch(r"`[a-z_]+`", cells[1]) and cells[1].strip("`") in schema.TAXONOMY:
            found[cells[1].strip("`")] = re.search(r"`([a-z_]+)`", cells[3]).group(1)
    return found


def test_the_default_route_is_the_first_one_spec_7_lists_for_the_class() -> None:
    spec = _spec_first_routes()
    assert set(spec) == set(schema.TAXONOMY) == set(FIRST_ROUTE)
    assert spec == FIRST_ROUTE
    for root_cause, route in FIRST_ROUTE.items():
        assert route in schema.TAXONOMY[root_cause][1]


# ---------------------------------------------------------------- properties

_groups = st.sampled_from(sorted(codes.codes("group")))
_carcs = st.sampled_from(sorted(codes.codes("carc")))
_line = st.lists(st.tuples(_groups, _carcs), min_size=1, max_size=3).map(tuple)
_rarcs = st.lists(st.sampled_from(sorted(codes.codes("rarc"))), max_size=2).map(tuple)


@given(lines=st.lists(_line, min_size=1, max_size=3), rarcs=_rarcs, paid=st.sampled_from(["0.00", "25.00"]))
def test_any_remit_gets_a_consistent_answer(lines: list[tuple[Adj, ...]], rarcs: tuple[str, ...], paid: str) -> None:
    everything = [a for line in lines for a in line]
    denial = any(a not in schema.NON_DENIAL_ADJUSTMENTS for a in everything)
    result = run(remit_claim(*lines, line_rarcs={1: rarcs}, paid_per_line=paid if denial else "25.00"))
    assert_valid(result)
    assert result.is_denial == denial
    if not denial:  # only cost share and contractual adjustments: a trap, never called a denial, never abstained
        assert result.root_cause in TRAPS and not result.abstain
        assert (result.root_cause == "trap_patient_responsibility") == any(g == "PR" for g, _ in everything)


def test_the_answer_does_not_depend_on_line_order() -> None:
    lines = ((("CO", "45"), ("PR", "3")), (("CO", "97"),), (("CO", "45"),))
    forward, backward = run(remit_claim(*lines)), run(remit_claim(*reversed(lines)))
    assert (forward.root_cause, forward.route) == (backward.root_cause, backward.route) == (
        "coding_bundling", "correct_and_resubmit")  # fmt: skip


# ---------------------------------------------------------------- the dev split of the corpus

DEV = corpus.scenario_ids("dev")


def test_the_dev_split_has_the_size_the_gates_file_states() -> None:
    gates = yaml.safe_load((ROOT / "scoring/gates.yaml").read_text())
    assert len(DEV) == gates["corpus"]["dev"]
    assert len(set(DEV)) == len(DEV)


def test_the_dev_report_lists_dev_scenarios_only() -> None:
    from triage.baseline.__main__ import dev_report

    listed = set(re.findall(r"^(S-[0-9]{3}) ", dev_report(), flags=re.MULTILINE))
    assert listed == set(DEV)


def test_an_unknown_split_is_refused() -> None:
    with pytest.raises(ValueError):
        corpus.scenario_ids("train")


@pytest.mark.parametrize("scenario_id", DEV)
def test_every_dev_scenario_gets_a_valid_answer(scenario_id: str) -> None:
    acknowledgment, adjudication = corpus.load_inputs(scenario_id)
    result = classify(scenario_id, acknowledgment, adjudication)
    assert result.scenario_id == scenario_id
    assert_valid(result)
    assert (result.root_cause == "frontend_rejection") == (adjudication is None) == (not acknowledgment.accepted)


def test_run_split_answers_each_dev_scenario_once_and_the_same_way_twice() -> None:
    first, second = corpus.run_split("dev"), corpus.run_split("dev")
    assert tuple(r.scenario_id for r in first) == DEV
    assert first == second


# ---------------------------------------------------------------- architecture


def test_the_baseline_imports_nothing_from_the_agent_tools_or_review() -> None:
    """The baseline is a separate system from the agent: it shares the schema, the code loader and the 835 parser."""
    allowed = ("triage", "triage.schema", "triage.codes", "triage.x12.parse_835", "triage.baseline")
    paths = sorted((ROOT / "src/triage/baseline").glob("*.py"))
    assert paths
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                if name.split(".")[0] == "triage":
                    assert name in allowed or name.startswith("triage.baseline."), (path.name, name)
