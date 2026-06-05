"""Data model for the intelligent repair engine.

The engine never regenerates the whole application. It:
  1. inspects validation errors,
  2. maps each to the smallest affected section,
  3. regenerates / fixes only that section,
  4. merges the result back into the existing config.

These types make every step inspectable and explainable: what triggered the
repair (why), each scoped change (what changed), and which top-level sections
were left byte-identical (what remained untouched).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Callable, List, Optional, Set

from pydantic import BaseModel, ConfigDict, Field

from ..ir.appmodel import AppModelIR
from ..ir.appspec import AppSpec
from ..ir.diagnostics import RepairTier, Verdict
from ..validation.models import ValidationError

# Top-level spec sections. The unit at which we report touched vs untouched.
SECTIONS = ("db", "api", "ui", "auth")


class SpecSection(str, Enum):
    DB = "db"
    API = "api"
    UI = "ui"
    AUTH = "auth"


# --------------------------------------------------------------------------- #
#  Repair context — what strategies may use beyond the spec itself
# --------------------------------------------------------------------------- #
@dataclass
class RepairContext:
    """Side inputs available to repair strategies.

    `source_model` enables *targeted regeneration*: a single missing table can
    be re-lowered from the original AppModelIR instead of guessed or dropped.
    `regenerator` is the L2 escape hatch (re-run an upstream stage) used only
    when deterministic strategies cannot make progress.
    """

    source_model: Optional[AppModelIR] = None
    regenerator: Optional[Callable[[AppSpec, Verdict], Optional[AppSpec]]] = None


# --------------------------------------------------------------------------- #
#  Records: change / operation / plan / report
# --------------------------------------------------------------------------- #
class RepairChange(BaseModel):
    """One concrete, scoped modification the executor performed."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    section: SpecSection
    target: str = Field(description="Fine-grained location, e.g. 'db.tables[contacts]'.")
    action: str = Field(description="Verb: added | removed | regenerated | modified.")
    error_codes: List[str] = Field(default_factory=list, description="Errors this resolved.")
    reason: str
    before: Optional[str] = None
    after: Optional[str] = None


class RepairOperation(BaseModel):
    """A planned (not-yet-executed) repair, tying errors to a strategy."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    strategy: str
    section: SpecSection
    tier: RepairTier
    error_codes: List[str] = Field(default_factory=list)
    rationale: str


class RepairPlan(BaseModel):
    """The plan: which scoped operations will run, and what is unhandled."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    operations: List[RepairOperation] = Field(default_factory=list)
    triggering_errors: List[ValidationError] = Field(default_factory=list)
    unhandled_errors: List[ValidationError] = Field(default_factory=list)

    @property
    def sections_targeted(self) -> List[str]:
        return sorted({op.section if isinstance(op.section, str) else op.section.value
                       for op in self.operations})


class RepairReport(BaseModel):
    """Explainable outcome: why / what changed / what was untouched."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    success: bool
    iterations: int
    why: List[str] = Field(default_factory=list, description="Errors that triggered repair.")
    changes: List[RepairChange] = Field(default_factory=list)
    touched_sections: List[str] = Field(default_factory=list)
    untouched_sections: List[str] = Field(default_factory=list)
    residual_errors: List[ValidationError] = Field(default_factory=list)
    plan: Optional[RepairPlan] = None

    def explain(self) -> str:
        """Human-readable narrative of the repair."""
        lines: List[str] = []
        status = "succeeded" if self.success else "incomplete"
        lines.append(f"Repair {status} in {self.iterations} iteration(s).")

        lines.append("\nWHY (validation errors that triggered repair):")
        lines.extend(f"  - {w}" for w in self.why) if self.why else lines.append("  - (none)")

        lines.append("\nWHAT CHANGED (scoped edits only):")
        if self.changes:
            for c in self.changes:
                codes = ",".join(c.error_codes)
                lines.append(f"  - [{c.section}] {c.action}: {c.target}  ({codes})")
                lines.append(f"      reason: {c.reason}")
        else:
            lines.append("  - (no changes applied)")

        lines.append(f"\nTOUCHED SECTIONS: {self.touched_sections or ['none']}")
        lines.append(f"UNTOUCHED (preserved byte-for-byte): {self.untouched_sections}")

        if self.residual_errors:
            lines.append("\nRESIDUAL ERRORS (could not be repaired deterministically):")
            lines.extend(f"  - {e.error_code}: {e.message}" for e in self.residual_errors)
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
#  Strategy contract
# --------------------------------------------------------------------------- #
class RepairStrategy(ABC):
    """A scoped repair: handles specific error codes within one section.

    Strategies are *self-checking*: `repair` recomputes what is actually wrong
    from the live spec rather than trusting a possibly-stale error list, so they
    are idempotent and safe to compose in a fixpoint loop.
    """

    name: str = "strategy"
    section: SpecSection = SpecSection.DB
    tier: RepairTier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = set()
    priority: int = 100  # lower runs first

    def applies_to(self, error: ValidationError) -> bool:
        code = error.error_code
        code = code.value if hasattr(code, "value") else code
        return code in self.handles

    @abstractmethod
    def repair(
        self, spec: AppSpec, errors: List[ValidationError], ctx: RepairContext
    ) -> List[RepairChange]:
        """Mutate `spec` in place, within this strategy's section only.

        Returns the list of changes performed (possibly empty).
        """
