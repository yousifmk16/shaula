"""Chunk-boundary deduplicator and nearby duplicate paragraph detector."""

from __future__ import annotations

import difflib
import re
from typing import Any

from shoula.style.arabic_morph import light10_stem, normalize_arabic

_TOKEN_RE = re.compile(r"[\u0621-\u064A0-9A-Za-z]+")
_PUNCT_ONLY_RE = re.compile(r"^[«»\"'…\.\!\؟\?\s\-—―△▼▲▽★☆◆◇•*]+$")
_OPEN_QUOTES = ("«", '"', "“")
_CLOSE_QUOTES = ("»", '"', "”")


def _is_short_dialogue(text: str, max_len: int = 70) -> bool:
    """Return True if ``text`` is a short quoted dialogue or speaker-prefixed sound effect."""
    stripped = text.strip()
    if len(stripped) >= max_len or not stripped.endswith(_CLOSE_QUOTES):
        return False
    return stripped.startswith(_OPEN_QUOTES) or bool(re.search(r"[:：]\s*[«\"“]", stripped))


def _stem_set(text: str) -> set[str]:
    norm = normalize_arabic(text.lower())
    return {light10_stem(tok) for tok in _TOKEN_RE.findall(norm) if len(tok) >= 2}


def paragraph_similarity(a: str, b: str) -> float:
    """Compute a combined Arabic stem-Jaccard and SequenceMatcher similarity in [0, 1]."""
    na = normalize_arabic(a.strip())
    nb = normalize_arabic(b.strip())
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    # Skip pure punctuation/short dialogue tokens like «…»
    if _PUNCT_ONLY_RE.fullmatch(na) or _PUNCT_ONLY_RE.fullmatch(nb):
        return 0.0
    if min(len(na), len(nb)) < 28:
        return 1.0 if na == nb else 0.0

    sa = _stem_set(na)
    sb = _stem_set(nb)
    jaccard = len(sa & sb) / max(len(sa | sb), 1) if (sa and sb) else 0.0
    # Prevent template prefixes (e.g. "الفقرة الأولى..." vs "الفقرة الثانية...") from colliding
    if jaccard < 0.45:
        return jaccard
    seq = difflib.SequenceMatcher(a=na, b=nb, autojunk=False).ratio()
    return max(jaccard, (jaccard * 0.65 + seq * 0.35))


def deduplicate_boundary(
    prev_paras: list[str],
    next_paras: list[str],
    *,
    window: int = 5,
    threshold: float = 0.52,
) -> tuple[list[str], int]:
    """Strip leading paragraphs in ``next_paras`` that re-translate the tail of ``prev_paras``."""
    if not prev_paras or not next_paras:
        return next_paras, 0

    tail = prev_paras[-window:]
    drop_until = 0
    scan_limit = min(window, len(next_paras))

    for i in range(scan_limit):
        cand = next_paras[i].strip()
        if not cand:
            continue
        # Only drop short punctuation/dialogue lines if they sit between duplicate blocks
        if _PUNCT_ONLY_RE.fullmatch(cand) or len(cand) < 12:
            continue
        best_sim = max(paragraph_similarity(t, cand) for t in tail)
        if best_sim >= threshold:
            drop_until = i + 1
        elif drop_until > 0:
            # Stop once we reach clearly fresh prose after a duplicate prefix
            break

    if drop_until > 0:
        return next_paras[drop_until:], drop_until
    return next_paras, 0


def detect_chapter_duplicates(
    paragraphs: list[str],
    *,
    lookback: int = 12,
    threshold: float = 0.58,
) -> list[dict[str, Any]]:
    """Detect exact or paraphrased duplicate paragraphs within ``lookback`` positions."""
    duplicates: list[dict[str, Any]] = []
    for i, para in enumerate(paragraphs):
        p = para.strip()
        if len(p) < 28 or _PUNCT_ONLY_RE.fullmatch(p) or _is_short_dialogue(p):
            continue
        start = max(0, i - lookback)
        for j in range(start, i):
            prev = paragraphs[j].strip()
            if len(prev) < 28 or _PUNCT_ONLY_RE.fullmatch(prev) or _is_short_dialogue(prev):
                continue
            sim = paragraph_similarity(prev, p)
            if sim >= threshold:
                duplicates.append(
                    {
                        "paragraph_a": j + 1,
                        "paragraph_b": i + 1,
                        "similarity": round(sim, 3),
                        "preview_a": prev[:80],
                        "preview_b": p[:80],
                    }
                )
                break
    return duplicates


def repair_chapter_text(
    text: str,
    *,
    lookback: int = 16,
    threshold: float = 0.56,
) -> tuple[str, dict[str, int]]:
    """Deterministically remove redundant duplicate paragraphs and normalize Arabic typography."""
    from shoula.style.typography import normalize_arabic_typography

    paras = [p.strip() for p in text.replace("\r\n", "\n").split("\n\n") if p.strip()]
    dups = detect_chapter_duplicates(paras, lookback=lookback, threshold=threshold)
    drop_indices = {int(d["paragraph_b"]) - 1 for d in dups}

    repaired_paras = [p for idx, p in enumerate(paras) if idx not in drop_indices]
    repaired = "\n\n".join(repaired_paras).strip() + "\n" if repaired_paras else ""
    repaired, typo_fixes = normalize_arabic_typography(repaired)
    return repaired, {
        "duplicates_removed": len(drop_indices),
        "typography_fixes": typo_fixes,
    }
