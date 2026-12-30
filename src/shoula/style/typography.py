"""Arabic literary typography and punctuation normalizer."""

from __future__ import annotations

import re

from shoula.formats import PROTECTED_TOKEN_RE

# Match inline code spans, URLs, Markdown links, HTML/ASS tags, placeholders, and timestamps
_PROTECTED_RE = PROTECTED_TOKEN_RE
_AR_CHAR = r"[\u0621-\u064A\u064B-\u0652]"
_AR_OR_QUOTE = rf"(?:{_AR_CHAR}|»)"

_LATIN_COMMA_RE = re.compile(rf"({_AR_OR_QUOTE}),")
_LATIN_QMARK_RE = re.compile(rf"({_AR_OR_QUOTE})\?")
_LATIN_SEMI_RE = re.compile(rf"({_AR_OR_QUOTE});")
_AR_QUOTES_RE = re.compile(r'(?:"|“|”)([^"\n“”]*?[\u0621-\u064A][^"\n“”]*?)(?:"|“|”)')
_JP_BAR_RE = re.compile(r"―+")
_MIXED_EXCL_Q_RE = re.compile(r"!\?|؟!|!؟")
_MULTI_SPACE_RE = re.compile(r" {2,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r" +([،؛؟!.])")


def _normalize_segment(seg: str) -> tuple[str, int]:
    fixes = 0

    seg, n = _LATIN_COMMA_RE.subn(r"\1،", seg)
    fixes += n
    seg, n = _LATIN_QMARK_RE.subn(r"\1؟", seg)
    fixes += n
    seg, n = _LATIN_SEMI_RE.subn(r"\1؛", seg)
    fixes += n
    seg, n = _AR_QUOTES_RE.subn(r"«\1»", seg)
    fixes += n
    seg, n = _JP_BAR_RE.subn("—", seg)
    fixes += n
    seg, n = _MIXED_EXCL_Q_RE.subn("؟!", seg)
    fixes += n
    seg, n = _SPACE_BEFORE_PUNCT_RE.subn(r"\1", seg)
    fixes += n
    seg, n = _MULTI_SPACE_RE.subn(" ", seg)
    fixes += n
    return seg, fixes


def normalize_arabic_typography(text: str) -> tuple[str, int]:
    """Normalize punctuation and quotes in Arabic prose without touching URLs, code, or English."""
    total_fixes = 0
    out_lines: list[str] = []

    for line in text.splitlines():
        stripped = line.lstrip()
        if not stripped or stripped.startswith(("#", "```")):
            out_lines.append(line)
            continue

        parts = _PROTECTED_RE.split(line)
        new_parts: list[str] = []
        for idx, part in enumerate(parts):
            # Odd indices are protected code/URL/link tokens
            if idx % 2 == 1:
                new_parts.append(part)
            else:
                norm, count = _normalize_segment(part)
                total_fixes += count
                new_parts.append(norm)
        out_lines.append("".join(new_parts))

    result = "\n".join(out_lines)
    if text.endswith("\n"):
        result += "\n"
    return result, total_fixes
