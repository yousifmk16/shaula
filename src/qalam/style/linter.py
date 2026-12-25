"""Deterministic Anti-‘Aranjiyyah linter and glossary adherence checker."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from qalam.models import CharacterStore, GlossaryStore, LintFinding, LintReport

RULES_PATH = Path(__file__).parent / "aranjiyyah.yaml"
_ARABIC_WORD_RE = re.compile(r"[\u0621-\u064A]+")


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
        occurrences = len(re.findall(rf"(?<![\u0621-\u064A]){re.escape(token)}(?![\u0621-\u064A])", text))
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

    # Normalize penalty relative to passage length (~50 words = 1.0x unit) so
    # error-dense passages drop sharply while long clean chapters stay ~95-100.
    length_factor = max(total_words / 50.0, 0.22)
    normalized_penalty = total_penalty / length_factor
    score = max(0, min(100, round(100 - normalized_penalty)))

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
    """Warn if an approved glossary term or character appears in the source but its Arabic form is missing."""
    warnings: list[str] = []
    ar_norm = _norm_ar_simple(ar_text)
    en_lower = source_en.lower()

    for entry in glossary.entries:
        if entry.status != "approved":
            continue
        present_en = entry.en and entry.en.lower() in en_lower
        present_jp = entry.jp and source_jp and entry.jp in source_jp
        if present_en or present_jp:
            expected = _norm_ar_simple(entry.ar)
            # Check full phrase or distinctive stem (first/last word if multi-word)
            if expected and expected not in ar_norm:
                warnings.append(
                    f"مصطلح غائب أو مختلف: {entry.en} ({entry.jp}) → المتوقّع: «{entry.ar}»"
                )

    for char in characters.characters:
        if char.status != "approved":
            continue
        # Match either full name or last/first distinctive name
        parts = [p for p in char.name_en.split() if len(p) >= 3]
        present_en = any(p.lower() in en_lower for p in parts) if parts else False
        present_jp = char.name_jp and source_jp and char.name_jp in source_jp
        if present_en or present_jp:
            ar_parts = [_norm_ar_simple(p) for p in char.name_ar.split() if len(p) >= 2]
            if ar_parts and not any(p in ar_norm for p in ar_parts):
                warnings.append(
                    f"شخصية غائبة أو مختلفة: {char.name_en} → المتوقّع: «{char.name_ar}» ({char.gender})"
                )

    return warnings
