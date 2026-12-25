"""Anti-Aranjiyyah style rules, tone presets, and deterministic Arabic linter."""

from qalam.style.linter import (
    check_glossary_adherence,
    lint_arabic_text,
    load_aranjiyyah_rules,
)
from qalam.style.tones import TONE_PRESETS, build_style_guide

__all__ = [
    "TONE_PRESETS",
    "build_style_guide",
    "check_glossary_adherence",
    "lint_arabic_text",
    "load_aranjiyyah_rules",
]
