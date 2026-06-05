"""Per-stage and per-run metrics.

The pipeline records a `StageMetrics` for every stage execution and aggregates
them into a `RunTrace`. This is the data behind the evaluation framework
(success rate, retries, latency, cost). Cost is estimated from a tunable
price table so the cost-vs-quality tradeoff can be reported with real numbers.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

# Approximate Gemini pricing (USD per 1M tokens). Used for cost analysis only;
# tune to match current published rates. Unknown models cost 0 (deterministic
# stages make no LLM calls).
_PRICING: Dict[str, Dict[str, float]] = {
    "gemini-2.5-flash": {"in": 0.075, "out": 0.30},
    "gemini-2.5-pro": {"in": 1.25, "out": 5.00},
}


@dataclass
class StageMetrics:
    """Metrics for a single stage execution."""

    stage: str
    attempts: int = 0
    latency_ms: float = 0.0
    status: str = "ok"  # ok | repaired | failed | skipped
    model: Optional[str] = None
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hit: bool = False
    error_count: int = 0
    warning_count: int = 0
    notes: Optional[str] = None

    @property
    def cost_usd(self) -> float:
        rates = _PRICING.get(self.model or "")
        if not rates:
            return 0.0
        return (
            self.input_tokens / 1_000_000 * rates["in"]
            + self.output_tokens / 1_000_000 * rates["out"]
        )

    @property
    def retries(self) -> int:
        return max(0, self.attempts - 1)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["cost_usd"] = round(self.cost_usd, 6)
        data["retries"] = self.retries
        return data


@dataclass
class RunTrace:
    """Aggregate trace for one compile request."""

    request_id: str
    prompt: str
    stages: List[StageMetrics] = field(default_factory=list)
    spec_hash: str = ""
    success: bool = False
    total_latency_ms: float = 0.0
    _t0: float = field(default_factory=time.perf_counter, repr=False)

    def record(self, metrics: StageMetrics) -> None:
        self.stages.append(metrics)

    def finalize(self, success: bool, spec_hash: str = "") -> None:
        self.success = success
        self.spec_hash = spec_hash
        self.total_latency_ms = (time.perf_counter() - self._t0) * 1000.0

    @property
    def total_cost_usd(self) -> float:
        return round(sum(s.cost_usd for s in self.stages), 6)

    @property
    def total_retries(self) -> int:
        return sum(s.retries for s in self.stages)

    @property
    def total_llm_calls(self) -> int:
        return sum(s.llm_calls for s in self.stages)

    def to_dict(self) -> dict:
        return {
            "request_id": self.request_id,
            "prompt": self.prompt,
            "success": self.success,
            "spec_hash": self.spec_hash,
            "total_latency_ms": round(self.total_latency_ms, 2),
            "total_cost_usd": self.total_cost_usd,
            "total_retries": self.total_retries,
            "total_llm_calls": self.total_llm_calls,
            "stages": [s.to_dict() for s in self.stages],
        }
