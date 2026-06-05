"""ValidationEngine — runs every check group over a spec.

Entry points (progressively deeper):

  validate_json(raw)  -> parses JSON first   (detects #1 invalid JSON)
  validate_dict(data) -> pydantic-validates  (detects #2 missing fields, #3 types)
  validate_spec(spec) -> semantic+cross-layer (detects #4-#8)

Each check group returns a ValidationResult; the engine aggregates them into a
ValidationReport. Pure and deterministic.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set

from pydantic import ValidationError as PydanticValidationError

from ..ir.appspec import AppSpec
from ..ir.diagnostics import RepairTier
from ..naming import table_name
from .models import (
    Category,
    ErrorCode,
    Severity,
    ValidationError,
    ValidationReport,
    ValidationResult,
)


def _mk(
    code: ErrorCode,
    severity: Severity,
    category: Category,
    location: str,
    message: str,
    hint: Optional[str] = None,
    repair_tier: RepairTier = RepairTier.L0_DETERMINISTIC,
    **details: Any,
) -> ValidationError:
    return ValidationError(
        error_code=code,
        severity=severity,
        category=category,
        location=location,
        message=message,
        hint=hint,
        repair_tier=repair_tier,
        details=details,
    )


class ValidationEngine:
    """Stateless validator. One instance can be reused across requests."""

    # ------------------------------------------------------------------ #
    #  Public entry points
    # ------------------------------------------------------------------ #
    def validate_json(self, raw: str) -> ValidationReport:
        """#1 Invalid JSON: parse, then fall through to dict validation."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            err = _mk(
                ErrorCode.JSON_PARSE_ERROR, Severity.CRITICAL, Category.JSON,
                location=f"line {exc.lineno}, col {exc.colno}",
                message=f"Invalid JSON: {exc.msg}",
                repair_tier=RepairTier.L2_STAGE_REGEN,
                pos=exc.pos,
            )
            return ValidationReport.single(err, source="json")
        report = self.validate_dict(data)
        return report.model_copy(update={"source": "json"})

    def validate_dict(self, data: Dict[str, Any]) -> ValidationReport:
        """#2 Missing fields + #3 type mismatches via pydantic, then semantic."""
        try:
            spec = AppSpec.model_validate(data)
        except PydanticValidationError as exc:
            errors = self._from_pydantic(exc)
            result = ValidationResult.build("schema", Category.SCHEMA, errors)
            return ValidationReport.from_results([result], source="dict")
        report = self.validate_spec(spec)
        return report.model_copy(update={"source": "dict"})

    def validate_spec(self, spec: AppSpec) -> ValidationReport:
        """#4-#8 semantic + cross-layer checks over a typed spec."""
        results = [
            self._check_structural(spec),
            self._check_api_db(spec),
            self._check_ui_api(spec),
            self._check_hallucinated(spec),
            self._check_auth(spec),
            self._check_semantic(spec),
        ]
        return ValidationReport.from_results(results, source="spec")

    # ------------------------------------------------------------------ #
    #  Structural (schema) — #2/#3 when starting from a typed spec
    # ------------------------------------------------------------------ #
    def _from_pydantic(self, exc: PydanticValidationError) -> List[ValidationError]:
        out: List[ValidationError] = []
        for e in exc.errors():
            location = ".".join(str(p) for p in e["loc"]) or "<root>"
            is_missing = str(e["type"]).startswith("missing")
            out.append(
                _mk(
                    ErrorCode.MISSING_REQUIRED_FIELD if is_missing else ErrorCode.TYPE_MISMATCH,
                    Severity.CRITICAL, Category.SCHEMA,
                    location=location,
                    message=e["msg"],
                    repair_tier=RepairTier.L2_STAGE_REGEN,
                    pydantic_type=e["type"],
                )
            )
        return out

    def _check_structural(self, spec: AppSpec) -> ValidationResult:
        errs: List[ValidationError] = []
        if not spec.app_name.strip():
            errs.append(_mk(ErrorCode.APP_NAME_EMPTY, Severity.CRITICAL, Category.SCHEMA,
                            "app_name", "App name is empty.",
                            repair_tier=RepairTier.L2_STAGE_REGEN))
        if not spec.db.tables:
            errs.append(_mk(ErrorCode.NO_TABLES, Severity.CRITICAL, Category.SCHEMA,
                            "db.tables", "Spec defines no tables.",
                            repair_tier=RepairTier.L2_STAGE_REGEN))

        seen_tables: Set[str] = set()
        for i, table in enumerate(spec.db.tables):
            loc = f"db.tables[{i}]"
            if table.name in seen_tables:
                errs.append(_mk(ErrorCode.DUPLICATE_TABLE, Severity.CRITICAL, Category.SCHEMA,
                                loc, f"Duplicate table '{table.name}'."))
            seen_tables.add(table.name)
            if not any(c.primary_key for c in table.columns):
                errs.append(_mk(ErrorCode.MISSING_PK, Severity.CRITICAL, Category.SCHEMA,
                                loc, f"Table '{table.name}' has no primary key.",
                                hint="add an 'id' TEXT PRIMARY KEY column"))
            seen_cols: Set[str] = set()
            for j, col in enumerate(table.columns):
                if col.name in seen_cols:
                    errs.append(_mk(ErrorCode.DUPLICATE_COLUMN, Severity.CRITICAL, Category.SCHEMA,
                                    f"{loc}.columns[{j}]",
                                    f"Duplicate column '{col.name}' in '{table.name}'."))
                seen_cols.add(col.name)
        return ValidationResult.build("structural", Category.SCHEMA, errs)

    # ------------------------------------------------------------------ #
    #  #6 API <-> DB
    # ------------------------------------------------------------------ #
    def _check_api_db(self, spec: AppSpec) -> ValidationResult:
        errs: List[ValidationError] = []
        tables = {t.name for t in spec.db.tables}
        table_cols = {t.name: {c.name for c in t.columns} for t in spec.db.tables}

        for i, ep in enumerate(spec.api.endpoints):
            tname = table_name(ep.entity)
            if tname not in tables:
                errs.append(_mk(ErrorCode.MISSING_TABLE, Severity.CRITICAL, Category.API_DB,
                                f"api.endpoints[{i}]",
                                f"Endpoint '{ep.method} {ep.path}' targets entity "
                                f"'{ep.entity}' but table '{tname}' is missing.",
                                hint="drop the endpoint or add the table",
                                missing_table=tname, entity=ep.entity))

        for i, table in enumerate(spec.db.tables):
            for k, fk in enumerate(table.foreign_keys):
                loc = f"db.tables[{i}].foreign_keys[{k}]"
                if fk.references_table not in tables:
                    errs.append(_mk(ErrorCode.FK_TABLE_MISSING, Severity.CRITICAL, Category.API_DB,
                                    loc, f"FK '{table.name}.{fk.column}' references missing "
                                         f"table '{fk.references_table}'."))
                elif fk.references_column not in table_cols[fk.references_table]:
                    errs.append(_mk(ErrorCode.FK_COLUMN_MISSING, Severity.CRITICAL, Category.API_DB,
                                    loc, f"FK '{table.name}.{fk.column}' references missing column "
                                         f"'{fk.references_table}.{fk.references_column}'."))
        return ValidationResult.build("api_db", Category.API_DB, errs)

    # ------------------------------------------------------------------ #
    #  #7 UI <-> API
    # ------------------------------------------------------------------ #
    def _check_ui_api(self, spec: AppSpec) -> ValidationResult:
        errs: List[ValidationError] = []
        api_paths = {e.path for e in spec.api.endpoints}
        table_cols = {t.name: {c.name for c in t.columns} for t in spec.db.tables}
        tables = set(table_cols)

        for p, page in enumerate(spec.ui.pages):
            for c, comp in enumerate(page.components):
                loc = f"ui.pages[{p}].components[{c}]"
                if comp.bound_endpoint and comp.bound_endpoint not in api_paths:
                    errs.append(_mk(ErrorCode.UI_API_MISMATCH, Severity.CRITICAL, Category.UI_API,
                                    loc, f"Component binds to unknown endpoint "
                                         f"'{comp.bound_endpoint}'.",
                                    hint="bind to an existing endpoint"))
                # Field<->column mapping only when the entity actually has a table.
                if comp.entity and table_name(comp.entity) in tables:
                    cols = table_cols[table_name(comp.entity)]
                    for field in comp.fields:
                        if field not in cols:
                            errs.append(_mk(ErrorCode.UI_FIELD_UNKNOWN, Severity.CRITICAL, Category.UI_API,
                                            f"{loc}.fields",
                                            f"Field '{field}' is not a column of '{comp.entity}'.",
                                            hint="remove the hallucinated field", field=field))
        return ValidationResult.build("ui_api", Category.UI_API, errs)

    # ------------------------------------------------------------------ #
    #  #5 Hallucinated entities (referenced by UI but absent from DB)
    # ------------------------------------------------------------------ #
    def _check_hallucinated(self, spec: AppSpec) -> ValidationResult:
        errs: List[ValidationError] = []
        tables = {t.name for t in spec.db.tables}
        for p, page in enumerate(spec.ui.pages):
            for c, comp in enumerate(page.components):
                if comp.entity and table_name(comp.entity) not in tables:
                    errs.append(_mk(ErrorCode.HALLUCINATED_ENTITY, Severity.CRITICAL, Category.CROSS_LAYER,
                                    f"ui.pages[{p}].components[{c}]",
                                    f"UI references entity '{comp.entity}' that has no table.",
                                    hint="drop the component or add the entity",
                                    entity=comp.entity))
        return ValidationResult.build("hallucinated", Category.CROSS_LAYER, errs)

    # ------------------------------------------------------------------ #
    #  #8 Auth rule conflicts / permission integrity
    # ------------------------------------------------------------------ #
    def _check_auth(self, spec: AppSpec) -> ValidationResult:
        errs: List[ValidationError] = []
        tables = {t.name for t in spec.db.tables}
        roles = set(spec.auth.roles)
        valid_actions = {"create", "read", "update", "delete"}

        # Permissions: entity exists, role declared, no duplicates.
        seen_pairs: Set[tuple] = set()
        granted: Set[str] = set()  # "entity.action" granted to someone
        for i, perm in enumerate(spec.auth.permissions):
            loc = f"auth.permissions[{i}]"
            if table_name(perm.entity) not in tables:
                errs.append(_mk(ErrorCode.PERM_ENTITY_MISSING, Severity.CRITICAL, Category.AUTH,
                                loc, f"Permission references unknown entity '{perm.entity}'."))
            if perm.role not in roles:
                errs.append(_mk(ErrorCode.PERM_ROLE_UNDECLARED, Severity.CRITICAL, Category.AUTH,
                                loc, f"Permission role '{perm.role}' is not declared in auth.roles.",
                                hint="add the role to auth.roles"))
            pair = (perm.role, perm.entity)
            if pair in seen_pairs:
                errs.append(_mk(ErrorCode.AUTH_DUP_PERMISSION, Severity.WARNING, Category.AUTH,
                                loc, f"Duplicate permission for role '{perm.role}' on "
                                     f"'{perm.entity}' (later grant may shadow earlier)."))
            seen_pairs.add(pair)
            for action in perm.actions:
                granted.add(f"{perm.entity}.{action}")

        # Rules: entity exists, action valid, and not redundant (denies something
        # nobody is granted -> the rule is a dead no-op).
        for i, rule in enumerate(spec.auth.rules):
            loc = f"auth.rules[{i}]"
            for token in rule.deny:
                ent, _, act = token.partition(".")
                if table_name(ent) not in tables:
                    errs.append(_mk(ErrorCode.AUTH_RULE_ENTITY_MISSING, Severity.CRITICAL, Category.AUTH,
                                    loc, f"Rule '{rule.id}' denies on unknown entity '{ent}'."))
                elif act and act not in valid_actions:
                    errs.append(_mk(ErrorCode.AUTH_RULE_ACTION_INVALID, Severity.CRITICAL, Category.AUTH,
                                    loc, f"Rule '{rule.id}' uses invalid action '{act}'."))
                elif act and token not in granted:
                    errs.append(_mk(ErrorCode.AUTH_RULE_REDUNDANT, Severity.INFO, Category.AUTH,
                                    loc, f"Rule '{rule.id}' denies '{token}', which no permission "
                                         f"grants — the rule has no effect.",
                                    hint="grant the capability first, or drop the rule"))
        return ValidationResult.build("auth", Category.AUTH, errs)

    # ------------------------------------------------------------------ #
    #  Semantic coherence (advisory)
    # ------------------------------------------------------------------ #
    def _check_semantic(self, spec: AppSpec) -> ValidationResult:
        errs: List[ValidationError] = []
        surfaced = {
            table_name(comp.entity)
            for page in spec.ui.pages
            for comp in page.components
            if comp.entity
        }
        for i, table in enumerate(spec.db.tables):
            if table.name not in surfaced:
                errs.append(_mk(ErrorCode.ORPHAN_TABLE, Severity.WARNING, Category.SEMANTIC,
                                f"db.tables[{i}]",
                                f"Table '{table.name}' is not shown on any page.",
                                hint="add a list page for this entity"))
        roles_with_perms = {p.role for p in spec.auth.permissions}
        for role in spec.auth.roles:
            if role not in roles_with_perms:
                errs.append(_mk(ErrorCode.ROLE_NO_PERMISSION, Severity.WARNING, Category.SEMANTIC,
                                "auth.permissions", f"Role '{role}' has no permissions."))
        return ValidationResult.build("semantic", Category.SEMANTIC, errs)
