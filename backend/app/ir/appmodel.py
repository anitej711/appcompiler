"""AppModelIR — output of S2 (System Design).

The typed core of the compiler. This is the *only* artifact produced
creatively by the LLM; everything downstream (S3 lowering, runtime) is a pure
function of it. Entities, relations, roles, permissions, business rules and
pages are all expressed with constrained enums so the design space is bounded
and deterministic to lower.

Scaffolding only: field definitions, no design logic.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class FieldType(str, Enum):
    """Constrained set of column/field types the runtime knows how to build."""

    UUID = "uuid"
    STRING = "string"
    TEXT = "text"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    DATETIME = "datetime"
    ENUM = "enum"


class Action(str, Enum):
    """CRUD actions a permission may grant on an entity."""

    CREATE = "create"
    READ = "read"
    UPDATE = "update"
    DELETE = "delete"


class Scope(str, Enum):
    """Row-level scope of a permission."""

    ALL = "all"  # any row of the entity
    OWN = "own"  # only rows owned by the acting user


class EntityField(BaseModel):
    """A single field on an entity (becomes a DB column + API/UI field)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="snake_case field name.")
    type: FieldType = Field(description="Field type from the constrained enum.")
    pk: bool = Field(default=False, description="True if primary key.")
    required: bool = Field(default=False, description="True if NOT NULL.")
    unique: bool = Field(default=False, description="True if UNIQUE.")
    ref: Optional[str] = Field(
        default=None,
        description="Foreign-key target as 'Entity.field', e.g. 'User.id'.",
    )
    enum_values: Optional[List[str]] = Field(
        default=None, description="Allowed values when type == 'enum'."
    )


class Entity(BaseModel):
    """A domain object: lowered into one DB table + one CRUD resource."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="PascalCase entity name, e.g. 'Contact'.")
    fields: List[EntityField] = Field(
        default_factory=list, description="Columns for this entity."
    )


class Permission(BaseModel):
    """Grants a role a set of actions on an entity, optionally row-scoped."""

    model_config = ConfigDict(extra="forbid")

    role: str = Field(description="Role this permission applies to.")
    entity: str = Field(description="Entity name this permission governs.")
    actions: List[Action] = Field(
        default_factory=list, description="Allowed CRUD actions."
    )
    scope: Scope = Field(default=Scope.ALL, description="Row-level scope.")


class BusinessRule(BaseModel):
    """A conditional access constraint, e.g. premium gating.

    `when` is a boolean condition; if it holds, the actions in `deny` are
    blocked and `message` is surfaced. Kept declarative so the runtime can
    enforce it deterministically without executing arbitrary code.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(description="Stable rule id, e.g. 'premium_gate'.")
    when: str = Field(description="Condition expression, e.g. \"user.plan != 'premium'\".")
    deny: List[str] = Field(
        default_factory=list,
        description="Denied capabilities as 'Entity.action', e.g. 'Analytics.read'.",
    )
    message: str = Field(description="User-facing explanation when denied.")


class PageType(str, Enum):
    """Kinds of pages the generic frontend renderer can materialize."""

    LIST = "list"
    DETAIL = "detail"
    FORM = "form"
    DASHBOARD = "dashboard"


class Page(BaseModel):
    """A screen in the generated app, bound to an entity where applicable."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Display name, e.g. 'Contacts'.")
    type: PageType = Field(description="Page kind from the constrained enum.")
    entity: Optional[str] = Field(
        default=None, description="Entity this page is bound to (None for dashboards)."
    )
    widgets: List[str] = Field(
        default_factory=list,
        description="Dashboard widget descriptors (used when type == 'dashboard').",
    )


class AppModelIR(BaseModel):
    """The designed application: the contract S3 deterministically lowers."""

    model_config = ConfigDict(extra="forbid")

    app_name: str = Field(description="Human-readable app name.")
    entities: List[Entity] = Field(
        default_factory=list, description="Domain entities."
    )
    roles: List[str] = Field(
        default_factory=list, description="All roles in the system."
    )
    permissions: List[Permission] = Field(
        default_factory=list, description="Role/entity/action grants."
    )
    business_rules: List[BusinessRule] = Field(
        default_factory=list, description="Declarative access constraints."
    )
    pages: List[Page] = Field(
        default_factory=list, description="Screens in the generated app."
    )
