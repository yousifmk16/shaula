"""Content-addressed disk cache for LLM responses."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from shaula.models import LLMMessage, LLMResponse

DEFAULT_CACHE_DIR = Path(".shaula_cache")


class DiskLLMCache:
    """Stores successful non-mock LLM responses keyed by SHA-256 of request parameters."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR

    @staticmethod
    def make_key(
        provider: str,
        model: str,
        temperature: float,
        json_mode: bool,
        messages: list[LLMMessage],
    ) -> str:
        payload = {
            "provider": provider,
            "model": model,
            "temperature": round(temperature, 4),
            "json_mode": json_mode,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get(self, key: str) -> LLMResponse | None:
        path = self.cache_dir / f"{key}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return LLMResponse.model_validate(data)
        except (OSError, ValueError):
            return None

    def put(self, key: str, response: LLMResponse) -> None:
        if response.provider == "mock":
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cache_dir / f"{key}.json"
        path.write_text(
            json.dumps(response.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
