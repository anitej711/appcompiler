"""S2 — System Design (LLM, STRONG tier).

The only creative stage. Lowers IntentIR into a concrete AppModelIR: entities
with typed fields, relations, roles, permissions, business rules, and pages.
Output is constrained by AppModelIR's enums (field types, actions, scopes,
page types), which bounds the design space and makes downstream lowering
deterministic.
"""

from __future__ import annotations

from typing import List, Tuple

from ..ir.appmodel import AppModelIR
from ..ir.diagnostics import Diagnostic
from ..ir.intent import IntentIR
from ..llm.client import Tier
from ..metrics import StageMetrics
from ..pipeline.base import BasePipelineStage
from ..pipeline.context import PipelineContext

_SYSTEM = """You are the System Design stage of an application compiler.
Given an extracted intent, design a concrete application model. Output ONLY a
JSON object matching this schema (use these exact enum values):

field types: uuid | string | text | integer | float | boolean | datetime | enum
actions:     create | read | update | delete
scope:       all | own
page types:  list | detail | form | dashboard

{
  "app_name": str,
  "entities": [
    {"name": "PascalCase",
     "fields": [
       {"name": "snake_case", "type": <field type>, "pk": bool,
        "required": bool, "unique": bool,
        "ref": "Entity.field" | null,        // foreign key, optional
        "enum_values": [str] | null}         // only when type == "enum"
     ]}
  ],
  "roles": [str],
  "permissions": [
    {"role": str, "entity": "PascalCase", "actions": [<action>], "scope": <scope>}
  ],
  "business_rules": [
    {"id": str, "when": str, "deny": ["Entity.action"], "message": str}
  ],
  "pages": [
    {"name": str, "type": <page type>, "entity": "PascalCase" | null,
     "widgets": [str]}
  ]
}

Rules:
- Every entity MUST have exactly one field with "pk": true (typically an "id"
  of type "uuid").
- Foreign keys use "ref": "Entity.field" and the referenced entity MUST exist.
- Permissions/rules may only reference entities and roles you define.
- Output JSON only. No prose, no code fences.

EXTRACTED INTENT:
"""


def build_prompt(intent: IntentIR) -> str:
    return _SYSTEM + intent.model_dump_json(indent=2) + "\n"


class SystemDesignStage(BasePipelineStage[IntentIR, AppModelIR]):
    name = "s2_design"
    input_model = IntentIR
    output_model = AppModelIR
    uses_llm = True

    def execute(
        self, data: IntentIR, ctx: PipelineContext, metrics: StageMetrics
    ) -> Tuple[AppModelIR, List[Diagnostic]]:
        if ctx.llm is None:
            raise RuntimeError("S2 requires an LLM client but none was provided.")
        parsed, usage = ctx.llm.generate_json(
            build_prompt(data), AppModelIR, tier=Tier.STRONG
        )
        metrics.model = usage.model
        metrics.llm_calls += 1
        metrics.input_tokens = usage.input_tokens
        metrics.output_tokens = usage.output_tokens
        metrics.cache_hit = usage.cache_hit
        return AppModelIR.model_validate(parsed), []
