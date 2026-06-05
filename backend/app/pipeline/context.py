"""PipelineContext — explicit shared state for a single compile request.

Everything a stage needs is passed in here: settings, logger, the LLM client,
the run trace, and an `artifacts` map of completed stage outputs. There is no
module-level mutable state, so stages have no hidden dependencies and can be
run in isolation by constructing a context directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ..config import Settings
from ..logging_config import get_logger
from ..metrics import RunTrace

# Typed as Any to avoid an import cycle with the llm package; at runtime this is
# an llm.LLMClient (or None for the deterministic-only path).
LLMClientLike = Any


@dataclass
class PipelineContext:
    request_id: str
    raw_prompt: str
    settings: Settings
    trace: RunTrace
    llm: Optional[LLMClientLike] = None
    artifacts: Dict[str, Any] = field(default_factory=dict)

    def put(self, key: str, value: Any) -> None:
        """Record a stage output so later stages / partial regen can read it."""
        self.artifacts[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self.artifacts.get(key, default)

    def log(self, level: str, message: str, **fields: Any) -> None:
        """Log with request/stage context bound into the record."""
        logger = get_logger("pipeline")
        extra = {"request_id": self.request_id, **fields}
        getattr(logger, level)(message, extra=extra)
