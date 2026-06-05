"""Intermediate Representations (IRs) — the typed contracts between stages.

The pipeline lowers one IR into the next, and every boundary is a strict
Pydantic model so invalid data is rejected at the seam rather than flowing
downstream:

    raw prompt
        -> IntentIR     (s1_intent.py)   what the user asked for
        -> AppModelIR   (s2_design.py)   the designed app: entities/roles/rules
        -> AppSpec      (s3_schema.py)   lowered db/api/ui/auth, runnable

Diagnostics (diagnostics.py) are the structured error currency produced by
validation (S4) and consumed by repair (S5).
"""

from .appmodel import AppModelIR
from .appspec import AppSpec
from .diagnostics import Diagnostic, Severity, Verdict
from .intent import IntentIR

__all__ = [
    "IntentIR",
    "AppModelIR",
    "AppSpec",
    "Diagnostic",
    "Severity",
    "Verdict",
]
