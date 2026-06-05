"""S3 — Schema Generation (PURE, no LLM).

Thin stage wrapper around the deterministic lowering in `app.lowering`
(`lower_appmodel`). The lowering lives in its own module so the repair engine
can reuse single-section lowering (`lower_table`) without an import cycle.
Because lowering is pure, identical AppModelIR always yields an identical
AppSpec — this is where determinism is won.
"""

from __future__ import annotations

from typing import List, Tuple

from ..ir.appmodel import AppModelIR
from ..ir.appspec import AppSpec
from ..ir.diagnostics import Diagnostic
from ..lowering import lower_appmodel
from ..metrics import StageMetrics
from ..pipeline.base import BasePipelineStage
from ..pipeline.context import PipelineContext

__all__ = ["SchemaGenerationStage", "lower_appmodel"]


class SchemaGenerationStage(BasePipelineStage[AppModelIR, AppSpec]):
    name = "s3_schema"
    input_model = AppModelIR
    output_model = AppSpec
    uses_llm = False

    def execute(
        self, data: AppModelIR, ctx: PipelineContext, metrics: StageMetrics
    ) -> Tuple[AppSpec, List[Diagnostic]]:
        return lower_appmodel(data), []
