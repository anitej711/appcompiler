"""Canonicalization + content hashing.

Determinism is proven by hashing the lowered spec: same input -> same
`spec_hash`. Hashing uses a canonical JSON encoding (sorted keys, no
whitespace) and excludes the hash field itself so the value is stable.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel


def canonical_dumps(obj: Any) -> str:
    """Deterministic JSON: sorted keys, compact separators."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def spec_hash(spec: BaseModel) -> str:
    """sha256 over the canonicalized spec, excluding meta.spec_hash."""
    data = spec.model_dump(mode="json")
    meta = data.get("meta")
    if isinstance(meta, dict):
        meta.pop("spec_hash", None)
    return hashlib.sha256(canonical_dumps(data).encode("utf-8")).hexdigest()


def content_key(*parts: str) -> str:
    """Stable cache key from arbitrary string parts (e.g. prompt + model)."""
    joined = "\x1f".join(parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()
