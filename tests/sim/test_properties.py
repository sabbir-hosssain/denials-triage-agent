"""E2.5 (#23): the simulator is deterministic and everything it adjudicates balances (docs/SPEC.md §3, §5).

Hypothesis invents payers and claims. A payer is a random, randomly ordered subset of the twelve rule types
with invented parameters, written to YAML and loaded through the E2.1 loader, so every generated payer is a
valid payer file; nothing here reads data/universe/ (lane:data). The emit codes are fixed and come from
data/codes/, because the properties are about amounts and repeatability, not about which code is emitted.

Nothing here pins an amount, a status or a rule: the tests state what must hold for any input, so they keep
passing when a payer file, a fee or a rounding rule changes. A claim the engine refuses to price (decisions/68.md:
a denied line next to payable lines that pay 0.00 has no status the schema accepts) produces no adjudication and
is left out of the remit; the tests do not pin that refusal either.

The simulator has no remit builder yet (the generator, E3.3, assembles remits), so the remit-level check builds
the canonical Remit here from the engine's adjudications (decisions/23.md).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from triage.schema import ZERO, Claim, ClaimAdjudication, Coverage, Party, Remit, ServiceLine
from triage.sim import engine, frontend, pricing, rules

CODES = ("ZZ003", "ZZ004", "ZZ030")
MEMBER_ID = "SHA00000001"
DAY0 = date(2026, 3, 2)
CENT = Decimal("0.01")


# --- strategies: payers ------------------------------------------------------------------------------------

def emit(group: str, carc: str, *rarcs: str) -> dict:
    return {"group": group, "carc": carc} | ({"rarcs": list(rarcs)} if rarcs else {})


def money(low: int, high: int) -> st.SearchStrategy[str]:
    return st.integers(min_value=low, max_value=high).map(lambda cents: f"{Decimal(cents) / 100:.2f}")


code_lists = st.lists(st.sampled_from(CODES), min_size=1, unique=True)
pairs = st.fixed_dictionaries({"primary": st.sampled_from(CODES), "included": st.sampled_from(CODES)})
rates = st.integers(min_value=0, max_value=10_000).map(lambda n: f"{Decimal(n) / 10_000:.4f}")


@st.composite
def cost_shares(draw: st.DrawFn) -> dict:
    rule: dict = {}
    parts = (("deductible", "emit_deductible", money(0, 30_000), "1"), ("copay", "emit_copay", money(0, 30_000), "3"),
             ("coinsurance_rate", "emit_coinsurance", rates, "2"))
    for key, emit_key, values, carc in parts:
        if draw(st.booleans()):
            rule |= {key: draw(values), emit_key: emit("PR", carc)}
    return rule


# rule type -> the rule's parameters (everything but id and type), as config/payer_rules.schema.json shapes them
RULE_PARAMS: dict[str, st.SearchStrategy[dict]] = {
    "frontend_member_id_format": st.just({"pattern": "SHA[0-9]{8}",
                                          "emit": {"status_category": "A7", "status_code": "164"}}),
    "coverage_window": st.just({"emit_before": emit("CO", "26"), "emit_after": emit("CO", "27")}),
    "prior_auth_required": st.fixed_dictionaries({"codes": code_lists, "emit": st.just(emit("CO", "197"))}),
    "timely_filing_days": st.fixed_dictionaries({"days": st.integers(1, 120), "emit": st.just(emit("CO", "29"))}),
    "duplicate_window_days": st.fixed_dictionaries({"days": st.integers(0, 30), "emit": st.just(emit("CO", "18"))}),
    "non_covered_codes": st.fixed_dictionaries(
        {"codes": code_lists, "emit": st.sampled_from(["CO", "PR"]).map(lambda group: emit(group, "96", "N130"))}),
    "bundling_pairs": st.fixed_dictionaries({"pairs": st.lists(pairs, min_size=1, max_size=2),
                                             "emit": st.just(emit("CO", "97", "M15"))}),
    "requires_info": st.fixed_dictionaries(
        {"codes": code_lists, "emit": st.just(emit("CO", "16", "M76"))},
        optional={"requires": st.sampled_from(["prior_auth_ref", "modifier", "second_diagnosis"])}),
    "cob_secondary": st.just({"emit": emit("OA", "22")}),
    "fee_schedule": st.fixed_dictionaries({"allowed": st.fixed_dictionaries({code: money(0, 30_000) for code in CODES}),
                                           "emit": st.just(emit("CO", "45"))}),
    "cost_share": cost_shares(),
}


@st.composite
def payer_files(draw: st.DrawFn) -> dict:
    """The content of one payer file: some of the rule types, in any order."""
    types = draw(st.lists(st.sampled_from(sorted(RULE_PARAMS)), min_size=1, unique=True))
    rule_list = [{"id": f"A-{n:02d}", "type": rule_type, **draw(RULE_PARAMS[rule_type])}
                 for n, rule_type in enumerate(types, start=1)]
    return {"payer_id": "SH-PLAN-A", "name": "SH Plan A", "plan_type": "commercial", "synthetic": True,
            "rules": rule_list}


# --- strategies: claims ------------------------------------------------------------------------------------

@st.composite
def service_lines(draw: st.DrawFn, line_no: int) -> ServiceLine:
    return ServiceLine(
        line_no=line_no,
        procedure_code=draw(st.sampled_from(CODES)),
        modifiers=draw(st.sampled_from([(), ("GT",)])),
        units=Decimal(draw(st.sampled_from(["1", "2", "0.5", "1.25"]))),
        charge=draw(st.integers(min_value=1, max_value=50_000).map(lambda cents: Decimal(cents) / 100)),
        service_date=DAY0 + timedelta(days=draw(st.sampled_from([-90, 0, 0, 1, 5, 40]))),
    )


@st.composite
def claims(draw: st.DrawFn, claim_id: str, member_ids: st.SearchStrategy[str]) -> Claim:
    lines = tuple(draw(service_lines(n)) for n in range(1, draw(st.integers(1, 4)) + 1))
    return Claim(
        claim_id=claim_id,
        billing_provider=Party(id="PRV-01", name="TeleHealthSH", role="billing_provider", npi_like="1000000001",
                               tax_id_like="900000001"),
        patient=Party(id=draw(st.sampled_from(["PAT-001", "PAT-002"])), name="Synthetic Patient", role="patient",
                      birth_date=date(1980, 1, 2)),
        coverage=Coverage(payer_id="SH-PLAN-A", member_id=draw(member_ids), plan_type="commercial",
                          effective_from=date(2026, 1, 1),
                          effective_to=draw(st.sampled_from([None, DAY0, date(2026, 3, 31)])),
                          is_primary=draw(st.booleans())),
        diagnoses=draw(st.sampled_from([("J06.9",), ("J06.9", "R51.9")])),
        lines=lines,
        total_charge=sum((ln.charge for ln in lines), ZERO),
        submitted_on=DAY0 + timedelta(days=draw(st.sampled_from([3, 45, 200]))),
        prior_auth_ref=draw(st.sampled_from([None, " ", "AUTH-0001"])),
        frequency_code=draw(st.sampled_from(["1", "7"])),
    )


def batches(*member_ids: str) -> st.SearchStrategy[tuple[Claim, ...]]:
    """One to four claims sent to the payer in order; each later claim sees the earlier ones as history. Member
    IDs are drawn from those given; with none given every claim carries one the front end accepts."""
    drawn = st.sampled_from(member_ids or (MEMBER_ID,))
    return st.integers(1, 4).flatmap(
        lambda n: st.tuples(*(claims(f"CLM-{i:04d}", drawn) for i in range(1, n + 1))))


# --- running the simulator ---------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def payer_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("payers")


def load(directory: Path, payer_file: dict) -> rules.PayerRules:
    """Write the payer file and read it back with the real loader: a fresh PayerRules on every call."""
    path = directory / "plan_a.yaml"
    path.write_text(yaml.safe_dump(payer_file, sort_keys=False))
    return rules.load_payer(path)


def rebuilt(batch: tuple[Claim, ...]) -> tuple[Claim, ...]:
    """Equal claims that share no object with the originals."""
    return tuple(Claim.model_validate_json(claim.model_dump_json()) for claim in batch)


def simulate(claim: Claim, payer: rules.PayerRules, history: tuple[Claim, ...], seed: int) -> str:
    """Everything the simulator says about one claim, as JSON text in the order the simulator produced it."""
    front = frontend.apply_frontend(claim, payer, seed)
    out: dict = {"acknowledgment": front.acknowledgment.model_dump(mode="json"), "frontend_rule_id": front.rule_id}
    if front.acknowledgment.accepted:
        try:
            result = engine.adjudicate(claim, payer, history, seed)
        except pricing.PricingError as exc:
            out["refused"] = str(exc)
        else:
            out |= {"adjudication": result.adjudication.model_dump(mode="json"), "rule_ids": result.rule_ids,
                    "pricing_rule_ids": result.pricing_rule_ids}
    return json.dumps(out)


def adjudicated(batch: tuple[Claim, ...], payer: rules.PayerRules, seed: int) -> list[tuple[Claim, ClaimAdjudication]]:
    """(claim, its adjudication) for every claim of the batch the engine adjudicates, in order."""
    done = []
    for position, claim in enumerate(batch):
        try:
            done.append((claim, engine.adjudicate(claim, payer, batch[:position], seed).adjudication))
        except pricing.PricingError:
            pass  # decisions/68.md: a denied line plus payable lines that pay 0.00; no adjudication exists
    return done


def remit_for(payer: rules.PayerRules, adjudications: tuple[ClaimAdjudication, ...], payee: Party) -> Remit:
    """One payment for the batch. The total is summed by code; the Remit validators must accept it as it is."""
    total = sum((adj.paid for adj in adjudications), ZERO)
    return Remit(
        payer=Party(id=payer.payer_id, name=payer.name, role="payer"),
        payee=payee,
        payment_amount=total,
        payment_method="NON" if total == ZERO else "CHK",
        payment_date=date(2026, 3, 20),
        trace_number="TRN0000001",
        claims=adjudications,
    )


# --- what "balances" means ---------------------------------------------------------------------------------

def total_of(amounts) -> Decimal:
    return sum(amounts, ZERO)


def assert_whole_cents(*amounts: Decimal) -> None:
    assert all(type(amount) is Decimal and amount == amount.quantize(CENT) for amount in amounts)


def assert_claim_balances(adj: ClaimAdjudication, sent: Claim) -> None:
    """SPEC §3 at line and claim level, worked out here and not left to the schema validators."""
    assert [(ln.line_no, ln.charge) for ln in adj.lines] == [(ln.line_no, ln.charge) for ln in sent.lines]
    for ln in adj.lines:
        assert_whole_cents(ln.charge, ln.allowed, ln.paid, *(a.amount for a in ln.adjustments))
        assert ln.charge - ln.paid == total_of(a.amount for a in ln.adjustments)  # every line balances
        assert ZERO <= ln.paid <= ln.charge
        assert all(a.amount > ZERO for a in ln.adjustments)  # Build 3 writes no reversals and no 0.00 reasons
    every = adj.all_adjustments()
    assert_whole_cents(adj.charge, adj.paid, adj.patient_responsibility, *(a.amount for a in adj.claim_adjustments))
    assert adj.charge == sent.total_charge == total_of(ln.charge for ln in adj.lines)
    assert adj.charge - adj.paid == total_of(a.amount for a in every)  # every claim balances
    assert adj.paid == total_of(ln.paid for ln in adj.lines) - total_of(a.amount for a in adj.claim_adjustments)
    assert adj.patient_responsibility == total_of(a.amount for a in every if a.group == "PR")
    assert ClaimAdjudication.model_validate_json(adj.model_dump_json()) == adj  # and survives the JSON round trip


def assert_remit_balances(remit: Remit) -> None:
    """SPEC §3 at remit level: the payment is the claim payments, which are the charges less every adjustment."""
    assert_whole_cents(remit.payment_amount)
    assert remit.payment_amount == total_of(claim.paid for claim in remit.claims)
    assert remit.payment_amount == (total_of(claim.charge for claim in remit.claims)
                                    - total_of(a.amount for claim in remit.claims for a in claim.all_adjustments()))
    assert (remit.payment_method == "NON") == (remit.payment_amount == ZERO)
    assert Remit.model_validate_json(remit.model_dump_json()) == remit


def assert_batch_balances(batch: tuple[Claim, ...], payer: rules.PayerRules, seed: int) -> Remit:
    done = adjudicated(batch, payer, seed)
    for claim, adj in done:
        assert_claim_balances(adj, claim)
    remit = remit_for(payer, tuple(adj for _, adj in done), batch[0].billing_provider)
    assert_remit_balances(remit)
    return remit


# --- a fixed batch: one claim of each status, for the tests that need known ground ---------------------------

FIXED_PAYER = {
    "payer_id": "SH-PLAN-A", "name": "SH Plan A", "plan_type": "commercial", "synthetic": True,
    "rules": [
        {"id": "A-01", "type": "frontend_member_id_format", "pattern": "SHA[0-9]{8}",
         "emit": {"status_category": "A7", "status_code": "164"}},
        {"id": "A-02", "type": "non_covered_codes", "codes": ["ZZ030"], "emit": emit("CO", "96", "N130")},
        {"id": "A-03", "type": "bundling_pairs", "pairs": [{"primary": "ZZ003", "included": "ZZ004"}],
         "emit": emit("CO", "97", "M15")},
        # Pricing is spread over five rules so that several fire on one claim: an output that followed set or
        # dict hashing anywhere would then differ between hash seeds.
        {"id": "A-04", "type": "fee_schedule", "allowed": {"ZZ003": "80.00", "ZZ030": "12.00"},
         "emit": emit("CO", "45")},
        {"id": "A-05", "type": "cost_share", "deductible": "10.00", "emit_deductible": emit("PR", "1")},
        {"id": "A-06", "type": "fee_schedule", "allowed": {"ZZ004": "55.55"}, "emit": emit("CO", "45")},
        {"id": "A-07", "type": "cost_share", "copay": "20.00", "emit_copay": emit("PR", "3")},
        {"id": "A-08", "type": "cost_share", "coinsurance_rate": "0.15", "emit_coinsurance": emit("PR", "2")},
    ],
}


def fixed_claim(claim_id: str, *codes_and_charges: tuple[str, str], member_id: str = MEMBER_ID) -> Claim:
    lines = tuple(ServiceLine(line_no=n, procedure_code=code, units=Decimal("1.25"), charge=Decimal(charge),
                              service_date=DAY0) for n, (code, charge) in enumerate(codes_and_charges, start=1))
    return Claim(
        claim_id=claim_id,
        billing_provider=Party(id="PRV-01", name="TeleHealthSH", role="billing_provider", npi_like="1000000001",
                               tax_id_like="900000001"),
        patient=Party(id="PAT-001", name="Synthetic Patient", role="patient", birth_date=date(1980, 1, 2)),
        coverage=Coverage(payer_id="SH-PLAN-A", member_id=member_id, plan_type="commercial",
                          effective_from=date(2026, 1, 1)),
        diagnoses=("J06.9",),
        lines=lines,
        total_charge=sum((ln.charge for ln in lines), ZERO),
        submitted_on=DAY0 + timedelta(days=3),
    )


FIXED_BATCH = (
    fixed_claim("CLM-0001", ("ZZ003", "140.10"), ("ZZ004", "99.99")),  # ZZ004 is bundled into ZZ003: one line denied
    fixed_claim("CLM-0002", ("ZZ004", "99.99")),  # no primary on the claim: nothing denied
    fixed_claim("CLM-0003", ("ZZ030", "35.50")),  # non-covered: denied
)
REJECTED = fixed_claim("CLM-0004", ("ZZ003", "140.10"), member_id="NOT-A-MEMBER")


# --- balancing ---------------------------------------------------------------------------------------------

@settings(deadline=None)
@given(payer_file=payer_files(), batch=batches(), seed=st.integers(min_value=0, max_value=2**32))
def test_every_generated_adjudication_balances_at_line_claim_and_remit_level(
    payer_dir: Path, payer_file: dict, batch: tuple[Claim, ...], seed: int
) -> None:
    assert_batch_balances(batch, load(payer_dir, payer_file), seed)


def test_the_balance_checks_see_paid_partially_paid_and_denied_claims(payer_dir: Path) -> None:
    """The property above is not vacuous: its checks run on a remit that pays, and on all three statuses."""
    remit = assert_batch_balances(FIXED_BATCH, load(payer_dir, FIXED_PAYER), seed=0)
    assert {claim.status for claim in remit.claims} == {"paid", "partially_paid", "denied"}
    assert remit.payment_amount > ZERO
    assert any(a.group == "PR" for claim in remit.claims for a in claim.all_adjustments())


def test_a_remit_of_denied_claims_only_pays_nothing_and_balances(payer_dir: Path) -> None:
    remit = assert_batch_balances(FIXED_BATCH[2:], load(payer_dir, FIXED_PAYER), seed=0)
    assert (remit.payment_amount, remit.payment_method) == (ZERO, "NON")


def test_the_balance_checks_see_a_processed_claim_that_pays_nothing(payer_dir: Path) -> None:
    """Gate 1b (#68): the deductible is larger than the scheduled amount, so the claim is paid at 0.00, and the
    line, claim and remit checks all run on it."""
    payer_file = FIXED_PAYER | {"rules": [
        {"id": "A-01", "type": "fee_schedule", "allowed": {"ZZ003": "30.00"}, "emit": emit("CO", "45")},
        {"id": "A-02", "type": "cost_share", "deductible": "40.00", "emit_deductible": emit("PR", "1")},
    ]}
    batch = (fixed_claim("CLM-0001", ("ZZ003", "50.00")),)
    remit = assert_batch_balances(batch, load(payer_dir, payer_file), seed=0)
    assert [(claim.status, claim.paid) for claim in remit.claims] == [("paid", ZERO)]
    assert (remit.payment_amount, remit.payment_method) == (ZERO, "NON")


# --- determinism -------------------------------------------------------------------------------------------

@settings(deadline=None)
@given(payer_file=payer_files(), batch=batches(MEMBER_ID, "NOT-A-MEMBER"),
       seed=st.integers(min_value=0, max_value=2**32))
def test_same_claim_rules_history_and_seed_give_identical_json(
    payer_dir: Path, payer_file: dict, batch: tuple[Claim, ...], seed: int
) -> None:
    """Equal inputs built twice from scratch give the same JSON, in whatever order the claims are run."""
    payer = load(payer_dir, payer_file)
    first = [simulate(claim, payer, batch[:position], seed) for position, claim in enumerate(batch)]
    payer, batch = load(payer_dir, payer_file), rebuilt(batch)
    again = {position: simulate(batch[position], payer, batch[:position], seed)
             for position in reversed(range(len(batch)))}  # last claim first: no state carries between calls
    assert [again[position] for position in range(len(batch))] == first


def replay(case_path: str) -> str:
    """Run the batch stored in a case file (payer file, claims, seed) and return every output as one JSON text."""
    case = json.loads(Path(case_path).read_text())
    payer = load(Path(case_path).parent, case["payer"])
    batch = tuple(Claim.model_validate(claim) for claim in case["claims"])
    return json.dumps([simulate(claim, payer, batch[:position], case["seed"]) for position, claim in enumerate(batch)])


REPLAY_IN_A_NEW_PROCESS = "import sys; sys.path.insert(0, sys.argv[1]); import test_properties; " \
                          "print(test_properties.replay(sys.argv[2]))"


def test_output_is_identical_in_a_new_process_whatever_the_hash_seed(tmp_path: Path) -> None:
    """A second run shares nothing with the first, and Python's set and dict hashing differs between the runs."""
    batch = (*FIXED_BATCH, REJECTED)
    case = tmp_path / "case.json"
    case.write_text(json.dumps({"payer": FIXED_PAYER, "seed": 7,
                                "claims": [claim.model_dump(mode="json") for claim in batch]}))
    here = replay(str(case))
    assert len(json.loads(here)) == len(batch)
    for hash_seed in ("0", "1", "2", "3"):
        run = subprocess.run([sys.executable, "-c", REPLAY_IN_A_NEW_PROCESS, str(Path(__file__).parent), str(case)],
                             capture_output=True, text=True, check=True, env=os.environ | {"PYTHONHASHSEED": hash_seed})
        assert run.stdout.strip() == here
