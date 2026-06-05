"""S6 — Runtime Preparation (PURE, no LLM).

Lowers a validated AppSpec into something the generic runtime can serve:
  - materializes a real SQLite database from AppSpec.db (proves executability)
  - builds the concrete route table the CRUD router will mount

Side effect (DB file creation) is deterministic given the spec + request id.
"""

from __future__ import annotations

import os
from typing import List, Tuple

from ..ir.appspec import AppSpec
from ..ir.diagnostics import Diagnostic
from ..metrics import StageMetrics
from ..pipeline.base import BasePipelineStage
from ..pipeline.context import PipelineContext
from ..runtime.db_builder import build_sqlite
from ..runtime.manifest import RouteInfo, RuntimeManifest


def prepare_runtime(spec: AppSpec, db_dir: str, request_id: str) -> RuntimeManifest:
    """Pure-ish: materialize SQLite + build the route manifest."""
    db_path = os.path.join(db_dir, f"{request_id}.sqlite")
    build_sqlite(spec.db, db_path)

    routes = [
        RouteInfo(
            method=ep.method,
            path=ep.path,
            entity=ep.entity,
            action=ep.action,
            auth_required=ep.auth_required,
        )
        for ep in spec.api.endpoints
    ]
    return RuntimeManifest(
        app_name=spec.app_name,
        db_path=db_path,
        tables=[t.name for t in spec.db.tables],
        routes=routes,
        roles=list(spec.auth.roles),
        spec_hash=spec.meta.spec_hash,
    )


class RuntimePreparationStage(BasePipelineStage[AppSpec, RuntimeManifest]):
    name = "s6_runtime"
    input_model = AppSpec
    output_model = RuntimeManifest
    uses_llm = False

    def execute(
        self, data: AppSpec, ctx: PipelineContext, metrics: StageMetrics
    ) -> Tuple[RuntimeManifest, List[Diagnostic]]:
        manifest = prepare_runtime(
            data, ctx.settings.runtime_db_dir, ctx.request_id
        )
        return manifest, []
