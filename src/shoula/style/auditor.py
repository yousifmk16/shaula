"""Automated chapter translation quality auditor (LiTransProQA/LinguaGacha-inspired)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from shoula.formats import PROTECTED_TOKEN_RE
from shoula.models import CharacterStore, GlossaryStore
from shoula.pipeline.dedup import detect_chapter_duplicates
from shoula.pipeline.engine import TranslationPipeline, split_paragraphs
from shoula.style.linter import check_glossary_adherence, lint_arabic_text
from shoula.style.voice_audit import audit_voice_consistency

_PROTECTED_RE = PROTECTED_TOKEN_RE
_JP_SCRIPT_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF]+")
_LATIN_WORD_RE = re.compile(r"\b[A-Za-z]{4,}\b")


@dataclass
class AuditReport:
    chapter_id: str
    grade: str
    score: int
    ar_words: int
    en_words: int
    ar_en_ratio: float | None
    ar_paragraphs: int
    src_paragraphs: int
    aranjiyyah_score: int
    aranjiyyah_findings: int
    glossary_warnings: list[str] = field(default_factory=list)
    jp_leaks: list[str] = field(default_factory=list)
    latin_leaks: list[str] = field(default_factory=list)
    duplicates: list[dict[str, Any]] = field(default_factory=list)
    gender_mismatches: list[dict[str, Any]] = field(default_factory=list)
    unbalanced_quotes: list[dict[str, Any]] = field(default_factory=list)
    voice_marker_checks: list[dict[str, Any]] = field(default_factory=list)
    dialogue_ratio: float = 0.0
    character_mentions: dict[str, int] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)


def _grade_from_score(score: int) -> str:
    if score >= 95:
        return "A+"
    if score >= 88:
        return "A"
    if score >= 78:
        return "B"
    if score >= 65:
        return "C"
    return "F"


def audit_translation_text(
    chapter_id: str,
    ar_text: str,
    source_en: str = "",
    source_jp: str = "",
    glossary: GlossaryStore | None = None,
    characters: CharacterStore | None = None,
) -> AuditReport:
    """Run deterministic quality checks across script leaks, duplicates, ratio, style, and glossary."""
    issues: list[str] = []
    penalty = 0

    lint = lint_arabic_text(ar_text)
    g_warnings = check_glossary_adherence(
        ar_text,
        source_en,
        source_jp,
        glossary or GlossaryStore(),
        characters or CharacterStore(),
    )

    # Strip protected markdown/code/URLs before checking foreign script leaks
    cleaned = _PROTECTED_RE.sub("", ar_text)
    jp_leaks = sorted(set(_JP_SCRIPT_RE.findall(cleaned)))
    latin_leaks = sorted(set(_LATIN_WORD_RE.findall(cleaned)))
    if jp_leaks:
        penalty += min(25, len(jp_leaks) * 8)
        issues.append(f"تسرب أحرف يابانية غير مترجمة ({len(jp_leaks)}): {', '.join(jp_leaks[:5])}")
    if latin_leaks:
        penalty += min(20, len(latin_leaks) * 4)
        issues.append(f"تسرب كلمات لاتينية غير مترجمة ({len(latin_leaks)}): {', '.join(latin_leaks[:5])}")

    ar_paras = split_paragraphs(ar_text)
    duplicates = detect_chapter_duplicates(ar_paras)
    if duplicates:
        penalty += min(30, len(duplicates) * 10)
        issues.append(
            f"تكرار فقرات أو إعادة ترجمة عند حدود المقاطع ({len(duplicates)} حالة)"
        )

    clean_en = _PROTECTED_RE.sub("", source_en)
    en_words = len(re.findall(r"[A-Za-z]+", clean_en)) if clean_en.strip() else 0
    ar_words = len(re.findall(r"[\u0621-\u064A]+", cleaned))
    ratio: float | None = None
    if en_words >= 50:
        ratio = round(ar_words / en_words, 3)
        if ratio < 0.55:
            penalty += 18
            issues.append(f"نسبة طول منخفضة (AR/EN={ratio}) — احتمال حذف أو تلخيص.")
        elif ratio > 1.15:
            penalty += 12
            issues.append(f"نسبة طول مرتفعة (AR/EN={ratio}) — احتمال تكرار أو حشو.")

    primary_src = source_en if source_en.strip() else source_jp
    src_paras = len(split_paragraphs(primary_src)) if primary_src.strip() else 0

    if lint.score < 95:
        penalty += min(25, 100 - lint.score)
        issues.append(f"درجة العرنجية {lint.score}/100 ({len(lint.findings)} ملاحظة)")
    elif lint.findings:
        penalty += min(5, len(lint.findings))
        issues.append(f"{len(lint.findings)} ملاحظة طفيفة في فاحص العرنجية")

    if g_warnings:
        penalty += min(20, len(g_warnings) * 5)
        issues.append(f"{len(g_warnings)} تحذير قاموس/شخصيات")

    voice = audit_voice_consistency(
        ar_text,
        source_en=source_en,
        source_jp=source_jp,
        characters=characters,
    )
    if voice.gender_mismatches:
        penalty += min(20, len(voice.gender_mismatches) * 8)
        issues.append(
            f"تعارض تذكير/تأنيث محتمل ({len(voice.gender_mismatches)} موضع)"
        )
    if voice.unbalanced_quotes:
        penalty += min(10, len(voice.unbalanced_quotes) * 3)
        issues.append(
            f"أقواس تنصيص عربية غير متوازنة «» ({len(voice.unbalanced_quotes)} فقرة)"
        )
    missing_tics = [v for v in voice.voice_marker_checks if v["status"] == "missing"]
    if missing_tics:
        penalty += min(8, len(missing_tics) * 4)
        issues.append(
            f"لوازم نطق شخصيات مفقودة ({len(missing_tics)})"
        )

    score = max(0, min(100, 100 - penalty))
    return AuditReport(
        chapter_id=chapter_id,
        grade=_grade_from_score(score),
        score=score,
        ar_words=ar_words,
        en_words=en_words,
        ar_en_ratio=ratio,
        ar_paragraphs=len(ar_paras),
        src_paragraphs=src_paras,
        aranjiyyah_score=lint.score,
        aranjiyyah_findings=len(lint.findings),
        glossary_warnings=g_warnings,
        jp_leaks=jp_leaks,
        latin_leaks=latin_leaks,
        duplicates=duplicates,
        gender_mismatches=voice.gender_mismatches,
        unbalanced_quotes=voice.unbalanced_quotes,
        voice_marker_checks=voice.voice_marker_checks,
        dialogue_ratio=voice.dialogue_ratio,
        character_mentions=voice.character_mentions,
        issues=issues,
    )


def audit_chapter(pipeline: TranslationPipeline, chapter_id: str) -> AuditReport:
    """Audit a translated chapter inside a Shoula project."""
    cdir = pipeline.chapter_dir(chapter_id)
    target = cdir / "final.md"
    if not target.exists():
        target = cdir / "draft.md"
    if not target.exists():
        raise FileNotFoundError(f"No translated final.md or draft.md found for {chapter_id!r}")
    ar_text = target.read_text(encoding="utf-8")
    source_en = (
        (cdir / "source_en.txt").read_text(encoding="utf-8")
        if (cdir / "source_en.txt").exists()
        else ""
    )
    source_jp = (
        (cdir / "source_jp.txt").read_text(encoding="utf-8")
        if (cdir / "source_jp.txt").exists()
        else ""
    )
    return audit_translation_text(
        chapter_id=chapter_id,
        ar_text=ar_text,
        source_en=source_en,
        source_jp=source_jp,
        glossary=pipeline.load_glossary(),
        characters=pipeline.load_characters(),
    )
