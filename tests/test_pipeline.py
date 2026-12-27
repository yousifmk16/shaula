"""End-to-end tests for the 3-pass translation pipeline and RTL exports."""

import json
import zipfile
from pathlib import Path

from shaula.io.export import export_epub, export_html, export_markdown
from shaula.models import (
    CharacterProfile,
    CharacterStore,
    GlossaryEntry,
    GlossaryStore,
    ProjectConfig,
)
from shaula.pipeline.engine import TranslationPipeline


def _seed_temp_project(tmp_path: Path) -> TranslationPipeline:
    pipe = TranslationPipeline("test-rezero", projects_dir=tmp_path)
    pipe.save_config(
        ProjectConfig(
            slug="test-rezero",
            title="Re:Zero Arc 7 Test",
            title_ar="ري زيرو: القوس السابع (تجربة)",
            author="Tappei Nagatsuki",
        )
    )
    pipe.save_glossary(
        GlossaryStore(
            entries=[
                GlossaryEntry(
                    en="Pleiades Watchtower",
                    jp="プレアデス監視塔",
                    ar="برج مراقبة الثريا",
                    category="location",
                ),
                GlossaryEntry(
                    en="Vollachian Empire",
                    jp="ヴォラキア帝国",
                    ar="إمبراطورية فولاكيا",
                    category="location",
                ),
            ]
        )
    )
    pipe.save_characters(
        CharacterStore(
            characters=[
                CharacterProfile(
                    name_en="Natsuki Subaru",
                    name_jp="ナツキ・スバル",
                    name_ar="ناتسوكي سوبارو",
                    gender="ذكر",
                ),
                CharacterProfile(
                    name_en="Rem",
                    name_jp="レム",
                    name_ar="ريم",
                    gender="أنثى",
                ),
            ]
        )
    )
    cdir = pipe.chapter_dir("arc7-ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text(
        "Subaru pushed himself up from the damp earth. The Pleiades Watchtower was gone.\n\n"
        '"Where are we? This might be the Vollachian Empire!"\n\n'
        "Rem watched him warily, distrusting the scent lingering around him.",
        encoding="utf-8",
    )
    (cdir / "source_jp.txt").write_text(
        "スバルは湿った地面から身を起こした。プレアデス監視塔の姿はなかった。\n\n"
        "「ここはどこだ？　まさかヴォラキア帝国か！」\n\n"
        "レムは彼に纏う匂いを警戒しながら睨んでいた。",
        encoding="utf-8",
    )
    return pipe


def test_full_pipeline_resume_and_exports(tmp_path: Path) -> None:
    pipe = _seed_temp_project(tmp_path)
    final_text, report = pipe.translate_chapter(
        "arc7-ch01",
        provider_override="mock",
        auto_approve_glossary=False,
    )
    cdir = pipe.chapter_dir("arc7-ch01")
    assert (cdir / "analysis.json").exists()
    assert (cdir / "draft.md").exists()
    assert (cdir / "qa_report.json").exists()
    assert (cdir / "final.md").exists()
    assert "سوبارو" in final_text
    assert report.lint_after.score >= 90

    # Pending glossary proposal should have been captured
    glossary = pipe.load_glossary()
    pending = [e for e in glossary.entries if e.status == "pending"]
    assert any(e.en == "Vollachian Soldier" for e in pending)

    # Rolling memory should be updated
    memory = pipe.load_memory()
    assert len(memory.chapters) == 1
    assert memory.chapters[0].chapter_id == "arc7-ch01"

    # Resume from QA stage should clean dirty draft calques
    (cdir / "draft.md").write_text(
        "أصبح قلبه قاسياً ثم قام بالتفكير بالرغم من الخطر.",
        encoding="utf-8",
    )
    resumed_text, resumed_report = pipe.translate_chapter(
        "arc7-ch01",
        from_stage="qa",
        provider_override="mock",
    )
    assert "قسا قلبه" in resumed_text
    assert "فكّر" in resumed_text
    assert resumed_report.lint_after.score >= resumed_report.lint_before.score

    # Verify Markdown, RTL HTML, and RTL EPUB 3 exports
    md_path = export_markdown(pipe, tmp_path / "out.md")
    html_path = export_html(pipe, tmp_path / "out.html")
    epub_path = export_epub(pipe, tmp_path / "out.epub")

    assert "الاستهلال التجريبي" in md_path.read_text(encoding="utf-8")
    html_content = html_path.read_text(encoding="utf-8")
    assert 'dir="rtl"' in html_content
    assert 'lang="ar"' in html_content

    with zipfile.ZipFile(epub_path, "r") as zf:
        names = zf.namelist()
        assert names[0] == "mimetype"
        assert "META-INF/container.xml" in names
        assert "OEBPS/content.opf" in names
        assert "OEBPS/nav.xhtml" in names
        opf = zf.read("OEBPS/content.opf").decode("utf-8")
        assert 'page-progression-direction="rtl"' in opf
        assert "<dc:language>ar</dc:language>" in opf

    # Ensure qa_report.json is valid JSON
    qa_data = json.loads((cdir / "qa_report.json").read_text(encoding="utf-8"))
    assert qa_data["chapter_id"] == "arc7-ch01"
