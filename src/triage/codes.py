"""Loader for the frozen code subsets in data/codes/ (shared file; owner: lane:sim, story E2.1).

Other lanes import it; they never write their own. `codes(name)` is the membership set for one kind of code;
`missing(name, values)` is the check behind "every code a rule emits exists in data/codes/" (CLAUDE.md invariant 8).
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache
from pathlib import Path

import yaml

CODES_DIR = Path(__file__).resolve().parents[2] / "data" / "codes"
CODE_SETS = ("group", "carc", "rarc", "claim_status", "hcpcs_l2", "zz_fictional", "icd10cm")


@cache
def load(code_set: str) -> dict:
    """Return the parsed YAML for one code set (claim_status returns both categories and codes)."""
    if code_set not in CODE_SETS:
        raise KeyError(f"unknown code set {code_set!r}")
    return yaml.safe_load((CODES_DIR / f"{code_set}.yaml").read_text())


@cache
def codes(code_set: str) -> frozenset[str]:
    """The codes in one set. Besides CODE_SETS, two derived sets exist: `procedure` (HCPCS Level II plus the
    fictional ZZ codes: everything a service line may carry) and `claim_status_category` (277CA categories)."""
    if code_set == "procedure":
        return codes("hcpcs_l2") | codes("zz_fictional")
    if code_set == "claim_status_category":
        return frozenset(str(k) for k in load("claim_status")["categories"])
    return frozenset(str(k) for k in load(code_set)["codes"])


def rejection_categories() -> frozenset[str]:
    """277CA status categories that mean the claim was rejected at the front end."""
    return frozenset(str(k) for k, row in load("claim_status")["categories"].items() if row["rejection"])


def missing(code_set: str, values: Iterable[str]) -> tuple[str, ...]:
    """The values that are not in the code set, in input order. Empty means every value is a known code."""
    known = codes(code_set)
    return tuple(v for v in values if v not in known)


@cache
def mapping() -> dict:
    """The (group, CARC [, RARC]) → root-cause mapping. For the baseline and data tests; never a tool."""
    return yaml.safe_load((CODES_DIR / "mapping.yaml").read_text())
