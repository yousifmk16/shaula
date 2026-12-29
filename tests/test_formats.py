"""Tests for universal multi-format parsing, placeholder parity, and lossless reassembly."""

from pathlib import Path

from shoula.formats import (
    check_placeholder_parity,
    detect_script_format,
    parse_script,
    reassemble_script,
)
from shoula.models import ProjectConfig
from shoula.pipeline.engine import TranslationPipeline
from shoula.skill_harness import (
    check_skill_workspace,
    finish_skill_workspace,
    prepare_skill_workspace,
)
from shoula.style.typography import normalize_arabic_typography


def test_detect_and_roundtrip_srt() -> None:
    srt = (
        "1\n"
        "00:00:01,000 --> 00:00:03,000\n"
        "<i>Hello world.</i>\n"
        "Second line.\n\n"
        "2\n"
        "00:00:04,000 --> 00:00:06,000\n"
        "- Wait here.\n"
    )
    assert detect_script_format(srt) == "srt"
    parsed = parse_script(srt)
    assert parsed.format == "srt"
    assert parsed.units == ["<i>Hello world.</i>", "Second line.", "- Wait here."]
    ids = ["P001", "P002", "P003"]
    rows = {
        "P001": "<i>مرحبًا بالعالم.</i>",
        "P002": "سطرٌ ثانٍ.",
        "P003": "- انتظر هنا.",
    }
    out = reassemble_script(parsed, rows, ids)
    assert "00:00:01,000 --> 00:00:03,000" in out
    assert "<i>مرحبًا بالعالم.</i>\nسطرٌ ثانٍ." in out
    assert "- انتظر هنا." in out


def test_detect_and_roundtrip_vtt_and_ass() -> None:
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.500\nFirst cue\n"
    assert detect_script_format(vtt) == "vtt"
    pv = parse_script(vtt)
    assert reassemble_script(pv, {"P001": "السطر الأول"}, ["P001"]).startswith("WEBVTT\n\n00:00:01.000 --> 00:00:02.500\nالسطر الأول")

    ass = (
        "[Script Info]\nTitle: Demo\n\n[Events]\n"
        "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\i1}Hold on!{\\i0}\\NWait!\n"
    )
    assert detect_script_format(ass) == "ass"
    pa = parse_script(ass)
    assert pa.units == ["{\\i1}Hold on!{\\i0}\\NWait!"]
    re_ass = reassemble_script(pa, {"P001": "{\\i1}انتظر!{\\i0}\\Nتمهّل!"}, ["P001"])
    assert "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\i1}انتظر!{\\i0}\\Nتمهّل!" in re_ass


def test_detect_and_roundtrip_vn_screenplay_article_and_novel() -> None:
    vn = "[ARIA] Welcome, {player_name}!\\NWait %d seconds.\n[KAEL] Ready."
    assert detect_script_format(vn) == "vn_script"
    pvn = parse_script(vn)
    assert len(pvn.units) == 2

    sp = "INT. VAULT - NIGHT\n\nMAYA\nHold steady."
    assert detect_script_format(sp) == "screenplay"
    psp = parse_script(sp)
    assert "INT. VAULT - NIGHT" not in psp.units
    re_sp = reassemble_script(psp, {"P001": "مايا", "P002": "اثبت مكانك."}, ["P001", "P002"])
    assert "INT. VAULT - NIGHT\n\nمايا\nاثبت مكانك." in re_sp

    art = "# Heading\n\nUse `shoula_cache` here.\n\n```python\nx = 1\n```"
    assert detect_script_format(art) == "article"
    part = parse_script(art)
    re_art = reassemble_script(part, {"P001": "عنوان", "P002": "استعمل `shoula_cache` هنا."}, ["P001", "P002"])
    assert "# عنوان" in re_art
    assert "```python\nx = 1\n```" in re_art

    assert detect_script_format("Just a normal novel paragraph.\n\nAnd another.") == "novel"


def test_typography_and_placeholder_parity_guard(tmp_path: Path) -> None:
    raw = "مرحبا {player_name}, كيف حالك? <i>نعم</i>\\N{\\i1}حسنا{\\i0}"
    norm, _ = normalize_arabic_typography(raw)
    assert "{player_name}" in norm
    assert "<i>" in norm and "</i>" in norm
    assert "\\N" in norm
    assert "{\\i1}" in norm and "{\\i0}" in norm
    assert "؟" in norm

    missing, extra = check_placeholder_parity(
        "[ARIA] Hi {player_name}!\\N%d", "[ARIA] مرحبًا!\\N"
    )
    assert "{player_name}" in missing
    assert "%d" in missing
    assert extra == []

    pipe = TranslationPipeline("fmt-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="fmt-demo", title="Format Demo"))
    cdir = pipe.chapter_dir("vn01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text(
        "[ARIA] Welcome, {player_name}!\\N\n[KAEL] Wait %d min.",
        encoding="utf-8",
    )
    work = tmp_path / "work"
    prepare_skill_workspace(pipe, "vn01", work)
    ctx = (work / "context.md").read_text(encoding="utf-8")
    assert "## Format & Style Policy" in ctx

    # Drop {player_name} -> must trigger placeholder-mismatch flag
    (work / "batch_001.txt").write_text(
        "P001 | [ARIA] أهلاً!\\N\nP002 | [KAEL] انتظر %d دقيقة.\n",
        encoding="utf-8",
    )
    chk = check_skill_workspace(pipe, work)
    assert chk["ok"] is False
    assert any(f["code"] == "placeholder-mismatch" and f["id"] == "P001" for f in chk["flags"])

    # Restore {player_name} -> PASS and lossless finish
    (work / "batch_001.txt").write_text(
        "P001 | [ARIA] أهلاً يا {player_name}!\\N\nP002 | [KAEL] انتظر %d دقيقة.\n",
        encoding="utf-8",
    )
    out_path = tmp_path / "out.txt"
    fin = finish_skill_workspace(pipe, work, out_path)
    assert fin["ok"] is True
    assert fin["written"] is True
    assert "{player_name}" in out_path.read_text(encoding="utf-8")
