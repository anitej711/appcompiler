"""BasePipelineStage — the abstract contract every stage implements.

A stage declares its `input_model` and `output_model` (explicit schemas),
whether it `uses_llm` (which enables retries), and implements `execute()`.
The base class owns the cross-cutting concerns so each stage stays focused on
its transformation:

  - input type checking
  - bounded retry (LLM stages only; deterministic stages run once)
  - timing + metrics capture
  - output type checking
  - converting exceptions into a FAILED StageResult with a diagnostic

`execute()` receives the metrics object so LLM stages can record token usage.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Generic, List, Optional, Tuple, Type, TypeVar

from pydantic import BaseModel

from ..ir.diagnostics import Diagnostic, RepairTier, Severity
from ..metrics import StageMetrics
from .context import PipelineContext
from .result import StageResult

I = TypeVar("I")
O = TypeVar("O")


class BasePipelineStage(ABC, Generic[I, O]):
    name: str = "stage"
    input_model: Optional[Type[BaseModel]] = None
    output_model: Optional[Type[BaseModel]] = None
    uses_llm: bool = False

    def __init__(self, max_retries: Optional[int] = None) -> None:
        # None -> derive from settings at run time.
        self._max_retries_override = max_retries

    # -- subclass contract -------------------------------------------------
    @abstractmethod
    def execute(
        self, data: I, ctx: PipelineContext, metrics: StageMetrics
    ) -> Tuple[O, List[Diagnostic]]:
        """Perform the transformation. Raise on unrecoverable failure."""

    # -- orchestration wrapper --------------------------------------------
    def _effective_retries(self, ctx: PipelineContext) -> int:
        if self._max_retries_override is not None:
            return max(1, self._max_retries_override)
        if self.uses_llm:
            return max(1, ctx.settings.max_llm_retries)
        return 1  # deterministic stages are referentially transparent

    def run(self, data: I, ctx: PipelineContext) -> StageResult[O]:
        metrics = StageMetrics(stage=self.name)
        self._check_input(data)

        attempts = self._effective_retries(ctx)
        start = time.perf_counter()
        last_error: Optional[Exception] = None

        for attempt in range(1, attempts + 1):
            metrics.attempts = attempt
            try:
                output, diagnostics = self.execute(data, ctx, metrics)
                self._check_output(output)
                metrics.latency_ms = (time.perf_counter() - start) * 1000.0
                metrics.error_count = sum(
                    1 for d in diagnostics if d.severity == Severity.ERROR
                )
                metrics.warning_count = sum(
                    1 for d in diagnostics if d.severity == Severity.WARNING
                )
                ctx.trace.record(metrics)
                return StageResult.success(output, metrics, diagnostics)
            except Exception as exc:  # noqa: BLE001 - boundary: convert to diagnostic
                last_error = exc
                ctx.log(
                    "warning",
                    f"stage '{self.name}' attempt {attempt}/{attempts} failed: {exc}",
                    stage=self.name,
                )

        metrics.latency_ms = (time.perf_counter() - start) * 1000.0
        metrics.status = "failed"
        diagnostic = Diagnostic(
            code="STAGE_EXECUTION_FAILED",
            severity=Severity.ERROR,
            stage=self.name,
            path="",
            message=f"Stage '{self.name}' failed after {attempts} attempt(s): {last_error}",
            repair_tier=RepairTier.L2_STAGE_REGEN,
        )
        metrics.error_count = 1
        ctx.trace.record(metrics)
        return StageResult.failure([diagnostic], metrics)

    # -- type guards -------------------------------------------------------
    def _check_input(self, data: I) -> None:
        if self.input_model and isinstance(data, BaseModel):
            if not isinstance(data, self.input_model):
                raise TypeError(
                    f"{self.name}: expected input {self.input_model.__name__}, "
                    f"got {type(data).__name__}"
                )

    def _check_output(self, output: O) -> None:
        if self.output_model and not isinstance(output, self.output_model):
            raise TypeError(
                f"{self.name}: expected output {self.output_model.__name__}, "
                f"got {type(output).__name__}"
            )
