"""Diagnostics — the structured error currency of the pipeline.

Validation (S4) emits `Diagnostic` objects; repair (S5) consumes them and
routes each to the smallest-scope fix (L0 deterministic / L1 field-scoped /
L2 stage re-gen). Because diagnostics are typed and carry a `path` and `code`,
repair can target the exact broken location instead of blindly retrying.

Scaffolding only: type definitions, no validation logic.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class Severity(str, Enum):
    """How serious a diagnostic is."""

    ERROR = "error"  # hard: spec cannot ship until resolved
    WARNING = "warning"  # soft: may be auto-assumed / logged


class RepairTier(str, Enum):
    """Which repair strategy a diagnostic should route to."""

    L0_DETERMINISTIC = "L0"  # fixable in pure code (default, drop, canonicalize)
    L1_FIELD_SCOPED = "L1"  # tiny scoped LLM patch
    L2_STAGE_REGEN = "L2"  # re-run a single stage with the error as context


class Diagnostic(BaseModel):
    """A single problem found in an IR/spec, located precisely for repair."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(description="Stable machine code, e.g. 'FK_TARGET_MISSING'.")
    severity: Severity = Field(description="error | warning.")
    stage: str = Field(description="Which validation tier raised it, e.g. 'referential'.")
    path: str = Field(
        description="JSON path to the offending node, e.g. 'db.tables[2].columns[0]'."
    )
    message: str = Field(description="Human-readable description.")
    repair_tier: RepairTier = Field(
        description="Smallest repair scope expected to resolve this."
    )
    fix_hint: Optional[str] = Field(
        default=None, description="Optional hint to guide deterministic/LLM repair."
    )


class Verdict(BaseModel):
    """Aggregate result of a validation pass over a spec."""

    model_config = ConfigDict(extra="forbid")

    ok: bool = Field(description="True iff there are zero ERROR-severity diagnostics.")
    diagnostics: List[Diagnostic] = Field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for d in self.diagnostics if d.severity == Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for d in self.diagnostics if d.severity == Severity.WARNING)
