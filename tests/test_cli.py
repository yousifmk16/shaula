"""CLI smoke tests via Typer CliRunner."""

from pathlib import Path

from typer.testing import CliRunner

from shoula.cli import app

runner = CliRunner()


def test_cli_providers_and_status() -> None:
    res = runner.invoke(app, ["providers"])
    assert res.exit_code == 0
    assert "gemini" in res.stdout
    assert "anthropic" in res.stdout
    assert "openrouter" in res.stdout
    assert "ollama" in res.stdout

    res_status = runner.invoke(app, ["status", "rezero-arc7"])
    assert res_status.exit_code == 0
    assert "rezero-arc7" in res_status.stdout


def test_cli_init_import_translate_lint_export(tmp_path: Path) -> None:
    src_file = tmp_path / "ch1.txt"
    src_file.write_text(
        "Subaru woke up in a dense forest.\n\nRem stared at him coldly.",
        encoding="utf-8",
    )
    proj_args = ["--projects-dir", str(tmp_path)]

    r_init = runner.invoke(app, ["init", "demo", "--title", "Demo Novel", *proj_args])
    assert r_init.exit_code == 0

    r_imp = runner.invoke(
        app,
        ["import", "demo", "--chapter", "ch01", "--en", str(src_file), *proj_args],
    )
    assert r_imp.exit_code == 0

    r_tr = runner.invoke(
        app,
        [
            "translate",
            "demo",
            "--chapter",
            "ch01",
            "--provider-override",
            "mock",
            "--auto",
            *proj_args,
        ],
    )
    assert r_tr.exit_code == 0
    assert "Translation Complete" in r_tr.stdout

    final_md = tmp_path / "demo" / "chapters" / "ch01" / "final.md"
    r_lint = runner.invoke(app, ["lint", str(final_md)])
    assert r_lint.exit_code == 0
    assert "Anti-‘Aranjiyyah Score" in r_lint.stdout

    out_epub = tmp_path / "demo.epub"
    r_exp = runner.invoke(
        app, ["export", "demo", "--format", "epub", "--output", str(out_epub), *proj_args]
    )
    assert r_exp.exit_code == 0
    assert out_epub.exists()
