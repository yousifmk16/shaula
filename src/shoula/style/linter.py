"""Deterministic Anti-‘Aranjiyyah linter and glossary adherence checker."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from shoula.models import CharacterStore, GlossaryStore, LintFinding, LintReport
from shoula.style.arabic_morph import phrase_matches_morphologically

RULES_PATH = Path(__file__).parent / "aranjiyyah.yaml"
_ARABIC_WORD_RE = re.compile(r"[\u0621-\u064A]+")

_GENERIC_EN_NAME_WORDS: frozenset[str] = frozenset(
    {
        "the",
        "man",
        "woman",
        "boy",
        "girl",
        "child",
        "old",
        "young",
        "masked",
        "hooded",
        "white",
        "black",
        "red",
        "blue",
        "lord",
        "lady",
        "sir",
        "king",
        "queen",
        "emperor",
        "empress",
        "prince",
        "princess",
        "general",
        "captain",
        "commander",
        "soldier",
        "guard",
        "hunter",
        "witch",
        "archbishop",
        "sage",
        "knight",
        "spirit",
        "dragon",
        "beast",
        "monster",
        "stranger",
        "voice",
        "person",
        "shadow",
        "figure",
        "chief",
        "leader",
        "master",
        "mistress",
        "great",
        "little",
        "big",
        "small",
    }
)

_GENERIC_AR_NAME_WORDS: frozenset[str] = frozenset(
    {
        "الرجل",
        "رجل",
        "المراه",
        "امراه",
        "الفتاه",
        "فتاه",
        "الفتي",
        "فتي",
    }
)


@lru_cache(maxsize=1)
def load_aranjiyyah_rules(path: Path | None = None) -> dict[str, Any]:
    """Load the structured Anti-‘Aranjiyyah rulebook from YAML."""
    target = path or RULES_PATH
    with target.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def format_aranjiyyah_prompt_block(max_examples: int = 8) -> str:
    """Format the Al-‘Aranjiyyah principles and before→after examples for LLM prompts."""
    data = load_aranjiyyah_rules()
    lines: list[str] = [
        "### دليل مكافحة العرنجية (مُستمد من كتاب «العرنجية» لأحمد الغامدي):",
        "العرنجية هي كتابةُ فكرٍ وتراكيبَ أجنبيةٍ بألفاظٍ عربية. التزم بالقواعد الآتية التزاماً صارماً:",
        "",
    ]
    for cat in data.get("categories", []):
        lines.append(f"**{cat['name_ar']}:**")
        for principle in cat.get("principles", []):
            lines.append(f"- {principle}")
        lines.append("")

    examples = data.get("examples", [])[:max_examples]
    if examples:
        lines.append("**أمثلة تطبيقية (تجنّب → الصحيح الأصيل):**")
        for ex in examples:
            lines.append(f"- ❌ {ex['before']}  ←  ✅ {ex['after']}")
    return "\n".join(lines).strip()


def lint_arabic_text(
    text: str,
    *,
    rules_data: dict[str, Any] | None = None,
) -> LintReport:
    """Scan Arabic prose for ‘Aranjiyyah patterns and compute a 0–100 cleanliness score."""
    data = rules_data if rules_data is not None else load_aranjiyyah_rules()
    rules = data.get("rules", [])
    density_checks = data.get("density_checks", [])

    findings: list[LintFinding] = []
    category_counts: dict[str, int] = {}
    total_penalty = 0

    lines = text.splitlines()
    for line_idx, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        for rule in rules:
            pattern = rule.get("pattern", "")
            if not pattern:
                continue
            for match in re.finditer(pattern, line):
                cat = rule.get("category", "general")
                penalty = int(rule.get("penalty", 3))
                total_penalty += penalty
                category_counts[cat] = category_counts.get(cat, 0) + 1
                findings.append(
                    LintFinding(
                        line=line_idx,
                        column=match.start() + 1,
                        rule_id=rule["id"],
                        category=cat,
                        severity=rule.get("severity", "medium"),
                        matched_text=match.group(0),
                        message=rule.get("message", ""),
                        suggestion=rule.get("suggestion", ""),
                        penalty=penalty,
                    )
                )

    total_words = len(_ARABIC_WORD_RE.findall(text))
    scale = max(total_words / 200.0, 1.0)
    for check in density_checks:
        token = check["token"]
        occurrences = len(
            re.findall(
                rf"(?<![\u0621-\u064A])(?:[وف])?{re.escape(token)}(?![\u0621-\u064A])",
                text,
            )
        )
        allowed = int(check.get("max_per_200_words", 2) * scale)
        if occurrences > allowed:
            extra = occurrences - allowed
            penalty = extra * int(check.get("penalty_per_extra", 3))
            total_penalty += penalty
            cat = check.get("category", "grammar_prepositions")
            category_counts[cat] = category_counts.get(cat, 0) + 1
            findings.append(
                LintFinding(
                    line=1,
                    column=1,
                    rule_id=check["id"],
                    category=cat,
                    severity="low",
                    matched_text=f"{token} ({occurrences}× / مسموح {allowed})",
                    message=check["message"],
                    suggestion=check["suggestion"],
                    penalty=penalty,
                )
            )

    # Sublinear length scaling past 200 words so findings in 4k-8k word chapters
    # visibly deduct points instead of silently rounding back to 100.
    if total_words <= 200:
        length_factor = max(total_words / 50.0, 0.22)
    else:
        length_factor = 4.0 + ((total_words - 200) / 250.0) ** 0.75
    normalized_penalty = total_penalty / length_factor
    raw_score = 100.0 - normalized_penalty
    score = max(0, min(99 if findings else 100, round(raw_score)))

    return LintReport(
        score=score,
        total_words=total_words,
        findings=findings,
        category_counts=category_counts,
    )


def _norm_ar_simple(text: str) -> str:
    """Normalize Arabic lightly for glossary substring matching (strip diacritics/tatweel)."""
    return re.sub(r"[\u064B-\u0652\u0640]", "", text)


def check_glossary_adherence(
    ar_text: str,
    source_en: str,
    source_jp: str,
    glossary: GlossaryStore,
    characters: CharacterStore,
) -> list[str]:
    """Warn if an approved glossary term or character appears in the source but its Arabic form is missing.

    Matches longer terms first and masks matched spans so compound terms like
    ``Earth Dragon`` / ``地竜`` do not falsely trigger shorter entries like ``Dragon`` / ``龍``.
    """
    warnings: list[str] = []
    ar_norm = _norm_ar_simple(ar_text)
    en_buf = source_en.lower()
    jp_buf = source_jp

    approved_entries = sorted(
        (e for e in glossary.entries if e.status == "approved"),
        key=lambda e: max(len(e.en or ""), len(e.jp or "")),
        reverse=True,
    )
    for entry in approved_entries:
        present_en = False
        present_jp = False
        if entry.en:
            en_pat = re.compile(rf"(?<![a-z0-9]){re.escape(entry.en.lower())}(?![a-z0-9])")
            if en_pat.search(en_buf):
                present_en = True
                en_buf = en_pat.sub(lambda m: " " * len(m.group(0)), en_buf)
        if entry.jp and jp_buf and entry.jp in jp_buf:
            present_jp = True
            jp_buf = jp_buf.replace(entry.jp, " " * len(entry.jp))
        if (present_en or present_jp) and entry.ar:
            candidates = [entry.ar, *entry.aliases]
            if not any(phrase_matches_morphologically(cand, ar_text) for cand in candidates if cand):
                warnings.append(
                    f"مصطلح غائب أو مختلف: {entry.en} ({entry.jp}) → المتوقّع: «{entry.ar}»"
                )

    en_lower = source_en.lower()
    for char in characters.characters:
        if char.status != "approved":
            continue
        en_clean = re.sub(r"\(.*?\)", "", char.name_en).strip()
        parts = [p for p in re.findall(r"[A-Za-z][A-Za-z'-]*", en_clean) if len(p) >= 3]
        proper_parts = [p for p in parts if p.lower() not in _GENERIC_EN_NAME_WORDS]
        if proper_parts:
            present_en = bool(
                re.search(rf"(?<![a-z0-9]){re.escape(en_clean.lower())}(?![a-z0-9])", en_lower)
                or any(
                    re.search(rf"(?<![a-z0-9]){re.escape(p.lower())}(?![a-z0-9])", en_lower)
                    for p in proper_parts
                )
            )
        elif len(parts) >= 2:
            present_en = bool(
                re.search(rf"(?<![a-z0-9]){re.escape(en_clean.lower())}(?![a-z0-9])", en_lower)
            )
        elif len(parts) == 1:
            present_en = bool(
                re.search(rf"(?<![A-Za-z]){re.escape(parts[0])}(?![A-Za-z])", source_en)
            )
        else:
            present_en = False

        jp_clean = re.sub(r"（.*?）", "", char.name_jp).strip() if char.name_jp else ""
        present_jp = bool(jp_clean and source_jp and jp_clean in source_jp)
        if present_en or present_jp:
            ar_clean = re.sub(r"\(.*?\)", "", char.name_ar).strip()
            if ar_clean and phrase_matches_morphologically(ar_clean, ar_text):
                continue
            raw_ar_parts = [_norm_ar_simple(p) for p in ar_clean.split() if len(p) >= 2]
            specific_ar_parts = [
                p
                for p in raw_ar_parts
                if p.replace("ة", "ه").replace("ى", "ي") not in _GENERIC_AR_NAME_WORDS
            ]
            ar_parts = specific_ar_parts or raw_ar_parts
            if ar_parts and not any(
                p in ar_norm or phrase_matches_morphologically(p, ar_text) for p in ar_parts
            ):
                warnings.append(
                    f"شخصية غائبة أو مختلفة: {char.name_en} → المتوقّع: «{char.name_ar}» ({char.gender})"
                )

    return warnings
