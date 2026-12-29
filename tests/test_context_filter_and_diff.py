"""Tests for dynamic context filter, address matrix, TEaR/MQM QA, and RTL HTML diff report."""

import json
from pathlib import Path

from shoula.io.diff_report import generate_diff_html
from shoula.models import (
    ChapterAnalysis,
    CharacterProfile,
    CharacterStore,
    GlossaryEntry,
    GlossaryStore,
    ProjectConfig,
    SceneBrief,
)
from shoula.pipeline.context_filter import filter_context_for_chunk
from shoula.pipeline.engine import TranslationPipeline
from shoula.pipeline.prompts import build_writer_messages


def test_dynamic_context_filter_and_address_matrix_prompt() -> None:
    terms = [
        GlossaryEntry(en="Pleiades Watchtower", jp="プレアデス監視塔", ar="برج مراقبة الثريا", category="location"),
        GlossaryEntry(en="Yang Sword", jp="陽剣", ar="سيف اليانغ", category="item"),
        *[
            GlossaryEntry(en=f"Unused Term {i}", ar=f"مصطلح {i}", category="general")
            for i in range(30)
        ],
    ]
    chars = [
        CharacterProfile(
            name_en="Ram",
            name_jp="ラム",
            name_ar="رام",
            gender="أنثى",
            address_map={"Natsuki Subaru": "باروس (بسخريةٍ وجفاء)"},
        ),
        CharacterProfile(name_en="Emilia", name_jp="エミリア", name_ar="إميليا", gender="أنثى"),
        *[
            CharacterProfile(name_en=f"Extra Char {i}", name_ar=f"شخصية {i}", gender="ذكر")
            for i in range(25)
        ],
    ]
    scene = SceneBrief(
        scene_number=1,
        start_paragraph=1,
        end_paragraph=5,
        active_characters=["Ram"],
        metaphor_idiom_notes=["torn up root and branch → اقتُلِع من جذوره"],
    )
    fg, fc = filter_context_for_chunk(
        "Ram looked around the Pleiades Watchtower.",
        "ラムはプレアデス監視塔を見渡した。",
        [scene],
        GlossaryStore(entries=terms),
        CharacterStore(characters=chars),
    )
    assert [e.en for e in fg.entries] == ["Pleiades Watchtower"]
    assert [c.name_en for c in fc.characters] == ["Ram"]

    msgs = build_writer_messages(
        ProjectConfig(slug="t", title="Test"),
        ChapterAnalysis(chapter_id="c1", summary="ملخص"),
        "Ram spoke.",
        "",
        fg,
        fc,
        [scene],
        "",
    )
    user_text = msgs[1].content
    assert "يخاطب Natsuki Subaru بـ «باروس (بسخريةٍ وجفاء)»" in user_text
    assert "اقتُلِع من جذوره" in user_text


def test_tear_mqm_and_rtl_diff_report(tmp_path: Path) -> None:
    pipe = TranslationPipeline("diff-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="diff-demo", title="Demo"))
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text("Ram felt helpless.", encoding="utf-8")

    pipe.translate_chapter("ch01", provider_override="mock", auto_approve_glossary=True)
    qa_data = json.loads((cdir / "qa_report.json").read_text(encoding="utf-8"))
    assert qa_data["mqm_scores"]["glossary"] == 100
    assert "aranjiyyah" in qa_data["mqm_scores"]

    # Force a visible word diff between draft and final
    (cdir / "draft.md").write_text("أصبح قلب رام قاسياً.\n\nفقرة ثابتة.", encoding="utf-8")
    (cdir / "final.md").write_text("قسا قلب رام.\n\nفقرة ثابتة.", encoding="utf-8")
    out_html = generate_diff_html(pipe, "ch01")
    content = out_html.read_text(encoding="utf-8")
    assert 'dir="rtl"' in content
    assert "<del>" in content
    assert "<ins>" in content
    assert "aranjiyyah" in content
