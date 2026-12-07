"""Shared pytest setup. Gate 1b (decisions/gate-1b.md): Hypothesis runs derandomized in CI, so property tests
are repeatable run to run; locally they keep exploring random examples."""

import os

from hypothesis import settings

settings.register_profile("ci", derandomize=True)
if os.environ.get("CI"):
    settings.load_profile("ci")
