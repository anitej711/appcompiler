"""LLM control layer.

Confines all nondeterminism to a single, instrumented surface:
  - temperature pinned to 0
  - content-addressed cache (same input -> cached output)
  - bounded retry + JSON repair on malformed output
  - token accounting for the cost model

Stages never call the SDK directly; they go through `LLMClient`.
"""

from .client import LLMClient, LLMUsage, Tier
from .cache import LLMCache

__all__ = ["LLMClient", "LLMUsage", "Tier", "LLMCache"]
