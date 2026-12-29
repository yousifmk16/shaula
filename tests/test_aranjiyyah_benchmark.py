"""Tests for Anti-‘Aranjiyyah Engine v3, 4-tier adversarial benchmark, stylometrics & blind judge."""

from pathlib import Path

from shoula.models import ProjectConfig
from shoula.pipeline.engine import TranslationPipeline
from shoula.style.benchmark import (
    evaluate_chapter_stylometrics,
    judge_chapter_literary_quality,
    run_aranjiyyah_benchmark,
)
from shoula.style.linter import lint_arabic_text, load_aranjiyyah_rules
from shoula.style.typography import normalize_arabic_typography


def test_aranjiyyah_v3_rule_count() -> None:
    rules = load_aranjiyyah_rules().get("rules", [])
    assert len(rules) >= 60


def test_four_tier_adversarial_benchmark_precision_and_recall() -> None:
    res = run_aranjiyyah_benchmark()
    assert res["false_positives_on_clean"] == 0, res["clean_results"]
    assert res["false_positives_on_traps"] == 0, res["trap_results"]
    assert res["clean_avg"] == 100.0
    assert res["trap_avg"] == 100.0
    assert res["detection_rate_on_subtle"] == 1.0, res["subtle_results"]
    assert res["detection_rate_on_dirty"] == 1.0, res["dirty_results"]
    assert res["f1_score"] == 1.0
    assert res["separation_margin"] >= 45.0
    assert res["subtle_margin"] >= 25.0


def test_long_chapter_score_does_not_saturate_to_100() -> None:
    clean_filler = "نهض سوبارو ومضى في الغابة المظلمة بصمتٍ وحذرٍ يراقب ما حوله. " * 400
    with_calque = clean_filler + " قام بالتفكير طويلاً."
    rep = lint_arabic_text(with_calque)
    assert len(rep.findings) >= 1
    assert rep.score < 100


def test_stylometrics_and_mock_blind_judge(tmp_path: Path) -> None:
    sample = (
        "نهض سوبارو متثاقلاً من فوق التراب الرطب، يتفحّص ما حوله بوجلٍ.\n\n"
        "قالت ريم بصوتٍ خافت: «ما شأنك بي؟ ومن أين تعرف اسمي؟»\n\n"
        "فكتم أنفاسه لحظةً ثم أجاب: «لا أريد بك سوءاً.»"
    )
    m = evaluate_chapter_stylometrics(sample, draft_text=sample + " قام بالهرب.")
    assert 0.0 <= m["mattr_100"] <= 1.0
    assert m["sentence_rhythm_cv"] >= 0.0
    assert 0.0 <= m["syndetic_cohesion"] <= 1.0
    assert 0.0 <= m["voice_divergence"] <= 1.0
    assert m["draft_to_final_delta"] > 0.0
    assert 0.0 <= m["craft_score"] <= 100.0

    pipe = TranslationPipeline("judge-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="judge-demo", title="Judge Demo"))
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "final.md").write_text(sample, encoding="utf-8")

    jres = judge_chapter_literary_quality(pipe, "ch01", provider_override="mock")
    assert jres["literary_score"] == 82
    assert len(jres["critiques"]) == 1


def test_arabic_typography_normalizer_preserves_urls_and_code() -> None:
    raw = (
        'قالت ريم, "من أنت? لماذا تتبعني;"   ثم أشارت إلى `a, b; c?` و https://example.com?a=1,2\n'
        "# عنوان لا يُمسّ, أبداً\n"
    )
    fixed, count = normalize_arabic_typography(raw)
    assert count >= 4
    assert "«من أنت؟ لماذا تتبعني؛»" in fixed
    assert "ريم،" in fixed
    assert "`a, b; c?`" in fixed
    assert "https://example.com?a=1,2" in fixed
    assert "# عنوان لا يُمسّ, أبداً" in fixed
