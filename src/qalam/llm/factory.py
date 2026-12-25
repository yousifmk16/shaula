"""Factory and diagnostics for LLM providers."""

from __future__ import annotations

import os
from typing import Any

import httpx

from qalam.llm.base import LLMProvider
from qalam.llm.providers import (
    AnthropicProvider,
    GeminiProvider,
    MockProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    OpenRouterProvider,
)

PROVIDER_MAP: dict[str, type[LLMProvider]] = {
    "gemini": GeminiProvider,
    "anthropic": AnthropicProvider,
    "openrouter": OpenRouterProvider,
    "openai": OpenAICompatibleProvider,
    "ollama": OllamaProvider,
    "mock": MockProvider,
}


def create_provider(
    provider_name: str,
    model: str,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> LLMProvider:
    """Instantiate an LLMProvider by name."""
    key = provider_name.strip().lower()
    cls = PROVIDER_MAP.get(key)
    if cls is None:
        supported = ", ".join(sorted(PROVIDER_MAP))
        raise ValueError(f"Unknown provider {provider_name!r}. Supported: {supported}")
    return cls(model=model, api_key=api_key, base_url=base_url, transport=transport)


def check_provider_statuses() -> list[dict[str, Any]]:
    """Report configuration status for all supported providers."""
    ollama_url = os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"
    return [
        {
            "provider": "gemini",
            "env_var": "GEMINI_API_KEY",
            "configured": bool(os.getenv("GEMINI_API_KEY")),
            "default_model": "gemini-2.5-pro",
            "role": "Analyzer / Orchestrator (long context)",
        },
        {
            "provider": "anthropic",
            "env_var": "ANTHROPIC_API_KEY",
            "configured": bool(os.getenv("ANTHROPIC_API_KEY")),
            "default_model": "claude-sonnet-4-20250514",
            "role": "Literary Arabic Writer & QA Editor",
        },
        {
            "provider": "openrouter",
            "env_var": "OPENROUTER_API_KEY",
            "configured": bool(os.getenv("OPENROUTER_API_KEY")),
            "default_model": "anthropic/claude-sonnet-4",
            "role": "All-in-one gateway (Gemini + Claude + more)",
        },
        {
            "provider": "openai",
            "env_var": "OPENAI_API_KEY",
            "configured": bool(os.getenv("OPENAI_API_KEY")),
            "default_model": "gpt-4o",
            "role": f"OpenAI / compatible ({os.getenv('OPENAI_BASE_URL') or 'api.openai.com'})",
        },
        {
            "provider": "ollama",
            "env_var": "OLLAMA_BASE_URL",
            "configured": True,
            "default_model": "qwen3:32b",
            "role": f"Local server ({ollama_url})",
        },
        {
            "provider": "mock",
            "env_var": "(none)",
            "configured": True,
            "default_model": "mock-v1",
            "role": "Offline dry-run & testing",
        },
    ]
