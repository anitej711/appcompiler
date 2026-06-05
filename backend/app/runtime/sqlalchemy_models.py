"""Dynamically build SQLAlchemy models from an AppSpec.db.

Given a validated DB schema, this constructs real declarative ORM classes at
runtime (one per table), creates the SQLite schema, and returns a session
factory. No code generation strings — the models are live Python classes built
with `type()`, so the generated app is immediately runnable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Type

from sqlalchemy import Column, Float, ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

from ..ir.appspec import AppSpec, Table

# SQLite storage type (from AppSpec) -> SQLAlchemy column type.
_SA_TYPE = {"TEXT": String, "INTEGER": Integer, "REAL": Float}


@dataclass
class RuntimeDB:
    models: Dict[str, Type]  # keyed by table name
    engine: object
    session_factory: object


def _build_column(table: Table, col) -> Column:
    sa_type = _SA_TYPE.get(col.sql_type, String)
    fk = next((f for f in table.foreign_keys if f.column == col.name), None)

    if col.primary_key:
        # Integer PKs autoincrement; TEXT PKs (uuid) are assigned at insert time.
        if sa_type is Integer:
            return Column(sa_type, primary_key=True, autoincrement=True)
        return Column(sa_type, primary_key=True)

    args = [sa_type]
    if fk is not None:
        args.append(ForeignKey(f"{fk.references_table}.{fk.references_column}"))
    return Column(*args, nullable=not col.not_null, unique=col.unique)


def build_models(spec: AppSpec, db_url: str = "sqlite://") -> RuntimeDB:
    """Construct ORM classes + schema for the spec. In-memory by default."""
    Base = declarative_base()
    models: Dict[str, Type] = {}

    for table in spec.db.tables:
        attrs = {"__tablename__": table.name}
        for col in table.columns:
            attrs[col.name] = _build_column(table, col)
        # Class name is cosmetic; the tablename is what matters.
        models[table.name] = type(table.name.capitalize(), (Base,), attrs)

    # StaticPool keeps a single shared in-memory DB across connections (needed
    # for the demo / TestClient). File URLs work too for persistence.
    connect_args = {"check_same_thread": False}
    engine_kwargs = {"connect_args": connect_args}
    if db_url in ("sqlite://", "sqlite:///:memory:"):
        engine_kwargs["poolclass"] = StaticPool

    engine = create_engine(db_url, **engine_kwargs)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return RuntimeDB(models=models, engine=engine, session_factory=session_factory)


def row_to_dict(obj) -> dict:
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}
