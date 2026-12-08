"""Corpus invariants (E3.4), the tests behind CI job `invariants` (which runs only this file).

They read the COMMITTED corpus in data/x12/ (the files a reader of the repo gets), parse every 835 back into the
canonical remit and check, from the parsed values and not from the simulator's word:
  - every remit balances per line, per claim and in total (CLAUDE.md invariant 6; gates.yaml balancing_failures_max);
  - every code in the corpus is in data/codes/ (invariant 8);
  - no provider ID is a valid NPI and no name is a real name (invariant 8 and SPEC §3).

Each check is a function that returns the failures it found, and a test feeds it a deliberately broken input, so the
check is shown able to fail. Labels, scenarios and gates.yaml are never edited to make a test pass (invariant 9).
"""

import json
import os
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from data.generator import universe as uni
from triage import codes
from triage.schema import ZERO, Acknowledgment, Remit
from triage.x12.parse_835 import parse_835

ROOT = Path(__file__).resolve().parents[2]
COMMITTED = ROOT / "data" / "x12"
GATES = yaml.safe_load((ROOT / "scoring" / "gates.yaml").read_text())
SCENARIOS = sorted(p.name for p in COMMITTED.glob("S-*") if p.is_dir())
D = Decimal


@pytest.fixture(scope="module")
def universe() -> uni.Universe:
    return uni.load_universe()


def _files(sid: str) -> dict[str, str]:
    return {p.name: p.read_text() for p in (COMMITTED / sid).iterdir()}


def _remits(universe: uni.Universe) -> dict[str, Remit]:
    out = {}
    for sid in SCENARIOS:
        path = COMMITTED / sid / "835.edi"
        if path.exists():
            out[sid] = parse_835(path.read_text(), patient_ids=universe.patient_ids_by_member(),
                                 payee_ids=universe.payee_ids())
    return out


def _acks() -> dict[str, Acknowledgment]:
    return {sid: Acknowledgment.model_validate_json((COMMITTED / sid / "277ca.json").read_text()) for sid in SCENARIOS}


def test_the_committed_corpus_has_the_scenario_count_the_gates_name() -> None:
    assert len(SCENARIOS) == GATES["corpus"]["scenarios"]


# ------------------------------------------------------------------ invariant 6: every remit balances


def balance_failures(remit: Remit) -> list[str]:
    """Every way a remit fails SPEC §3: per line, per claim, patient responsibility, and remit total = sum of claims."""
    bad = []
    if remit.payment_amount != sum((c.paid for c in remit.claims), ZERO):
        bad.append("remit total is not the sum of claim payments")
    for claim in remit.claims:
        if claim.charge - claim.paid != sum((a.amount for a in claim.all_adjustments()), ZERO):
            bad.append(f"{claim.claim_id}: claim charge - paid != sum of adjustments")
        if claim.charge != sum((ln.charge for ln in claim.lines), ZERO):
            bad.append(f"{claim.claim_id}: claim charge != sum of line charges")
        if claim.paid != sum((ln.paid for ln in claim.lines), ZERO):
            bad.append(f"{claim.claim_id}: claim paid != sum of line payments")
        if claim.patient_responsibility != sum((a.amount for a in claim.all_adjustments() if a.group == "PR"), ZERO):
            bad.append(f"{claim.claim_id}: patient responsibility != sum of PR adjustments")
        for line in claim.lines:
            if line.charge - line.paid != sum((a.amount for a in line.adjustments), ZERO):
                bad.append(f"{claim.claim_id} line {line.line_no}: charge - paid != sum of adjustments")
    return bad


def test_every_generated_remit_balances_and_the_failure_count_is_the_gates_maximum(universe: uni.Universe) -> None:
    remits = _remits(universe)
    assert remits  # rejected claims have no 835 (test_generator.py pins which)
    failures = {sid: balance_failures(r) for sid, r in remits.items() if balance_failures(r)}
    assert sum(len(v) for v in failures.values()) <= GATES["hard"]["balancing_failures_max"], failures


