"""Tests for all LLM providers using httpx.MockTransport."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from qalam.llm.base import extract_json_object
from qalam.llm.providers import (
    AnthropicProvider,
    ClaudeCLIProvider,
    GeminiCLIProvider,
    GeminiProvider,
    MockProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    OpenRouterProvider,
)
from qalam.models import LLMMessage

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


def test_claude_cli_provider_parses_json() -> None:
    fake_proc = SimpleNamespace(
        returncode=0,
        stdout=json.dumps(
            {
                "result": "نهض سوبارو من فوق التراب الرطب.",
                "usage": {"input_tokens": 15, "output_tokens": 11},
            }
        ),
        stderr="",
    )
    with (
        patch("qalam.llm.providers.shutil.which", return_value="claude"),
        patch("qalam.llm.providers.subprocess.run", return_value=fake_proc) as mock_run,
    ):
        resp = ClaudeCLIProvider(model="sonnet").complete(MSGS)
    assert resp.content == "نهض سوبارو من فوق التراب الرطب."
    assert resp.input_tokens == 15
    assert resp.output_tokens == 11
    cmd = mock_run.call_args.args[0]
    assert "-p" in cmd
    assert "--output-format" in cmd
    assert mock_run.call_args.kwargs["encoding"] == "utf-8"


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
        patch("qalam.llm.providers.shutil.which", return_value="gemini"),
        patch("qalam.llm.providers.subprocess.run", return_value=fake_proc) as mock_run,
    ):
        resp = GeminiCLIProvider(model="gemini-2.5-pro").complete(MSGS, json_mode=True)
    assert resp.content == '{"chapter_title_ar": "المعمودية"}'
    assert resp.input_tokens == 30
    assert resp.output_tokens == 8
    assert mock_run.call_args.kwargs["encoding"] == "utf-8"


def test_mock_provider_returns_arabic() -> None:
    resp = MockProvider().complete([LLMMessage(role="user", content="Translate chapter")])
    assert "سوبارو" in resp.content
