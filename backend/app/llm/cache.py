"""Content-addressed file cache for LLM responses.

Keyed by sha256(prompt + model). A hit makes the call free and deterministic,
which directly serves both the determinism requirement and the cost budget.
Stored as one JSON file per key under the configured cache directory.
"""

from __future__ import annotations

import json
import os
from typing import Optional

from ..canonical import content_key


class LLMCache:
    def __init__(self, directory: str, enabled: bool = True) -> None:
        self.directory = directory
        self.enabled = enabled
        if self.enabled:
            os.makedirs(self.directory, exist_ok=True)

    def _path(self, key: str) -> str:
        return os.path.join(self.directory, f"{key}.json")

    def get(self, prompt: str, model: str) -> Optional[dict]:
        if not self.enabled:
            return None
        path = self._path(content_key(prompt, model))
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None

    def put(self, prompt: str, model: str, payload: dict) -> None:
        if not self.enabled:
            return
        path = self._path(content_key(prompt, model))
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        os.replace(tmp, path)  # atomic write
