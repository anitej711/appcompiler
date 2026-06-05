"""Concrete repair strategies — each scoped to a single section.

Every strategy edits only its own section and records exactly what it changed.
The most "intelligent" one is RegenerateMissingTableStrategy: when a table is
missing, it re-lowers *just that one entity* from the source AppModelIR (the
"repair only db_schema.contacts" case) instead of dropping references or
regenerating the app.
"""

from __future__ import annotations

from typing import List, Set

from ..ir.appspec import AppSpec, Column
from ..ir.diagnostics import RepairTier
from ..lowering import lower_table
from ..naming import table_name
from ..validation.models import ErrorCode, ValidationError
from .models import RepairChange, RepairContext, RepairStrategy, SpecSection


def _change(section, target, action, codes, reason, before=None, after=None) -> RepairChange:
    return RepairChange(section=section, target=target, action=action,
                        error_codes=codes, reason=reason, before=before, after=after)


# --------------------------------------------------------------------------- #
#  DB section
# --------------------------------------------------------------------------- #
class RegenerateMissingTableStrategy(RepairStrategy):
    """Re-lower a single missing table from the source model. Targeted regen."""

    name = "regenerate_missing_table"
    section = SpecSection.DB
    tier = RepairTier.L2_STAGE_REGEN
    handles: Set[str] = {ErrorCode.MISSING_TABLE.value}
    priority = 10  # try regen before any drop

    def repair(self, spec: AppSpec, errors: List[ValidationError], ctx: RepairContext) -> List[RepairChange]:
        if ctx.source_model is None:
            return []  # nothing to regenerate from -> fall through to drop strategy
        existing = {t.name for t in spec.db.tables}
        referenced = {table_name(ep.entity): ep.entity for ep in spec.api.endpoints}
        by_name = {e.name: e for e in ctx.source_model.entities}

        changes: List[RepairChange] = []
        for tname, entity_name in referenced.items():
            if tname in existing:
                continue
            entity = by_name.get(entity_name)
            if entity is None:
                continue  # not in source -> leave for drop strategy
            spec.db.tables.append(lower_table(entity))
            existing.add(tname)
            changes.append(_change(
                SpecSection.DB, f"db.tables[{tname}]", "regenerated",
                [ErrorCode.MISSING_TABLE.value],
                reason=f"Re-lowered '{entity_name}' from the source model; "
                       f"UI/auth/other tables left untouched.",
                after=f"table '{tname}' ({len(entity.fields)} columns)",
            ))
        return changes


class DropOrphanEndpointStrategy(RepairStrategy):
    """Remove endpoints whose entity has no table (and cannot be regenerated)."""

    name = "drop_orphan_endpoint"
    section = SpecSection.API
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.MISSING_TABLE.value}
    priority = 50  # after regen

    def repair(self, spec: AppSpec, errors: List[ValidationError], ctx: RepairContext) -> List[RepairChange]:
        tables = {t.name for t in spec.db.tables}
        kept, dropped = [], []
        for ep in spec.api.endpoints:
            if table_name(ep.entity) in tables:
                kept.append(ep)
            else:
                dropped.append(ep)
        if not dropped:
            return []
        spec.api.endpoints = kept
        return [_change(
            SpecSection.API, "api.endpoints", "removed",
            [ErrorCode.MISSING_TABLE.value],
            reason="Dropped endpoints whose entity has no table and is absent from the source model.",
            before=f"{len(kept) + len(dropped)} endpoints",
            after=f"{len(kept)} endpoints",
        )]


class AddPrimaryKeyStrategy(RepairStrategy):
    name = "add_primary_key"
    section = SpecSection.DB
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.MISSING_PK.value}
    priority = 20

    def repair(self, spec, errors, ctx):
        changes = []
        for table in spec.db.tables:
            if not any(c.primary_key for c in table.columns):
                table.columns.insert(0, Column(name="id", sql_type="TEXT",
                                               primary_key=True, not_null=True))
                changes.append(_change(
                    SpecSection.DB, f"db.tables[{table.name}]", "modified",
                    [ErrorCode.MISSING_PK.value],
                    reason="Added synthetic 'id' primary key.",
                    after="id TEXT PRIMARY KEY",
                ))
        return changes


