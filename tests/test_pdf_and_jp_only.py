"""Tests for PDF importer, EPUB importer, and JP-only translation mode."""

import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from pypdf import PdfWriter

from shaula.io.ingest import (
    _clean_pdf_pages_to_text,
    extract_epub_chapter,
    extract_pdf_chapter,
    list_epub_chapters,
    list_pdf_chapters,
)
from shaula.models import (
    CharacterProfile,
    CharacterStore,
    GlossaryEntry,
    GlossaryStore,
    ProjectConfig,
)
from shaula.pipeline.engine import TranslationPipeline


def test_clean_pdf_pages_reflows_and_strips_headers_and_page_numbers() -> None:
    pages = [
        "My Novel Header\n1\nSubaru stood up from the damp\nground and looked around.\n“Where are we?”\nMy Novel Header",
        "My Novel Header\n2\nHe felt a sharp wind blow\nthrough the trees.\nMy Novel Header",
        "My Novel Header\n3\nRem watched him warily.\nMy Novel Header",
    ]
    cleaned = _clean_pdf_pages_to_text(pages)
    assert "My Novel Header" not in cleaned
    assert "\n1\n" not in cleaned
    assert "Subaru stood up from the damp ground and looked around." in cleaned
    assert "“Where are we?”" in cleaned
    assert "Rem watched him warily." in cleaned


def test_list_and_extract_pdf_chapters_with_mocked_reader(tmp_path: Path) -> None:
    pdf_path = tmp_path / "sample.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=400, height=600)
    writer.add_blank_page(width=400, height=600)
    with pdf_path.open("wb") as fh:
        writer.write(fh)

    page1 = MagicMock()
    page1.extract_text.return_value = "Chapter 1 – Initiation\nSubaru woke up in the forest."
    page2 = MagicMock()
    page2.extract_text.return_value = "Chapter 2 – Tracking\nHe found footprints in the mud."

    mock_reader = MagicMock()
    mock_reader.pages = [page1, page2]
    mock_reader.outline = []

    with patch("shaula.io.ingest.PdfReader", return_value=mock_reader):
        chapters = list_pdf_chapters(pdf_path)
        assert len(chapters) == 2
        assert chapters[0]["title"] == "Chapter 1 – Initiation"
        assert chapters[0]["start_page"] == 1
        assert chapters[0]["end_page"] == 1
        title, text = extract_pdf_chapter(pdf_path, 1)
        assert title == "Chapter 1 – Initiation"
        assert "Subaru woke up in the forest." in text


def test_list_and_extract_epub_chapter(tmp_path: Path) -> None:
    epub_path = tmp_path / "mini.epub"
    with zipfile.ZipFile(epub_path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles>'
            "</container>",
        )
        zf.writestr(
            "content.opf",
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
            '<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr(
            "ch1.xhtml",
            "<html><head><title>Ch 1</title></head><body><h1>Chapter 1</h1><p>Hello Vollachia.</p></body></html>",
        )
    items = list_epub_chapters(epub_path)
    assert len(items) == 1
    assert items[0]["title"] == "Chapter 1"
    title, text = extract_epub_chapter(epub_path, 1)
    assert title == "Chapter 1"
    assert "Hello Vollachia." in text


def test_jp_only_pipeline_translation(tmp_path: Path) -> None:
    pipe = TranslationPipeline("jp-only-demo", projects_dir=tmp_path)
    pipe.save_config(
        ProjectConfig(
            slug="jp-only-demo",
            title="Re:Zero JP Only",
            title_ar="ري زيرو",
            source_language="jp",
            reference_language=None,
            dual_source=False,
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
                )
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
                )
            ]
        )
    )
    cdir = pipe.chapter_dir("arc7-ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    # Write JP ONLY — no source_en.txt
    (cdir / "source_jp.txt").write_text(
        "――噴煙が晴れたとき、スバルはプレアデス監視塔が消えていることに気づいた。\n\n"
        "「ここはどこだ？」",
        encoding="utf-8",
    )

    final_text, report = pipe.translate_chapter(
        "arc7-ch01",
        provider_override="mock",
        auto_approve_glossary=True,
    )
    assert (cdir / "analysis.json").exists()
    assert (cdir / "draft.md").exists()
    assert (cdir / "qa_report.json").exists()
    assert (cdir / "final.md").exists()
    assert "سوبارو" in final_text
    assert report.lint_after.score >= 90
