"""Tests for oversized-chunk splitting, chunked QA checkpoints, and live-caught glossary/Aranjiyyah fixes."""

import json
from pathlib import Path
from unittest.mock import patch

from shoula.models import (
    ChapterAnalysis,
    CharacterStore,
    ChunkPlan,
    GlossaryEntry,
    GlossaryStore,
    LLMResponse,
    ProjectConfig,
)
from shoula.pipeline.engine import TranslationPipeline, enforce_chunk_word_limit
from shoula.style.linter import check_glossary_adherence, lint_arabic_text


def test_glossary_masks_compound_terms_longest_first() -> None:
    glossary = GlossaryStore(
        entries=[
            GlossaryEntry(en="Dragon", jp="竜", ar="تنين", category="general"),
            GlossaryEntry(en="Earth Dragon", jp="地竜", ar="تنين الأرض", category="general"),
            GlossaryEntry(en="Divine Dragon", jp="神龍", ar="التنين الإلهي", category="title"),
        ]
    )
    warnings = check_glossary_adherence(
        ar_text="ركضت باتراش، وهي تنين الأرض الأسود.",
        source_en="Patrasche, the black Earth Dragon, crouched nearby.",
        source_jp="黒い地竜のパトラッシュがうずくまっていた。",
        glossary=glossary,
        characters=CharacterStore(),
    )
    assert warnings == []


def test_lex_harfiyyan_caught_by_linter() -> None:
    rep = lint_arabic_text("لا ترى حتى ما تحت قدميها، حرفياً!")
    assert any(f.rule_id == "lex_harfiyyan" for f in rep.findings)


def test_enforce_chunk_word_limit_splits_oversized_chunk() -> None:
    paras = [" ".join(["word"] * 300) for _ in range(15)]  # 4,500 words total
    oversized = [ChunkPlan(chunk_index=1, start_paragraph=1, end_paragraph=15, focus="Act 1")]
    split = enforce_chunk_word_limit(oversized, paras, max_words=1500)
    assert len(split) == 3
    assert split[0].start_paragraph == 1
    assert split[-1].end_paragraph == 15
    covered = set()
    for c in split:
        covered.update(range(c.start_paragraph, c.end_paragraph + 1))
    assert covered == set(range(1, 16))


def test_draft_and_chunked_qa_resume_from_checkpoints(tmp_path: Path) -> None:
    pipe = TranslationPipeline("ckpt-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="ckpt-demo", title="Ckpt", chunk_word_target=15))
    cdir = pipe.chapter_dir("ch01")
    chunk_dir = cdir / "chunks"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text(
        " ".join(["alpha"] * 20) + "\n\n" + " ".join(["beta"] * 20),
        encoding="utf-8",
    )
    analysis = ChapterAnalysis(
        chapter_id="ch01",
        summary="ملخص",
        chunks=[
            ChunkPlan(chunk_index=1, start_paragraph=1, end_paragraph=1),
            ChunkPlan(chunk_index=2, start_paragraph=2, end_paragraph=2),
        ],
    )
    (cdir / "analysis.json").write_text(
        json.dumps(analysis.model_dump(mode="json"), ensure_ascii=False),
        encoding="utf-8",
    )
    # Pre-seed chunk 1 checkpoint so draft_chapter skips calling LLM for chunk 1
    (chunk_dir / "draft_01.md").write_text("الفقرة الأولى محفوظة.\n", encoding="utf-8")

    with patch.object(
        TranslationPipeline,
        "_invoke_provider",
        return_value=LLMResponse(content="الفقرة الثانية جديدة.", provider="mock", model="mock-v1"),
    ) as mock_inv:
        draft = pipe.draft_chapter("ch01", provider_override="mock")
    assert mock_inv.call_count == 1
    assert "الفقرة الأولى محفوظة." in draft
    assert "الفقرة الثانية جديدة." in draft
    assert (chunk_dir / "draft_02.md").exists()


def test_export_hf_dataset_writes_sft_and_dpo_jsonl(tmp_path: Path) -> None:
    from shoula.io.dataset_export import export_hf_dataset

    pipe = TranslationPipeline("hf-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="hf-demo", title="HF Demo"))
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text("Ram felt helpless.", encoding="utf-8")
    (cdir / "draft.md").write_text("أصبح قلب رام قاسياً.\n\nفقرة ثابتة.", encoding="utf-8")
    (cdir / "final.md").write_text("قسا قلب رام.\n\nفقرة ثابتة.", encoding="utf-8")

    res = export_hf_dataset(pipe, tmp_path / "ds")
    assert res["sft_count"] == 1
    assert res["dpo_count"] == 1
    sft_line = json.loads(Path(res["sft_path"]).read_text(encoding="utf-8").strip())
    dpo_line = json.loads(Path(res["dpo_path"]).read_text(encoding="utf-8").strip())
    assert sft_line["translation_ar"].startswith("قسا قلب رام.")
    assert dpo_line["chosen"] == "قسا قلب رام."
    assert dpo_line["rejected"] == "أصبح قلب رام قاسياً."
