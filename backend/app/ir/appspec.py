"""AppSpec — output of S3 (Schema Generation), the runnable artifact.

A fully lowered specification with four sub-schemas plus metadata. It is a pure
deterministic function of AppModelIR, which is what makes the same input yield
byte-identical output (`meta.spec_hash`). The runtime (S6) interprets this
directly into a live CRUD app; nothing here requires manual fixes.

Cross-layer referential invariants the validator (S4) enforces:
  - every ApiEndpoint.entity      exists in db.tables
  - every UiComponent field       maps to an api field of its bound endpoint
  - every ForeignKey target       exists in db.tables
  - every AuthPermission.entity   exists in db.tables

Scaffolding only: field definitions, no lowering logic.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# --------------------------------------------------------------------------- #
#  DB sub-schema
# --------------------------------------------------------------------------- #
class ForeignKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column: str = Field(description="Local column holding the foreign key.")
    references_table: str = Field(description="Target table name.")
    references_column: str = Field(description="Target column name.")


class Column(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    sql_type: str = Field(description="Concrete SQLite type, e.g. 'TEXT', 'INTEGER'.")
    primary_key: bool = False
    not_null: bool = False
    unique: bool = False


class Table(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    columns: List[Column] = Field(default_factory=list)
    foreign_keys: List[ForeignKey] = Field(default_factory=list)


class DbSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tables: List[Table] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
#  API sub-schema
# --------------------------------------------------------------------------- #
class ApiEndpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(description="Route template, e.g. '/contacts/{id}'.")
    method: str = Field(description="HTTP method: GET/POST/PUT/DELETE.")
    entity: str = Field(description="Entity this endpoint operates on.")
    action: str = Field(description="CRUD action this endpoint performs.")
    auth_required: bool = Field(
        default=True, description="Whether auth middleware guards this route."
    )


class ApiSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    endpoints: List[ApiEndpoint] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
#  UI sub-schema
# --------------------------------------------------------------------------- #
class UiComponent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(description="Component kind: 'table' | 'form' | 'cards'.")
    entity: Optional[str] = Field(
        default=None, description="Bound entity, if any."
    )
    fields: List[str] = Field(
        default_factory=list,
        description="Field names shown; must map to the bound API endpoint.",
    )
    bound_endpoint: Optional[str] = Field(
        default=None, description="API path this component reads/writes."
    )


class UiPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    type: str = Field(description="Page kind: list/detail/form/dashboard.")
    components: List[UiComponent] = Field(default_factory=list)


class UiSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pages: List[UiPage] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
#  Auth sub-schema
# --------------------------------------------------------------------------- #
class AuthPermission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    entity: str
    actions: List[str] = Field(default_factory=list)
    scope: str = Field(default="all", description="'all' | 'own'.")


class AuthRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    when: str
    deny: List[str] = Field(default_factory=list)
    message: str


class AuthSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roles: List[str] = Field(default_factory=list)
    permissions: List[AuthPermission] = Field(default_factory=list)
    rules: List[AuthRule] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
#  Metadata
# --------------------------------------------------------------------------- #
class SpecMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spec_hash: str = Field(
        default="", description="sha256 of the canonicalized spec (determinism key)."
    )
    assumptions: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Assumptions carried forward from IntentIR for transparency.",
    )
    model_versions: Dict[str, str] = Field(
        default_factory=dict,
        description="Pinned model ids per stage, e.g. {'s1': 'gemini-2.5-flash'}.",
    )


# --------------------------------------------------------------------------- #
#  Top-level AppSpec
# --------------------------------------------------------------------------- #
class AppSpec(BaseModel):
    """The complete, runnable application specification."""

    model_config = ConfigDict(extra="forbid")

    app_name: str
    db: DbSchema = Field(default_factory=DbSchema)
    api: ApiSchema = Field(default_factory=ApiSchema)
    ui: UiSchema = Field(default_factory=UiSchema)
    auth: AuthSchema = Field(default_factory=AuthSchema)
    meta: SpecMeta = Field(default_factory=SpecMeta)
