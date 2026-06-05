"""Materialize AppSpec.db into a real SQLite database.

Pure, dependency-free (stdlib sqlite3). Deterministic: same DbSchema produces
the same DDL. The generated database file is what proves the spec is
executable rather than merely well-formed.
"""

from __future__ import annotations

import os
import sqlite3
from typing import List

from ..ir.appspec import DbSchema, Table


def _column_ddl(table: Table) -> List[str]:
    parts: List[str] = []
    for col in table.columns:
        piece = f'"{col.name}" {col.sql_type}'
        if col.primary_key:
            piece += " PRIMARY KEY"
        if col.not_null and not col.primary_key:
            piece += " NOT NULL"
        if col.unique and not col.primary_key:
            piece += " UNIQUE"
        parts.append(piece)
    for fk in table.foreign_keys:
        parts.append(
            f'FOREIGN KEY ("{fk.column}") '
            f'REFERENCES "{fk.references_table}" ("{fk.references_column}")'
        )
    return parts


def create_table_sql(table: Table) -> str:
    body = ",\n  ".join(_column_ddl(table))
    return f'CREATE TABLE IF NOT EXISTS "{table.name}" (\n  {body}\n);'


def build_sqlite(db: DbSchema, db_path: str) -> List[str]:
    """Create all tables at `db_path`. Returns the executed DDL statements.

    Existing file is replaced so each build is reproducible.
    """
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    if os.path.exists(db_path):
        os.remove(db_path)

    statements = [create_table_sql(t) for t in db.tables]
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        for stmt in statements:
            conn.execute(stmt)
        conn.commit()
    finally:
        conn.close()
    return statements
