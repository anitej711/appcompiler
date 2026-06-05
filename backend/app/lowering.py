"""Pure lowering: AppModelIR -> AppSpec.

Extracted into its own module (no pipeline/stage imports) so it can be reused
by both the schema-generation stage (S3) and the repair engine — which needs to
regenerate a *single* table/endpoint set from the source model without pulling
in the whole stages package (which would create an import cycle).

Deterministic: identical AppModelIR always produces an identical AppSpec.
"""

from __future__ import annotations

from typing import List

from .ir.appmodel import AppModelIR, Entity, FieldType
from .ir.appspec import (
    ApiEndpoint,
    ApiSchema,
    AppSpec,
    AuthPermission,
    AuthRule,
    AuthSchema,
    Column,
    DbSchema,
    ForeignKey,
    Table,
    UiComponent,
    UiPage,
    UiSchema,
)
from .naming import collection_path, item_path, table_name

# Field type -> concrete SQLite storage type.
_SQL_TYPE = {
    FieldType.UUID: "TEXT",
    FieldType.STRING: "TEXT",
    FieldType.TEXT: "TEXT",
    FieldType.INTEGER: "INTEGER",
    FieldType.FLOAT: "REAL",
    FieldType.BOOLEAN: "INTEGER",
    FieldType.DATETIME: "TEXT",
    FieldType.ENUM: "TEXT",
}


def lower_table(entity: Entity) -> Table:
    """Lower a single entity to a DB table. The unit of targeted regeneration."""
    columns: List[Column] = []
    fks: List[ForeignKey] = []
    for field in entity.fields:
        columns.append(
            Column(
                name=field.name,
                sql_type=_SQL_TYPE[field.type],
                primary_key=field.pk,
                not_null=field.required or field.pk,
                unique=field.unique,
            )
        )
        if field.ref:
            ref_entity, ref_col = field.ref.split(".", 1)
            fks.append(
                ForeignKey(
                    column=field.name,
                    references_table=table_name(ref_entity),
                    references_column=ref_col,
                )
            )
    return Table(name=table_name(entity.name), columns=columns, foreign_keys=fks)


def lower_endpoints_for(entity: Entity) -> List[ApiEndpoint]:
    """Lower the CRUD endpoint set for a single entity."""
    coll, item = collection_path(entity.name), item_path(entity.name)
    return [
        ApiEndpoint(path=coll, method="GET", entity=entity.name, action="read", auth_required=True),
        ApiEndpoint(path=coll, method="POST", entity=entity.name, action="create", auth_required=True),
        ApiEndpoint(path=item, method="GET", entity=entity.name, action="read", auth_required=True),
        ApiEndpoint(path=item, method="PUT", entity=entity.name, action="update", auth_required=True),
        ApiEndpoint(path=item, method="DELETE", entity=entity.name, action="delete", auth_required=True),
    ]


def _lower_db(model: AppModelIR) -> DbSchema:
    return DbSchema(tables=[lower_table(e) for e in model.entities])


def _lower_api(model: AppModelIR) -> ApiSchema:
    endpoints: List[ApiEndpoint] = []
    for entity in model.entities:
        endpoints.extend(lower_endpoints_for(entity))
    return ApiSchema(endpoints=endpoints)


def _field_names(entity: Entity) -> List[str]:
    return [f.name for f in entity.fields]


def _editable_field_names(entity: Entity) -> List[str]:
    return [f.name for f in entity.fields if not f.pk]


def _lower_ui(model: AppModelIR) -> UiSchema:
    by_name = {e.name: e for e in model.entities}
    pages: List[UiPage] = []
    for page in model.pages:
        components: List[UiComponent] = []
        entity = by_name.get(page.entity) if page.entity else None
        if page.type.value in ("list", "detail") and entity:
            components.append(
                UiComponent(type="table", entity=entity.name, fields=_field_names(entity),
                            bound_endpoint=collection_path(entity.name))
            )
        elif page.type.value == "form" and entity:
            components.append(
                UiComponent(type="form", entity=entity.name, fields=_editable_field_names(entity),
                            bound_endpoint=collection_path(entity.name))
            )
        elif page.type.value == "dashboard":
            components.append(
                UiComponent(type="cards", entity=None, fields=page.widgets, bound_endpoint=None)
            )
        pages.append(UiPage(name=page.name, type=page.type.value, components=components))
    return UiSchema(pages=pages)


def _lower_auth(model: AppModelIR) -> AuthSchema:
    permissions = [
        AuthPermission(role=p.role, entity=p.entity,
                       actions=[a.value for a in p.actions], scope=p.scope.value)
        for p in model.permissions
    ]
    rules = [AuthRule(id=r.id, when=r.when, deny=r.deny, message=r.message)
             for r in model.business_rules]
    return AuthSchema(roles=list(model.roles), permissions=permissions, rules=rules)


def lower_appmodel(model: AppModelIR) -> AppSpec:
    """Pure lowering: AppModelIR -> AppSpec."""
    return AppSpec(
        app_name=model.app_name,
        db=_lower_db(model),
        api=_lower_api(model),
        ui=_lower_ui(model),
        auth=_lower_auth(model),
    )
