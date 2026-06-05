"""Pydantic models for the validation engine.

Everything the engine emits is a typed, serializable model so errors are
machine-readable by construction. `ValidationError.model_dump(mode="json")`
yields exactly the shape consumers expect:

    {"error_code": "MISSING_TABLE", "severity": "CRITICAL",
     "location": "api.endpoints[3]", "message": "..."}
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ..ir.diagnostics import Diagnostic, RepairTier, Severity as DiagSeverity, Verdict


class Severity(str, Enum):
    """Issue severity. Only CRITICAL blocks a spec from shipping."""

    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"


class Category(str, Enum):
    """Which validation concern produced an issue."""

    JSON = "json"  # invalid JSON
    SCHEMA = "schema"  # missing fields / type mismatches / structural
    API_DB = "api_db"  # API <-> DB mismatches
    UI_API = "ui_api"  # UI <-> API mismatches
    CROSS_LAYER = "cross_layer"  # hallucinated entities across layers
    AUTH = "auth"  # auth rule conflicts / permission integrity
    SEMANTIC = "semantic"  # logical coherence (orphans, dead roles)


class ErrorCode(str, Enum):
    """Stable, machine-readable error codes."""

    # JSON / schema (structural)
    JSON_PARSE_ERROR = "JSON_PARSE_ERROR"
    SCHEMA_VALIDATION_ERROR = "SCHEMA_VALIDATION_ERROR"
    MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
    TYPE_MISMATCH = "TYPE_MISMATCH"
    APP_NAME_EMPTY = "APP_NAME_EMPTY"
    NO_TABLES = "NO_TABLES"
    MISSING_PK = "MISSING_PK"
    DUPLICATE_TABLE = "DUPLICATE_TABLE"
    DUPLICATE_COLUMN = "DUPLICATE_COLUMN"

    # API <-> DB
    MISSING_TABLE = "MISSING_TABLE"
    FK_TABLE_MISSING = "FK_TABLE_MISSING"
    FK_COLUMN_MISSING = "FK_COLUMN_MISSING"

    # UI <-> API
    UI_API_MISMATCH = "UI_API_MISMATCH"
    UI_FIELD_UNKNOWN = "UI_FIELD_UNKNOWN"

    # Cross-layer
    HALLUCINATED_ENTITY = "HALLUCINATED_ENTITY"

    # Auth
    PERM_ENTITY_MISSING = "PERM_ENTITY_MISSING"
    PERM_ROLE_UNDECLARED = "PERM_ROLE_UNDECLARED"
    AUTH_DUP_PERMISSION = "AUTH_DUP_PERMISSION"
    AUTH_RULE_ENTITY_MISSING = "AUTH_RULE_ENTITY_MISSING"
    AUTH_RULE_ACTION_INVALID = "AUTH_RULE_ACTION_INVALID"
    AUTH_RULE_REDUNDANT = "AUTH_RULE_REDUNDANT"

    # Semantic
    ORPHAN_TABLE = "ORPHAN_TABLE"
    ROLE_NO_PERMISSION = "ROLE_NO_PERMISSION"


class ValidationError(BaseModel):
    """A single machine-readable validation issue."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    error_code: ErrorCode
    severity: Severity
    category: Category
    location: str = Field(description="Path to the offending node, e.g. 'db.tables[2]'.")
    message: str
    hint: Optional[str] = Field(default=None, description="Suggested fix.")
    repair_tier: RepairTier = Field(
        default=RepairTier.L0_DETERMINISTIC,
        description="Smallest repair scope expected to resolve this.",
    )
    details: Dict[str, Any] = Field(default_factory=dict)


class ValidationResult(BaseModel):
    """Outcome of a single check group (one Category)."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    check: str = Field(description="Check group name, e.g. 'api_db'.")
    category: Category
    passed: bool = Field(description="True iff this group produced no CRITICAL error.")
    errors: List[ValidationError] = Field(default_factory=list)

    @classmethod
    def build(cls, check: str, category: Category, errors: List[ValidationError]) -> "ValidationResult":
        has_critical = any(e.severity == Severity.CRITICAL.value for e in errors)
        return cls(check=check, category=category, passed=not has_critical, errors=errors)


class ValidationReport(BaseModel):
    """Aggregate validation report across all check groups."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    valid: bool = Field(description="True iff there are zero CRITICAL errors.")
    source: str = Field(description="What was validated: 'json' | 'dict' | 'spec'.")
    results: List[ValidationResult] = Field(default_factory=list)
    errors: List[ValidationError] = Field(default_factory=list)
    counts: Dict[str, int] = Field(default_factory=dict)

    # -- constructors ------------------------------------------------------
    @classmethod
    def from_results(cls, results: List[ValidationResult], source: str) -> "ValidationReport":
        errors = [e for r in results for e in r.errors]
        counts = {
            Severity.CRITICAL.value: sum(1 for e in errors if e.severity == Severity.CRITICAL.value),
            Severity.WARNING.value: sum(1 for e in errors if e.severity == Severity.WARNING.value),
            Severity.INFO.value: sum(1 for e in errors if e.severity == Severity.INFO.value),
        }
        return cls(
            valid=counts[Severity.CRITICAL.value] == 0,
            source=source,
            results=results,
            errors=errors,
            counts=counts,
        )

    @classmethod
    def single(cls, error: ValidationError, source: str) -> "ValidationReport":
        """Convenience for hard-stop failures (e.g. invalid JSON)."""
        result = ValidationResult.build(error.category.value if isinstance(error.category, Category) else str(error.category),
                                        Category(error.category) if not isinstance(error.category, Category) else error.category,
                                        [error])
        return cls.from_results([result], source)

    # -- accessors ---------------------------------------------------------
    @property
    def critical_count(self) -> int:
        return self.counts.get(Severity.CRITICAL.value, 0)

    @property
    def warning_count(self) -> int:
        return self.counts.get(Severity.WARNING.value, 0)

    @property
    def info_count(self) -> int:
        return self.counts.get(Severity.INFO.value, 0)

    def machine_readable(self) -> dict:
        """Full report as plain JSON-able dict."""
        return self.model_dump(mode="json")

    # -- bridge to the repair engine --------------------------------------
    def to_verdict(self) -> Verdict:
        """Adapt to the diagnostic currency consumed by S5 repair.

        CRITICAL -> ERROR (blocks); WARNING/INFO -> WARNING (advisory).
        """
        diagnostics = [
            Diagnostic(
                code=e.error_code if isinstance(e.error_code, str) else e.error_code.value,
                severity=DiagSeverity.ERROR if e.severity == Severity.CRITICAL.value else DiagSeverity.WARNING,
                stage=e.category if isinstance(e.category, str) else e.category.value,
                path=e.location,
                message=e.message,
                repair_tier=e.repair_tier,
                fix_hint=e.hint,
            )
            for e in self.errors
        ]
        return Verdict(ok=self.valid, diagnostics=diagnostics)