def test_the_balance_check_can_fail_on_a_line_a_claim_and_a_total(universe: uni.Universe) -> None:
    """Counter-examples built from a real parsed remit by bumping one amount; frozen models are rebuilt with
    model_construct so that the schema validators do not stop us from making the broken input."""
    remit = next(r for r in _remits(universe).values() if r.claims[0].lines)
    assert balance_failures(remit) == []
    claim = remit.claims[0]
    line = claim.lines[0]
    bumped = D("0.01")
    bad_line = line.model_construct(**{**dict(line), "paid": line.paid + bumped})
    bad_claim = claim.model_construct(**{**dict(claim), "lines": (bad_line, *claim.lines[1:])})
    assert any("line" in f for f in balance_failures(remit.model_construct(**{**dict(remit), "claims": (bad_claim,)})))
    bad_claim2 = claim.model_construct(**{**dict(claim), "paid": claim.paid + bumped})
    assert any("claim" in f for f in balance_failures(remit.model_construct(**{**dict(remit), "claims": (bad_claim2,)})))
    bad_total = remit.model_construct(**{**dict(remit), "payment_amount": remit.payment_amount + bumped})
    assert any("remit total" in f for f in balance_failures(bad_total))


def test_every_837p_total_charge_is_the_sum_of_its_service_lines() -> None:
    for sid in SCENARIOS:
        edi = _files(sid)["837p.edi"]
        segments = [s.split("*") for s in edi.split("~")]
        clm = [s for s in segments if s[0] == "CLM"]
        sv1 = [s for s in segments if s[0] == "SV1"]
        assert len(clm) == 1, sid
        assert D(clm[0][2]) == sum((D(s[2]) for s in sv1), ZERO), sid


# ------------------------------------------------------------------ invariant 8: every code is from data/codes/


def code_failures(remit: Remit | None, ack: Acknowledgment) -> list[str]:
    """Codes found in the remit and the acknowledgment that are not in data/codes/."""
    bad = [f"claim status category {ack.status_category}"] * (ack.status_category not in codes.codes("claim_status_category"))
    bad += [f"claim status code {ack.status_code}"] * bool(codes.missing("claim_status", [ack.status_code]))
    if remit is not None:
        for claim in remit.claims:
            bad += [f"RARC {r}" for r in codes.missing("rarc", claim.claim_rarcs)]
            bad += [f"group {a.group}" for a in claim.all_adjustments() if codes.missing("group", [a.group])]
            bad += [f"CARC {a.carc}" for a in claim.all_adjustments() if codes.missing("carc", [a.carc])]
            for line in claim.lines:
                bad += [f"procedure {line.procedure_code}"] * bool(codes.missing("procedure", [line.procedure_code]))
                bad += [f"RARC {r}" for r in codes.missing("rarc", line.rarcs)]
    return bad


def test_every_group_carc_rarc_procedure_and_claim_status_in_the_corpus_is_in_data_codes(universe: uni.Universe) -> None:
    remits, acks = _remits(universe), _acks()
    for sid in SCENARIOS:
        assert code_failures(remits.get(sid), acks[sid]) == [], sid


def test_the_code_check_can_fail_on_an_unknown_carc_group_rarc_procedure_and_status(universe: uni.Universe) -> None:
    remits, acks = _remits(universe), _acks()
    sid, remit = next((s, r) for s, r in remits.items() if r.claims[0].all_adjustments() and r.claims[0].lines)
    claim = remit.claims[0]
    line = claim.lines[0]
    adj = line.adjustments[0] if line.adjustments else claim.all_adjustments()[0]
    broken_line = line.model_construct(**{**dict(line), "procedure_code": "99213", "rarcs": ("ZZ999",),
                                         "adjustments": (adj.model_construct(**{**dict(adj), "carc": "9999", "group": "XX"}),)})
    broken_claim = claim.model_construct(**{**dict(claim), "lines": (broken_line,)})
    found = code_failures(remit.model_construct(**{**dict(remit), "claims": (broken_claim,)}), acks[sid])
    assert {"procedure 99213", "RARC ZZ999", "CARC 9999", "group XX"} <= set(found)
    broken_ack = acks[sid].model_construct(**{**dict(acks[sid]), "status_category": "Z9", "status_code": "99999"})
    assert {"claim status category Z9", "claim status code 99999"} <= set(code_failures(None, broken_ack))


