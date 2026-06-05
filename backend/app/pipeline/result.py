"""StageResult — the typed envelope every stage returns.

Carries the produced output (if any), structured diagnostics, and the metrics
for the execution. The orchestrator inspects `.ok` to decide whether to
continue, repair, or abort — it never needs to know a stage's internals.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Generic, List, Optional, TypeVar

from ..ir.diagnostics import Diagnostic
from ..metrics import StageMetrics

T = TypeVar("T")


class StageStatus(str, Enum):
    OK = "ok"
    REPAIRED = "repaired"  # succeeded, but only after repair
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class StageResult(Generic[T]):
    status: StageStatus
    output: Optional[T] = None
    diagnostics: List[Diagnostic] = field(default_factory=list)
    metrics: Optional[StageMetrics] = None

    @property
    def ok(self) -> bool:
        return self.status in (StageStatus.OK, StageStatus.REPAIRED)

    @classmethod
    def success(
        cls,
        output: T,
        metrics: StageMetrics,
        diagnostics: Optional[List[Diagnostic]] = None,
        repaired: bool = False,
    ) -> "StageResult[T]":
        return cls(
            status=StageStatus.REPAIRED if repaired else StageStatus.OK,
            output=output,
            diagnostics=diagnostics or [],
            metrics=metrics,
        )

    @classmethod
    def failure(
        cls, diagnostics: List[Diagnostic], metrics: StageMetrics
    ) -> "StageResult[T]":
        return cls(status=StageStatus.FAILED, output=None, diagnostics=diagnostics, metrics=metrics)