class DropDanglingForeignKeyStrategy(RepairStrategy):
    name = "drop_dangling_fk"
    section = SpecSection.DB
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.FK_TABLE_MISSING.value, ErrorCode.FK_COLUMN_MISSING.value}
    priority = 30

    def repair(self, spec, errors, ctx):
        tables = {t.name for t in spec.db.tables}
        table_cols = {t.name: {c.name for c in t.columns} for t in spec.db.tables}
        changes = []
        for table in spec.db.tables:
            kept = []
            for fk in table.foreign_keys:
                valid = (fk.references_table in tables
                         and fk.references_column in table_cols[fk.references_table])
                if valid:
                    kept.append(fk)
                else:
                    changes.append(_change(
                        SpecSection.DB, f"db.tables[{table.name}].foreign_keys[{fk.column}]",
                        "removed", [ErrorCode.FK_TABLE_MISSING.value, ErrorCode.FK_COLUMN_MISSING.value],
                        reason=f"FK targeted missing "
                               f"{fk.references_table}.{fk.references_column}.",
                    ))
            table.foreign_keys = kept
        return changes


class DedupeTablesStrategy(RepairStrategy):
    name = "dedupe_tables_columns"
    section = SpecSection.DB
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.DUPLICATE_TABLE.value, ErrorCode.DUPLICATE_COLUMN.value}
    priority = 15

    def repair(self, spec, errors, ctx):
        changes = []
        seen_tables: Set[str] = set()
        kept_tables = []
        for table in spec.db.tables:
            if table.name in seen_tables:
                changes.append(_change(SpecSection.DB, f"db.tables[{table.name}]", "removed",
                                       [ErrorCode.DUPLICATE_TABLE.value],
                                       reason="Duplicate table definition."))
                continue
            seen_tables.add(table.name)
            seen_cols: Set[str] = set()
            cols = []
            for col in table.columns:
                if col.name in seen_cols:
                    changes.append(_change(SpecSection.DB,
                                           f"db.tables[{table.name}].columns[{col.name}]", "removed",
                                           [ErrorCode.DUPLICATE_COLUMN.value],
                                           reason="Duplicate column."))
                    continue
                seen_cols.add(col.name)
                cols.append(col)
            table.columns = cols
            kept_tables.append(table)
        spec.db.tables = kept_tables
        return changes


# --------------------------------------------------------------------------- #
#  UI section
# --------------------------------------------------------------------------- #
class DropHallucinatedComponentStrategy(RepairStrategy):
    name = "drop_hallucinated_component"
    section = SpecSection.UI
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.HALLUCINATED_ENTITY.value}
    priority = 20

    def repair(self, spec, errors, ctx):
        tables = {t.name for t in spec.db.tables}
        changes = []
        for page in spec.ui.pages:
            kept = []
            for comp in page.components:
                if comp.entity and table_name(comp.entity) not in tables:
                    changes.append(_change(SpecSection.UI, f"ui.pages[{page.name}]", "removed",
                                           [ErrorCode.HALLUCINATED_ENTITY.value],
                                           reason=f"Component referenced non-existent entity "
                                                  f"'{comp.entity}'."))
                    continue
                kept.append(comp)
            page.components = kept
        return changes


class DropHallucinatedFieldStrategy(RepairStrategy):
    name = "drop_hallucinated_field"
    section = SpecSection.UI
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.UI_FIELD_UNKNOWN.value}
    priority = 30

    def repair(self, spec, errors, ctx):
        table_cols = {t.name: {c.name for c in t.columns} for t in spec.db.tables}
        changes = []
        for page in spec.ui.pages:
            for comp in page.components:
                if not comp.entity:
                    continue
                cols = table_cols.get(table_name(comp.entity), set())
                bad = [f for f in comp.fields if f not in cols]
                if bad:
                    comp.fields = [f for f in comp.fields if f in cols]
                    changes.append(_change(SpecSection.UI, f"ui.pages[{page.name}].components",
                                           "modified", [ErrorCode.UI_FIELD_UNKNOWN.value],
                                           reason=f"Removed fields not present on "
                                                  f"'{comp.entity}': {bad}."))
        return changes


