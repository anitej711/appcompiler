"""Pipeline framework.

Four generic abstractions shared by every stage:

  - StageResult        typed result envelope (status + output + diagnostics + metrics)
  - PipelineContext    explicit shared state passed to each stage (no globals)
  - BasePipelineStage  ABC: input/output schemas, retry, timing, metrics capture
  - PipelineOrchestrator  runs stages in order; owns retry/repair budget + trace

Every stage is independently testable: construct it, hand it a typed input and
a PipelineContext, call `run()`, assert on the StageResult.
"""

from .base import BasePipelineStage
from .context import PipelineContext
from .result import StageResult, StageStatus

# NOTE: PipelineOrchestrator is intentionally NOT imported here. It depends on
# `app.stages`, which depends back on `app.pipeline.base` — importing it at
# package-init time would create a circular import. Import it directly:
#     from app.pipeline.orchestrator import PipelineOrchestrator

__all__ = [
    "BasePipelineStage",
    "PipelineContext",
    "StageResult",
    "StageStatus",
]
