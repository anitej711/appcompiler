"""RepairPlanner — inspects validation errors and decides what to repair.

Maps each CRITICAL error to the strategy/section that handles it, producing a
RepairPlan. Errors no strategy can handle are surfaced as `unhandled_errors`
(these are the cases that require L2 stage regeneration). Warnings/INFO never
trigger repair.
"""

from __future__ import annotations

from typing import Dict, List

from ..validation.models import Severity, ValidationError
from .models import RepairOperation, RepairPlan, RepairStrategy
from .strategies import REGISTRY


class RepairPlanner:
    def __init__(self, strategies: List[RepairStrategy] | None = None) -> None:
        self.strategies = strategies if strategies is not None else REGISTRY

    def plan(self, errors: List[ValidationError]) -> RepairPlan:
        critical = [e for e in errors if _sev(e) == Severity.CRITICAL.value]

        operations: List[RepairOperation] = []
        triggering: List[ValidationError] = []
        handled_ids: set = set()

        for strat in sorted(self.strategies, key=lambda s: s.priority):
            matched = [e for e in critical if strat.applies_to(e)]
            if not matched:
                continue
            operations.append(
                RepairOperation(
                    strategy=strat.name,
                    section=strat.section,
                    tier=strat.tier,
                    error_codes=sorted({_code(e) for e in matched}),
                    rationale=f"{strat.name} handles {sorted({_code(e) for e in matched})} "
                              f"in section '{strat.section.value}'.",
                )
            )
            for e in matched:
                triggering.append(e)
                handled_ids.add(id(e))

        unhandled = [e for e in critical if id(e) not in handled_ids]
        # De-duplicate triggering errors while preserving order.
        seen: set = set()
        unique_trigger = []
        for e in triggering:
            if id(e) not in seen:
                seen.add(id(e))
                unique_trigger.append(e)

        return RepairPlan(
            operations=operations,
            triggering_errors=unique_trigger,
            unhandled_errors=unhandled,
        )


def _sev(e: ValidationError) -> str:
    return e.severity.value if hasattr(e.severity, "value") else e.severity


def _code(e: ValidationError) -> str:
    return e.error_code.value if hasattr(e.error_code, "value") else e.error_code
