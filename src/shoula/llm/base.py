"""Base LLM provider interface, retry logic, and JSON extraction helpers."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from typing import Any

import httpx

from shoula.models import LLMMessage, LLMResponse

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    """Raised when an LLM request fails after retries or lacks credentials."""


class ClaudeQuotaLimitError(LLMError):
    """Raised when Claude Pro/Max 5-hour utilization reaches the safety ceiling."""

    def __init__(
        self,
        utilization: float,
        resets_at: int,
        limit: float = 0.95,
        message: str | None = None,
    ) -> None:
        self.utilization = utilization
        self.resets_at = resets_at
        self.limit = limit
        if message is None:
            import time
            from datetime import UTC, datetime

            remaining_min = max(0, int((resets_at - time.time()) // 60)) if resets_at else 0
            reset_str = (
                datetime.fromtimestamp(resets_at, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
                if resets_at
                else "unknown"
            )
            message = (
                f"Claude 5-hour limit guard triggered: {utilization * 100:.1f}% used "
                f"(ceiling {limit * 100:.0f}%). Pausing claude-cli until {reset_str} "
                f"(~{remaining_min} min remaining)."
            )
        super().__init__(message)


def extract_json_object(text: str) -> dict[str, Any]:
    """Extract and parse the outermost JSON object from LLM output."""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Empty LLM response; expected a JSON object.")

    # Strip markdown code fences if present
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Fallback: locate the outermost {...} balanced object
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidate = cleaned[start : end + 1]
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed

    raise ValueError(f"Could not extract valid JSON object from response: {cleaned[:200]!r}")


class LLMProvider(ABC):
    """Abstract base class for all LLM providers."""

    provider_name: str = "base"

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 180.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/") if base_url else None
        self.timeout = timeout
        self.max_retries = max_retries
        self._transport = transport

    def _make_client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout, transport=self._transport)

    def _post_json_with_retry(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any],
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                with self._make_client() as client:
                    response = client.post(
                        url,
                        headers=headers,
                        json=json_body,
                        params=params,
                    )
                if response.status_code in RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                    delay = min(2**attempt, 16)
                    time.sleep(delay)
                    continue
                if response.status_code >= 400:
                    raise LLMError(
                        f"{self.provider_name} API error {response.status_code}: {response.text[:500]}"
                    )
                return response.json()
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(min(2**attempt, 16))
                    continue
                raise LLMError(f"{self.provider_name} network error: {exc}") from exc
        raise LLMError(f"{self.provider_name} request failed: {last_error}")

    @abstractmethod
    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        """Send chat messages to the provider and return an LLMResponse."""
