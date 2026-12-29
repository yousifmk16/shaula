"""Concrete LLM provider implementations: Gemini, Anthropic, OpenRouter, OpenAI-compatible, Ollama, and Mock."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from shaula.llm.base import ClaudeQuotaLimitError, LLMError, LLMProvider
from shaula.models import LLMMessage, LLMResponse

DEFAULT_CLAUDE_QUOTA_PATH = Path(".shaula_claude_quota.json")
DEFAULT_MAX_5H_UTILIZATION = 0.95


def load_claude_quota(quota_file: Path | None = None) -> dict[str, Any]:
    """Load the latest persisted Claude rate_limit_info snapshot."""
    target = quota_file or DEFAULT_CLAUDE_QUOTA_PATH
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_claude_quota(rate_limit_info: dict[str, Any], quota_file: Path | None = None) -> None:
    """Persist Claude's latest rate_limit_info snapshot to disk."""
    target = quota_file or DEFAULT_CLAUDE_QUOTA_PATH
    payload = dict(rate_limit_info)
    payload["updated_at"] = int(time.time())
    try:
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _split_system_and_chat(messages: list[LLMMessage]) -> tuple[str, list[LLMMessage]]:
    """Extract system instruction text separately from user/assistant messages."""
    system_parts: list[str] = []
    chat_messages: list[LLMMessage] = []
    for msg in messages:
        if msg.role == "system":
            system_parts.append(msg.content)
        else:
            chat_messages.append(msg)
    return "\n\n".join(system_parts), chat_messages


DEFAULT_GEMINI_FALLBACK_MODELS: tuple[str, ...] = ("gemini-3-flash-preview", "gemini-3.1-flash-lite")


class GeminiProvider(LLMProvider):
    """Google Gemini API provider (generativelanguage.googleapis.com)."""

    provider_name = "gemini"

    def __init__(
        self,
        model: str = "gemini-3.8-flash",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 180.0,
        max_retries: int = 3,
        fallback_models: list[str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key or os.getenv("GEMINI_API_KEY") or "",
            base_url=base_url or "https://generativelanguage.googleapis.com/v1beta",
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )
        if fallback_models is not None:
            self.fallback_models = list(fallback_models)
        elif transport is None:
            self.fallback_models = [m for m in DEFAULT_GEMINI_FALLBACK_MODELS if m != model]
        else:
            self.fallback_models = []

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        if not self.api_key:
            raise LLMError(
                "GEMINI_API_KEY is not set. Add it to your .env file or switch provider."
            )

        system_text, chat_messages = _split_system_and_chat(messages)
        contents: list[dict[str, Any]] = []
        for msg in chat_messages:
            role = "model" if msg.role == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg.content}]})

        generation_config: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        if json_mode:
            generation_config["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": generation_config,
        }
        if system_text:
            payload["systemInstruction"] = {"parts": [{"text": system_text}]}

        candidate_models = [self.model, *[m for m in self.fallback_models if m != self.model]]
        used_model = self.model
        data: dict[str, Any] | None = None
        for idx, candidate in enumerate(candidate_models):
            url = f"{self.base_url}/models/{candidate}:generateContent"
            try:
                data = self._post_json_with_retry(
                    url,
                    headers={"Content-Type": "application/json"},
                    params={"key": self.api_key},
                    json_body=payload,
                )
                used_model = candidate
                break
            except LLMError as exc:
                err_s = str(exc)
                is_failover = any(
                    marker in err_s
                    for marker in ("API error 503", "API error 429", "API error 404", "network error")
                )
                if is_failover and idx + 1 < len(candidate_models):
                    continue
                raise

        if data is None:
            raise LLMError("Gemini failed across all candidate models.")

        candidates = data.get("candidates") or []
        if not candidates:
            raise LLMError(f"Gemini returned no candidates: {str(data)[:400]}")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(part.get("text", "") for part in parts)
        usage = data.get("usageMetadata", {})
        return LLMResponse(
            content=text,
            provider=self.provider_name,
            model=used_model,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
            raw=data,
        )


