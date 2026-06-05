"""Runtime layer — deterministically materializes an AppSpec into a live app.

`db_builder` turns AppSpec.db into a real SQLite database; `manifest` describes
the route table and storage the runtime will serve. The generic FastAPI CRUD
router (built in a later module) consumes the manifest to expose endpoints.
"""

from .manifest import RouteInfo, RuntimeManifest

# NOTE: app_factory / sqlalchemy_models pull in FastAPI + SQLAlchemy. They are
# imported lazily by callers (not at package init) so the deterministic core
# stays importable without those deps. Use:
#     from app.runtime.app_factory import build_runtime_app

__all__ = ["RuntimeManifest", "RouteInfo"]
