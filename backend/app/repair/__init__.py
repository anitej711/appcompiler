"""Intelligent, section-scoped repair engine.

Never regenerates the whole application. Inspects validation errors, determines
the affected section, regenerates/fixes only that section, and merges the result
back into the existing config — then explains why, what changed, and what was
left untouched.

  RepairPlanner   inspect errors -> RepairPlan (which sections, which strategies)
  RepairExecutor  apply scoped strategies to a copy, merge, fixpoint, diff
  RepairStrategy  one scoped fix (e.g. regenerate a single missing table)
  RepairReport    explainable outcome (why / what changed / untouched)
"""

from .executor import RepairExecutor
from .models import (
    RepairChange,
    RepairContext,
    RepairOperation,
    RepairPlan,
    RepairReport,
    RepairStrategy,
    SpecSection,
)
from .planner import RepairPlanner
from .strategies import REGISTRY

__all__ = [
    "RepairPlanner",
    "RepairExecutor",
    "RepairStrategy",
    "RepairReport",
    "RepairPlan",
    "RepairChange",
    "RepairOperation",
    "RepairContext",
    "SpecSection",
    "REGISTRY",
]