class AnthropicProvider(LLMProvider):
    """Anthropic Claude Messages API provider."""

    provider_name = "anthropic"

    def __init__(
        self,
        model: str = "claude-sonnet-4-20250514",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 180.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key or os.getenv("ANTHROPIC_API_KEY") or "",
            base_url=base_url or "https://api.anthropic.com/v1",
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        if not self.api_key:
            raise LLMError(
                "ANTHROPIC_API_KEY is not set. Add it to your .env file or switch provider."
            )

        system_text, chat_messages = _split_system_and_chat(messages)
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": m.role, "content": m.content} for m in chat_messages],
        }
        if system_text:
            payload["system"] = system_text

        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }
        data = self._post_json_with_retry(
            f"{self.base_url}/messages",
            headers=headers,
            json_body=payload,
        )

        blocks = data.get("content") or []
        text = "".join(
            block.get("text", "") for block in blocks if block.get("type") == "text"
        )
        usage = data.get("usage", {})
        return LLMResponse(
            content=text,
            provider=self.provider_name,
            model=self.model,
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            raw=data,
        )


class OpenAICompatibleProvider(LLMProvider):
    """OpenAI API and compatible endpoints (DeepSeek, Groq, LM Studio, vLLM)."""

    provider_name = "openai"

    def __init__(
        self,
        model: str = "gpt-4o",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 180.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key or os.getenv("OPENAI_API_KEY") or "",
            base_url=base_url or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1",
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )

    def _extra_headers(self) -> dict[str, str]:
        return {}

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        if not self.api_key:
            raise LLMError(
                f"{self.provider_name.upper()} API key is not set. Add it to your .env file."
            )

        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            **self._extra_headers(),
        }
        data = self._post_json_with_retry(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json_body=payload,
        )

        choices = data.get("choices") or []
        if not choices:
            raise LLMError(f"{self.provider_name} returned no choices: {str(data)[:400]}")
        text = choices[0].get("message", {}).get("content", "")
        usage = data.get("usage", {})
        return LLMResponse(
            content=text,
            provider=self.provider_name,
            model=self.model,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            raw=data,
        )


class OpenRouterProvider(OpenAICompatibleProvider):
    """OpenRouter provider (single key access to Gemini, Claude, GPT, Qwen, etc.)."""

    provider_name = "openrouter"

    def __init__(
        self,
        model: str = "anthropic/claude-sonnet-4",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 180.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key or os.getenv("OPENROUTER_API_KEY") or "",
            base_url=base_url or "https://openrouter.ai/api/v1",
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )

    def _extra_headers(self) -> dict[str, str]:
        return {
            "HTTP-Referer": "https://github.com/shaula-translator",
            "X-Title": "Shaula Arabic Novel Translator",
        }


