"""S1 — Intent Extraction (LLM, FAST tier).

Turns a raw natural-language prompt into a normalized IntentIR. S1 only
*extracts* — it does not design. Ambiguity is captured explicitly in
`assumptions` / `conflicts` rather than resolved silently, which is how the
failure-handling story (vague / conflicting / underspecified) begins.
"""

from __future__ import annotations

from typing import List, Tuple

from pydantic import BaseModel, ConfigDict

from ..ir.intent import IntentIR
from ..ir.diagnostics import Diagnostic
from ..llm.client import Tier
from ..metrics import StageMetrics
from ..pipeline.base import BasePipelineStage
from ..pipeline.context import PipelineContext


class PromptInput(BaseModel):
    """Typed wrapper so S1 has an explicit input schema like every other stage."""

    model_config = ConfigDict(extra="forbid")

    prompt: str


_SYSTEM = """You are the Intent Extraction stage of an application compiler.
Extract — do NOT design. Read the user's request and output ONLY a JSON object
matching this schema:

{
  "app_name": str,
  "domain": str,                      // e.g. "crm", "ecommerce", "blog"
  "features": [str],                  // e.g. "auth", "dashboard", "payments"
  "raw_entities": [str],              // nouns the user mentioned, singular
  "roles_mentioned": [str],           // e.g. "admin", "user"
  "assumptions": [{"field": str, "assumed": str, "reason": str}],
  "conflicts": [{"a": str, "b": str, "resolution": str}]
}

Rules:
- If the request is vague or underspecified, record what you assume in
  "assumptions" instead of inventing silently.
- If two requirements conflict, record them in "conflicts" with a resolution.
- Output JSON only. No prose, no code fences.

USER REQUEST:
"""


def build_prompt(prompt: str) -> str:
    return _SYSTEM + prompt.strip() + "\n"


class IntentExtractionStage(BasePipelineStage[PromptInput, IntentIR]):
    name = "s1_intent"
    input_model = PromptInput
    output_model = IntentIR
    uses_llm = True

    def execute(
        self, data: PromptInput, ctx: PipelineContext, metrics: StageMetrics
    ) -> Tuple[IntentIR, List[Diagnostic]]:
        if ctx.llm is None:
            raise RuntimeError("S1 requires an LLM client but none was provided.")
        parsed, usage = ctx.llm.generate_json(
            build_prompt(data.prompt), IntentIR, tier=Tier.FAST
        )
        metrics.model = usage.model
        metrics.llm_calls += 1
        metrics.input_tokens = usage.input_tokens
        metrics.output_tokens = usage.output_tokens
        metrics.cache_hit = usage.cache_hit
        return IntentIR.model_validate(parsed), []
