"""Tests for the zero-dependency Linear Precision RTL HTML workbench."""

from pathlib import Path

from typer.testing import CliRunner

from shoula.cli import app
from shoula.io.workbench import build_workbench_payload, generate_workbench_html
from shoula.models import CharacterProfile, GlossaryEntry, ProjectConfig
from shoula.pipeline.engine import TranslationPipeline

runner = CliRunner()


def test_workbench_payload_and_linear_precision_tokens(tmp_path: Path) -> None:
    pipe = TranslationPipeline("demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="demo", title="Demo Novel", title_ar="رواية تجريبية"))
    g = pipe.load_glossary()
    g.entries.append(GlossaryEntry(en="Watchtower", jp="監視塔", ar="برج المراقبة"))
    pipe.save_glossary(g)
    c = pipe.load_characters()
    c.characters.append(
        CharacterProfile(name_en="Rem", name_ar="ريم", gender="أنثى", voice_notes="هادئة")
    )
    pipe.save_characters(c)

    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "source_en.txt").write_text("Rem woke up in the watchtower.", encoding="utf-8")
    (cdir / "final.md").write_text("استيقظت ريم في برج المراقبة.", encoding="utf-8")

    payload = build_workbench_payload(pipe)
    assert payload["summary"]["chapter_count"] == 1
    assert payload["chapters"][0]["id"] == "ch01"

    out = tmp_path / "out" / "demo-workbench.html"
    generated = generate_workbench_html(pipe, output_path=out)
    html_text = generated.read_text(encoding="utf-8")

    # Verify strict Linear Precision design tokens & accessibility
    for token in ("#08090a", "#0f1011", "#5e6ad2", "tabular-nums", "prefers-reduced-motion"):
        assert token in html_text
    # Ensure zero slop gradients or glass blur
    assert "linear-gradient" not in html_text
    assert "radial-gradient" not in html_text
    assert "backdrop-filter" not in html_text
    # Verify RTL & embedded chapter content
    assert 'dir="rtl"' in html_text
    assert "استيقظت ريم في برج المراقبة." in html_text


def test_workbench_cli_command(tmp_path: Path) -> None:
    projects_dir = tmp_path / "projects"
    pipe = TranslationPipeline("demo", projects_dir=projects_dir)
    pipe.save_config(ProjectConfig(slug="demo", title="CLI Demo"))
    cdir = pipe.chapter_dir("ch01")
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "final.md").write_text("نص عربي فصيح.", encoding="utf-8")

    out = tmp_path / "workbench.html"
    res = runner.invoke(
        app,
        ["workbench", "demo", "--output", str(out), "--projects-dir", str(projects_dir)],
    )
    assert res.exit_code == 0, res.output
    assert out.exists()
