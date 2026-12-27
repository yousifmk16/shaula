"""Tests for all LLM providers using httpx.MockTransport."""

import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from shaula.llm.base import ClaudeQuotaLimitError, LLMError, extract_json_object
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
    load_claude_quota,
)
from shaula.models import LLMMessage

MSGS = [
    LLMMessage(role="system", content="You are an Arabic literary translator."),
    LLMMessage(role="user", content="Translate: Hello"),
]


def test_extract_json_object_handles_fences_and_surrounding_text() -> None:
    raw = 'Sure! Here is the JSON:\n```json\n{"a": 1, "b": "مرحبا"}\n```\nDone.'
    assert extract_json_object(raw) == {"a": 1, "b": "مرحبا"}


def test_gemini_provider_request_and_parse() -> None:
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}],
                "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 5},
            },
        )

    provider = GeminiProvider(
        model="gemini-2.5-pro",
        api_key="test-gem-key",
        transport=httpx.MockTransport(handler),
    )
    resp = provider.complete(MSGS, json_mode=True)
    assert "gemini-2.5-pro:generateContent" in captured["url"]
    assert "key=test-gem-key" in captured["url"]
    assert captured["body"]["systemInstruction"]["parts"][0]["text"] == MSGS[0].content
    assert captured["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert resp.content == '{"ok": true}'
    assert resp.input_tokens == 12


def test_anthropic_provider_request_and_parse() -> None:
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "مرحباً يا صديقي"}],
                "usage": {"input_tokens": 10, "output_tokens": 7},
            },
        )

    provider = AnthropicProvider(
        model="claude-sonnet-4-20250514",
        api_key="test-ant-key",
        transport=httpx.MockTransport(handler),
    )
    resp = provider.complete(MSGS)
    assert captured["headers"]["x-api-key"] == "test-ant-key"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert captured["body"]["system"] == MSGS[0].content
    assert resp.content == "مرحباً يا صديقي"
    assert resp.output_tokens == 7


def test_openrouter_provider_request_and_parse() -> None:
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ترجمة عبر أوبن راوتر"}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 6},
            },
        )

    provider = OpenRouterProvider(
        model="anthropic/claude-sonnet-4",
        api_key="test-or-key",
        transport=httpx.MockTransport(handler),
    )
    resp = provider.complete(MSGS)
    assert "openrouter.ai" in captured["url"]
    assert captured["headers"]["authorization"] == "Bearer test-or-key"
    assert "x-title" in captured["headers"]
    assert resp.content == "ترجمة عبر أوبن راوتر"


def test_openai_compatible_provider_custom_base_url() -> None:
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "OK"}}], "usage": {}},
        )

    provider = OpenAICompatibleProvider(
        model="deepseek-chat",
        api_key="test-key",
        base_url="https://api.deepseek.com/v1",
        transport=httpx.MockTransport(handler),
    )
    resp = provider.complete(MSGS, json_mode=True)
    assert captured["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert resp.content == "OK"


def test_ollama_provider_request_and_parse() -> None:
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "message": {"content": "ترجمة محلية"},
                "prompt_eval_count": 20,
                "eval_count": 9,
            },
        )

    provider = OllamaProvider(
        model="qwen3:32b",
        transport=httpx.MockTransport(handler),
    )
    resp = provider.complete(MSGS, json_mode=True)
    assert captured["url"].endswith("/api/chat")
    assert captured["body"]["format"] == "json"
    assert resp.content == "ترجمة محلية"


