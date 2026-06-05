"""Gemini client wrapper.

Responsibilities:
  - select the model by tier (two-tier routing: FAST for intent/repair,
    STRONG for design)
  - force deterministic decoding (temperature=0, JSON mime type)
  - serve from cache when possible
  - parse + repair JSON, with bounded retries on malformed output
  - report token usage for the cost model

The `google.generativeai` import is lazy so the deterministic half of the
pipeline (S3/S4/S6) runs without the SDK installed or an API key present.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple, Type

from pydantic import BaseModel, ValidationError

from ..config import Settings, get_settings
from .cache import LLMCache


class Tier(str, Enum):
    """Which model tier a stage requests."""

    FAST = "fast"  # Gemini Flash — cheap, high volume
    STRONG = "strong"  # Gemini Pro — reasoning-heavy design


@dataclass
class LLMUsage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hit: bool = False


class LLMError(RuntimeError):
    """Raised when the model cannot produce valid JSON within the retry budget."""


_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def _extract_json(text: str) -> dict:
    """Best-effort JSON recovery: strip code fences, grab the outermost object."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = re.sub(r"^json", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = _JSON_BLOCK.search(cleaned)
        if not match:
            raise
        return json.loads(match.group(0))


class LLMClient:
    """Deterministic, cached, schema-validating wrapper over Gemini."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.cache = LLMCache(
            self.settings.llm_cache_dir, enabled=self.settings.llm_cache_enabled
        )
        self._models: dict[str, object] = {}  # lazy model handles

    # -- model routing -----------------------------------------------------
    def model_for(self, tier: Tier) -> str:
        if tier is Tier.STRONG:
            return self.settings.gemini_model_design
        return self.settings.gemini_model_intent

    def _handle(self, model_name: str):
        if model_name in self._models:
            return self._models[model_name]
        try:
            import google.generativeai as genai
        except ImportError as exc:  # pragma: no cover - env-dependent
            raise LLMError(
                "google-generativeai is not installed; LLM stages unavailable."
            ) from exc
        if not self.settings.gemini_api_key:
            raise LLMError("GEMINI_API_KEY is not set; LLM stages unavailable.")
        genai.configure(api_key=self.settings.gemini_api_key)
        handle = genai.GenerativeModel(model_name)
        self._models[model_name] = handle
        return handle

    # -- generation --------------------------------------------------------
    def generate_json(
        self,
        prompt: str,
        schema: Type[BaseModel],
        tier: Tier,
    ) -> Tuple[dict, LLMUsage]:
        """Return (validated dict, usage). Raises LLMError on persistent failure.

        The result is validated against `schema` here so callers always receive
        a structurally-correct payload (or an explicit error).
        """
        model_name = self.model_for(tier)

        cached = self.cache.get(prompt, model_name)
        if cached is not None:
            return cached, LLMUsage(model=model_name, cache_hit=True)

        handle = self._handle(model_name)
        generation_config = {
            "temperature": self.settings.llm_temperature,
            "response_mime_type": "application/json",
        }

        last_error: Optional[Exception] = None
        for _ in range(max(1, self.settings.max_llm_retries)):
            try:
                response = handle.generate_content(
                    prompt, generation_config=generation_config
                )
                parsed = _extract_json(response.text)
                schema.model_validate(parsed)  # reject hallucinated shape early
                usage = self._usage(response, model_name)
                self.cache.put(prompt, model_name, parsed)
                return parsed, usage
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_error = exc  # malformed/invalid -> retry
        raise LLMError(
            f"{model_name} failed to produce valid JSON for {schema.__name__}: "
            f"{last_error}"
        )

    @staticmethod
    def _usage(response, model_name: str) -> LLMUsage:
        meta = getattr(response, "usage_metadata", None)
        return LLMUsage(
            model=model_name,
            input_tokens=getattr(meta, "prompt_token_count", 0) or 0,
            output_tokens=getattr(meta, "candidates_token_count", 0) or 0,
            cache_hit=False,
        )
