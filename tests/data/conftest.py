"""Make the repo root importable so tests can `import data.generator` (`data/` is a plain directory, not a package
installed by the project; `make corpus` runs `python -m data.generator.build` from the repo root)."""

import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