def test_claude_cli_provider_parses_json(tmp_path: Path) -> None:
    quota_path = tmp_path / "quota.json"
    future_reset = int(time.time()) + 3600
    stream_lines = "\n".join(
        [
            json.dumps(
                {
                    "type": "rate_limit_event",
                    "rate_limit_info": {
                        "status": "allowed",
                        "resetsAt": future_reset,
                        "rateLimitType": "five_hour",
                        "unifiedWindows": {
                            "five_hour": {"utilization": 0.42, "resetsAt": future_reset, "status": "allowed"},
                            "seven_day": {"utilization": 0.35, "resetsAt": future_reset + 86400, "status": "allowed"},
                        },
                    },
                }
            ),
            json.dumps(
                {
                    "type": "result",
                    "is_error": False,
                    "result": "نهض سوبارو من فوق التراب الرطب.",
                    "usage": {"input_tokens": 15, "output_tokens": 11},
                }
            ),
        ]
    )
    fake_proc = SimpleNamespace(returncode=0, stdout=stream_lines, stderr="")
    with (
        patch("shaula.llm.providers.shutil.which", return_value="claude"),
        patch("shaula.llm.providers.subprocess.run", return_value=fake_proc) as mock_run,
    ):
        resp = ClaudeCLIProvider(model="sonnet", quota_file=quota_path).complete(MSGS)
    assert resp.content == "نهض سوبارو من فوق التراب الرطب."
    assert resp.input_tokens == 15
    assert resp.output_tokens == 11
    cmd = mock_run.call_args.args[0]
    assert "-p" in cmd
    assert "stream-json" in cmd
    assert "--safe-mode" in cmd
    assert mock_run.call_args.kwargs["encoding"] == "utf-8"
    saved = load_claude_quota(quota_path)
    assert saved["unifiedWindows"]["five_hour"]["utilization"] == 0.42
    assert saved["unifiedWindows"]["five_hour"]["resetsAt"] == future_reset


def test_claude_cli_blocks_at_95_percent_until_reset(tmp_path: Path) -> None:
    quota_path = tmp_path / "quota.json"
    future_reset = int(time.time()) + 3600
    quota_path.write_text(
        json.dumps(
            {
                "status": "allowed",
                "resetsAt": future_reset,
                "unifiedWindows": {
                    "five_hour": {"utilization": 0.95, "resetsAt": future_reset, "status": "allowed"}
                },
            }
        ),
        encoding="utf-8",
    )
    with (
        patch("shaula.llm.providers.shutil.which", return_value="claude"),
        patch("shaula.llm.providers.subprocess.run") as mock_run,
        pytest.raises(ClaudeQuotaLimitError) as exc_info,
    ):
        ClaudeCLIProvider(model="sonnet", quota_file=quota_path).complete(MSGS)
    assert exc_info.value.utilization == 0.95
    assert mock_run.call_count == 0

    # Once the 5-hour window resets (resetsAt in the past), calls resume normally
    past_reset = int(time.time()) - 10
    quota_path.write_text(
        json.dumps(
            {
                "status": "allowed",
                "resetsAt": past_reset,
                "unifiedWindows": {
                    "five_hour": {"utilization": 0.98, "resetsAt": past_reset, "status": "allowed"}
                },
            }
        ),
        encoding="utf-8",
    )
    fake_proc = SimpleNamespace(
        returncode=0,
        stdout=json.dumps({"type": "result", "is_error": False, "result": "تم الاستئناف", "usage": {}}),
        stderr="",
    )
    with (
        patch("shaula.llm.providers.shutil.which", return_value="claude"),
        patch("shaula.llm.providers.subprocess.run", return_value=fake_proc) as mock_run2,
    ):
        resp = ClaudeCLIProvider(model="sonnet", quota_file=quota_path).complete(MSGS)
    assert resp.content == "تم الاستئناف"
    assert mock_run2.call_count == 1


def test_gemini_cli_provider_parses_json() -> None:
    fake_proc = SimpleNamespace(
        returncode=0,
        stdout=json.dumps(
            {
                "response": '{"chapter_title_ar": "المعمودية"}',
                "stats": {"models": {"gemini-2.5-pro": {"tokens": {"input": 30, "candidates": 8}}}},
            }
        ),
        stderr="",
    )
    with (
        patch("shaula.llm.providers.shutil.which", return_value="gemini"),
        patch("shaula.llm.providers.subprocess.run", return_value=fake_proc) as mock_run,
    ):
        resp = GeminiCLIProvider(model="gemini-2.5-pro").complete(MSGS, json_mode=True)
    assert resp.content == '{"chapter_title_ar": "المعمودية"}'
    assert resp.input_tokens == 30
    assert resp.output_tokens == 8
    assert mock_run.call_args.kwargs["encoding"] == "utf-8"


def test_mock_provider_returns_arabic() -> None:
    resp = MockProvider().complete([LLMMessage(role="user", content="Translate chapter")])
    assert "سوبارو" in resp.content


