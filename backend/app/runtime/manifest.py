"""RuntimeManifest — the deterministic output of S6 (Runtime Preparation).

Describes everything the generic runtime needs to serve the generated app:
the materialized SQLite path, the table list, the concrete route table, and
the roles. Produced purely from an AppSpec.
"""

from __future__ import annotations

from typing import List

from pydantic import BaseModel, ConfigDict, Field


class RouteInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: str
    path: str
    entity: str
    action: str
    auth_required: bool = True


class RuntimeManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_name: str
    db_path: str
    tables: List[str] = Field(default_factory=list)
    routes: List[RouteInfo] = Field(default_factory=list)
    roles: List[str] = Field(default_factory=list)
    spec_hash: str = ""
