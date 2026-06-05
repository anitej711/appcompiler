"""S4 — Validation stage.

Thin pipeline adapter over the dedicated ValidationEngine
(`app/validation/`). The engine is the single source of truth for correctness;
this stage just runs it and bridges the rich ValidationReport to the `Verdict`
currency that the repair engine (S5) consumes.

Exposes:
  validate_spec(spec)   -> Verdict          (used by S5 repair loop)
  validate_report(spec) -> ValidationReport (rich, machine-readable)
"""

from __future__ import annotations

from typing import List, Tuple

from ..ir.appspec import AppSpec
from ..ir.diagnostics import Diagnostic, Verdict
from ..metrics import StageMetrics
from ..pipeline.base import BasePipelineStage
from ..pipeline.context import PipelineContext
from ..validation import ValidationEngine, ValidationReport

_engine = ValidationEngine()


def validate_report(spec: AppSpec) -> ValidationReport:
    """Full machine-readable validation report."""
    return _engine.validate_spec(spec)


def validate_spec(spec: AppSpec) -> Verdict:
    """Verdict adapter for the repair engine. Pure."""
    return _engine.validate_spec(spec).to_verdict()


class ValidationStage(BasePipelineStage[AppSpec, Verdict]):
    name = "s4_validate"
    input_model = AppSpec
    output_model = Verdict
    uses_llm = False

    def execute(
        self, data: AppSpec, ctx: PipelineContext, metrics: StageMetrics
    ) -> Tuple[Verdict, List[Diagnostic]]:
        report = _engine.validate_spec(data)
        verdict = report.to_verdict()
        metrics.notes = (
            f"critical={report.critical_count} "
            f"warning={report.warning_count} info={report.info_count}"
        )
        return verdict, list(verdict.diagnostics)
