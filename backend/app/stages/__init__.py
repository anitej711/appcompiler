"""The six pipeline stages.

  S1 IntentExtractionStage   NL prompt   -> IntentIR      (LLM, FAST)
  S2 SystemDesignStage       IntentIR    -> AppModelIR    (LLM, STRONG)
  S3 SchemaGenerationStage   AppModelIR  -> AppSpec       (pure)
  S4 ValidationStage         AppSpec     -> Verdict       (pure)
  S5 RepairStage             Repair req  -> AppSpec       (pure L0 + L2 regen)
  S6 RuntimePreparationStage AppSpec     -> RuntimeManifest (pure)

Pure helpers (`lower_appmodel`, `validate_spec`, `repair_spec`, `prepare_runtime`)
are exported for direct, LLM-free unit testing.
"""

from .s1_intent import IntentExtractionStage, PromptInput
from .s2_design import SystemDesignStage
from .s3_schema import SchemaGenerationStage, lower_appmodel
from .s4_validate import ValidationStage, validate_spec
from .s5_repair import RepairRequest, RepairStage, apply_l0, repair_spec
from .s6_runtime import RuntimePreparationStage, prepare_runtime

__all__ = [
    "IntentExtractionStage",
    "PromptInput",
    "SystemDesignStage",
    "SchemaGenerationStage",
    "lower_appmodel",
    "ValidationStage",
    "validate_spec",
    "RepairStage",
    "RepairRequest",
    "apply_l0",
    "repair_spec",
    "RuntimePreparationStage",
    "prepare_runtime",
]