def test_gemini_provider_falls_back_on_503() -> None:
    called_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called_urls.append(str(request.url))
        if "gemini-3.8-flash" in str(request.url):
            return httpx.Response(503, text='{"error":{"code":503,"status":"UNAVAILABLE"}}')
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"fallback": true}'}]}}],
                "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 4},
            },
        )

    provider = GeminiProvider(
        model="gemini-3.8-flash",
        api_key="test-key",
        max_retries=0,
        fallback_models=["gemini-2.5-flash"],
        transport=httpx.MockTransport(handler),
    )
    resp = provider.complete(MSGS, json_mode=True)
    assert len(called_urls) == 2
    assert "gemini-3.8-flash" in called_urls[0]
    assert "gemini-2.5-flash" in called_urls[1]
    assert resp.model == "gemini-2.5-flash"
    assert resp.content == '{"fallback": true}'


def test_gemini_provider_falls_back_on_404_and_timeout() -> None:
    called_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called_urls.append(str(request.url))
        if "gemini-3.8-flash" in str(request.url):
            raise httpx.ReadTimeout("timeout", request=request)
        if "gemini-3-flash-preview" in str(request.url):
            return httpx.Response(404, text='{"error":{"code":404,"status":"NOT_FOUND"}}')
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"ok": "lite"}'}]}}],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3},
            },
        )

    provider = GeminiProvider(
        model="gemini-3.8-flash",
        api_key="test-key",
        max_retries=0,
        fallback_models=["gemini-3-flash-preview", "gemini-3.1-flash-lite"],
        transport=httpx.MockTransport(handler),
    )
    resp = provider.complete(MSGS, json_mode=True)
    assert len(called_urls) == 3
    assert resp.model == "gemini-3.1-flash-lite"
    assert resp.content == '{"ok": "lite"}'


def test_agy_cli_provider_parses_stream_json_and_neon_alias() -> None:
    ndjson = "\n".join(
        [
            json.dumps({"event": "init", "conversation_id": "abc"}),
            json.dumps(
                {
                    "event": "result",
                    "result": {
                        "conversation_id": "abc",
                        "status": "SUCCESS",
                        "response": '{"literary_score": 88}',
                        "usage": {"input_tokens": 120, "output_tokens": 45},
                    },
                }
            ),
        ]
    )
    fake_proc = SimpleNamespace(returncode=0, stdout=ndjson, stderr="")
    with (
        patch("shaula.llm.providers.find_agy_binary", return_value="agy"),
        patch("shaula.llm.providers.subprocess.run", return_value=fake_proc) as mock_run,
    ):
        resp = AgyCLIProvider(model="neon").complete(MSGS, json_mode=True)
    assert resp.provider == "agy-cli"
    assert resp.model == "gemini-4-neon-high"
    assert resp.content == '{"literary_score": 88}'
    assert resp.input_tokens == 120
    assert resp.output_tokens == 45
    cmd = mock_run.call_args.args[0]
    assert "--input-format" in cmd and "stream-json" in cmd
    assert "--model" in cmd and "gemini-4-neon-high" in cmd
    assert "--disable-slash-commands" in cmd
    stdin_obj = json.loads(mock_run.call_args.kwargs["input"].strip())
    assert stdin_obj["event"] == "user"
    assert "Translate: Hello" in stdin_obj["message"]["content"]


def test_agy_cli_provider_effort_flag_and_missing_binary() -> None:
    fake_proc = SimpleNamespace(
        returncode=0,
        stdout=json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "ok"}}),
        stderr="",
    )
    with (
        patch("shaula.llm.providers.find_agy_binary", return_value="agy"),
        patch("shaula.llm.providers.subprocess.run", return_value=fake_proc) as mock_run,
    ):
        resp = AgyCLIProvider(model="neon-xhigh", effort="xhigh").complete(MSGS)
    assert resp.model == "gemini-4-neon-xhigh"
    cmd = mock_run.call_args.args[0]
    assert "--effort" in cmd and "xhigh" in cmd

    with (
        patch("shaula.llm.providers.find_agy_binary", return_value=None),
        pytest.raises(LLMError, match="install.ps1"),
    ):
        AgyCLIProvider(model="neon").complete(MSGS)
