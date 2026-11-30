"""Loader for the frozen code subsets in data/codes/ (shared file; owner: lane:sim, story E2.1).

Bootstrap stub: the minimal loader every lane needs. Other lanes import it; they never write their own.
"""

from __future__ import annotations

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


def codes(code_set: str) -> frozenset[str]:
    data = load(code_set)
    return frozenset(str(k) for k in data["codes"])


@cache
def mapping() -> dict:
    """The (group, CARC [, RARC]) → root-cause mapping. For the baseline and data tests; never a tool."""
    return yaml.safe_load((CODES_DIR / "mapping.yaml").read_text())
