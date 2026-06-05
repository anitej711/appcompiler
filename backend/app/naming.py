"""Shared, pure naming conventions.

Both the schema-generation stage (S3) and the validator (S4) must agree on how
an entity name maps to a table name / route path. Centralizing the rule here
keeps that mapping a single source of truth instead of hidden, divergent logic
in two places.
"""

from __future__ import annotations


def table_name(entity: str) -> str:
    """Map a PascalCase entity name to a snake/plural table name.

    Contact -> contacts, Company -> companies, Address -> addresses.
    Deterministic and dependency-free.
    """
    base = entity.strip().lower()
    if not base:
        return base
    if base.endswith("y") and base[-2:-1] not in "aeiou":
        return base[:-1] + "ies"
    if base.endswith(("s", "x", "z", "ch", "sh")):
        return base + "es"
    return base + "s"


def collection_path(entity: str) -> str:
    """Collection route for an entity, e.g. Contact -> '/contacts'."""
    return "/" + table_name(entity)


def item_path(entity: str) -> str:
    """Item route for an entity, e.g. Contact -> '/contacts/{id}'."""
    return collection_path(entity) + "/{id}"
