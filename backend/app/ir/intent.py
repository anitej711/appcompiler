"""IntentIR — output of S1 (Intent Extraction).

A flat, normalized record of *what the user asked for*. S1 only extracts; it
does not design. Ambiguity is captured explicitly in `assumptions` and
`conflicts` rather than being silently resolved, so the failure-handling story
(vague / conflicting / underspecified prompts) is structural.

Scaffolding only: field definitions, no extraction logic.
"""

from __future__ import annotations

from typing import List

from pydantic import BaseModel, ConfigDict, Field


class Assumption(BaseModel):
    """A gap the system filled in because the prompt was underspecified."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(description="What was underspecified, e.g. 'auth.method'.")
    assumed: str = Field(description="The value the system assumed.")
    reason: str = Field(description="Why this assumption is reasonable.")


class Conflict(BaseModel):
    """Two requirements that cannot both hold; records the chosen resolution."""

    model_config = ConfigDict(extra="forbid")

    a: str = Field(description="First conflicting requirement.")
    b: str = Field(description="Second conflicting requirement.")
    resolution: str = Field(description="How the conflict was resolved.")


class IntentIR(BaseModel):
    """Structured intermediate form of the user's natural-language request."""

    model_config = ConfigDict(extra="forbid")

    app_name: str = Field(description="Human-readable name for the app.")
    domain: str = Field(
        description="Coarse domain label, e.g. 'crm', 'ecommerce', 'blog'."
    )
    features: List[str] = Field(
        default_factory=list,
        description="Requested capabilities, e.g. 'auth', 'dashboard', 'payments'.",
    )
    raw_entities: List[str] = Field(
        default_factory=list,
        description="Noun-like entities mentioned, e.g. 'contact', 'plan'.",
    )
    roles_mentioned: List[str] = Field(
        default_factory=list,
        description="User roles referenced, e.g. 'admin', 'user'.",
    )
    assumptions: List[Assumption] = Field(
        default_factory=list,
        description="Documented assumptions made for underspecified inputs.",
    )
    conflicts: List[Conflict] = Field(
        default_factory=list,
        description="Detected conflicts and how they were resolved.",
    )