class OllamaProvider(LLMProvider):
    """Local Ollama server provider (/api/chat)."""

    provider_name = "ollama"

    def __init__(
        self,
        model: str = "qwen3:32b",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 300.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key,
            base_url=base_url or os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434",
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "stream": False,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if json_mode:
            payload["format"] = "json"

        data = self._post_json_with_retry(
            f"{self.base_url}/api/chat",
            headers={"Content-Type": "application/json"},
            json_body=payload,
        )
        text = data.get("message", {}).get("content", "")
        return LLMResponse(
            content=text,
            provider=self.provider_name,
            model=self.model,
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
            raw=data,
        )


class ClaudeCLIProvider(LLMProvider):
    """Subscription-backed Claude provider using the locally installed `claude` CLI.

    Enforces a configurable 5-hour utilization ceiling (default 95%) using
    `rate_limit_event` emitted by `--output-format stream-json --verbose`, and
    passes `--safe-mode` to strip MCP/plugin prompt overhead (~320k tokens -> lean).
    """

    provider_name = "claude-cli"

    def __init__(
        self,
        model: str = "sonnet",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 300.0,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
        max_five_hour_utilization: float | None = None,
        quota_file: Path | None = None,
    ) -> None:
        super().__init__(
            model=model,
            api_key="cli",
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )
        if max_five_hour_utilization is None:
            env_val = os.getenv("CLAUDE_MAX_5H_UTILIZATION")
            max_five_hour_utilization = float(env_val) if env_val else DEFAULT_MAX_5H_UTILIZATION
        self.max_five_hour_utilization = max_five_hour_utilization
        self.quota_file = quota_file or DEFAULT_CLAUDE_QUOTA_PATH

    def _check_quota_before_call(self) -> None:
        info = load_claude_quota(self.quota_file)
        if not info:
            return
        now = time.time()
        unified = info.get("unifiedWindows") or {}
        five_hour = unified.get("five_hour") or {}
        resets_at = int(five_hour.get("resetsAt") or info.get("resetsAt") or 0)
        # If the 5-hour window has already reset, allow the call
        if resets_at and now >= resets_at:
            return
        utilization = float(five_hour.get("utilization") or 0.0)
        fh_status = five_hour.get("status")
        top_status = info.get("status")
        allowed_statuses = {"allowed", "allowed_warning"}
        if (
            utilization >= self.max_five_hour_utilization
            or (fh_status is not None and fh_status not in allowed_statuses)
            or (top_status is not None and top_status not in allowed_statuses)
        ):
            raise ClaudeQuotaLimitError(
                utilization=utilization,
                resets_at=resets_at,
                limit=self.max_five_hour_utilization,
            )

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        # Fail fast before spawning Claude if 5-hour limit ceiling is reached
        self._check_quota_before_call()

        claude_bin = shutil.which("claude")
        if not claude_bin:
            raise LLMError(
                "Claude CLI (`claude`) not found on PATH. Install Claude Code or switch to `anthropic` API."
            )

        system_text, chat_messages = _split_system_and_chat(messages)
        prompt_parts: list[str] = []
        if system_text:
            prompt_parts.append(system_text)
        for msg in chat_messages:
            if msg.role == "assistant":
                prompt_parts.append(f"[Assistant]\n{msg.content}")
            else:
                prompt_parts.append(msg.content)
        full_prompt = "\n\n".join(prompt_parts)

        cmd = [
            claude_bin,
            "-p",
            "--model",
            self.model,
            "--output-format",
            "stream-json",
            "--verbose",
            "--safe-mode",
            "--no-session-persistence",
            "--tools",
            "",
            "--strict-mcp-config",
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=full_prompt,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=self.timeout,
                cwd=tempfile.gettempdir(),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"claude-cli timed out after {self.timeout}s") from exc

        stdout = proc.stdout.strip()
        content_parts: list[str] = []
        result_text: str | None = None
        in_tok = None
        out_tok = None
        raw: dict[str, Any] = {}
        is_error = False

        for line in stdout.splitlines():
            line = line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            ev_type = event.get("type")
            if ev_type == "rate_limit_event":
                info = event.get("rate_limit_info")
                if isinstance(info, dict):
                    save_claude_quota(info, self.quota_file)
            elif ev_type == "assistant":
                msg = event.get("message") or {}
                for block in msg.get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "text":
                        content_parts.append(str(block.get("text") or ""))
            elif ev_type == "result":
                raw = event
                is_error = bool(event.get("is_error"))
                if "result" in event and event["result"] is not None:
                    result_text = str(event["result"])
                usage = event.get("usage") or {}
                if isinstance(usage, dict):
                    in_tok = usage.get("input_tokens")
                    out_tok = usage.get("output_tokens")

        if proc.returncode != 0 or is_error:
            err = (result_text or proc.stderr or stdout or "").strip()
            if "rate limit" in err.lower() or "usage limit" in err.lower() or "limit reached" in err.lower():
                info = load_claude_quota(self.quota_file)
                fh = (info.get("unifiedWindows") or {}).get("five_hour") or {}
                raise ClaudeQuotaLimitError(
                    utilization=float(fh.get("utilization") or 1.0),
                    resets_at=int(fh.get("resetsAt") or info.get("resetsAt") or 0),
                    limit=self.max_five_hour_utilization,
                    message=f"Claude rate limit reached: {err[:400]}",
                )
            raise LLMError(f"claude-cli exited with code {proc.returncode}: {err[:500]}")

        content = result_text if result_text is not None else ("".join(content_parts) or stdout)
        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=self.model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            raw=raw,
        )


