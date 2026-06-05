"""Assemble a runnable FastAPI app from a validated AppSpec.

This is the runtime: input is a validated config, output is a working
application. For every entity in the spec it registers generic CRUD routes
backed by the dynamically-built SQLAlchemy models, guarded by the auth
dependency and role/business-rule enforcement.

`build_runtime_app(spec)` returns a FastAPI instance ready to serve (via
uvicorn) or to drive with a TestClient — runnable immediately, no manual edits.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Type
from uuid import uuid4

from fastapi import Body, Depends, FastAPI, HTTPException
from sqlalchemy import Integer

from ..ir.appspec import AppSpec, Table
from ..naming import collection_path, table_name
from .auth import authorize, make_auth_dependency
from .sqlalchemy_models import RuntimeDB, build_models, row_to_dict


def _spec_table(spec: AppSpec, name: str) -> Optional[Table]:
    return next((t for t in spec.db.tables if t.name == name), None)


def _owner_column(spec_table: Table, users_table: str) -> Optional[str]:
    """The column that links a row to its owning user (for 'own' scope)."""
    for fk in spec_table.foreign_keys:
        if fk.references_table == users_table:
            return fk.column
    return None


def _pk_info(model: Type):
    pk = next(c for c in model.__table__.columns if c.primary_key)
    return pk.name, isinstance(pk.type, Integer)


def _register_entity(
    app: FastAPI, spec: AppSpec, entity: str, db: RuntimeDB, get_user
) -> None:
    table = table_name(entity)
    model = db.models[table]
    spec_table = _spec_table(spec, table)
    owner_col = _owner_column(spec_table, table_name("User")) if spec_table else None
    columns = [c.name for c in model.__table__.columns]
    pk_name, pk_is_int = _pk_info(model)
    # Path param name must match the handler arg (`item_id`); the spec uses
    # `{id}` cosmetically, but the served route binds `{item_id}`.
    coll = collection_path(entity)
    item = coll + "/{item_id}"
    Session = db.session_factory

    def cast_id(item_id: str):
        return int(item_id) if pk_is_int else item_id

    # ---- LIST -------------------------------------------------------------
    def list_items(current: Dict = Depends(get_user)):
        scope = authorize(spec, current, entity, "read")
        with Session() as s:
            q = s.query(model)
            if scope == "own" and owner_col:
                q = q.filter(getattr(model, owner_col) == current["id"])
            return [row_to_dict(o) for o in q.all()]

    # ---- CREATE -----------------------------------------------------------
    def create_item(payload: Dict = Body(...), current: Dict = Depends(get_user)):
        scope = authorize(spec, current, entity, "create")
        data = {k: v for k, v in payload.items() if k in columns}
        if not pk_is_int and not data.get(pk_name):
            data[pk_name] = uuid4().hex
        if scope == "own" and owner_col and not data.get(owner_col):
            data[owner_col] = current["id"]
        with Session() as s:
            obj = model(**data)
            s.add(obj)
            s.commit()
            s.refresh(obj)
            return row_to_dict(obj)

    # ---- READ ONE ---------------------------------------------------------
    def get_item(item_id: str, current: Dict = Depends(get_user)):
        scope = authorize(spec, current, entity, "read")
        with Session() as s:
            obj = s.get(model, cast_id(item_id))
            if obj is None:
                raise HTTPException(404, f"{entity} not found.")
            if scope == "own" and owner_col and getattr(obj, owner_col) != current["id"]:
                raise HTTPException(403, "You do not own this resource.")
            return row_to_dict(obj)

    # ---- UPDATE -----------------------------------------------------------
    def update_item(item_id: str, payload: Dict = Body(...), current: Dict = Depends(get_user)):
        scope = authorize(spec, current, entity, "update")
        with Session() as s:
            obj = s.get(model, cast_id(item_id))
            if obj is None:
                raise HTTPException(404, f"{entity} not found.")
            if scope == "own" and owner_col and getattr(obj, owner_col) != current["id"]:
                raise HTTPException(403, "You do not own this resource.")
            for k, v in payload.items():
                if k in columns and k != pk_name:
                    setattr(obj, k, v)
            s.commit()
            s.refresh(obj)
            return row_to_dict(obj)

    # ---- DELETE -----------------------------------------------------------
    def delete_item(item_id: str, current: Dict = Depends(get_user)):
        scope = authorize(spec, current, entity, "delete")
        with Session() as s:
            obj = s.get(model, cast_id(item_id))
            if obj is None:
                raise HTTPException(404, f"{entity} not found.")
            if scope == "own" and owner_col and getattr(obj, owner_col) != current["id"]:
                raise HTTPException(403, "You do not own this resource.")
            s.delete(obj)
            s.commit()
            return {"deleted": item_id}

    tag = [entity]
    app.add_api_route(coll, list_items, methods=["GET"], tags=tag, name=f"list_{table}")
    app.add_api_route(coll, create_item, methods=["POST"], tags=tag, name=f"create_{table}")
    app.add_api_route(item, get_item, methods=["GET"], tags=tag, name=f"get_{table}")
    app.add_api_route(item, update_item, methods=["PUT"], tags=tag, name=f"update_{table}")
    app.add_api_route(item, delete_item, methods=["DELETE"], tags=tag, name=f"delete_{table}")


def seed_users(spec: AppSpec, db: RuntimeDB) -> Dict[str, str]:
    """Seed demo users so the auth layer has identities. Returns email->id."""
    users_table = table_name("User")
    UserModel = db.models.get(users_table)
    if UserModel is None:
        return {}
    cols = {c.name for c in UserModel.__table__.columns}
    demo = [
        {"email": "admin@demo.com", "role": "admin", "plan": "premium"},
        {"email": "free@demo.com", "role": "user", "plan": "free"},
        {"email": "premium@demo.com", "role": "user", "plan": "premium"},
    ]
    ids: Dict[str, str] = {}
    with db.session_factory() as s:
        for row in demo:
            uid = uuid4().hex
            payload = {"id": uid}
            payload.update({k: v for k, v in row.items() if k in cols})
            s.add(UserModel(**payload))
            ids[row["email"]] = uid
        s.commit()
    return ids


def build_runtime_app(
    spec: AppSpec, db_url: str = "sqlite://", seed: bool = True
) -> FastAPI:
    """Build a runnable FastAPI app from a validated AppSpec."""
    app = FastAPI(title=spec.app_name, version="generated")
    db = build_models(spec, db_url=db_url)
    get_user = make_auth_dependency(spec, db.models, db.session_factory)

    entities: List[str] = []
    for ep in spec.api.endpoints:
        if ep.entity not in entities:
            entities.append(ep.entity)
    for entity in entities:
        if table_name(entity) in db.models:
            _register_entity(app, spec, entity, db, get_user)

    app.state.runtime_db = db
    app.state.spec = spec
    app.state.demo_users = seed_users(spec, db) if seed else {}

    @app.get("/__meta__", tags=["_runtime"])
    def meta():
        return {
            "app_name": spec.app_name,
            "entities": entities,
            "tables": [t.name for t in spec.db.tables],
            "roles": spec.auth.roles,
            "routes": [
                {"method": e.method, "path": e.path, "entity": e.entity, "action": e.action}
                for e in spec.api.endpoints
            ],
            "demo_users": app.state.demo_users,
        }

    return app