class UnbindDeadEndpointStrategy(RepairStrategy):
    name = "unbind_dead_endpoint"
    section = SpecSection.UI
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.UI_API_MISMATCH.value}
    priority = 40

    def repair(self, spec, errors, ctx):
        api_paths = {e.path for e in spec.api.endpoints}
        changes = []
        for page in spec.ui.pages:
            for comp in page.components:
                if comp.bound_endpoint and comp.bound_endpoint not in api_paths:
                    old = comp.bound_endpoint
                    comp.bound_endpoint = None
                    changes.append(_change(SpecSection.UI, f"ui.pages[{page.name}].components",
                                           "modified", [ErrorCode.UI_API_MISMATCH.value],
                                           reason=f"Unbound component from missing endpoint '{old}'."))
        return changes


# --------------------------------------------------------------------------- #
#  AUTH section
# --------------------------------------------------------------------------- #
class DeclareMissingRoleStrategy(RepairStrategy):
    name = "declare_missing_role"
    section = SpecSection.AUTH
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.PERM_ROLE_UNDECLARED.value}
    priority = 20

    def repair(self, spec, errors, ctx):
        roles = list(spec.auth.roles)
        changes = []
        for perm in spec.auth.permissions:
            if perm.role not in roles:
                roles.append(perm.role)
                changes.append(_change(SpecSection.AUTH, "auth.roles", "added",
                                       [ErrorCode.PERM_ROLE_UNDECLARED.value],
                                       reason=f"Declared role '{perm.role}' used by a permission."))
        spec.auth.roles = roles
        return changes


class DropInvalidPermissionStrategy(RepairStrategy):
    name = "drop_invalid_permission"
    section = SpecSection.AUTH
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.PERM_ENTITY_MISSING.value}
    priority = 30

    def repair(self, spec, errors, ctx):
        tables = {t.name for t in spec.db.tables}
        kept, dropped = [], []
        for perm in spec.auth.permissions:
            (kept if table_name(perm.entity) in tables else dropped).append(perm)
        if not dropped:
            return []
        spec.auth.permissions = kept
        return [_change(SpecSection.AUTH, "auth.permissions", "removed",
                        [ErrorCode.PERM_ENTITY_MISSING.value],
                        reason=f"Removed {len(dropped)} permission(s) on non-existent entities.")]


class PruneRuleClauseStrategy(RepairStrategy):
    name = "prune_rule_clause"
    section = SpecSection.AUTH
    tier = RepairTier.L0_DETERMINISTIC
    handles: Set[str] = {ErrorCode.AUTH_RULE_ENTITY_MISSING.value,
                         ErrorCode.AUTH_RULE_ACTION_INVALID.value}
    priority = 40

    def repair(self, spec, errors, ctx):
        tables = {t.name for t in spec.db.tables}
        valid_actions = {"create", "read", "update", "delete"}
        changes = []
        for rule in spec.auth.rules:
            kept, removed = [], []
            for token in rule.deny:
                ent, _, act = token.partition(".")
                ok = table_name(ent) in tables and (not act or act in valid_actions)
                (kept if ok else removed).append(token)
            if removed:
                rule.deny = kept
                changes.append(_change(SpecSection.AUTH, f"auth.rules[{rule.id}]", "modified",
                                       [ErrorCode.AUTH_RULE_ENTITY_MISSING.value,
                                        ErrorCode.AUTH_RULE_ACTION_INVALID.value],
                                       reason=f"Pruned invalid deny clauses: {removed}."))
        return changes


# Registry in stable order; the executor sorts by `priority` at run time.
REGISTRY: List[RepairStrategy] = [
    RegenerateMissingTableStrategy(),
    DedupeTablesStrategy(),
    AddPrimaryKeyStrategy(),
    DropDanglingForeignKeyStrategy(),
    DropOrphanEndpointStrategy(),
    DropHallucinatedComponentStrategy(),
    DropHallucinatedFieldStrategy(),
    UnbindDeadEndpointStrategy(),
    DeclareMissingRoleStrategy(),
    DropInvalidPermissionStrategy(),
    PruneRuleClauseStrategy(),
]