class GeminiCLIProvider(LLMProvider):
    """Subscription-backed Gemini provider using Google's official `gemini` CLI."""

    provider_name = "gemini-cli"

    def __init__(
        self,
        model: str = "gemini-3.8-flash",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 300.0,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            model=model,
            api_key="cli",
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        gemini_bin = shutil.which("gemini")
        if not gemini_bin:
            raise LLMError(
                "Gemini CLI (`gemini`) not found on PATH. Install with `npm install -g @google/gemini-cli` or set GEMINI_API_KEY."
            )

        system_text, chat_messages = _split_system_and_chat(messages)
        prompt_parts: list[str] = []
        if system_text:
            prompt_parts.append(system_text)
        for msg in chat_messages:
            if msg.role == "assistant":
                prompt_parts.append(f"[Assistant]\n{msg.content}")
            else:
                prompt_parts.append(msg.content)
        full_prompt = "\n\n".join(prompt_parts)

        cmd = [
            gemini_bin,
            "--model",
            self.model,
            "--output-format",
            "json",
            "-p",
            "Follow the instructions provided on stdin.",
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=full_prompt,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=self.timeout,
                cwd=tempfile.gettempdir(),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"gemini-cli timed out after {self.timeout}s") from exc

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise LLMError(f"gemini-cli exited with code {proc.returncode}: {err[:500]}")

        stdout = proc.stdout.strip()
        in_tok = None
        out_tok = None
        raw: dict[str, Any] = {}
        try:
            data = json.loads(stdout)
            if isinstance(data, dict):
                raw = data
                content = str(data.get("response") or data.get("result") or stdout)
                stats = data.get("stats") or {}
                if isinstance(stats, dict):
                    models_stats = stats.get("models") or {}
                    if isinstance(models_stats, dict) and models_stats:
                        first_model = next(iter(models_stats.values()))
                        tokens = (first_model or {}).get("tokens") or {}
                        in_tok = tokens.get("input") or tokens.get("prompt")
                        out_tok = tokens.get("candidates") or tokens.get("output")
            else:
                content = stdout
        except json.JSONDecodeError:
            content = stdout

        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=self.model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            raw=raw,
        )


AGY_MODEL_ALIASES: dict[str, str] = {
    "neon": "gemini-4-neon-high",
    "gemini-4-neon": "gemini-4-neon-high",
    "neon-low": "gemini-4-neon-low",
    "neon-medium": "gemini-4-neon-medium",
    "neon-high": "gemini-4-neon-high",
    "neon-xhigh": "gemini-4-neon-xhigh",
    "carbon": "gemini-4-carbon-high",
    "gemini-4-carbon": "gemini-4-carbon-high",
    "hydrogen": "gemini-4-hydrogen-high",
    "gemini-4-hydrogen": "gemini-4-hydrogen-high",
    "helium": "gemini-helium-high",
    "gemini-helium": "gemini-helium-high",
    "claude-opus": "claude-opus-5-5-high",
    "claude-sonnet": "claude-sonnet-5-5-high",
}


def find_agy_binary() -> str | None:
    """Locate the Antigravity CLI (`agy`) binary in PATH or default install directories."""
    found = shutil.which("agy")
    if found:
        return found
    local_app = os.getenv("LOCALAPPDATA")
    candidates: list[Path] = []
    if local_app:
        candidates.append(Path(local_app) / "agy" / "bin" / "agy.exe")
    candidates.append(Path.home() / ".local" / "bin" / "agy")
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return None


