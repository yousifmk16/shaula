"""Anti-Aranjiyyah style rules, tone presets, and deterministic Arabic linter."""

from shaula.style.benchmark import run_aranjiyyah_benchmark
from shaula.style.linter import (
    check_glossary_adherence,
    lint_arabic_text,
    load_aranjiyyah_rules,
)
from shaula.style.tones import TONE_PRESETS, build_style_guide
from shaula.style.typography import normalize_arabic_typography

__all__ = [
    "TONE_PRESETS",
    "build_style_guide",
    "check_glossary_adherence",
    "lint_arabic_text",
    "load_aranjiyyah_rules",
    "normalize_arabic_typography",
    "run_aranjiyyah_benchmark",
]
