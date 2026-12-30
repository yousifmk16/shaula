"""Arabic gender-agreement, guillemet-balance, and character-voice consistency auditor.

Inspired by LiTransProQA (Zhang et al., 2025) and LITEVAL-CORPUS (NAACL 2025).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from shoula.models import CharacterStore
from shoula.pipeline.engine import split_paragraphs

_DIACRITICS_RE = re.compile(r"[\u064B-\u0652\u0670\u0640]")
_JP_CUE_RE = re.compile(r"[（(][〜~]?([\u3040-\u30FF\u4E00-\u9FFF]{2,10})[）)]")
_AR_QUOTED_RE = re.compile(r"«([^»]{2,40})»")
_BOUNDARY_PRE = r"(?:^|(?<=[\s،؛:.!?؟«»—\-]))"
_BOUNDARY_POST = r"(?=$|[\s،؛:.!?؟«»—\-])"

# Strictly intransitive / speech-reporting / bodily past verbs that do not take a direct human object
_STRICT_MASC_VERBS: tuple[str, ...] = (
    "قال",
    "ابتسم",
    "ضحك",
    "صرخ",
    "هتف",
    "همس",
    "تمتم",
    "نهض",
    "وقف",
    "جلس",
    "التفت",
    "أومأ",
    "ارتجف",
    "تراجع",
    "تنهد",
    "تردد",
    "عبس",
    "شهق",
    "بكى",
    "حدق",
    "أطرق",
    "تلعثم",
    "تصلب",
    "انحنى",
    "ركض",
    "سار",
    "سقط",
    "ارتعش",
    "أجفل",
    "تجهم",
    "استدار",
    "توقف",
    "كان",
    "يقول",
    "يبتسم",
    "يضحك",
    "يصرخ",
    "يهتف",
    "يهمس",
    "ينهض",
    "يقف",
    "يجلس",
    "يلتفت",
    "يرتجف",
    "يتراجع",
    "يتنهد",
    "يبكي",
    "يركض",
    "يسير",
    "يسقط",
)

_STRICT_FEM_VERBS: tuple[str, ...] = (
    "قالت",
    "ابتسمت",
    "ضحكت",
    "صرخت",
    "هتفت",
    "همست",
    "تمتمت",
    "نهضت",
    "وقفت",
    "جلست",
    "التفتت",
    "أومأت",
    "ارتجفت",
    "تراجعت",
    "تنهدت",
    "ترددت",
    "عبست",
    "شهقت",
    "بكت",
    "حدقت",
    "أطرقت",
    "تلعثمت",
    "تصلبت",
    "انحنت",
    "ركضت",
    "سارت",
    "سقطت",
    "ارتعشت",
    "أجفلت",
    "تجهمت",
    "استدارت",
    "توقفت",
    "كانت",
    "تقول",
    "تبتسم",
    "تضحك",
    "تصرخ",
    "تهتف",
    "تهمس",
    "تنهض",
    "تقف",
    "تجلس",
    "تلتفت",
    "ترتجف",
    "تتراجع",
    "تتنهد",
    "تبكي",
    "تركض",
    "تسير",
    "تسقط",
)

_GENERIC_AR_NAME_TOKENS: frozenset[str] = frozenset(
    {
        "الرجل",
        "رجل",
        "المرأة",
        "امرأة",
        "الفتاة",
        "فتاة",
        "الفتى",
        "فتى",
        "الصبية",
        "الطفلة",
        "الوشاح",
        "الثعلبي",
        "الملثم",
    }
)

# Common natural Arabic equivalents for frequent Japanese verbal tics
_EXTRA_TIC_SYNONYMS: dict[str, tuple[str, ...]] = {
    "かしら": ("لعمري", "فلتعلم", "هيهات", "لا مراء", "حقًا", "بيتي"),
}


@dataclass
class VoiceAuditReport:
    gender_mismatches: list[dict[str, Any]] = field(default_factory=list)
    unbalanced_quotes: list[dict[str, Any]] = field(default_factory=list)
    voice_marker_checks: list[dict[str, Any]] = field(default_factory=list)
    dialogue_ratio: float = 0.0
    character_mentions: dict[str, int] = field(default_factory=dict)


def _strip_diacritics(text: str) -> str:
    return _DIACRITICS_RE.sub("", text)


def _character_ar_tokens(name_ar: str) -> list[str]:
    clean = re.sub(r"\(.*?\)", "", name_ar).strip()
    clean = _strip_diacritics(clean)
    return [
        tok
        for tok in clean.split()
        if len(tok) >= 3 and tok not in _GENERIC_AR_NAME_TOKENS
    ]


def check_gender_agreement(
    ar_text: str,
    characters: CharacterStore | None,
) -> list[dict[str, Any]]:
    """Detect high-confidence past-tense verb gender mismatches immediately before character names."""
    if not characters or not ar_text.strip():
        return []

    mismatches: list[dict[str, Any]] = []
    lines = ar_text.splitlines()
    masc_alt = "|".join(re.escape(v) for v in _STRICT_MASC_VERBS)
    fem_alt = "|".join(re.escape(v) for v in _STRICT_FEM_VERBS)

    patterns: list[tuple[str, str, re.Pattern[str]]] = []
    for char in characters.characters:
        if char.status != "approved" or char.gender not in ("ذكر", "أنثى"):
            continue
        tokens = _character_ar_tokens(char.name_ar)
        if not tokens:
            continue
        name_alt = "|".join(re.escape(t) for t in tokens)
        bad_verbs = masc_alt if char.gender == "أنثى" else fem_alt
        pat = re.compile(
            rf"{_BOUNDARY_PRE}(?:[وف])?(?P<verb>{bad_verbs})\s+(?P<name>{name_alt}){_BOUNDARY_POST}"
        )
        patterns.append((char.name_en, char.gender, pat))

    for line_idx, raw_line in enumerate(lines, start=1):
        if not raw_line.strip():
            continue
        norm_line = _strip_diacritics(raw_line)
        for char_name, expected_gender, pat in patterns:
            for match in pat.finditer(norm_line):
                start = max(0, match.start() - 18)
                end = min(len(norm_line), match.end() + 24)
                mismatches.append(
                    {
                        "line": line_idx,
                        "character": char_name,
                        "expected_gender": expected_gender,
                        "verb": match.group("verb"),
                        "snippet": norm_line[start:end].strip(),
                    }
                )
    return mismatches


def check_guillemet_balance(ar_text: str) -> list[dict[str, Any]]:
    """Flag paragraphs where opening « and closing » Arabic guillemets do not match."""
    unbalanced: list[dict[str, Any]] = []
    for idx, para in enumerate(split_paragraphs(ar_text), start=1):
        open_c = para.count("«")
        close_c = para.count("»")
        if open_c != close_c:
            unbalanced.append(
                {
                    "paragraph": idx,
                    "open_count": open_c,
                    "close_count": close_c,
                    "preview": para[:90],
                }
            )
    return unbalanced


def check_voice_markers(
    ar_text: str,
    source_en: str,
    source_jp: str,
    characters: CharacterStore | None,
) -> list[dict[str, Any]]:
    """Check whether documented JP verbal tics are preserved via Arabic equivalents."""
    del source_en  # reserved for future EN verbal tic rules
    if not characters or not source_jp.strip() or not ar_text.strip():
        return []

    norm_ar = _strip_diacritics(ar_text)
    checks: list[dict[str, Any]] = []

    for char in characters.characters:
        if char.status != "approved" or not char.voice_notes:
            continue
        jp_match = _JP_CUE_RE.search(char.voice_notes)
        if not jp_match:
            continue
        jp_cue = jp_match.group(1)
        source_hits = source_jp.count(jp_cue)
        if source_hits < 2:
            continue

        ar_markers = {_strip_diacritics(m.strip()) for m in _AR_QUOTED_RE.findall(char.voice_notes)}
        ar_markers.update(_strip_diacritics(m) for m in _EXTRA_TIC_SYNONYMS.get(jp_cue, ()))
        if not ar_markers:
            continue

        arabic_hits = sum(norm_ar.count(marker) for marker in ar_markers if marker)
        checks.append(
            {
                "character": char.name_en,
                "jp_cue": jp_cue,
                "source_hits": source_hits,
                "arabic_hits": arabic_hits,
                "status": "preserved" if arabic_hits > 0 else "missing",
            }
        )
    return checks


def count_character_mentions(
    ar_text: str,
    characters: CharacterStore | None,
) -> dict[str, int]:
    """Count mentions of approved characters in Arabic prose (descending, non-zero only)."""
    if not characters or not ar_text.strip():
        return {}

    norm_ar = _strip_diacritics(ar_text)
    counts: dict[str, int] = {}
    for char in characters.characters:
        if char.status != "approved":
            continue
        tokens = _character_ar_tokens(char.name_ar)
        if not tokens:
            continue
        name_alt = "|".join(re.escape(t) for t in tokens)
        pat = re.compile(rf"{_BOUNDARY_PRE}(?:[وفبكل])?(?:{name_alt}){_BOUNDARY_POST}")
        hits = len(pat.findall(norm_ar))
        if hits > 0:
            counts[char.name_en] = hits
    return dict(sorted(counts.items(), key=lambda kv: kv[1], reverse=True))


def audit_voice_consistency(
    ar_text: str,
    source_en: str = "",
    source_jp: str = "",
    characters: CharacterStore | None = None,
) -> VoiceAuditReport:
    """Run all Arabic voice, gender-agreement, and guillemet consistency checks."""
    paras = split_paragraphs(ar_text)
    dialogue_paras = sum(1 for p in paras if "«" in p and "»" in p)
    dialogue_ratio = round(dialogue_paras / max(len(paras), 1), 3) if paras else 0.0

    return VoiceAuditReport(
        gender_mismatches=check_gender_agreement(ar_text, characters),
        unbalanced_quotes=check_guillemet_balance(ar_text),
        voice_marker_checks=check_voice_markers(ar_text, source_en, source_jp, characters),
        dialogue_ratio=dialogue_ratio,
        character_mentions=count_character_mentions(ar_text, characters),
    )
