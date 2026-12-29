"""Unit tests for Wave N engines: Genre & Skopos Profiler and RAG Style & Motif Memory."""

from __future__ import annotations

from pathlib import Path

from shoula.engines.skopos import profile_genre_skopos
from shoula.engines.style_memory import load_style_exemplars, retrieve_style_exemplars
from shoula.eval.runner import run_skill_eval
from shoula.models import LLMMessage, LLMResponse
from shoula.pipeline.engine import TranslationPipeline
from shoula.style.linter import lint_arabic_text


class _EchoProvider:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []

    def complete(self, messages: list[LLMMessage], *, json_mode: bool = False) -> LLMResponse:
        self.prompts.append(messages[-1].content)
        return LLMResponse(content=self.reply, provider="mock", model="echo")


def test_skopos_profile_and_register_only_modes() -> None:
    prov = _EchoProvider("X" * 700)
    prof = profile_genre_skopos("Dark fantasy scene", "JP text", prov, mode="profile")
    assert len(prof) <= 450
    assert "Register Guard" in prov.prompts[0]

    reg = profile_genre_skopos("Noir office scene", "", prov, mode="register_only")
    assert len(reg) <= 240
    assert "lexical ceiling" in prov.prompts[1]


def test_builtin_style_exemplars_have_zero_aranjiyyah_findings() -> None:
    exemplars = load_style_exemplars()
    assert len(exemplars) >= 18
    for ex in exemplars:
        res = lint_arabic_text(str(ex["ar"]))
        assert res.findings == [], f"Exemplar {ex['id']} triggered lint: {res.findings}"


def test_retrieve_style_exemplars_ranks_by_relevance() -> None:
    noir_out = retrieve_style_exemplars(
        "The detective stood by the rain blinds checking the suspect's alibi.",
        mode="fewshot",
    )
    assert "المحقق" in noir_out or "حجته" in noir_out

    gender_out = retrieve_style_exemplars(
        "Patrasche, the black ground dragon, lowered her head silently.",
        mode="fewshot",
    )
    assert "تنينة الأرض السوداء" in gender_out

    motif_out = retrieve_style_exemplars(
        "In the end, he was hot on her heels through the forest.",
        mode="motifs",
    )
    assert len(motif_out) <= 350
    assert "«" in motif_out


def test_retrieve_style_exemplars_merges_project_local_yaml(tmp_path: Path) -> None:
    local_yaml = tmp_path / "style_memory.yaml"
    local_yaml.write_text(
        'exemplars:\n'
        '  - id: custom_zephyr\n'
        '    tags: [zephyr, clockwork]\n'
        '    motif: custom local motif\n'
        '    en: "The zephyr clockwork chimed at midnight."\n'
        '    ar: "دقّت ساعة النسيم الميكانيكية عند منتصف الليل."\n',
        encoding="utf-8",
    )
    out = retrieve_style_exemplars(
        "The zephyr clockwork mechanism stopped.",
        project_dir=tmp_path,
        mode="fewshot",
    )
    assert "ساعة النسيم" in out


def test_eval_runner_injects_wave_n_engines_mock(tmp_path: Path) -> None:
    pipe = TranslationPipeline("rezero-arc7")
    summary = run_skill_eval(
        pipe,
        run_name="mock-wave-n",
        suite="dev",
        brief_spec="mock:mock-v1",
        engine_skopos="profile",
        engine_rag="fewshot",
        output_root=tmp_path,
        only_ids=["dev_01_opening_gender"],
        provider_override="mock",
    )
    assert summary["engine_skopos"] == "profile"
    assert summary["engine_rag"] == "fewshot"
    ctx_path = tmp_path / "mock-wave-n" / "dev_01_opening_gender" / "work" / "context.md"
    ctx = ctx_path.read_text(encoding="utf-8")
    assert "## Genre & Skopos Profile" in ctx
    assert "## Style & Motif Exemplars" in ctx
