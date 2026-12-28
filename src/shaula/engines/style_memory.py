"""Engine #4: RAG Style & Motif Translation Memory.

Zero-dependency lexical (TF-IDF / token overlap + tag boost + char-trigram)
retriever over curated anti-‘Aranjiyyah EN→AR literary exemplars (plus optional
project-local `style_memory.yaml`).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Literal

import yaml

RagMode = Literal["fewshot", "motifs"]

_BUILTIN_PATH = Path(__file__).parent / "style_exemplars.yaml"
_WORD_RE = re.compile(r"[A-Za-z]{3,}")
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "were", "was",
        "are", "but", "not", "you", "your", "she", "her", "his", "him",
        "they", "their", "them", "had", "has", "have", "into", "over",
        "out", "off", "all", "just", "only", "until", "while", "what",
        "when", "where", "which", "who", "whom", "been", "being", "could",
        "would", "should", "can", "will", "did", "does", "done", "then",
        "than", "about", "there", "here", "one", "more", "some", "any",
    }
)


def _tokenize(text: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(text) if w.lower() not in _STOPWORDS]


def _char_trigrams(text: str) -> set[str]:
    clean = re.sub(r"\s+", " ", text.lower()).strip()
    if len(clean) < 3:
        return {clean} if clean else set()
    return {clean[i : i + 3] for i in range(len(clean) - 2)}


def load_style_exemplars(project_dir: Path | None = None) -> list[dict[str, Any]]:
    """Load built-in exemplars and optionally merge `project_dir/style_memory.yaml`."""
    entries: list[dict[str, Any]] = []
    if _BUILTIN_PATH.exists():
        data = yaml.safe_load(_BUILTIN_PATH.read_text(encoding="utf-8")) or {}
        entries.extend(list(data.get("exemplars") or []))

    if project_dir is not None:
        local_path = project_dir / "style_memory.yaml"
        if local_path.exists():
            local_data = yaml.safe_load(local_path.read_text(encoding="utf-8")) or {}
            entries.extend(list(local_data.get("exemplars") or []))
    return entries


def _score_exemplars(en_text: str, exemplars: list[dict[str, Any]]) -> list[tuple[float, dict[str, Any]]]:
    q_tokens = _tokenize(en_text)
    q_set = set(q_tokens)
    q_counts = Counter(q_tokens)
    q_trigrams = _char_trigrams(en_text[:1800])

    # Document frequency over exemplars (tags + en tokens)
    df: Counter[str] = Counter()
    ex_token_sets: list[tuple[set[str], set[str]]] = []
    for ex in exemplars:
        t_set = set(_tokenize(str(ex.get("en", ""))))
        tag_set = {str(t).lower() for t in (ex.get("tags") or [])}
        ex_token_sets.append((t_set, tag_set))
        for tok in t_set | tag_set:
            df[tok] += 1

    n_docs = max(len(exemplars), 1)
    scored: list[tuple[float, dict[str, Any]]] = []
    for ex, (t_set, tag_set) in zip(exemplars, ex_token_sets, strict=True):
        score = 0.0
        for tok in q_set & t_set:
            idf = math.log(1.0 + (n_docs / (1.0 + df[tok])))
            score += idf * (1.0 + 0.25 * min(q_counts[tok], 4))
        for tok in q_set & tag_set:
            idf = math.log(1.0 + (n_docs / (1.0 + df[tok])))
            score += 1.6 * idf
        # Light char-trigram similarity tie-breaker
        ex_tri = _char_trigrams(str(ex.get("en", "")))
        if ex_tri and q_trigrams:
            overlap = len(ex_tri & q_trigrams) / max(len(ex_tri), 1)
            score += 0.8 * overlap
        scored.append((score, ex))

    scored.sort(key=lambda item: item[0], reverse=True)
    return scored


def retrieve_style_exemplars(
    en_text: str,
    *,
    project_dir: Path | None = None,
    top_k: int = 3,
    mode: RagMode = "fewshot",
) -> str:
    """Return formatted EN→AR literary style exemplars or motif solutions."""
    exemplars = load_style_exemplars(project_dir=project_dir)
    if not exemplars or not en_text.strip():
        return ""

    limit = 2 if mode == "motifs" else max(1, top_k)
    max_chars = 350 if mode == "motifs" else 750
    scored = _score_exemplars(en_text, exemplars)

    picked = [ex for s, ex in scored if s > 0.35][:limit]
    if not picked and mode == "fewshot":
        picked = [ex for _, ex in scored[:2]]
    if not picked:
        return ""

    lines: list[str] = []
    for ex in picked:
        en_s = str(ex.get("en", "")).strip()
        ar_s = str(ex.get("ar", "")).strip()
        if not en_s or not ar_s:
            continue
        if mode == "motifs":
            motif = str(ex.get("motif", "")).strip()
            prefix = f"[{motif}] " if motif else ""
            lines.append(f'- {prefix}«{ar_s}»')
        else:
            lines.append(f'- EN: "{en_s}" → AR: «{ar_s}»')

    result = "\n".join(lines).strip()
    return result[:max_chars].strip()
