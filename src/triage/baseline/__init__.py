"""The strengthened rule-based baseline the agent must beat (SPEC §10, §11 gate 4)."""

from triage.baseline import corpus
from triage.baseline.router import BaselineResult, classify

__all__ = ["BaselineResult", "classify", "corpus"]
