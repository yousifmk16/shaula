"""Tests for deterministic chapter auto-repair (shaula repair)."""

from pathlib import Path

from typer.testing import CliRunner

from shaula.cli import app
from shaula.models import ProjectConfig
from shaula.pipeline.dedup import repair_chapter_text
from shaula.pipeline.engine import TranslationPipeline

runner = CliRunner()


def test_repair_chapter_text_removes_duplicates_and_fixes_typography() -> None:
    raw = (
        "حاول سوبارو أن يبتسم ليطمئنها، لكن ردّ فعلها لم يكن على ما رجا.\n\n"
        "فقد ضاعت «ذكرياتها»، فلا أساس تبني عليه ثقتها بسوبارو.\n\n"
        "حاول سوبارو أن يبتسم ليطمئنها، لكن ردّ فعلها لم يكن على ما رجا.\n\n"
        "«ما هذا――!؟» قال سوبارو وهو يتراجع."
    )
    repaired, stats = repair_chapter_text(raw)
    assert stats["duplicates_removed"] == 1
    assert stats["typography_fixes"] >= 2
    assert repaired.count("حاول سوبارو أن يبتسم") == 1
    assert "――" not in repaired
    assert "؟!" in repaired


def test_repair_cli_dry_run_and_write(tmp_path: Path) -> None:
    pipe = TranslationPipeline("rep-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="rep-demo", title="Rep Demo"))
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    dup_line = "فقد ضاعت ذكرياتها فلا أساس تبني عليه ثقتها بسوبارو في هذا المكان."
    final_path = cdir / "final.md"
    final_path.write_text(f"{dup_line}\n\n{dup_line}\n\nفقرة أخرى سليمة.\n", encoding="utf-8")

    r_dry = runner.invoke(
        app, ["repair", "rep-demo", "-c", "ch01", "--dry-run", "--projects-dir", str(tmp_path)]
    )
    assert r_dry.exit_code == 0
    assert final_path.read_text(encoding="utf-8").count(dup_line) == 2

    r_fix = runner.invoke(
        app, ["repair", "rep-demo", "-c", "ch01", "--projects-dir", str(tmp_path)]
    )
    assert r_fix.exit_code == 0
    assert final_path.read_text(encoding="utf-8").count(dup_line) == 1
