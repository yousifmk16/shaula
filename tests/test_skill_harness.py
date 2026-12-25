"""Tests for the minimal AMS-inspired Qalam skill harness (`prepare` → `check` → `finish`)."""

import json
from pathlib import Path

from typer.testing import CliRunner

from qalam.cli import app
from qalam.models import CharacterProfile, GlossaryEntry, ProjectConfig
from qalam.pipeline.engine import TranslationPipeline
from qalam.skill_harness import (
    check_skill_workspace,
    finish_skill_workspace,
    prepare_skill_workspace,
    row_hash,
)

runner = CliRunner()


def _setup_project(tmp_path: Path) -> TranslationPipeline:
    pipe = TranslationPipeline("sk-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="sk-demo", title="Skill Demo"))
    g = pipe.load_glossary()
    g.entries.append(GlossaryEntry(en="Watchtower", jp="監視塔", ar="برج المراقبة"))
    pipe.save_glossary(g)
    c = pipe.load_characters()
    c.characters.append(CharacterProfile(name_en="Rem", name_ar="ريم", gender="أنثى"))
    pipe.save_characters(c)
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text(
        "Rem looked up at the Watchtower.\n\nShe stayed silent.\n\nThe wind blew softly.",
        encoding="utf-8",
    )
    return pipe


def test_prepare_check_patch_keep_and_finish(tmp_path: Path) -> None:
    pipe = _setup_project(tmp_path)
    work = tmp_path / "work"
    summary = prepare_skill_workspace(pipe, "ch01", work)
    assert summary["total_paragraphs"] == 3
    assert summary["glossary_count"] == 1
    assert summary["character_count"] == 1
    assert "P001 | Rem looked up" in (work / "input.txt").read_text(encoding="utf-8")

    # Write batch with 1 gender error, 1 unbalanced quote, and 1 clean line
    (work / "batch_001.txt").write_text(
        "P001 | قال ريم وهي تنظر إلى برج المراقبة.\nP002 | «بقيت صامتة.\nP003 | هبّت الريحُ برفق.\n",
        encoding="utf-8",
    )
    chk = check_skill_workspace(pipe, work)
    assert chk["ok"] is False
    codes = {f["code"] for f in chk["flags"]}
    assert "gender-mismatch" in codes
    assert "unbalanced-quotes" in codes

    # Patch P001 surgically, keep P002 via exact ID@hash token
    patch_file = work / "fixes.ndjson"
    patch_file.write_text(
        json.dumps(["P001", "قالت ريم وهي تنظر إلى برج المراقبة."], ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    keep_tok = f"P002@{row_hash('«بقيت صامتة.')}"
    out_md = tmp_path / "out.md"
    fin = finish_skill_workspace(
        pipe, work, out_md, patch_path=patch_file, keep_tokens=(keep_tok,)
    )
    assert fin["ok"] is True
    assert fin["written"] is True
    assert fin["patched"] == 1
    final_txt = out_md.read_text(encoding="utf-8")
    assert "قالت ريم وهي تنظر إلى برج المراقبة." in final_txt
    assert "هبّت الريحُ برفق." in final_txt


def test_skill_cli_roundtrip(tmp_path: Path) -> None:
    _setup_project(tmp_path)
    work = tmp_path / "cli_work"
    r1 = runner.invoke(
        app,
        [
            "skill",
            "prepare",
            "sk-demo",
            "-c",
            "ch01",
            "--workdir",
            str(work),
            "--max-paragraphs",
            "2",
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r1.exit_code == 0, r1.output

    (work / "batch_001.txt").write_text(
        "P001 | نظرت ريم إلى برج المراقبة.\nP002 | بقيت صامتة.\n",
        encoding="utf-8",
    )
    out_md = tmp_path / "cli_out.md"
    r2 = runner.invoke(
        app,
        [
            "skill",
            "finish",
            "sk-demo",
            "--workdir",
            str(work),
            "--out",
            str(out_md),
            "--projects-dir",
            str(tmp_path),
        ],
    )
    assert r2.exit_code == 0, r2.output
    assert out_md.exists()
