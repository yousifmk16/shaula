"""Phase 3: Minimum Bayes Risk (MBR) Candidate Reranker (NO BLEU / NO chrF++).

Ranks N candidate Arabic translations using:
- Deterministic Anti-‘Aranjiyyah score (`lint_arabic_text`)
- Classical/MSA morpho-syntax penalty (`check_morpho_syntax`)
- Shoula Craft stylometric score (`evaluate_chapter_stylometrics`)
- Pairwise Arabic word-set Jaccard consensus (zero n-gram BLEU / zero chrF++)
- Optional judge-assisted `reader_mirror` / faithfulness bonus when a provider is passed
"""

from __future__ import annotations

import json
import re
from typing import Any

from shoula.llm.base import LLMProvider
from shoula.models import LLMMessage
from shoula.style.benchmark import evaluate_chapter_stylometrics
from shoula.style.linter import lint_arabic_text
from shoula.style.morpho_syntax import check_morpho_syntax

_DIACRITICS_RE = re.compile(r"[\u064B-\u0652\u0670\u0640]")
_AR_TOKEN_RE = re.compile(r"[\u0621-\u064A]{2,}")


def _arabic_word_set(text: str) -> set[str]:
    clean = _DIACRITICS_RE.sub("", text)
    return set(_AR_TOKEN_RE.findall(clean))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _judge_reader_mirror_bonus(
    candidate: str,
    en_source: str,
    provider: LLMProvider,
) -> float:
    prompt = (
        f"Source:\n{en_source[:1200] or '(not provided)'}\n\n"
        f"Arabic Candidate:\n{candidate[:1600]}\n\n"
        'Return ONLY JSON: {"mirror": 1-5, "meaning_ok": true|false}.'
    )
    resp = provider.complete(
        [
            LLMMessage(
                role="system",
                content="You are a strict Arabic literary reader. Respond with JSON only.",
            ),
            LLMMessage(role="user", content=prompt),
        ],
        temperature=0.0,
        max_tokens=120,
        json_mode=True,
    )
    text = resp.content.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return 0.0
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return 0.0
    mirror = float(data.get("mirror", 3.0))
    meaning_ok = bool(data.get("meaning_ok", True))
    return (mirror - 3.0) * 5.0 + (0.0 if meaning_ok else -15.0)


def rerank_candidates_mbr(
    candidates: list[str],
    *,
    en_source: str = "",
    judge_provider: LLMProvider | None = None,
) -> dict[str, Any]:
    """Select the highest-scoring Arabic candidate using deterministic QA + Jaccard MBR."""
    cleaned = [c.strip() for c in candidates if c and c.strip()]
    if not cleaned:
        raise ValueError("At least one non-empty candidate translation is required.")

    word_sets = [_arabic_word_set(c) for c in cleaned]
    n = len(cleaned)
    ranking: list[dict[str, Any]] = []

    for idx, text in enumerate(cleaned):
        lint = lint_arabic_text(text)
        morpho_errs = len(check_morpho_syntax(text))
        stylo = evaluate_chapter_stylometrics(text)
        craft = float(stylo["craft_score"])

        if n > 1:
            consensus = sum(
                _jaccard(word_sets[idx], word_sets[j]) for j in range(n) if j != idx
            ) / (n - 1)
        else:
            consensus = 1.0

        judge_bonus = (
            _judge_reader_mirror_bonus(text, en_source, judge_provider)
            if judge_provider is not None
            else 0.0
        )

        # Weighted score: Anti-Aranjiyyah (0.35) + Craft (0.35) + Jaccard MBR (0.30) - morpho penalty
        total = (
            0.35 * float(lint.score)
            + 0.35 * craft
            + 30.0 * consensus
            - 8.0 * morpho_errs
            + judge_bonus
        )

        ranking.append(
            {
                "index": idx,
                "total_score": round(total, 2),
                "aranjiyyah_score": lint.score,
                "morpho_errors": morpho_errs,
                "craft_score": round(craft, 2),
                "jaccard_consensus": round(consensus, 4),
                "judge_bonus": round(judge_bonus, 2),
                "preview": text[:120],
            }
        )

    ranking.sort(key=lambda r: r["total_score"], reverse=True)
    best_idx = int(ranking[0]["index"])
    return {
        "best_index": best_idx,
        "best_text": cleaned[best_idx],
        "metric": "shoula_mbr_jaccard_no_bleu_no_chrf",
        "ranking": ranking,
    }