class AgyCLIProvider(LLMProvider):
    """Subscription-backed Google Antigravity CLI (`agy`) provider (Gemini 4 Neon, Carbon, etc.)."""

    provider_name = "agy-cli"

    def __init__(
        self,
        model: str = "gemini-4-neon-high",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 300.0,
        max_retries: int = 1,
        effort: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        raw_key = model.strip().lower()
        resolved = AGY_MODEL_ALIASES.get(raw_key, model.strip() or "gemini-4-neon-high")
        super().__init__(
            model=resolved,
            api_key=api_key or "agy-cli",
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )
        self.effort = effort

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        del temperature, max_tokens
        agy_bin = find_agy_binary()
        if not agy_bin:
            raise LLMError(
                "Antigravity CLI ('agy') not found in PATH. Install on Windows PowerShell with: "
                "irm https://antigravity.google/cli/install.ps1 | iex  then run 'agy login'."
            )

        system_text, chat_messages = _split_system_and_chat(messages)
        parts: list[str] = [
            (
                "IMPORTANT: Answer directly from the prompt text below. "
                "Do NOT invoke any tools, do NOT read or write files, and do NOT run shell commands."
            )
        ]
        if system_text:
            parts.append(f"SYSTEM INSTRUCTIONS:\n{system_text}")
        for msg in chat_messages:
            parts.append(f"{msg.role.upper()}:\n{msg.content}")
        if json_mode:
            parts.append(
                "IMPORTANT: Return ONLY a valid raw JSON object matching the requested schema. "
                "No markdown fences, no commentary."
            )
        prompt = "\n\n".join(parts)

        cmd = [
            agy_bin,
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--model",
            self.model,
            "--disable-slash-commands",
        ]
        if self.effort:
            cmd.extend(["--effort", self.effort])

        stdin_payload = (
            json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
        )
        try:
            proc = subprocess.run(
                cmd,
                input=stdin_payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                cwd=tempfile.gettempdir(),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"Antigravity CLI ('agy') timed out after {self.timeout}s") from exc
        except OSError as exc:
            raise LLMError(f"Failed to execute Antigravity CLI ('agy'): {exc}") from exc

        result_obj: dict[str, Any] | None = None
        for raw_line in proc.stdout.splitlines():
            line = raw_line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("event") == "result" and isinstance(event.get("result"), dict):
                result_obj = event["result"]
            elif "response" in event and "status" in event:
                result_obj = event

        if proc.returncode != 0 and result_obj is None:
            detail = (proc.stderr or proc.stdout).strip()[:500]
            hint = " Run 'agy login' first." if "auth" in detail.lower() else ""
            raise LLMError(f"agy-cli failed (exit {proc.returncode}): {detail}{hint}")

        if result_obj is None:
            detail = (proc.stderr or proc.stdout).strip()[:400]
            raise LLMError(f"agy-cli returned no result event: {detail}")

        status = str(result_obj.get("status", "SUCCESS")).upper()
        if status not in ("SUCCESS", "OK", ""):
            err_msg = str(result_obj.get("error") or result_obj)[:400]
            hint = " Run 'agy login' first." if "auth" in err_msg.lower() else ""
            raise LLMError(f"agy-cli error ({status}): {err_msg}{hint}")

        content = str(result_obj.get("response", "")).strip()
        usage = result_obj.get("usage") or {}
        in_tok = usage.get("input_tokens") if isinstance(usage, dict) else None
        out_tok = usage.get("output_tokens") if isinstance(usage, dict) else None
        return LLMResponse(
            content=content,
            provider=self.provider_name,
            model=self.model,
            input_tokens=in_tok if isinstance(in_tok, int) else None,
            output_tokens=out_tok if isinstance(out_tok, int) else None,
            raw=result_obj,
        )


class MockProvider(LLMProvider):
    """Deterministic offline provider for tests and dry-runs without API keys."""

    provider_name = "mock"

    def __init__(
        self,
        model: str = "mock-v1",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 10.0,
        max_retries: int = 0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            model=model,
            api_key="mock",
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )

    def complete(
        self,
        messages: list[LLMMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        combined = "\n".join(m.content for m in messages)
        if json_mode and "chapter_title_ar" in combined:
            # Pass 1 Analyzer response
            match = re.search(r"chapter_id:\s*([^\n]+)", combined)
            chapter_id = match.group(1).strip() if match else "sample-ch"
            para_nums = [int(n) for n in re.findall(r"^\[P(\d+)\]", combined, re.MULTILINE)]
            end_p = max(para_nums) if para_nums else 3
            payload = {
                "chapter_id": chapter_id,
                "chapter_title_ar": "الاستهلال التجريبي",
                "summary": "يستفيق سوبارو في غابة غريبة بعيداً عن برج مراقبة الثريا، ويجد ريم الفاقدة للذاكرة تنظر إليه بارتيابٍ شديد.",
                "key_events": [
                    "وصول سوبارو وريم ولويس إلى إمبراطورية فولاكيا.",
                    "توجّس ريم من عبق الساحرة العالق بسوبارو.",
                ],
                "scenes": [
                    {
                        "scene_number": 1,
                        "start_paragraph": 1,
                        "end_paragraph": end_p,
                        "setting": "غابة بادهايم في إمبراطورية فولاكيا",
                        "mood": "مشدود ومشوب بالريبة",
                        "active_characters": ["Natsuki Subaru", "Rem", "Louis Arneb"],
                        "gender_pronoun_notes": [
                            "سوبارو: مذكر (قال، التفت، خطا).",
                            "ريم: مؤنث (قالت، حدّقت، ارتابت).",
                            "لويس: مؤنث (تصدر أصواتاً طفولية غير مترابطة).",
                        ],
                        "honorific_guidance": [
                            "ريم لا تتذكر سوبارو؛ تخاطبه بحذرٍ وجفاءٍ دون ألقاب ألفة."
                        ],
                        "jp_en_nuance_notes": [
                            "الحفاظ على تباين نبرة سوبارو القلقة مقابل برود ريم المرتابة."
                        ],
                        "brief": "مشهد افتتاحي يرسّخ العزلة والخطر بعد انتقالهم المفاجئ.",
                    }
                ],
                "new_terms": [
                    {
                        "en": "Vollachian Soldier",
                        "jp": "帝国兵",
                        "ar": "جندي فولاكي",
                        "category": "faction",
                        "notes": "جنود إمبراطورية فولاكيا.",
                    }
                ],
                "new_characters": [],
                "chunks": [
                    {
                        "chunk_index": 1,
                        "start_paragraph": 1,
                        "end_paragraph": end_p,
                        "focus": "ترجمة المشهد الافتتاحي بفصحى أدبية رشيقة.",
                    }
                ],
                "continuity_notes": "يتّصل الفصل مباشرةً بنهاية القوس السادس في برج مراقبة الثريا.",
            }
            text = json.dumps(payload, ensure_ascii=False, indent=2)
        elif json_mode and "edits_made" in combined:
            # Pass 3 QA Editor response
            draft_match = re.search(
                r"<arabic_draft>\s*([\s\S]*?)\s*</arabic_draft>", combined
            )
            draft_text = (
                draft_match.group(1).strip()
                if draft_match
                else "نهض سوبارو من فوق التراب الرطب، يلتقط أنفاسه المتقطعة بينما خيّم الصمت على الغابة."
            )
            # Clean one known calque if a test passes dirty text into QA
            revised = draft_text.replace("أصبح قلبه قاسياً", "قسا قلبه")
            revised = revised.replace("قام بالتفكير", "فكّر")
            revised = revised.replace("بالرغم من", "على")
            revised = revised.replace("من خلال", "بـ")
            payload = {
                "revised_text": revised,
                "mqm_scores": {
                    "accuracy": 96,
                    "aranjiyyah": 98,
                    "gender_agreement": 99,
                    "character_voice": 95,
                    "glossary": 100,
                },
                "edits_made": [
                    {
                        "category": "الأسلوب ومكافحة العرنجية",
                        "issue": "مراجعة التراكيب والأفعال وضمان اتساق الضمائر.",
                        "fix": "تثبيت الإيجاز العربي الأصيل ومطابقة المصطلحات.",
                    }
                ],
                "review_queue": [],
                "fidelity_notes": "حُفظت فقرات الأصل كاملةً دون حذفٍ أو إضافة.",
                "approved": True,
            }
            text = json.dumps(payload, ensure_ascii=False, indent=2)
        else:
            # Pass 2 Writer response
            text = (
                "نهض سوبارو من فوق الأرض الرطبة متثاقلاً، يتفحّص ما حوله بوجلٍ بينما انحسر الدخان شيئاً فشيئاً عن أشجار الغابة الكثيفة. لم يبقَ لبرج مراقبة الثريا أثرٌ في الأفق، وكأنّ الظلال اقتلعتهم من ذلك المكان وقذفت بهم في أرضٍ غريبة لا يعرفونها.\n\n"
                "قال في نفسه والقلق يعتصر صدره: «أين نحن بحقّ السماء؟ إنّها ليست كثبان أوغريا الرملية... بل لعلّنا سقطنا في إمبراطورية فولاكيا نفسها!»\n\n"
                "على بُعد خطواتٍ منه، رمقته ريم بعينين باردتين يملؤهما الحذر، إذ فاح منها نفورٌ صامتٌ من عبق الساحرة العالق به. أمّا لويس فكانت تتمتم بأصواتٍ متقطعة لا يُفهم منها سوى براءةٍ غريبة تُحيّر الناظر."
            )

        return LLMResponse(
            content=text,
            provider=self.provider_name,
            model=self.model,
            input_tokens=len(combined) // 4,
            output_tokens=len(text) // 4,
        )
