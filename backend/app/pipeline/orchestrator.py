"""PipelineOrchestrator — the control plane.

Runs the six stages in order, threading typed artifacts through a single
PipelineContext, and owns the cross-stage concerns:

  - retry/repair budget (delegated to stages + the repair fixpoint loop)
  - validation -> repair handoff (S4 -> S5) with L2 stage re-generation
  - partial regeneration (`run_stage`) so a single stage can be re-run
  - the run trace / metrics aggregation
  - the determinism receipt (spec_hash) stamped onto the spec

The LLM client is constructed once and injected via the context. The
deterministic-only path (S3->S4->S5->S6 from a supplied AppModelIR) needs no
LLM, which keeps the system testable and partially functional without Gemini.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import List, Optional

from ..canonical import spec_hash
from ..config import Settings, get_settings
from ..ir.appmodel import AppModelIR
from ..ir.appspec import AppSpec
from ..ir.diagnostics import Diagnostic, Verdict
from ..llm.client import LLMClient
from ..metrics import RunTrace
from ..stages import (
    IntentExtractionStage,
    PromptInput,
    RepairRequest,
    RepairStage,
    RuntimePreparationStage,
    SchemaGenerationStage,
    SystemDesignStage,
    ValidationStage,
    lower_appmodel,
)
from ..runtime.manifest import RuntimeManifest
from .context import PipelineContext
from .result import StageStatus


@dataclass
class CompileOutcome:
    """Everything produced by a compile request."""

    success: bool
    spec: Optional[AppSpec]
    manifest: Optional[RuntimeManifest]
    verdict: Optional[Verdict]
    trace: RunTrace
    diagnostics: List[Diagnostic]
    repaired: bool = False
    pre_repair_errors: int = 0
    repair_iterations: int = 0


class PipelineOrchestrator:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.s1 = IntentExtractionStage()
        self.s2 = SystemDesignStage()
        self.s3 = SchemaGenerationStage()
        self.s4 = ValidationStage()
        self.s5 = RepairStage(regenerator=self._regenerate_design)
        self.s6 = RuntimePreparationStage()

    # -- context construction ---------------------------------------------
    def _new_context(
        self, prompt: str, request_id: str, use_llm: bool, llm=None
    ) -> PipelineContext:
        trace = RunTrace(request_id=request_id, prompt=prompt)
        # Dependency injection: an explicit `llm` (e.g. a scripted client for
        # reproducible evaluation) takes precedence over the real client.
        client = llm if llm is not None else (LLMClient(self.settings) if use_llm else None)
        return PipelineContext(
            request_id=request_id,
            raw_prompt=prompt,
            settings=self.settings,
            trace=trace,
            llm=client,
        )

    # -- L2 regenerator (repair targeting upstream) -----------------------
    def _regenerate_design(self, spec: AppSpec, verdict: Verdict) -> Optional[AppSpec]:
        """Re-run S2+S3 with the validation diagnostics as feedback.

        Used by the repair engine only when deterministic L0 cannot make
        progress. Returns None when no LLM/context is available so the caller
        falls through to a clean termination.
        """
        ctx = getattr(self, "_active_ctx", None)
        if ctx is None or ctx.llm is None:
            return None
        intent = ctx.get("intent")
        if intent is None:
            return None
        feedback = "\n".join(f"- {d.code} at {d.path}: {d.message}" for d in verdict.diagnostics)
        enriched = PromptInput(prompt=f"{ctx.raw_prompt}\n\nFIX THESE ISSUES:\n{feedback}")
        # Re-extract is unnecessary; re-design from the same intent with feedback.
        ctx.put("_repair_feedback", feedback)
        r2 = self.s2.run(intent, ctx)
        if not r2.ok or r2.output is None:
            return None
        return lower_appmodel(r2.output)

    # -- full compile ------------------------------------------------------
    def compile(
        self, prompt: str, request_id: Optional[str] = None, llm=None
    ) -> CompileOutcome:
        request_id = request_id or uuid.uuid4().hex[:12]
        ctx = self._new_context(prompt, request_id, use_llm=True, llm=llm)
        self._active_ctx = ctx  # accessible to the L2 regenerator

        # S1 Intent
        r1 = self.s1.run(PromptInput(prompt=prompt), ctx)
        if not r1.ok or r1.output is None:
            return self._fail(ctx, r1.diagnostics)
        ctx.put("intent", r1.output)

        # S2 Design
        r2 = self.s2.run(r1.output, ctx)
        if not r2.ok or r2.output is None:
            return self._fail(ctx, r2.diagnostics)
        ctx.put("appmodel", r2.output)

        return self._compile_from_appmodel(ctx, r2.output)

    # -- deterministic path (no LLM): compile from a supplied AppModelIR ---
    def compile_from_appmodel(
        self, model: AppModelIR, request_id: Optional[str] = None
    ) -> CompileOutcome:
        request_id = request_id or uuid.uuid4().hex[:12]
        ctx = self._new_context(model.app_name, request_id, use_llm=False)
        self._active_ctx = ctx
        ctx.put("appmodel", model)
        return self._compile_from_appmodel(ctx, model)

    def _compile_from_appmodel(
        self, ctx: PipelineContext, model: AppModelIR
    ) -> CompileOutcome:
        # S3 Schema generation
        r3 = self.s3.run(model, ctx)
        if not r3.ok or r3.output is None:
            return self._fail(ctx, r3.diagnostics)
        spec: AppSpec = r3.output

        # Carry assumptions + pinned model versions into meta.
        intent = ctx.get("intent")
        if intent is not None:
            spec.meta.assumptions = [a.model_dump() for a in intent.assumptions]
        spec.meta.model_versions = {
            "s1": self.settings.gemini_model_intent,
            "s2": self.settings.gemini_model_design,
        }

        # S4 Validate
        r4 = self.s4.run(spec, ctx)
        verdict: Verdict = r4.output if r4.output is not None else Verdict(ok=False)
        pre_repair_errors = verdict.error_count

        # S5 Repair (only if needed)
        repaired = False
        repair_iterations = 0
        if not verdict.ok:
            r5 = self.s5.run(RepairRequest(spec=spec, verdict=verdict), ctx)
            if r5.ok and r5.output is not None:
                spec = r5.output
                verdict = self.s4.run(spec, ctx).output or verdict
                report = ctx.get("repair_report")
                if report is not None:
                    repaired = len(report.changes) > 0
                    repair_iterations = report.iterations
                elif r5.metrics is not None:
                    repaired = r5.metrics.status == "repaired"

        # Stamp determinism receipt.
        spec.meta.spec_hash = spec_hash(spec)

        # S6 Runtime preparation
        r6 = self.s6.run(spec, ctx)
        manifest = r6.output if r6.ok else None

        success = verdict.ok and manifest is not None
        ctx.trace.finalize(success=success, spec_hash=spec.meta.spec_hash)
        return CompileOutcome(
            success=success,
            spec=spec,
            manifest=manifest,
            verdict=verdict,
            trace=ctx.trace,
            diagnostics=list(verdict.diagnostics),
            repaired=repaired,
            pre_repair_errors=pre_repair_errors,
            repair_iterations=repair_iterations,
        )

    # -- partial regeneration ---------------------------------------------
    def run_stage(self, stage_name: str, ctx: PipelineContext):
        """Re-run a single stage from current context artifacts.

        Enables targeted regeneration without replaying the whole pipeline.
        """
        mapping = {
            "s1_intent": (self.s1, PromptInput(prompt=ctx.raw_prompt)),
            "s2_design": (self.s2, ctx.get("intent")),
            "s3_schema": (self.s3, ctx.get("appmodel")),
            "s4_validate": (self.s4, ctx.get("appspec")),
            "s6_runtime": (self.s6, ctx.get("appspec")),
        }
        if stage_name not in mapping:
            raise ValueError(f"Unknown or non-regenerable stage: {stage_name}")
        stage, data = mapping[stage_name]
        if data is None:
            raise ValueError(f"Missing input artifact for stage '{stage_name}'.")
        return stage.run(data, ctx)

    # -- failure helper ----------------------------------------------------
    def _fail(self, ctx: PipelineContext, diagnostics: List[Diagnostic]) -> CompileOutcome:
        ctx.trace.finalize(success=False)
        return CompileOutcome(
            success=False,
            spec=None,
            manifest=None,
            verdict=None,
            trace=ctx.trace,
            diagnostics=diagnostics,
        )
