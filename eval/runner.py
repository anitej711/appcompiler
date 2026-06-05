"""Evaluation runner.

Drives every scenario through the real pipeline using the scripted (deterministic)
LLM, collects a RunRecord per scenario, and can verify determinism by compiling
each scenario twice and comparing spec hashes.
"""

from __future__ import annotations

from typing import List, Optional

from app.config import Settings, get_settings
from app.pipeline.orchestrator import PipelineOrchestrator

from .dataset import DATASET, Scenario
from .metrics_collector import RunRecord
from .scripted_llm import ScriptedLLM


class EvaluationRunner:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self.orchestrator = PipelineOrchestrator(self.settings)

    def _scripted(self, scenario: Scenario) -> ScriptedLLM:
        return ScriptedLLM(
            intent=scenario.intent.model_dump(mode="json"),
            appmodel=scenario.appmodel.model_dump(mode="json"),
        )

    def run_one(self, scenario: Scenario) -> RunRecord:
        try:
            outcome = self.orchestrator.compile(
                scenario.prompt, request_id=scenario.id, llm=self._scripted(scenario)
            )
        except Exception as exc:  # boundary: a crash is itself a failed run
            return RunRecord(
                id=scenario.id, prompt=scenario.prompt, kind=scenario.kind,
                category=scenario.category, expected=scenario.expected,
                success=False, matched_expected=(scenario.expected == "fail"),
                pre_repair_errors=0, repaired=False, repair_iterations=0,
                retries=0, latency_ms=0.0, final_valid=False, spec_hash="",
                error=f"{type(exc).__name__}: {exc}",
            )

        result = self._classify(outcome, scenario)
        return RunRecord(
            id=scenario.id, prompt=scenario.prompt, kind=scenario.kind,
            category=scenario.category, expected=scenario.expected,
            success=outcome.success,
            matched_expected=(result == scenario.expected),
            pre_repair_errors=outcome.pre_repair_errors,
            repaired=outcome.repaired,
            repair_iterations=outcome.repair_iterations,
            retries=outcome.trace.total_retries,
            latency_ms=round(outcome.trace.total_latency_ms, 3),
            final_valid=bool(outcome.verdict and outcome.verdict.ok),
            spec_hash=(outcome.spec.meta.spec_hash if outcome.spec else ""),
        )

    @staticmethod
    def _classify(outcome, scenario) -> str:
        """Bucket an outcome into valid | repaired | fail for expectation checks."""
        if not outcome.success:
            return "fail"
        return "repaired" if outcome.repaired else "valid"

    def run_all(self, dataset: Optional[List[Scenario]] = None) -> List[RunRecord]:
        return [self.run_one(s) for s in (dataset or DATASET)]

    def determinism_check(self, dataset: Optional[List[Scenario]] = None) -> float:
        """Compile each scenario twice; return the fraction with identical hashes."""
        data = dataset or DATASET
        identical = 0
        counted = 0
        for s in data:
            o1 = self.orchestrator.compile(s.prompt, request_id=f"{s.id}_a", llm=self._scripted(s))
            o2 = self.orchestrator.compile(s.prompt, request_id=f"{s.id}_b", llm=self._scripted(s))
            h1 = o1.spec.meta.spec_hash if o1.spec else "1"
            h2 = o2.spec.meta.spec_hash if o2.spec else "2"
            counted += 1
            identical += int(h1 == h2)
        return identical / (counted or 1)
