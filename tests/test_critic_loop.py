"""Tests for new critic-derived rules, voice-aware Pass 3 QA, and Pass 4 blind-critic polish."""

import json
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from shoula.cli import app
from shoula.models import (
    ChapterAnalysis,
    CharacterStore,
    GlossaryStore,
    LLMResponse,
    ProjectConfig,
)
from shoula.pipeline.engine import TranslationPipeline
from shoula.pipeline.prompts import build_critic_polish_messages, build_editor_messages
from shoula.style.linter import lint_arabic_text

runner = CliRunner()


def test_critic_derived_rules_majal_ruya_and_kana_qad() -> None:
    bad_majal = lint_arabic_text("وفي مجال رؤيته المستعاد تراءت له خيامٌ منصوبة.")
    assert any(f.rule_id == "lex_majal_ruya" for f in bad_majal.findings)

    bad_kana = lint_arabic_text(
        "كان قد خلع سترته، وكان قد شمّر عن ساعديه، وكان قد أتمّ عمله في الغرفة."
    )
    assert any(f.rule_id == "density_kana_qad" for f in bad_kana.findings)

    clean = lint_arabic_text("استردّ بصره فرأى خياماً منصوبةً في طرف الوادي، ثم نهض مسرعاً.")
    assert len(clean.findings) == 0


def test_editor_voice_diagnostics_and_critic_polish_prompt() -> None:
    cfg = ProjectConfig(slug="p", title="P")
    analysis = ChapterAnalysis(chapter_id="ch01", summary="ملخص")
    msgs = build_editor_messages(
        cfg,
        analysis,
        "Hello",
        "",
        "قال ريم: «أين أنت؟",
        GlossaryStore(),
        CharacterStore(),
        lint_arabic_text("قال ريم: «أين أنت؟"),
        voice_diagnostics=["تعارض تذكير/تأنيث محتمل: قال ريم"],
    )
    assert "تشخيص الصوت والأسلوب والتدقيق" in msgs[1].content
    assert "قال ريم" in msgs[1].content

    p_msgs = build_critic_polish_messages(
        cfg,
        "ch01",
        "وفي مجال رؤيته المستعاد تراءت له خيام.",
        {
            "literary_score": 78,
            "verdict": "نقص في التكثيف البلاغي.",
            "critiques": [
                {
                    "quote": "مجال رؤيته المستعاد",
                    "issue": "تعبير تقني بارد",
                    "better_ar": "وما إن استردّ بصره",
                }
            ],
        },
        GlossaryStore(),
        CharacterStore(),
    )
    assert "مجال رؤيته المستعاد" in p_msgs[1].content
    assert "وما إن استردّ بصره" in p_msgs[1].content


def test_critic_polish_chapter_skip_and_apply(tmp_path: Path) -> None:
    pipe = TranslationPipeline("crit-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="crit-demo", title="Critic Demo"))
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    orig = "وفي مجال رؤيته المستعاد تراءت له خيامٌ منصوبةٌ ونيرانٌ موقدة في قلب الغابة."
    (cdir / "final.md").write_text(orig, encoding="utf-8")

    # Above target -> skip polish (mock returns 82)
    res_skip = pipe.critic_polish_chapter("ch01", target_score=80, provider_override="mock")
    assert res_skip["polished"] is False
    assert (cdir / "critic_report.json").exists()

    # Below target -> run surgical polish with mocked editor response
    polished_ar = "وما إن استردّ بصره حتى تراءت له خيامٌ منصوبةٌ ونيرانٌ موقدة في قلب الغابة."
    fake_resp = LLMResponse(
        content=json.dumps(
            {
                "revised_text": polished_ar,
                "applied_fixes": [
                    {
                        "original": "مجال رؤيته المستعاد",
                        "revised": "استردّ بصره",
                        "reason": "إزالة التعبير التقني",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        provider="mock",
        model="mock-v1",
    )
    with patch("shoula.llm.providers.MockProvider.complete", return_value=fake_resp):
        res_apply = pipe.critic_polish_chapter("ch01", target_score=90, provider_override="mock")
    assert res_apply["polished"] is True
    assert len(res_apply["applied_fixes"]) == 1
    assert "استردّ بصره" in (cdir / "final.md").read_text(encoding="utf-8")


def test_polish_cli_command(tmp_path: Path) -> None:
    pipe = TranslationPipeline("cli-pol", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="cli-pol", title="CLI Polish"))
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "final.md").write_text("نهض سوبارو مسرعاً.", encoding="utf-8")

    res = runner.invoke(
        app,
        [
            "polish",
            "cli-pol",
            "-c",
            "ch01",
            "--target-score",
            "80",
            "--provider-override",
            "mock",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert res.exit_code == 0, res.output
    assert "Pass 4 Blind-Critic Polish" in res.output
