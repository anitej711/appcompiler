"""Validation Engine — machine-readable, multi-layer spec validation.

Public surface:

  ValidationEngine   runs all checks over raw JSON / a dict / a typed AppSpec
  ValidationError    one machine-readable issue (error_code/severity/location/message)
  ValidationResult   the outcome of a single check group (passed + its errors)
  ValidationReport   the aggregate report (valid + all errors + per-category results)

Severities: CRITICAL (blocks) | WARNING (should fix) | INFO (advisory).

The engine is pure and dependency-light; it is the single source of truth for
"is this spec correct?", and S4 delegates to it. A `ValidationReport.to_verdict()`
adapter bridges to the repair engine's diagnostic currency.
"""

from .engine import ValidationEngine
from .models import (
    Category,
    ErrorCode,
    Severity,
    ValidationError,
    ValidationReport,
    ValidationResult,
)

__all__ = [
    "ValidationEngine",
    "ValidationError",
    "ValidationResult",
    "ValidationReport",
    "Severity",
    "Category",
    "ErrorCode",
]
