"""Tests for smart Calibre/WCT EPUB chapter grouper and EN↔JP scene-break aligner."""

import zipfile
from pathlib import Path

from shaula.io.ingest import extract_epub_chapter, list_epub_chapters
from shaula.pipeline.align import (
    align_jp_for_en_range,
    analyze_alignment,
    is_scene_break,
    split_into_scenes,
)


def _build_calibre_split_epub(epub_path: Path) -> None:
    """Create a synthetic Calibre-split EPUB with ToC, boilerplate, and split chapters."""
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
            "<manifest>"
            '<item id="s1" href="split_001.html" media-type="application/xhtml+xml"/>'
            '<item id="s2" href="split_002.html" media-type="application/xhtml+xml"/>'
            '<item id="s3" href="split_003.html" media-type="application/xhtml+xml"/>'
            '<item id="s4" href="split_004.html" media-type="application/xhtml+xml"/>'
            "</manifest>"
            "<spine>"
            '<itemref idref="s1"/><itemref idref="s2"/><itemref idref="s3"/><itemref idref="s4"/>'
            "</spine></package>",
        )
        zf.writestr(
            "split_001.html",
            "<html><head><title>Novel</title></head><body>"
            "<p>Table of Contents for Arc 7</p>"
            "<p>Arc 7 Chapter 1 – Baptism</p>"
            "<p>Arc 7 Chapter 2 – Tracking</p>"
            "</body></html>",
        )
        zf.writestr(
            "split_002.html",
            "<html><head><title>Novel</title></head><body>"
            "<h1>Arc 7 Chapter 1 – Baptism</h1>"
            "<p>Original Translation by Witch Cult Translations</p>"
            "<p>Ram felt a rare sense of helplessness.</p>"
            "</body></html>",
        )
        zf.writestr(
            "split_003.html",
            "<html><head><title>Novel</title></head><body>"
            "<p>Illustration from Volume 26, coloring by Artist</p>"
            "<p>Emilia grabbed Ram's shoulder.</p>"
            "</body></html>",
        )
        zf.writestr(
            "split_004.html",
            "<html><head><title>Novel</title></head><body>"
            "<h1>Arc 7 Chapter 2 – Tracking</h1>"
            "<p>Subaru checked the muddy footprints.</p>"
            "</body></html>",
        )


def test_calibre_epub_grouper_skips_toc_and_merges_splits(tmp_path: Path) -> None:
    epub_path = tmp_path / "split.epub"
    _build_calibre_split_epub(epub_path)

    chapters = list_epub_chapters(epub_path, group_chapters=True)
    assert len(chapters) == 2
    assert chapters[0]["title"] == "Arc 7 Chapter 1 – Baptism"
    assert chapters[0]["hrefs"] == ["split_002.html", "split_003.html"]
    assert chapters[1]["title"] == "Arc 7 Chapter 2 – Tracking"

    title, text = extract_epub_chapter(epub_path, 1, group_chapters=True, strip_boilerplate=True)
    assert title == "Arc 7 Chapter 1 – Baptism"
    assert "Witch Cult Translations" not in text
    assert "Illustration from Volume" not in text
    assert "Ram felt a rare sense of helplessness." in text
    assert "Emilia grabbed Ram's shoulder." in text

    # Raw spine mode still exposes all 4 files
    raw = list_epub_chapters(epub_path, group_chapters=False)
    assert len(raw) == 4


def test_scene_break_detection() -> None:
    assert is_scene_break("△▼△▼△▼△")
    assert is_scene_break("※　※　※")
    assert is_scene_break("* * *")
    assert not is_scene_break("…")
    assert not is_scene_break("Ram looked at the broken floor.")


def test_exact_scene_alignment_and_mismatch_fallback() -> None:
    en_paras = [
        "Scene one opening line.",
        "Scene one second line.",
        "△▼△▼△▼△",
        "Scene two opening line in Vollachia.",
        "Scene two closing line with Rem.",
    ]
    jp_paras = [
        "第一場面の冒頭。",
        "第一場面の続き。",
        "第一場面の結び。",
        "△▼△▼△▼△",
        "第二場面の冒頭。",
        "第二場面の結び。",
    ]
    report = analyze_alignment(en_paras, jp_paras)
    assert report.en_scenes == 2
    assert report.jp_scenes == 2
    assert report.strategy == "scene-exact-weight"
    assert not report.warnings
    assert len(split_into_scenes(en_paras)) == 2

    aligned_s2 = align_jp_for_en_range(en_paras, jp_paras, 3, 5)
    assert "第二場面の冒頭。" in aligned_s2
    assert "第一場面の冒頭。" not in aligned_s2

    # Mismatch fallback warns cleanly instead of crashing
    jp_no_marker = [p for p in jp_paras if not is_scene_break(p)]
    mismatch = analyze_alignment(en_paras, jp_no_marker)
    assert mismatch.strategy == "chapter-weight"
    assert mismatch.warnings
    fallback = align_jp_for_en_range(en_paras, jp_no_marker, 3, 5)
    assert len(fallback) >= 1
