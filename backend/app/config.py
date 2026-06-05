"""Typed application configuration.

A single `Settings` object is the only place env vars are read. Every other
module imports `get_settings()` rather than touching `os.environ`, so the
configuration surface is centralized, typed, and testable.

Scaffolding only: defines the schema and loader. No business logic.
"""

from __future__ import annotations

from functools import lru_cache
from typing import List, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Strongly-typed runtime configuration, loaded from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Gemini API ---
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")

    # --- Two-tier model routing ---
    gemini_model_intent: str = Field(
        default="gemini-2.5-flash", alias="GEMINI_MODEL_INTENT"
    )
    gemini_model_design: str = Field(
        default="gemini-2.5-pro", alias="GEMINI_MODEL_DESIGN"
    )

    # --- Determinism ---
    llm_temperature: float = Field(default=0.0, alias="LLM_TEMPERATURE")

    # --- Pipeline budgets ---
    max_repair_iterations: int = Field(default=4, alias="MAX_REPAIR_ITERATIONS")
    max_llm_retries: int = Field(default=2, alias="MAX_LLM_RETRIES")

    # --- Caching ---
    llm_cache_enabled: bool = Field(default=True, alias="LLM_CACHE_ENABLED")
    llm_cache_dir: str = Field(default=".cache/llm", alias="LLM_CACHE_DIR")

    # --- Runtime / storage ---
    runtime_db_dir: str = Field(
        default="backend/app/runtime/_generated", alias="RUNTIME_DB_DIR"
    )

    # --- Server ---
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")
    cors_origins: List[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://localhost:3000"],
        alias="CORS_ORIGINS",
    )

    # --- Logging ---
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        default="INFO", alias="LOG_LEVEL"
    )
    log_format: Literal["console", "json"] = Field(
        default="console", alias="LOG_FORMAT"
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        """Accept a comma-separated string from env and split into a list."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton (cached after first call)."""
    return Settings()
