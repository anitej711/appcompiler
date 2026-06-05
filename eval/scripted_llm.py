"""Scripted (deterministic) LLM client for reproducible evaluation.

Implements the same `generate_json(prompt, schema, tier)` contract as the real
LLMClient, but replays a fixed IntentIR (FAST tier) and AppModelIR (STRONG tier)
instead of calling Gemini. This removes the only nondeterministic surface, so
every eval run produces identical outcomes — while still exercising the real
deterministic stages (schema gen, validation, repair, runtime prep).
"""

from __future__ import annotations

from typing import Tuple, Type

from app.llm.client import LLMUsage, Tier


class ScriptedLLM:
    def __init__(self, intent: dict, appmodel: dict,
                 model_fast: str = "scripted-flash", model_strong: str = "scripted-pro"):
        self.intent = intent
        self.appmodel = appmodel
        self.model_fast = model_fast
        self.model_strong = model_strong

    def model_for(self, tier: Tier) -> str:
        return self.model_strong if tier is Tier.STRONG else self.model_fast

    def generate_json(self, prompt: str, schema: Type, tier: Tier) -> Tuple[dict, LLMUsage]:
        is_design = tier is Tier.STRONG or getattr(schema, "__name__", "") == "AppModelIR"
        payload = self.appmodel if is_design else self.intent
        model = self.model_strong if is_design else self.model_fast
        # Deterministic synthetic token counts (proportional to payload size).
        usage = LLMUsage(
            model=model,
            input_tokens=max(1, len(prompt) // 4),
            output_tokens=max(1, len(str(payload)) // 4),
            cache_hit=False,
        )
        return payload, usage