# ------------------------------------------------------------------ invariant 8: no real NPIs, no real names


def npi_check_digit_ok(npi: str) -> bool:
    """The NPI check digit (SPEC §3 npi_like; INFERENCE: Luhn over the prefix 80840 and the 10 digits), written
    separately from triage.schema so that the test is not marking its own homework."""
    total = 0
    for position, ch in enumerate(reversed("80840" + npi)):
        digit = int(ch)
        if position % 2 == 1:
            digit *= 2
            digit = digit - 9 if digit > 9 else digit
        total += digit
    return total % 10 == 0


def provider_ids(edi: str) -> list[str]:
    """Every id carried under the NPI qualifier: NM1 ...*XX*<id> in the 837P and N1*PE*<name>*XX*<id> in the 835."""
    found = []
    for segment in edi.split("~"):
        el = segment.split("*")
        if el[0] == "NM1" and len(el) > 9 and el[8] == "XX":
            found.append(el[9])
        if el[0] == "N1" and len(el) > 4 and el[3] == "XX":
            found.append(el[4])
    return found


def test_the_npi_check_accepts_a_real_shaped_npi_and_rejects_its_neighbour() -> None:
    base = "123456789"
    valid = next(base + str(c) for c in range(10) if npi_check_digit_ok(base + str(c)))
    assert sum(npi_check_digit_ok(base + str(c)) for c in range(10)) == 1
    assert not npi_check_digit_ok(valid[:-1] + str((int(valid[-1]) + 1) % 10))


def test_no_provider_id_in_the_universe_or_in_any_generated_file_is_a_valid_npi() -> None:
    providers = yaml.safe_load((ROOT / "data" / "universe" / "providers.yaml").read_text())
    declared = [providers["billing_provider"]["npi_like"], *(r["npi_like"] for r in providers["rendering_providers"])]
    seen = []
    for sid in SCENARIOS:
        files = _files(sid)
        seen += provider_ids(files["837p.edi"]) + provider_ids(files["277ca.edi"])
        seen += provider_ids(files["835.edi"]) if "835.edi" in files else []
        assert provider_ids(files["277ca.edi"]), f"{sid}: the 277CA carries no NPI-qualified id, so the scan reads nothing"
    assert declared and seen
    for npi in {*declared, *seen}:
        assert re.fullmatch(r"[0-9]{10}", npi), npi
        assert not npi_check_digit_ok(npi), f"{npi} passes the NPI check digit"
    assert set(seen) <= set(declared)


def test_every_name_in_every_generated_file_is_one_of_the_invented_universe_names() -> None:
    """Without embedding any list of real names: the names a file may carry are exactly those the universe invented
    (and all universe records are marked synthetic). Real names are the denylist check's job (next test)."""
    patients = yaml.safe_load((ROOT / "data" / "universe" / "patients.yaml").read_text())
    assert patients["synthetic"] is True and all(p["synthetic"] is True for p in patients["patients"])
    allowed = set()
    for p in patients["patients"]:
        first, last = p["name"].split(" ", 1)
        allowed.add((last.lower(), first.lower()))
    for sid in SCENARIOS:
        files = _files(sid)
        for edi in (files["837p.edi"], files.get("835.edi", "")):
            for segment in edi.split("~"):
                el = segment.split("*")
                if el[0] == "NM1" and el[1] in ("IL", "QC"):
                    assert (el[3].lower(), el[4].lower()) in allowed, (sid, "a name outside the universe")
        assert json.loads(files["meta.json"])["synthetic"] is True


def test_the_redaction_check_finds_no_real_name_when_a_denylist_is_available() -> None:
    """scripts/redaction_check.py reads REDACTION_DENYLIST (CI secret) or .redaction-denylist (gitignored). Without
    either, the script skips locally and this test skips with it: it proves nothing then, and CI is the authority."""
    if not os.environ.get("REDACTION_DENYLIST") and not (ROOT / ".redaction-denylist").exists():
        pytest.skip("no denylist available here; the redaction check in CI is authoritative")
    result = subprocess.run([sys.executable, "scripts/redaction_check.py"], check=False, cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout
