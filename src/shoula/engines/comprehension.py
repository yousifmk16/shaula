"""Phase 1 Engine: JP-Anchor Discrepancy & Comprehension-First Referent Engine.

Inspired by 2025–2026 *Paired-Task Comprehension-vs-Generation* and *Multi-Source Pivot*
research: before the writer drafts Literary Arabic, the Pass 1 orchestrator flags ONLY
genuine EN↔JP discrepancies (where an English fan-TL softened/omitted Japanese nuance)
and ambiguous pronoun/referent or negation-scope traps.
"""

from __future__ import annotations

from typing import Literal

from shoula.engines.balagha import _trim_lines_to_budget
from shoula.llm.base import LLMProvider
from shoula.models import LLMMessage

ComprehensionMode = Literal["full", "referents_only"]


def extract_comprehension_anchors(
    en_text: str,
    jp_text: str,
    provider: LLMProvider,
    *,
    mode: ComprehensionMode = "full",
) -> str:
    """Return ultra-concise factual comprehension & JP-discrepancy alerts, or empty string."""
    if not en_text.strip():
        return ""
    jp_block = f"\n\n[JAPANESE RAW]\n{jp_text[:5500]}" if jp_text.strip() else ""
    if mode == "referents_only":
        prompt = (
            "Read this excerpt and list AT MOST 3 ultra-short factual lines resolving ONLY "
            "genuinely ambiguous pronouns, omitted speakers, or negation scopes (e.g., "
            '`- P014: "she" → Rem, NOT Louis`).\n'
            "Do NOT summarize the plot, do NOT translate, and do NOT give style advice.\n"
            "If nothing is ambiguous, output ONLY: NONE\n"
            f"\n[ENGLISH]\n{en_text[:9000]}{jp_block}"
        )
        max_chars = 280
    else:
        jp_clause = (
            "- Up to 2 EN↔JP discrepancy alerts where English dropped, softened, or misread "
            "the Japanese raw (e.g., dropped nuance, speaker/gender shift, exact literal trigger).\n"
            if jp_text.strip()
            else ""
        )
        prompt = (
            "You are a bilingual reading-comprehension checker advising a literary translator.\n"
            "Output AT MOST 4 crisp, factual bullets ONLY for genuine pitfalls in this excerpt:\n"
            f"{jp_clause}"
            "- Up to 2 ambiguous pronoun/referent or negation-scope anchors "
            '(`- P014: "she" → Rem, NOT Louis`).\n'
            "Do NOT summarize the plot, do NOT translate the scene, and do NOT list generic rules.\n"
            "If there are NO real discrepancies or ambiguities, output ONLY: NONE\n"
            f"\n[ENGLISH]\n{en_text[:9000]}{jp_block}"
        )
        max_chars = 480

    resp = provider.complete([LLMMessage(role="user", content=prompt)])
    text = resp.content.strip()
    if text.upper() == "NONE":
        return ""
    return _trim_lines_to_budget(text, max_chars)
