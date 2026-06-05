"""S5 — Repair stage.

Pipeline adapter over the intelligent repair engine (`app/repair/`). The engine
inspects validation errors, fixes only the affected sections, merges them back
into the existing spec, and produces an explainable RepairReport (why / what
changed / what stayed untouched).

Backward-compatible helpers `repair_spec` and `apply_l0` are kept so existing
callers/tests continue to work; both delegate to the engine.
"""

from __future__ import annotations

from typing import Callable, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict

from ..ir.appspec import AppSpec
from ..ir.diagnostics import Diagnostic, Verdict
from ..metrics import StageMetrics
from ..pipeline.base import BasePipelineStage
from ..pipeline.context import PipelineContext
from ..repair import RepairContext, RepairExecutor
from ..validation import ValidationEngine

_engine = ValidationEngine()
_executor = RepairExecutor()

Regenerator = Callable[[AppSpec, Verdict], Optional[AppSpec]]


class RepairRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spec: AppSpec
    verdict: Verdict


# --------------------------------------------------------------------------- #
#  Backward-compatible functional API
# --------------------------------------------------------------------------- #
def repair_spec(
    spec: AppSpec,
    verdict: Verdict,
    max_iterations: int,
    regenerator: Optional[Regenerator] = None,
    source_model=None,
) -> Tuple[AppSpec, Verdict, int]:
    """Repair `spec`; returns (repaired_spec, final_verdict, iterations)."""
    report = _engine.validate_spec(spec)
    ctx = RepairContext(source_model=source_model, regenerator=regenerator)
    fixed, repair_report = _executor.execute(spec, report, ctx, max_iterations)
    return fixed, _engine.validate_spec(fixed).to_verdict(), repair_report.iterations


def apply_l0(spec: AppSpec) -> AppSpec:
    """One deterministic repair pass (no regeneration). Pure."""
    report = _engine.validate_spec(spec)
    fixed, _ = _executor.execute(spec, report, RepairContext(), max_iterations=1)
    return fixed


# --------------------------------------------------------------------------- #
#  Pipeline stage
# --------------------------------------------------------------------------- #
class RepairStage(BasePipelineStage[RepairRequest, AppSpec]):
    name = "s5_repair"
    input_model = RepairRequest
    output_model = AppSpec
    uses_llm = False  # L0 deterministic; optional L2 regenerator may use the LLM

    def __init__(self, regenerator: Optional[Regenerator] = None, max_retries=None):
        super().__init__(max_retries=max_retries)
        self._regenerator = regenerator

    def execute(
        self, data: RepairRequest, ctx: PipelineContext, metrics: StageMetrics
    ) -> Tuple[AppSpec, List[Diagnostic]]:
        report = _engine.validate_spec(data.spec)
        rctx = RepairContext(
            source_model=ctx.get("appmodel"),
            regenerator=self._regenerator,
        )
        fixed, repair_report = _executor.execute(
            data.spec, report, rctx, ctx.settings.max_repair_iterations
        )
        # Expose the explainable report to downstream consumers (routes, eval).
        ctx.put("repair_report", repair_report)
        metrics.notes = (
            f"iterations={repair_report.iterations} "
            f"touched={repair_report.touched_sections} "
            f"untouched={repair_report.untouched_sections} "
            f"residual={len(repair_report.residual_errors)}"
        )
        metrics.status = "repaired" if repair_report.changes else "ok"
        verdict = _engine.validate_spec(fixed).to_verdict()
        return fixed, list(verdict.diagnostics)
