"""Tests for Anti-‘Aranjiyyah Engine v2, typography normalizer, and golden benchmark."""

from qalam.style.benchmark import run_aranjiyyah_benchmark
from qalam.style.linter import load_aranjiyyah_rules
from qalam.style.typography import normalize_arabic_typography


def test_aranjiyyah_v2_rule_count() -> None:
    rules = load_aranjiyyah_rules().get("rules", [])
    assert len(rules) >= 40


def test_golden_benchmark_separation_and_precision() -> None:
    res = run_aranjiyyah_benchmark()
    assert res["false_positives_on_clean"] == 0, res["clean_results"]
    assert res["clean_avg"] >= 95.0
    assert res["dirty_avg"] <= 55.0
    assert res["detection_rate_on_dirty"] == 1.0
    assert res["separation_margin"] >= 45.0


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
