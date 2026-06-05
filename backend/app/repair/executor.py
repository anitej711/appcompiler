"""RepairExecutor — applies a plan to a *copy* and merges scoped fixes back.

Algorithm:
  1. Deep-copy the spec (the original is never mutated).
  2. Hash each top-level section so we can prove what stayed untouched.
  3. Fixpoint loop (bounded): plan -> apply scoped strategies -> re-validate.
     An iteration is accepted only if the CRITICAL count strictly decreases;
     otherwise the loop stops (guaranteed termination). If deterministic
     strategies stall and a regenerator (L2) is available, try it once.
  4. Diff section hashes to report touched vs untouched sections.

The result is the merged spec plus an explainable RepairReport.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from ..canonical import canonical_dumps
from ..ir.appspec import AppSpec
from ..validation import ValidationEngine
from ..validation.models import Severity, ValidationError, ValidationReport
from .models import (
    SECTIONS,
    RepairContext,
    RepairReport,
)
from .planner import RepairPlanner

_engine = ValidationEngine()


def _section_hash(spec: AppSpec, section: str) -> str:
    return canonical_dumps(getattr(spec, section).model_dump(mode="json"))


def _critical(errors: List[ValidationError]) -> List[ValidationError]:
    return [e for e in errors
            if (e.severity.value if hasattr(e.severity, "value") else e.severity)
            == Severity.CRITICAL.value]


class RepairExecutor:
    def __init__(self, planner: Optional[RepairPlanner] = None) -> None:
        self.planner = planner or RepairPlanner()

    def execute(
        self,
        spec: AppSpec,
        report: ValidationReport,
        ctx: RepairContext,
        max_iterations: int,
    ) -> tuple[AppSpec, RepairReport]:
        working = spec.model_copy(deep=True)
        before = {s: _section_hash(working, s) for s in SECTIONS}

        why = [f"{_code(e)}: {e.message}" for e in _critical(report.errors)]
        first_plan = self.planner.plan(report.errors)

        all_changes = []
        iterations = 0
        current = report

        while not current.valid and iterations < max_iterations:
            iterations += 1
            prev_critical = current.critical_count
            plan = self.planner.plan(current.errors)

            if not plan.operations:
                # Deterministic strategies cannot help -> try L2 regeneration once.
                regenerated = self._try_regenerate(working, current, ctx)
                if regenerated is not None:
                    working = regenerated
                    current = _engine.validate_spec(working)
                    continue
                break

            # Apply each applicable strategy, in priority order, to the live spec.
            for strat in sorted(self.planner.strategies, key=lambda s: s.priority):
                matched = [e for e in _critical(current.errors) if strat.applies_to(e)]
                if not matched:
                    continue
                all_changes.extend(strat.repair(working, matched, ctx))

            current = _engine.validate_spec(working)
            if current.critical_count >= prev_critical:
                break  # no progress -> stop (termination guarantee)

        after = {s: _section_hash(working, s) for s in SECTIONS}
        touched = [s for s in SECTIONS if before[s] != after[s]]
        untouched = [s for s in SECTIONS if before[s] == after[s]]

        report_out = RepairReport(
            success=current.valid,
            iterations=iterations,
            why=why,
            changes=all_changes,
            touched_sections=touched,
            untouched_sections=untouched,
            residual_errors=_critical(current.errors),
            plan=first_plan,
        )
        return working, report_out

    def _try_regenerate(
        self, spec: AppSpec, report: ValidationReport, ctx: RepairContext
    ) -> Optional[AppSpec]:
        if ctx.regenerator is None:
            return None
        candidate = ctx.regenerator(spec, report.to_verdict())
        if candidate is None:
            return None
        # Only accept if it strictly reduces critical errors.
        if _engine.validate_spec(candidate).critical_count < report.critical_count:
            return candidate
        return None


def _code(e: ValidationError) -> str:
    return e.error_code.value if hasattr(e.error_code, "value") else e.error_code
