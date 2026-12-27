"""Factory and diagnostics for LLM providers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx

from shaula.llm.base import LLMProvider
from shaula.llm.providers import (
    AgyCLIProvider,
    AnthropicProvider,
    ClaudeCLIProvider,
    GeminiCLIProvider,
    GeminiProvider,
    MockProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    OpenRouterProvider,
    find_agy_binary,
    load_claude_quota,
)

PROVIDER_MAP: dict[str, type[LLMProvider]] = {
    "agy-cli": AgyCLIProvider,
    "gemini": GeminiProvider,
    "gemini-cli": GeminiCLIProvider,
    "anthropic": AnthropicProvider,
    "claude-cli": ClaudeCLIProvider,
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


def _claude_cli_logged_in() -> bool:
    claude_bin = shutil.which("claude")
    if not claude_bin:
        return False
    try:
        proc = subprocess.run(
            [claude_bin, "auth", "status"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        data = json.loads(proc.stdout)
        return bool(isinstance(data, dict) and data.get("loggedIn"))
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return False


def _agy_cli_logged_in() -> bool:
    agy_bin = find_agy_binary()
    if not agy_bin:
        return False
    try:
        proc = subprocess.run(
            [agy_bin, "login", "--status"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _gemini_cli_ready() -> bool:
    if not shutil.which("gemini"):
        return False
    creds = Path.home() / ".gemini" / "oauth_creds.json"
    return creds.exists() or bool(os.getenv("GEMINI_API_KEY"))


def _claude_role_label() -> str:
    info = load_claude_quota()
    fh = (info.get("unifiedWindows") or {}).get("five_hour") or {}
    if fh and fh.get("utilization") is not None:
        pct = float(fh["utilization"]) * 100
        return f"Subscription Writer & QA (5h: {pct:.0f}% / 95% cap)"
    return "Subscription Literary Arabic Writer & QA"


def check_provider_statuses() -> list[dict[str, Any]]:
    """Report configuration status for all supported providers."""
    ollama_url = os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"
    return [
        {
            "provider": "agy-cli",
            "env_var": "Antigravity login (`agy login`)",
            "configured": _agy_cli_logged_in(),
            "default_model": "gemini-4-neon-high",
            "role": "Gemini 4 Neon Analyzer, Critic & Orchestrator",
        },
        {
            "provider": "gemini-cli",
            "env_var": "Google login",
            "configured": _gemini_cli_ready(),
            "default_model": "gemini-2.5-pro",
            "role": "Subscription Analyzer / Orchestrator",
        },
        {
            "provider": "gemini",
            "env_var": "GEMINI_API_KEY",
            "configured": bool(os.getenv("GEMINI_API_KEY")),
            "default_model": "gemini-3.8-flash",
            "role": "API Analyzer / Orchestrator (long context)",
        },
        {
            "provider": "claude-cli",
            "env_var": "Claude Pro/Max",
            "configured": _claude_cli_logged_in(),
            "default_model": "sonnet",
            "role": _claude_role_label(),
        },
        {
            "provider": "anthropic",
            "env_var": "ANTHROPIC_API_KEY",
            "configured": bool(os.getenv("ANTHROPIC_API_KEY")),
            "default_model": "claude-sonnet-4-20250514",
            "role": "API Literary Arabic Writer & QA Editor",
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
