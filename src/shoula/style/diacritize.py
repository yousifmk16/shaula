"""Phase 3: Functional Literary Diacritization (التشكيل الوظيفي الخفيف).

Applies selective, disambiguating Arabic *harakat* only to high-ambiguity
Classical/literary words and particles — never heavy schoolbook vowelization.
Features:
- Protects structured tokens (`P001`, URLs, HTML tags, `{{...}}`, code spans)
- Never overwrites words that already contain Arabic diacritics
- Zero C-extension dependencies (optional lazy `camel_tools` check)
"""

from __future__ import annotations

import importlib.util
import re
from typing import Any

_PROTECTED_TOKEN_RE = re.compile(
    r"(\{\{[^}]+\}\}|<[^>]+>|`[^`]+`|https?://\S+|\bP\d{3,4}\b)"
)
_AR_DIACRITIC_RE = re.compile(r"[\u064B-\u0652\u0670]")
_AR_WORD_RE = re.compile(r"[\u0621-\u064A\u064B-\u0652\u0670]+")

# Selective functional disambiguation table (only unambiguous high-value literary words)
_FUNCTIONAL_MAP: dict[str, str] = {
    "ثمة": "ثَمَّةَ",
    "وثمة": "وَثَمَّةَ",
    "فثمة": "فَثَمَّةَ",
    "قط": "قَطُّ",
    "بغتة": "بَغْتَةً",
    "حينا": "حِينًا",
    "دوما": "دَوْمًا",
    "أيضا": "أَيْضًا",
    "جدا": "جِدًّا",
    "سدى": "سُدًى",
    "البتة": "البَتَّةَ",
    "لئلا": "لِئَلَّا",
    "كيلا": "كَيْلَا",
    "حقا": "حَقًّا",
    "فعلا": "فِعْلًا",
    "إذ": "إِذْ",
    "إذا": "إِذَا",
    "لكن": "لَكِنْ",
    "رغم": "رَغْمَ",
    "نحو": "نَحْوَ",
    "إلى": "إِلَى",
    "سوى": "سِوَى",
    "معا": "مَعًا",
    "آنذاك": "آنَذَاكَ",
    "هكذا": "هَكَذَا",
    "ولئن": "وَلَئِنْ",
    "لئن": "لَئِنْ",
}


def has_camel_tools() -> bool:
    """Return True if optional `camel_tools` package is installed."""
    return importlib.util.find_spec("camel_tools") is not None


def _diacritize_segment(segment: str) -> tuple[str, int]:
    changes = 0

    def _repl(match: re.Match[str]) -> str:
        nonlocal changes
        word = match.group(0)
        # Never overwrite already-diacritized words
        if _AR_DIACRITIC_RE.search(word):
            return word
        target = _FUNCTIONAL_MAP.get(word)
        if target is None:
            return word
        changes += 1
        return target

    return _AR_WORD_RE.sub(_repl, segment), changes


def apply_functional_diacritics(ar_text: str) -> tuple[str, dict[str, Any]]:
    """Apply selective functional diacritics while preserving protected tokens and existing marks."""
    if not ar_text:
        return "", {"applied": 0, "skipped_existing": 0}

    existing_marks = len(_AR_DIACRITIC_RE.findall(ar_text))
    parts = _PROTECTED_TOKEN_RE.split(ar_text)
    out_parts: list[str] = []
    total_applied = 0
    for idx, part in enumerate(parts):
        # Odd indices are protected tokens matched by capture group
        if idx % 2 == 1:
            out_parts.append(part)
        else:
            new_part, cnt = _diacritize_segment(part)
            out_parts.append(new_part)
            total_applied += cnt

    return "".join(out_parts), {
        "applied": total_applied,
        "existing_marks_before": existing_marks,
        "camel_tools_available": has_camel_tools(),
    }


def diacritize_text(ar_text: str) -> str:
    """Convenience helper returning only the functionally diacritized Arabic text."""
    out, _ = apply_functional_diacritics(ar_text)
    return out
