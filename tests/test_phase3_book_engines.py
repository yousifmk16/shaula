"""Phase 3 tests: MBR Reranking (no BLEU/chrF++), Book Knowledge Graph, Functional Diacritization."""

from __future__ import annotations

import json
from pathlib import Path

from shoula.engines.book_graph import BookKnowledgeGraph
from shoula.engines.mbr_rerank import rerank_candidates_mbr
from shoula.models import LLMResponse
from shoula.style.diacritize import apply_functional_diacritics


class _MockJudge:
    provider_name = "mock"
    model = "mock-judge"

    def complete(self, *_: object, **__: object) -> LLMResponse:
        return LLMResponse(
            content=json.dumps({"mirror": 5, "meaning_ok": True}),
            provider="mock",
            model="mock-judge",
        )


def test_mbr_rerank_prefers_clean_literary_arabic() -> None:
    candidates = [
        # Bad: calque + morpho error
        "ليس هذا صحيحًا قطّ، وقام سوبارو بفتح الباب الحديدي بطريقة سريعة.",
        # Clean literary Arabic
        "لم يكن هذا صحيحًا البتّة، ففتح سوبارو الباب الحديدي بسرعة.",
        # Clean literary Arabic (close consensus with #1)
        "ما كان هذا صحيحًا البتّة، إذ فتح سوبارو الباب الحديدي مسرعًا.",
    ]
    res = rerank_candidates_mbr(candidates, en_source="It wasn't true at all; Subaru opened the iron door quickly.")
    assert res["metric"] == "shoula_mbr_jaccard_no_bleu_no_chrf"
    assert res["best_index"] in (1, 2)
    assert res["ranking"][-1]["index"] == 0
    assert res["ranking"][-1]["morpho_errors"] >= 1

    with_judge = rerank_candidates_mbr(candidates, judge_provider=_MockJudge())  # type: ignore[arg-type]
    assert with_judge["best_index"] in (1, 2)


def test_book_knowledge_graph_temporal_invalidation(tmp_path: Path) -> None:
    graph_path = tmp_path / "book_graph.json"
    kg = BookKnowledgeGraph(graph_path)
    kg.set_entity_state("Subaru", 1, "stranded in Vollachia", role="protagonist")
    kg.set_entity_state("Subaru", 12, "leading rebellion", note="escaped chaosflame")
    kg.set_relationship("Subaru", "ally", "Vincent", from_chapter=3)
    kg.set_relationship("Subaru", "rival", "Vincent", from_chapter=10)
    kg.save()

    # Reload from disk to verify persistence
    kg2 = BookKnowledgeGraph(graph_path)
    ch5 = kg2.query_for_chapter(5)
    assert ch5["states"]["Subaru"]["status"] == "stranded in Vollachia"
    assert len(ch5["edges"]) == 1
    assert ch5["edges"][0]["relation"] == "ally"

    ch12 = kg2.query_for_chapter(12)
    assert ch12["states"]["Subaru"]["status"] == "leading rebellion"
    assert len(ch12["edges"]) == 1
    assert ch12["edges"][0]["relation"] == "rival"

    ctx = kg2.format_context(12)
    assert "leading rebellion" in ctx
    assert "rival" in ctx


def test_functional_diacritics_protects_tokens_and_existing_marks() -> None:
    sample = "P001 ثمة رجل بغتة قال: ثَمَّةَ أمر مهم جدا {{TAG}} https://example.com"
    out, stats = apply_functional_diacritics(sample)
    assert "P001" in out
    assert "{{TAG}}" in out
    assert "https://example.com" in out
    # Already-diacritized word must stay untouched
    assert "ثَمَّةَ أمر" in out
    # Un-diacritized target words receive functional harakat
    assert "بَغْتَةً" in out
    assert "جِدًّا" in out
    assert stats["applied"] >= 3
