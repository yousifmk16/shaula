"""Tests for disk LLM cache, usage/cost ledger, and batch runner quota pause."""

from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from shaula.cli import app
from shaula.llm.base import ClaudeQuotaLimitError
from shaula.llm.cache import DiskLLMCache
from shaula.models import LLMMessage, LLMResponse, ProjectConfig
from shaula.pipeline.engine import TranslationPipeline
from shaula.pipeline.usage import append_usage_record, summarize_usage

runner = CliRunner()


def test_disk_cache_roundtrip_and_skips_mock(tmp_path: Path) -> None:
    cache = DiskLLMCache(cache_dir=tmp_path / "cache")
    msgs = [LLMMessage(role="user", content="Hello")]
    key = cache.make_key("gemini", "gemini-3.8-flash", 0.1, True, msgs)
    assert cache.get(key) is None

    # Mock responses are never cached
    cache.put(key, LLMResponse(content="nope", provider="mock", model="mock-v1"))
    assert cache.get(key) is None

    # Real provider responses cache cleanly
    cache.put(
        key,
        LLMResponse(
            content="مرحباً",
            provider="gemini",
            model="gemini-3.8-flash",
            input_tokens=10,
            output_tokens=4,
        ),
    )
    hit = cache.get(key)
    assert hit is not None
    assert hit.content == "مرحباً"
    assert hit.input_tokens == 10


def test_usage_ledger_and_cost_cli(tmp_path: Path) -> None:
    pipe = TranslationPipeline("ledger-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="ledger-demo", title="Demo"))
    append_usage_record(
        pipe.usage_log_path,
        chapter_id="ch01",
        stage="analyze",
        provider="gemini",
        model="gemini-3.8-flash",
        input_tokens=100,
        output_tokens=40,
        cached=False,
        duration_ms=500,
        cost_usd=0.001,
    )
    append_usage_record(
        pipe.usage_log_path,
        chapter_id="ch01",
        stage="analyze",
        provider="gemini",
        model="gemini-3.8-flash",
        input_tokens=100,
        output_tokens=40,
        cached=True,
        duration_ms=0,
        cost_usd=0.0,
    )
    summary = summarize_usage(pipe.usage_log_path)
    assert summary["total_calls"] == 2
    assert summary["cache_hits"] == 1
    assert summary["input_tokens"] == 100
    assert summary["output_tokens"] == 40

    res = runner.invoke(app, ["cost", "ledger-demo", "--projects-dir", str(tmp_path)])
    assert res.exit_code == 0
    assert "Usage Ledger" in res.stdout


def test_batch_runner_and_clean_quota_pause(tmp_path: Path) -> None:
    pipe = TranslationPipeline("batch-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="batch-demo", title="Batch Demo"))
    for cid in ("ch01", "ch02"):
        cdir = pipe.chapter_dir(cid)
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "source_en.txt").write_text("Subaru stood up in the forest.", encoding="utf-8")

    # Happy path with mock
    res = runner.invoke(
        app,
        [
            "batch",
            "batch-demo",
            "--all",
            "--auto",
            "--provider-override",
            "mock",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert res.exit_code == 0
    assert "Batch complete: 2/2" in res.stdout

    # Quota limit pauses cleanly with exit code 2
    with patch.object(
        TranslationPipeline,
        "translate_chapter",
        side_effect=ClaudeQuotaLimitError(utilization=0.96, resets_at=9999999999),
    ):
        res_pause = runner.invoke(
            app,
            ["batch", "batch-demo", "--all", "--projects-dir", str(tmp_path)],
        )
    assert res_pause.exit_code == 2
    assert "Batch Paused" in res_pause.stdout
    assert "ch01" in res_pause.stdout
