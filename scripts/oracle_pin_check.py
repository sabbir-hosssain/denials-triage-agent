#!/usr/bin/env python3
"""CI: fail unless the x12sdk oracle is pinned to exactly the approved version, as a dev-only dependency.
The approved version lives here (a protected path), so changing it needs an architect-approved PR (SPEC §4, D4)."""
import sys
import tomllib
from pathlib import Path

APPROVED = "x12sdk==3.2.0"

data = tomllib.loads(Path("pyproject.toml").read_text())
runtime = data.get("project", {}).get("dependencies", [])
dev = data.get("dependency-groups", {}).get("dev", [])
errors = []
if any(d.replace(" ", "").lower().startswith("x12sdk") for d in runtime):
    errors.append("x12sdk is a runtime dependency; it must be dev-only")
pins = [d.replace(" ", "") for d in dev if d.replace(" ", "").lower().startswith("x12sdk")]
if pins != [APPROVED]:
    errors.append(f"dev pin is {pins or 'missing'}; expected [{APPROVED}]")
lock = Path("uv.lock")
if lock.exists():
    locked = [p.get("version") for p in tomllib.loads(lock.read_text()).get("package", []) if p.get("name") == "x12sdk"]
    if locked != [APPROVED.split("==")[1]]:
        errors.append(f"uv.lock has x12sdk {locked or 'missing'}")
if errors:
    print("oracle-pin: " + "; ".join(errors))
    sys.exit(1)
print(f"oracle-pin: ok ({APPROVED}, dev-only)")
