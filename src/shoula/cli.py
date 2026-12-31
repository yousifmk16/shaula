"""Typer + Rich CLI for Shoula."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Literal

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from shoula.drop import translate_file, watch_drop_folder
from shoula.engines.book_graph import BookKnowledgeGraph
from shoula.engines.error_trap_memory import (
    harvest_traps_from_reports,
    save_learned_traps,
)
from shoula.engines.mbr_rerank import rerank_candidates_mbr
from shoula.eval import EVAL_WEIGHTS, run_skill_eval
from shoula.eval.slices import get_slices, load_slice_sources
from shoula.eval.transept import evaluate_transept_run
from shoula.io.dataset_export import export_hf_dataset
from shoula.io.diff_report import generate_diff_html
from shoula.io.dropzone import create_dropzone_server
from shoula.io.export import export_epub, export_html, export_markdown
from shoula.io.ingest import (
    extract_epub_chapter,
    extract_pdf_chapter,
    list_epub_chapters,
    list_pdf_chapters,
    load_text_source,
)
from shoula.io.roundtrip import export_xliff, import_xliff
from shoula.io.studio import create_studio_server, load_studio_chapter
from shoula.io.syosetsu import fetch_syosetsu_episodes
from shoula.io.workbench import generate_workbench_html, serve_workbench
from shoula.llm.base import ClaudeQuotaLimitError
from shoula.llm.factory import check_provider_statuses, create_provider
from shoula.llm.providers import DEFAULT_MAX_5H_UTILIZATION, load_claude_quota
from shoula.models import (
    CharacterProfile,
    GenderLabel,
    GlossaryEntry,
    HonorificsPolicy,
    ProjectConfig,
    ToneName,
)
from shoula.pipeline.dedup import repair_chapter_text
from shoula.pipeline.engine import DEFAULT_PROJECTS_DIR, StageName, TranslationPipeline
from shoula.pipeline.usage import summarize_usage
from shoula.skill_harness import (
    check_skill_workspace,
    finish_skill_workspace,
    prepare_skill_workspace,
    run_skill_chapter,
)
from shoula.style.auditor import audit_chapter
from shoula.style.benchmark import (
    benchmark_project_corpus,
    judge_chapter_literary_quality,
    run_aranjiyyah_benchmark,
)
from shoula.style.diacritize import apply_functional_diacritics
from shoula.style.linter import lint_arabic_text, load_aranjiyyah_rules

# Ensure UTF-8 stdout/stderr on Windows consoles so Arabic renders cleanly
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

load_dotenv()

app = typer.Typer(
    name="shoula",
    help="Shoula (شولة): Hybrid Gemini + Claude novel & script-to-Arabic translation pipeline with Anti-‘Aranjiyyah QA.",
    no_args_is_help=True,
)
glossary_app = typer.Typer(help="Manage locked and pending glossary terms.")
characters_app = typer.Typer(help="Manage character profiles, genders, and voice notes.")
skill_app = typer.Typer(help="Minimal AMS-inspired ID|Arabic skill harness (prepare/check/finish).")
app.add_typer(glossary_app, name="glossary")
app.add_typer(characters_app, name="characters")
app.add_typer(skill_app, name="skill")

console = Console()


def _parse_range(spec: str) -> list[int]:
    """Parse '1-3,5' into [1, 2, 3, 5]."""
    indices: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            indices.extend(range(int(start_s), int(end_s) + 1))
        else:
            indices.append(int(part))
    return sorted(set(indices))


def _pipe(
    slug: str,
    projects_dir: Path | None,
    *,
    use_cache: bool = True,
) -> TranslationPipeline:
    return TranslationPipeline(
        slug,
        projects_dir=projects_dir or DEFAULT_PROJECTS_DIR,
        use_cache=use_cache,
    )


@app.command()
def providers() -> None:
    """List supported LLM providers and whether their API keys are configured."""
    table = Table(title="Shoula LLM Providers")
    table.add_column("Provider", style="cyan")
    table.add_column("Env Var")
    table.add_column("Status")
    table.add_column("Default Model")
    table.add_column("Recommended Role")
    for item in check_provider_statuses():
        status = "[green]ready[/green]" if item["configured"] else "[yellow]missing key[/yellow]"
        table.add_row(
            item["provider"],
            item["env_var"],
            status,
            item["default_model"],
            item["role"],
        )
    console.print(table)


@app.command()
def quota() -> None:
    """Display the latest recorded Claude Pro/Max 5-hour and 7-day usage limits."""
    import time
    from datetime import UTC, datetime

    info = load_claude_quota()
    if not info:
        console.print(
            "[yellow]No Claude usage snapshot recorded yet. "
            "It updates automatically on every `claude-cli` call.[/yellow]"
        )
        return

    unified = info.get("unifiedWindows") or {}
    fh = unified.get("five_hour") or {}
    sd = unified.get("seven_day") or {}
    now = time.time()

    fh_util = float(fh.get("utilization") or 0.0)
    fh_reset = int(fh.get("resetsAt") or info.get("resetsAt") or 0)
    fh_expired = bool(fh_reset and now >= fh_reset)
    fh_rem = max(0, int((fh_reset - now) // 60)) if fh_reset else 0
    fh_reset_str = (
        datetime.fromtimestamp(fh_reset, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
        if fh_reset
        else "unknown"
    )

    sd_util = float(sd.get("utilization") or 0.0)
    sd_reset = int(sd.get("resetsAt") or 0)
    sd_reset_str = (
        datetime.fromtimestamp(sd_reset, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
        if sd_reset
        else "unknown"
    )

    paused = (not fh_expired) and (
        fh_util >= DEFAULT_MAX_5H_UTILIZATION or fh.get("status") not in ("allowed", None)
    )
    state_label = (
        "[bold red]PAUSED until reset[/bold red]"
        if paused
        else "[bold green]ACTIVE[/bold green]"
    )
    window_note = " (window expired — ready to reset)" if fh_expired else f" (~{fh_rem} min left)"

    console.print(
        Panel(
            f"State: {state_label} (ceiling: {DEFAULT_MAX_5H_UTILIZATION * 100:.0f}%)\n"
            f"5-hour window: [bold]{fh_util * 100:.1f}%[/bold] used | resets {fh_reset_str}{window_note}\n"
            f"7-day window:  [bold]{sd_util * 100:.1f}%[/bold] used | resets {sd_reset_str}",
            title="Claude Pro/Max Quota Guard",
        )
    )


@app.command()
def init(
    slug: str = typer.Argument(..., help="Project folder slug (e.g., my-novel)."),
    title: str = typer.Option(..., "--title", help="Original or English novel title."),
    title_ar: str = typer.Option("", "--title-ar", help="Arabic novel title."),
    author: str = typer.Option("", "--author", help="Author name."),
    tone: ToneName = typer.Option("literary-authentic", "--tone", help="Arabic tone preset."),
    honorifics: HonorificsPolicy = typer.Option(
        "localize", "--honorifics", help="Honorifics handling policy."
    ),
    dual_source: bool = typer.Option(
        True, "--dual-source/--single-source", help="Cross-check English with Japanese raw."
    ),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Create a new novel translation project."""
    pipe = _pipe(slug, projects_dir)
    if pipe.exists():
        console.print(f"[red]Project {slug!r} already exists.[/red]")
        raise typer.Exit(code=1)
    config = ProjectConfig(
        slug=slug,
        title=title,
        title_ar=title_ar,
        author=author,
        tone=tone,
        honorifics_policy=honorifics,
        dual_source=dual_source,
    )
    pipe.save_config(config)
    pipe.save_glossary(pipe.load_glossary())
    pipe.save_characters(pipe.load_characters())
    pipe.save_memory(pipe.load_memory())
    console.print(f"[green]Initialized project {slug!r} at {pipe.project_dir}[/green]")


@app.command("import")
def import_chapter(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID (e.g., arc7-ch01)."),
    en: str | None = typer.Option(None, "--en", help="English source path (.txt/.md/.html) or URL."),
    jp: str | None = typer.Option(None, "--jp", help="Japanese raw source path or URL."),
    title: str = typer.Option("", "--title", help="Optional chapter title."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Import chapter source text from local files or URLs."""
    if not en and not jp:
        console.print("[red]Provide at least --en or --jp.[/red]")
        raise typer.Exit(code=1)
    pipe = _pipe(slug, projects_dir)
    cdir = pipe.chapter_dir(chapter)
    cdir.mkdir(parents=True, exist_ok=True)
    if en:
        text_en = load_text_source(en)
        (cdir / "source_en.txt").write_text(text_en, encoding="utf-8")
        console.print(f"[green]Imported EN ({len(text_en.split())} words) → {cdir / 'source_en.txt'}[/green]")
    if jp:
        text_jp = load_text_source(jp)
        (cdir / "source_jp.txt").write_text(text_jp, encoding="utf-8")
        console.print(f"[green]Imported JP ({len(text_jp)} chars) → {cdir / 'source_jp.txt'}[/green]")
    if title:
        meta_path = cdir / "meta.json"
        meta_path.write_text(json.dumps({"title": title}, ensure_ascii=False, indent=2), encoding="utf-8")


@app.command("import-epub")
def import_epub(
    slug: str = typer.Argument(..., help="Project slug."),
    epub_path: Path = typer.Argument(..., help="Path to the EPUB file."),
    lang: Literal["en", "jp"] = typer.Option("en", "--lang", help="Language of the EPUB."),
    list_only: bool = typer.Option(False, "--list", help="List chapters in the EPUB and exit."),
    chapters: str = typer.Option("", "--chapters", help="1-based chapter range (e.g., 1-5,7)."),
    prefix: str = typer.Option("ch", "--prefix", help="Chapter ID prefix."),
    raw_spine: bool = typer.Option(
        False, "--raw-spine", help="List/extract raw spine files instead of grouping split chapters."
    ),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """List or extract chapters from a local EPUB file."""
    group = not raw_spine
    if list_only or not chapters:
        items = list_epub_chapters(epub_path, group_chapters=group)
        table = Table(title=f"EPUB Chapters: {epub_path.name}")
        table.add_column("#", justify="right")
        table.add_column("Title")
        table.add_column("Path / Files")
        for item in items:
            table.add_row(str(item["index"]), str(item["title"]), str(item["href"]))
        console.print(table)
        return

    pipe = _pipe(slug, projects_dir)
    for idx in _parse_range(chapters):
        title, text = extract_epub_chapter(epub_path, idx, group_chapters=group)
        cid = f"{prefix}{idx:02d}"
        cdir = pipe.chapter_dir(cid)
        cdir.mkdir(parents=True, exist_ok=True)
        fname = "source_en.txt" if lang == "en" else "source_jp.txt"
        (cdir / fname).write_text(text, encoding="utf-8")
        console.print(
            f"[green]Extracted {cid} ({title}, {len(text.split())} words) → {cdir / fname}[/green]"
        )


@app.command("import-pdf")
def import_pdf(
    slug: str = typer.Argument(..., help="Project slug."),
    pdf_path: Path = typer.Argument(..., help="Path to the PDF file."),
    lang: Literal["en", "jp"] = typer.Option("en", "--lang", help="Language of the PDF."),
    list_only: bool = typer.Option(False, "--list", help="List detected chapters in the PDF and exit."),
    chapters: str = typer.Option("", "--chapters", help="1-based chapter range (e.g., 1-3,5)."),
    prefix: str = typer.Option("ch", "--prefix", help="Chapter ID prefix (e.g., arc7-ch)."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """List or extract chapters from a local PDF file."""
    if not pdf_path.exists():
        console.print(f"[red]PDF file not found: {pdf_path}[/red]")
        raise typer.Exit(code=1)

    if list_only or not chapters:
        items = list_pdf_chapters(pdf_path)
        table = Table(title=f"PDF Chapters: {pdf_path.name}")
        table.add_column("#", justify="right")
        table.add_column("Title")
        table.add_column("Pages")
        for item in items:
            table.add_row(
                str(item["index"]),
                str(item["title"]),
                f"{item['start_page']}–{item['end_page']}",
            )
        console.print(table)
        return

    pipe = _pipe(slug, projects_dir)
    for idx in _parse_range(chapters):
        title, text = extract_pdf_chapter(pdf_path, idx)
        cid = f"{prefix}{idx:02d}"
        cdir = pipe.chapter_dir(cid)
        cdir.mkdir(parents=True, exist_ok=True)
        fname = "source_en.txt" if lang == "en" else "source_jp.txt"
        (cdir / fname).write_text(text, encoding="utf-8")
        console.print(
            f"[green]Extracted {cid} ({title}, {len(text.split())} words) → {cdir / fname}[/green]"
        )


@app.command("import-syosetsu")
def import_syosetsu(
    slug: str = typer.Argument(..., help="Project slug."),
    ncode: str = typer.Option(..., "--ncode", help="Syosetsu novel code (e.g., n2267be)."),
    start_ep: int = typer.Option(..., "--start-ep", help="Starting Syosetsu episode number."),
    count: int = typer.Option(1, "--count", help="Number of sequential episodes to fetch."),
    prefix: str = typer.Option("arc7-ch", "--prefix", help="Chapter ID prefix."),
    start_chapter: int = typer.Option(1, "--start-chapter", help="Starting chapter number for file IDs."),
    delay: float = typer.Option(1.0, "--delay", help="Polite delay (seconds) between requests."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Fetch sequential Japanese web novel chapters from Syosetsu."""
    pipe = _pipe(slug, projects_dir)
    episodes = fetch_syosetsu_episodes(ncode, start_ep, count, delay_sec=delay)
    for idx, ep in enumerate(episodes):
        ch_num = start_chapter + idx
        cid = f"{prefix}{ch_num:02d}"
        cdir = pipe.chapter_dir(cid)
        cdir.mkdir(parents=True, exist_ok=True)
        out = cdir / "source_jp.txt"
        out.write_text(str(ep["text"]), encoding="utf-8")
        console.print(
            f"[green]Fetched ep {ep['episode']} → {cid} ({ep['title']}, {len(str(ep['text']))} chars)[/green]"
        )


@app.command()
def audit(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option("", "--chapter", "-c", help="Chapter ID to audit."),
    all_chapters: bool = typer.Option(False, "--all", help="Audit all translated chapters."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Run automated translation health audit (script leaks, duplicates, ratio, glossary, ‘Aranjiyyah)."""
    pipe = _pipe(slug, projects_dir)
    targets = pipe.list_chapters() if all_chapters else ([chapter] if chapter else [])
    if not targets:
        console.print("[red]Provide --chapter <id> or --all.[/red]")
        raise typer.Exit(code=1)

    for cid in targets:
        try:
            rep = audit_chapter(pipe, cid)
        except FileNotFoundError:
            console.print(f"[dim]Skipping {cid} (no translation yet)[/dim]")
            continue
        color = "green" if rep.score >= 88 else "yellow" if rep.score >= 70 else "red"
        console.print(
            Panel(
                f"Grade: [{color}][bold]{rep.grade}[/bold] ({rep.score}/100)[/{color}]\n"
                f"Words: {rep.ar_words} AR / {rep.en_words} EN "
                f"(ratio: {rep.ar_en_ratio if rep.ar_en_ratio is not None else 'n/a'})\n"
                f"Paragraphs: {rep.ar_paragraphs} AR / {rep.src_paragraphs} SRC\n"
                f"Anti-‘Aranjiyyah: {rep.aranjiyyah_score}/100 ({rep.aranjiyyah_findings} findings)\n"
                f"Script leaks: {len(rep.jp_leaks)} JP, {len(rep.latin_leaks)} Latin | "
                f"Duplicates: {len(rep.duplicates)} | Glossary warnings: {len(rep.glossary_warnings)}\n"
                f"Voice/Gender: {len(rep.gender_mismatches)} gender mismatches | "
                f"{len(rep.unbalanced_quotes)} unbalanced quotes | "
                f"Dialogue: {rep.dialogue_ratio * 100:.0f}%",
                title=f"Audit Report: {cid}",
            )
        )
        for iss in rep.issues:
            console.print(f"  [yellow]• {iss}[/yellow]")
        for dup in rep.duplicates[:5]:
            console.print(
                f"  [red]  dup P{dup['paragraph_a']}≈P{dup['paragraph_b']} ({dup['similarity']}): "
                f"{dup['preview_b']}[/red]"
            )
        for gm in rep.gender_mismatches[:5]:
            console.print(
                f"  [red]  gender L{gm['line']}: «{gm['verb']} {gm['character']}» "
                f"({gm['expected_gender']})[/red]"
            )


@app.command()
def repair(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID to repair."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview changes without overwriting."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Auto-repair duplicate boundary paragraphs and Arabic typography in final.md."""
    pipe = _pipe(slug, projects_dir)
    cdir = pipe.chapter_dir(chapter)
    final_path = cdir / "final.md"
    if not final_path.exists():
        console.print(f"[red]Missing final.md for {chapter!r} at {final_path}[/red]")
        raise typer.Exit(code=1)

    before_rep = audit_chapter(pipe, chapter)
    original = final_path.read_text(encoding="utf-8")
    repaired, stats = repair_chapter_text(original)

    if not dry_run:
        final_path.write_text(repaired, encoding="utf-8")
        if (cdir / "draft.md").exists():
            generate_diff_html(pipe, chapter)
        after_rep = audit_chapter(pipe, chapter)
    else:
        from shoula.style.auditor import audit_translation_text

        after_rep = audit_translation_text(
            chapter_id=chapter,
            ar_text=repaired,
            source_en=(cdir / "source_en.txt").read_text(encoding="utf-8") if (cdir / "source_en.txt").exists() else "",
            source_jp=(cdir / "source_jp.txt").read_text(encoding="utf-8") if (cdir / "source_jp.txt").exists() else "",
            glossary=pipe.load_glossary(),
            characters=pipe.load_characters(),
        )

    tag = " (dry-run)" if dry_run else ""
    console.print(
        Panel(
            f"Duplicates removed: [bold]{stats['duplicates_removed']}[/bold]\n"
            f"Typography fixes:   [bold]{stats['typography_fixes']}[/bold]\n"
            f"Audit grade: [yellow]{before_rep.grade} ({before_rep.score})[/yellow] → "
            f"[bold green]{after_rep.grade} ({after_rep.score})[/bold green]\n"
            f"AR/EN ratio: {after_rep.ar_en_ratio} | Words: {after_rep.ar_words}",
            title=f"Repair Report: {chapter}{tag}",
        )
    )


@app.command()
def analyze(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID."),
    auto: bool = typer.Option(False, "--auto", help="Auto-approve newly detected terms/characters."),
    provider_override: str | None = typer.Option(
        None, "--provider-override", help="Override analyzer provider (e.g., mock, openrouter)."
    ),
    analyzer: str | None = typer.Option(
        None, "--analyzer", help="Stage override as provider:model."
    ),
    no_cache: bool = typer.Option(False, "--no-cache", help="Bypass the disk LLM cache."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Run Pass 1 (Gemini Analyzer / Orchestrator) on a chapter."""
    pipe = _pipe(slug, projects_dir, use_cache=not no_cache)
    analysis, added_t, added_c = pipe.analyze_chapter(
        chapter,
        provider_override=provider_override,
        analyzer_spec=analyzer,
        auto_approve_glossary=auto,
    )
    console.print(
        Panel(
            f"[bold]{analysis.chapter_title_ar}[/bold]\n\n{analysis.summary}\n\n"
            f"Scenes: {len(analysis.scenes)} | Chunks: {len(analysis.chunks)} | "
            f"New terms: {added_t} | New characters: {added_c}",
            title=f"Pass 1 Complete: {chapter}",
        )
    )


@app.command()
def translate(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID."),
    from_stage: StageName = typer.Option(
        "analyze", "--from-stage", help="Start/resume stage: analyze, draft, or qa."
    ),
    auto: bool = typer.Option(False, "--auto", help="Auto-approve newly detected terms/characters."),
    tone: ToneName | None = typer.Option(None, "--tone", help="Override Arabic tone preset."),
    provider_override: str | None = typer.Option(
        None, "--provider-override", help="Override all stages with one provider (e.g., mock)."
    ),
    analyzer: str | None = typer.Option(None, "--analyzer", help="Override analyzer as provider:model."),
    writer: str | None = typer.Option(None, "--writer", help="Override writer as provider:model."),
    editor: str | None = typer.Option(None, "--editor", help="Override editor as provider:model."),
    critic_loop: bool = typer.Option(False, "--critic-loop", help="Run Pass 4 blind-critic surgical polish."),
    critic_target: int = typer.Option(88, "--critic-target", help="Target literary score for Pass 4."),
    critic_model: str = typer.Option("agy-cli:gemini-4-neon-high", "--critic-model", help="Critic model spec as provider:model."),
    no_cache: bool = typer.Option(False, "--no-cache", help="Bypass the disk LLM cache."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Run or resume the full 3-pass (or 4-pass with --critic-loop) hybrid pipeline."""
    pipe = _pipe(slug, projects_dir, use_cache=not no_cache)

    def _on_stage(stage: str) -> None:
        console.print(f"[cyan]→ Running stage: {stage}[/cyan]")

    _, report = pipe.translate_chapter(
        chapter,
        from_stage=from_stage,
        auto_approve_glossary=auto,
        provider_override=provider_override,
        analyzer_spec=analyzer,
        writer_spec=writer,
        editor_spec=editor,
        tone_override=tone,
        critic_loop=critic_loop,
        critic_target=critic_target,
        critic_spec=critic_model,
        on_stage=_on_stage,
    )
    final_path = pipe.chapter_dir(chapter) / "final.md"
    console.print(
        Panel(
            f"Final output: {final_path}\n"
            f"Anti-‘Aranjiyyah score: [bold]{report.lint_before.score}[/bold] → "
            f"[bold green]{report.lint_after.score}[/bold green] / 100\n"
            f"Findings remaining: {len(report.lint_after.findings)} | "
            f"Glossary warnings: {len(report.lint_after.glossary_warnings)}\n"
            f"{report.lint_after.paragraph_parity_note}",
            title=f"Translation Complete: {chapter}",
        )
    )


@app.command()
def polish(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID."),
    target_score: int = typer.Option(88, "--target-score", help="Target blind-critic literary score."),
    critic_model: str = typer.Option("agy-cli:gemini-4-neon-high", "--critic-model", help="Critic model spec as provider:model."),
    editor: str | None = typer.Option(None, "--editor", help="Override editor as provider:model."),
    provider_override: str | None = typer.Option(None, "--provider-override", help="Override critic/editor provider (e.g., mock)."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Run Pass 4 blind-critic evaluation and surgical Arabic literary polish."""
    pipe = _pipe(slug, projects_dir)
    res = pipe.critic_polish_chapter(
        chapter,
        target_score=target_score,
        critic_spec=critic_model,
        editor_spec=editor,
        provider_override=provider_override,
    )
    cb = res["critic_before"]
    console.print(
        Panel(
            f"Critic: {cb.get('judge_model')} | Before: [bold]{cb.get('literary_score')}/100[/bold] "
            f"(target: {target_score})\n"
            f"Polished: [bold]{res['polished']}[/bold] | Fixes applied: {len(res['applied_fixes'])}\n"
            f"Post-polish Anti-‘Aranjiyyah score: [bold green]{res['lint_after_score']}/100[/bold green]",
            title=f"Pass 4 Blind-Critic Polish: {chapter}",
        )
    )


@app.command()
def status(
    slug: str = typer.Argument(..., help="Project slug."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Show project configuration, glossary counts, and chapter progress."""
    pipe = _pipe(slug, projects_dir)
    config = pipe.load_config()
    glossary = pipe.load_glossary()
    characters = pipe.load_characters()
    memory = pipe.load_memory()

    approved_t = sum(1 for e in glossary.entries if e.status == "approved")
    pending_t = len(glossary.entries) - approved_t
    approved_c = sum(1 for c in characters.characters if c.status == "approved")
    pending_c = len(characters.characters) - approved_c

    console.print(
        Panel(
            f"[bold]{config.title}[/bold]\n{config.title_ar}\n"
            f"Tone: {config.tone} | Honorifics: {config.honorifics_policy} | Dual-source: {config.dual_source}\n"
            f"Analyzer: {config.stages.analyzer.provider}:{config.stages.analyzer.model}\n"
            f"Writer:   {config.stages.writer.provider}:{config.stages.writer.model}\n"
            f"Editor:   {config.stages.editor.provider}:{config.stages.editor.model}\n"
            f"Glossary: {approved_t} approved, {pending_t} pending\n"
            f"Characters: {approved_c} approved, {pending_c} pending\n"
            f"Memory: {len(memory.chapters)} chapter summaries (arc recap: {'yes' if memory.arc_recap else 'no'})",
            title=f"Project: {slug}",
        )
    )

    chapters = pipe.list_chapters()
    if chapters:
        table = Table(title="Chapters")
        table.add_column("Chapter")
        table.add_column("EN")
        table.add_column("JP")
        table.add_column("Analysis")
        table.add_column("Draft")
        table.add_column("Final")
        for cid in chapters:
            cdir = pipe.chapter_dir(cid)

            def _mark(name: str, base: Path = cdir) -> str:
                return "[green]✓[/green]" if (base / name).exists() else "—"

            table.add_row(
                cid,
                _mark("source_en.txt"),
                _mark("source_jp.txt"),
                _mark("analysis.json"),
                _mark("draft.md"),
                _mark("final.md"),
            )
        console.print(table)
    else:
        console.print("[dim]No chapters imported yet. Use `shoula import`.[/dim]")


@app.command()
def lint(
    file_path: Path = typer.Argument(..., help="Arabic text/Markdown file to lint for ‘Aranjiyyah."),
) -> None:
    """Run the deterministic Anti-‘Aranjiyyah linter on any Arabic file."""
    if not file_path.exists():
        console.print(f"[red]File not found: {file_path}[/red]")
        raise typer.Exit(code=1)
    text = file_path.read_text(encoding="utf-8")
    report = lint_arabic_text(text)
    color = "green" if report.score >= 85 else "yellow" if report.score >= 65 else "red"
    console.print(
        f"Anti-‘Aranjiyyah Score: [{color}]{report.score}/100[/{color}] "
        f"({report.total_words} Arabic words, {len(report.findings)} findings)"
    )
    if report.findings:
        table = Table(title=f"Findings in {file_path.name}")
        table.add_column("Line", justify="right")
        table.add_column("Severity")
        table.add_column("Matched")
        table.add_column("Suggestion")
        for f in report.findings:
            table.add_row(str(f.line), f.severity, f.matched_text, f.suggestion)
        console.print(table)


@app.command()
def benchmark(
    project: str | None = typer.Option(None, "--project", "-p", help="Benchmark real translated chapters in this project."),
    chapter: str | None = typer.Option(None, "--chapter", "-c", help="Specific chapter ID for --judge."),
    judge: bool = typer.Option(False, "--judge", help="Run blind adversarial Arabic literary critic (Gemini by default)."),
    judge_model: str = typer.Option("gemini:gemini-3.1-flash-lite", "--judge-model", help="Critic model spec as provider:model."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Run the 4-tier adversarial Anti-‘Aranjiyyah benchmark, stylometrics & optional blind critic."""
    res = run_aranjiyyah_benchmark()
    rule_count = len(load_aranjiyyah_rules().get("rules", []))
    console.print(
        Panel(
            f"Rules loaded: [bold]{rule_count}[/bold] (40 passages, 4 tiers)\n"
            f"Tier 1 Clean avg:       [bold green]{res['clean_avg']}/100[/bold green] (FP: {res['false_positives_on_clean']})\n"
            f"Tier 2 False-Friends:   [bold green]{res['trap_avg']}/100[/bold green] (FP: {res['false_positives_on_traps']})\n"
            f"Tier 3 Subtle calques:  [bold yellow]{res['subtle_avg']}/100[/bold yellow] (detect: {res['detection_rate_on_subtle'] * 100:.1f}%)\n"
            f"Tier 4 Heavy calques:   [bold red]{res['dirty_avg']}/100[/bold red] (detect: {res['detection_rate_on_dirty'] * 100:.1f}%)\n"
            f"Precision: {res['precision']:.3f} | Recall: {res['recall']:.3f} | F1: [bold cyan]{res['f1_score']:.3f}[/bold cyan]\n"
            f"Margins — Dirty: [bold]{res['separation_margin']}[/bold] | Subtle: [bold]{res['subtle_margin']}[/bold]",
            title="Anti-‘Aranjiyyah Adversarial Benchmark v2",
        )
    )

    if project:
        pipe = _pipe(project, projects_dir)
        rows = benchmark_project_corpus(pipe)
        if rows:
            st = Table(title=f"Real-Chapter Stylometric Benchmark: {project}")
            st.add_column("Chapter")
            st.add_column("Words", justify="right")
            st.add_column("Lint", justify="right")
            st.add_column("Calques/1k", justify="right")
            st.add_column("MATTR", justify="right")
            st.add_column("Rhythm CV", justify="right")
            st.add_column("Cohesion", justify="right")
            st.add_column("Voice Div", justify="right")
            st.add_column("Craft", justify="right")
            for r in rows:
                st.add_row(
                    r["chapter_id"],
                    str(r["ar_words"]),
                    str(r["aranjiyyah_score"]),
                    f"{r['calques_per_1k']:.2f}",
                    f"{r['mattr_100']:.3f}",
                    f"{r['sentence_rhythm_cv']:.3f}",
                    f"{r['syndetic_cohesion']:.2f}",
                    f"{r['voice_divergence']:.3f}",
                    f"{r['craft_score']:.1f}",
                )
            console.print(st)

        if judge:
            targets = [chapter] if chapter else [r["chapter_id"] for r in rows]
            for cid in targets:
                try:
                    jres = judge_chapter_literary_quality(pipe, cid, judge_spec=judge_model)
                except Exception as exc:
                    console.print(f"[yellow]Blind judge failed for {cid}: {exc}[/yellow]")
                    continue
                console.print(
                    Panel(
                        f"Judge: {jres['judge_model']}\n"
                        f"Overall Literary Score: [bold]{jres['literary_score']}/100[/bold]\n"
                        f"Fidelity: {jres['fidelity']} | Anti-‘Aranjiyyah: {jres['aranjiyyah_purity']} | "
                        f"Elegance: {jres['literary_elegance']} | Voice: {jres['character_voice']} | "
                        f"Cohesion: {jres['cohesion_grammar']}\n\n"
                        f"{jres['verdict']}",
                        title=f"Blind Literary Critic: {cid}",
                    )
                )
                for idx, crit in enumerate(jres["critiques"], start=1):
                    console.print(
                        f"  [yellow]{idx}.[/yellow] «{crit.get('quote', '')}»\n"
                        f"     Issue: {crit.get('issue', '')}\n"
                        f"     Better: [green]{crit.get('better_ar', '')}[/green]"
                    )
        return

    table = Table(title="Per-Passage Results (4 Tiers)")
    table.add_column("Passage")
    table.add_column("Tier")
    table.add_column("Score", justify="right")
    table.add_column("Findings", justify="right")
    for item in res["clean_results"]:
        table.add_row(item["id"], "[green]clean[/green]", str(item["score"]), str(item["findings"]))
    for item in res["trap_results"]:
        table.add_row(item["id"], "[cyan]trap[/cyan]", str(item["score"]), str(item["findings"]))
    for item in res["subtle_results"]:
        table.add_row(item["id"], "[yellow]subtle[/yellow]", str(item["score"]), str(item["findings"]))
    for item in res["dirty_results"]:
        table.add_row(item["id"], "[red]dirty[/red]", str(item["score"]), str(item["findings"]))
    console.print(table)


@app.command()
def export(
    slug: str = typer.Argument(..., help="Project slug."),
    format: Literal["md", "html", "epub"] = typer.Option("epub", "--format", "-f"),
    output: Path | None = typer.Option(None, "--output", "-o"),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Export translated Arabic chapters to Markdown, RTL HTML, or RTL EPUB 3."""
    pipe = _pipe(slug, projects_dir)
    out = output or (Path("exports") / f"{slug}.{format}")
    if format == "md":
        result = export_markdown(pipe, out)
    elif format == "html":
        result = export_html(pipe, out)
    else:
        result = export_epub(pipe, out)
    console.print(f"[green]Exported {format.upper()} → {result}[/green]")


@app.command()
def diff(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Optional output HTML path."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Generate a side-by-side dark RTL HTML diff report (Draft vs Final)."""
    pipe = _pipe(slug, projects_dir)
    out = generate_diff_html(pipe, chapter, output_path=output)
    console.print(f"[green]Diff report generated → {out}[/green]")


@app.command()
def workbench(
    slug: str = typer.Argument(..., help="Project slug."),
    output: Path | None = typer.Option(None, "--output", "-o", help="Optional output HTML path."),
    serve: bool = typer.Option(False, "--serve", help="Serve the workbench on 127.0.0.1."),
    port: int = typer.Option(8765, "--port", help="Local port when using --serve."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Generate (and optionally serve) a Linear Precision RTL interactive workbench."""
    pipe = _pipe(slug, projects_dir)
    out = generate_workbench_html(pipe, output_path=output)
    console.print(f"[green]Workbench generated → {out}[/green]")
    if serve:
        serve_workbench(out, port=port)


@app.command("export-dataset")
def export_dataset_cmd(
    slug: str = typer.Argument(..., help="Project slug."),
    output_dir: Path | None = typer.Option(
        None, "--output-dir", "-o", help="Output directory for JSONL dataset files."
    ),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Export SFT parallel and DPO Anti-‘Aranjiyyah preference JSONL datasets (Hugging Face ready)."""
    pipe = _pipe(slug, projects_dir)
    out = output_dir or (Path("exports") / "datasets" / slug)
    res = export_hf_dataset(pipe, out)
    console.print(
        Panel(
            f"SFT parallel: {res['sft_count']} chapter(s) → {res['sft_path']}\n"
            f"DPO preferences: {res['dpo_count']} pair(s) → {res['dpo_path']}",
            title=f"Hugging Face Dataset Export: {slug}",
        )
    )


@app.command()
def cost(
    slug: str = typer.Argument(..., help="Project slug."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Show aggregated token usage, cache hits, and estimated cost for a project."""
    pipe = _pipe(slug, projects_dir)
    summary = summarize_usage(pipe.usage_log_path)
    console.print(
        Panel(
            f"Total calls: [bold]{summary['total_calls']}[/bold] "
            f"(cache hits: [green]{summary['cache_hits']}[/green])\n"
            f"Tokens: [bold]{summary['input_tokens']}[/bold] in / "
            f"[bold]{summary['output_tokens']}[/bold] out\n"
            f"Estimated cost: [bold]${summary['cost_usd']:.4f}[/bold]",
            title=f"Usage Ledger: {slug}",
        )
    )
    if summary["groups"]:
        table = Table(title="By Stage & Provider")
        table.add_column("Stage")
        table.add_column("Provider")
        table.add_column("Model")
        table.add_column("Calls", justify="right")
        table.add_column("Cached", justify="right")
        table.add_column("In", justify="right")
        table.add_column("Out", justify="right")
        table.add_column("USD", justify="right")
        for g in summary["groups"]:
            table.add_row(
                g["stage"],
                g["provider"],
                g["model"],
                str(g["calls"]),
                str(g["cache_hits"]),
                str(g["input_tokens"]),
                str(g["output_tokens"]),
                f"${g['cost_usd']:.4f}",
            )
        console.print(table)


@app.command()
def batch(
    slug: str = typer.Argument(..., help="Project slug."),
    chapters: str = typer.Option("", "--chapters", help="Comma-separated chapter IDs (e.g., arc7-ch01,arc7-ch02)."),
    all_chapters: bool = typer.Option(False, "--all", help="Translate all imported chapters."),
    from_stage: StageName = typer.Option("analyze", "--from-stage"),
    auto: bool = typer.Option(False, "--auto", help="Auto-approve new terms/characters."),
    provider_override: str | None = typer.Option(None, "--provider-override"),
    no_cache: bool = typer.Option(False, "--no-cache"),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Translate multiple chapters sequentially, pausing cleanly at Claude's 95% 5h limit."""
    pipe = _pipe(slug, projects_dir, use_cache=not no_cache)
    if all_chapters:
        targets = pipe.list_chapters()
    elif chapters:
        targets = [c.strip() for c in chapters.split(",") if c.strip()]
    else:
        console.print("[red]Specify --chapters id1,id2 or --all.[/red]")
        raise typer.Exit(code=1)

    completed: list[str] = []
    for idx, cid in enumerate(targets):
        console.print(f"[cyan]=== Batch [{idx + 1}/{len(targets)}]: {cid} ===[/cyan]")
        try:
            pipe.translate_chapter(
                cid,
                from_stage=from_stage,
                auto_approve_glossary=auto,
                provider_override=provider_override,
            )
            completed.append(cid)
            console.print(f"[green]✓ Completed {cid}[/green]")
        except ClaudeQuotaLimitError as exc:
            remaining = targets[idx:]
            console.print(
                Panel(
                    f"{exc}\n\n"
                    f"Completed ({len(completed)}): {', '.join(completed) or 'none'}\n"
                    f"Remaining ({len(remaining)}): {', '.join(remaining)}",
                    title="Batch Paused — 95% Claude Quota Guard",
                    border_style="yellow",
                )
            )
            raise typer.Exit(code=2) from exc

    console.print(f"[bold green]Batch complete: {len(completed)}/{len(targets)} chapters.[/bold green]")


@glossary_app.command("list")
def glossary_list(
    slug: str = typer.Argument(..., help="Project slug."),
    pending_only: bool = typer.Option(False, "--pending", help="Show pending terms only."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """List glossary entries for a project."""
    pipe = _pipe(slug, projects_dir)
    store = pipe.load_glossary()
    table = Table(title=f"Glossary: {slug}")
    table.add_column("English")
    table.add_column("Japanese")
    table.add_column("Arabic")
    table.add_column("Category")
    table.add_column("Status")
    for e in store.entries:
        if pending_only and e.status != "pending":
            continue
        style = "green" if e.status == "approved" else "yellow"
        table.add_row(e.en, e.jp, e.ar, e.category, f"[{style}]{e.status}[/{style}]")
    console.print(table)


@glossary_app.command("approve")
def glossary_approve(
    slug: str = typer.Argument(..., help="Project slug."),
    all_terms: bool = typer.Option(True, "--all/--one"),
    term: str = typer.Option("", "--term", help="Approve a single English term."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Approve pending glossary entries."""
    pipe = _pipe(slug, projects_dir)
    store = pipe.load_glossary()
    count = 0
    for e in store.entries:
        if e.status == "pending" and (term and e.en.lower() == term.lower() or (not term and all_terms)):
            e.status = "approved"
            count += 1
    pipe.save_glossary(store)
    console.print(f"[green]Approved {count} glossary term(s).[/green]")


@glossary_app.command("add")
def glossary_add(
    slug: str = typer.Argument(..., help="Project slug."),
    en: str = typer.Option(..., "--en"),
    ar: str = typer.Option(..., "--ar"),
    jp: str = typer.Option("", "--jp"),
    category: str = typer.Option("general", "--category"),
    notes: str = typer.Option("", "--notes"),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Add an approved glossary entry."""
    pipe = _pipe(slug, projects_dir)
    store = pipe.load_glossary()
    store.entries.append(
        GlossaryEntry(en=en, jp=jp, ar=ar, category=category, notes=notes, status="approved")
    )
    pipe.save_glossary(store)
    console.print(f"[green]Added term: {en} → {ar}[/green]")


@characters_app.command("list")
def characters_list(
    slug: str = typer.Argument(..., help="Project slug."),
    pending_only: bool = typer.Option(False, "--pending"),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """List character profiles for a project."""
    pipe = _pipe(slug, projects_dir)
    store = pipe.load_characters()
    table = Table(title=f"Characters: {slug}")
    table.add_column("English")
    table.add_column("Arabic")
    table.add_column("Gender")
    table.add_column("Role")
    table.add_column("Status")
    for c in store.characters:
        if pending_only and c.status != "pending":
            continue
        style = "green" if c.status == "approved" else "yellow"
        table.add_row(c.name_en, c.name_ar, c.gender, c.role, f"[{style}]{c.status}[/{style}]")
    console.print(table)


@characters_app.command("approve")
def characters_approve(
    slug: str = typer.Argument(..., help="Project slug."),
    name: str = typer.Option("", "--name", help="Approve a single character by English name."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Approve pending character profiles."""
    pipe = _pipe(slug, projects_dir)
    store = pipe.load_characters()
    count = 0
    for c in store.characters:
        if c.status == "pending" and (not name or c.name_en.lower() == name.lower()):
            c.status = "approved"
            count += 1
    pipe.save_characters(store)
    console.print(f"[green]Approved {count} character(s).[/green]")


@characters_app.command("add")
def characters_add(
    slug: str = typer.Argument(..., help="Project slug."),
    name_en: str = typer.Option(..., "--en"),
    name_ar: str = typer.Option(..., "--ar"),
    gender: GenderLabel = typer.Option("غير معروف", "--gender"),
    name_jp: str = typer.Option("", "--jp"),
    role: str = typer.Option("", "--role"),
    voice_notes: str = typer.Option("", "--voice"),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Add an approved character profile."""
    pipe = _pipe(slug, projects_dir)
    store = pipe.load_characters()
    store.characters.append(
        CharacterProfile(
            name_en=name_en,
            name_jp=name_jp,
            name_ar=name_ar,
            gender=gender,
            role=role,
            voice_notes=voice_notes,
            status="approved",
        )
    )
    pipe.save_characters(store)
    console.print(f"[green]Added character: {name_en} → {name_ar} ({gender})[/green]")


@skill_app.command("prepare")
def skill_prepare(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID."),
    workdir: Path = typer.Option(..., "--workdir", "-w", help="Working directory for skill files."),
    max_paragraphs: int | None = typer.Option(None, "--max-paragraphs", help="Optional slice limit."),
    batch_size: int = typer.Option(120, "--batch-size", help="Paragraphs per batch."),
    brief_model: str | None = typer.Option(
        None, "--brief-model", help="Optional Pass 1 literary brief model spec (e.g. agy-cli:gemini-4-neon-high)."
    ),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Prepare compact `context.md`, indexed `input.txt`, and `meta.json`."""
    pipe = _pipe(slug, projects_dir)
    brief_provider = None
    if brief_model:
        bp, bm = brief_model.split(":", 1) if ":" in brief_model else (brief_model, "")
        brief_provider = create_provider(bp.strip(), bm.strip())
    res = prepare_skill_workspace(
        pipe,
        chapter,
        workdir,
        max_paragraphs=max_paragraphs,
        batch_size=batch_size,
        brief_provider=brief_provider,
    )
    console.print(
        Panel(
            f"Workdir: {res['workdir']}\n"
            f"Paragraphs: {res['total_paragraphs']} | Batches: {res['batches']}\n"
            f"Filtered glossary: {res['glossary_count']} | Characters: {res['character_count']}",
            title=f"Skill Workspace Prepared: {chapter}",
        )
    )


@skill_app.command("check")
def skill_check(
    slug: str = typer.Argument(..., help="Project slug."),
    workdir: Path = typer.Option(..., "--workdir", "-w", help="Working directory."),
    patch: Path | None = typer.Option(None, "--patch", help="Optional NDJSON surgical patch file."),
    keep: list[str] = typer.Option([], "--keep", help="Verified ID@hash tokens to whitelist."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Run minimal high-precision guards on `batch_*.txt` rows."""
    pipe = _pipe(slug, projects_dir)
    res = check_skill_workspace(pipe, workdir, patch_path=patch, keep_tokens=tuple(keep))
    status_str = "[green]PASS[/green]" if res["ok"] else "[yellow]FLAGS FOUND[/yellow]"
    console.print(
        f"Skill Check: {status_str} — {res['total_translated']}/{res['total_expected']} IDs | "
        f"Patched: {res['patched']} | Flags: {len(res['flags'])} | Glossary warnings: {len(res['glossary_warnings'])}"
    )
    for fl in res["flags"][:20]:
        console.print(f"  [red]{fl['token']}[/red] [{fl['code']}]: {fl['detail']}")
    for w in res["glossary_warnings"][:10]:
        console.print(f"  [yellow]glossary: {w}[/yellow]")
    if not res["ok"]:
        raise typer.Exit(code=1)


@skill_app.command("finish")
def skill_finish(
    slug: str = typer.Argument(..., help="Project slug."),
    workdir: Path = typer.Option(..., "--workdir", "-w", help="Working directory."),
    out: Path = typer.Option(..., "--out", "-o", help="Output Markdown path."),
    patch: Path | None = typer.Option(None, "--patch", help="Optional NDJSON surgical patch file."),
    keep: list[str] = typer.Option([], "--keep", help="Verified ID@hash tokens to whitelist."),
    allow_flags: bool = typer.Option(False, "--allow-flags", help="Write output even with flags."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Assemble verified `P001..PNNN` paragraphs into normalized Arabic Markdown."""
    pipe = _pipe(slug, projects_dir)
    res = finish_skill_workspace(
        pipe, workdir, out, patch_path=patch, keep_tokens=tuple(keep), allow_flags=allow_flags
    )
    if not res["written"]:
        console.print(f"[red]Refused to write {out} — {len(res['flags'])} un-patched flag(s) remain.[/red]")
        for fl in res["flags"][:15]:
            console.print(f"  [red]{fl['token']}[/red] [{fl['code']}]: {fl['detail']}")
        raise typer.Exit(code=1)
    console.print(
        f"[green]Skill Finish → {res['output']}[/green] "
        f"({res['total_translated']}/{res['total_expected']} IDs, "
        f"patched: {res['patched']}, typo fixes: {res['typography_fixes']})"
    )


@skill_app.command("translate")
def skill_translate(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID."),
    workdir: Path | None = typer.Option(None, "--workdir", "-w", help="Working directory for batches/briefs."),
    out: Path | None = typer.Option(None, "--out", "-o", help="Output Markdown path."),
    batch_size: int = typer.Option(60, "--batch-size", help="Paragraphs per resumable batch."),
    skill_path: Path = typer.Option(
        Path(".agents/skills/shoula-translate/SKILL.md"), "--skill-path", help="Skill file to use."
    ),
    brief_model: str | None = typer.Option(
        "agy-cli:gemini-4-neon-high", "--brief-model", help="Pass 1 brief model spec (provider:model)."
    ),
    writer: str = typer.Option(
        "claude-cli:claude-opus-5-6", "--writer", help="Writer model spec (provider:model)."
    ),
    script_format: str = typer.Option("auto", "--format", help="Format: auto, novel, srt, vtt, ass, vn_script, screenplay, article."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Translate a full chapter using the proven champion stack (per-batch Neon brief + Opus writer)."""
    pipe = _pipe(slug, projects_dir)
    wd = workdir or (Path("exports") / "skill-runs" / chapter / "work")
    out_md = out or (pipe.chapter_dir(chapter) / "final.md")
    wp, wm = writer.split(":", 1) if ":" in writer else (writer, "")
    writer_provider = create_provider(wp.strip(), wm.strip())
    brief_provider = None
    if brief_model and brief_model.lower() != "none":
        bp, bm = brief_model.split(":", 1) if ":" in brief_model else (brief_model, "")
        brief_provider = create_provider(bp.strip(), bm.strip())

    res = run_skill_chapter(
        pipe,
        chapter,
        wd,
        out_md,
        skill_path=skill_path,
        writer_provider=writer_provider,
        brief_provider=brief_provider,
        batch_size=batch_size,
        script_format=script_format,
    )
    console.print(
        Panel(
            f"Output: [green]{res['out_path']}[/green]\n"
            f"Batches: {res['batches']} | IDs: {res['total_translated']}/{res['total_expected']}\n"
            f"Patched: {res['patched']} | Remaining flags: {res['remaining_flags']} | Typo fixes: {res['typography_fixes']}\n"
            f"Glossary warnings: {len(res['glossary_warnings'])}",
            title=f"Champion Skill Translate Complete: {chapter}",
        )
    )


@app.command("eval-skill")
def eval_skill_cmd(
    slug: str = typer.Argument(..., help="Project slug."),
    suite: Literal["dev", "heldout", "scripts"] = typer.Option("dev", "--suite", help="Eval split: dev, heldout, or scripts."),
    run_name: str = typer.Option("baseline-v0.1", "--run-name", help="Output folder name under --output-root."),
    skill_path: Path = typer.Option(
        Path(".agents/skills/shoula-translate/SKILL.md"), "--skill-path", help="Skill file to evaluate."
    ),
    baseline_dir: Path | None = typer.Option(
        None, "--baseline-dir", help="Optional locked champion baseline directory for pairwise A/B."
    ),
    writer: str = typer.Option("claude-cli:claude-opus-5-6", "--writer", help="Writer model spec as provider:model."),
    judge: str = typer.Option("agy-cli:gemini-4-neon-high", "--judge", help="Judge model spec as provider:model."),
    brief_model: str | None = typer.Option(
        None, "--brief-model", help="Optional Pass 1 literary brief model spec (e.g. agy-cli:gemini-4-neon-high)."
    ),
    critic_patch_model: str | None = typer.Option(
        None, "--critic-patch-model", help="Optional surgical critic model spec for <=4 fixes.ndjson flags."
    ),
    scene_polish_model: str | None = typer.Option(
        None, "--scene-polish-model", help="Optional whole-scene defect-diagnostician model spec."
    ),
    engine_emotion: str | None = typer.Option(
        None, "--engine-emotion", help="Engine #1 Emotion & Cadence mode: card or rhythm_only."
    ),
    engine_balagha: str | None = typer.Option(
        None, "--engine-balagha", help="Engine #2 Arabic Balagha mode: anchors or minimal."
    ),
    engine_skopos: str | None = typer.Option(
        None, "--engine-skopos", help="Engine #3 Genre & Skopos Profiler mode: profile or register_only."
    ),
    engine_rag: str | None = typer.Option(
        None, "--engine-rag", help="Engine #4 RAG Style & Motif Memory mode: fewshot or motifs."
    ),
    engine_traps: str | None = typer.Option(
        None, "--engine-traps", help="Engine #5 Error-Trap Memory mode: targeted or minimal."
    ),
    engine_chargraph: str | None = typer.Option(
        None, "--engine-chargraph", help="Engine #6 Character-State & Relationship Graph mode: graph or relations_only."
    ),
    engine_comprehension: str | None = typer.Option(
        None, "--engine-comprehension", help="Phase 1 JP-Anchor & Comprehension mode: full or referents_only."
    ),
    meaning_gate_polish: bool = typer.Option(
        False, "--meaning-gate-polish", help="Phase 1 dual-run consensus meaning gate -> whole-scene polish."
    ),
    style_guards: bool = typer.Option(
        False, "--style-guards", help="Enable high-precision ‘Aranjiyyah & colloquial-slang surgical patch guards."
    ),
    reuse_drafts_from: Path | None = typer.Option(
        None, "--reuse-drafts-from", help="Optional baseline run directory whose frozen batch_001.txt drafts are reused."
    ),
    slices: str = typer.Option("", "--slices", help="Optional comma-separated slice IDs."),
    output_root: Path = typer.Option(Path("exports/evals"), "--output-root", help="Root dir for eval outputs."),
    provider_override: str | None = typer.Option(None, "--provider-override", help="Override with mock for offline test."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Run the weighted multi-test `ShoulaEval` suite (GEMBA-MQM + Pairwise + LiTransProQA + Shoula Craft)."""
    pipe = _pipe(slug, projects_dir)
    only_ids = [s.strip() for s in slices.split(",") if s.strip()] or None
    summary = run_skill_eval(
        pipe,
        run_name=run_name,
        suite=suite,
        skill_path=skill_path,
        baseline_dir=baseline_dir,
        writer_spec=writer,
        judge_spec=judge,
        brief_spec=brief_model,
        critic_patch_spec=critic_patch_model,
        scene_polish_spec=scene_polish_model,
        engine_emotion=engine_emotion,
        engine_balagha=engine_balagha,
        engine_skopos=engine_skopos,
        engine_rag=engine_rag,
        engine_traps=engine_traps,
        engine_chargraph=engine_chargraph,
        engine_comprehension=engine_comprehension,
        meaning_gate_polish=meaning_gate_polish,
        strict_style_guards=style_guards,
        reuse_drafts_from=reuse_drafts_from,
        output_root=output_root,
        only_ids=only_ids,
        provider_override=provider_override,
    )
    table = Table(title=f"ShoulaEval Summary: {run_name} ({suite})")
    table.add_column("Slice")
    table.add_column("Gate")
    table.add_column("MQM (35%)", justify="right")
    table.add_column("Pairwise (30%)", justify="right")
    table.add_column("QA (20%)", justify="right")
    table.add_column("Craft (15%)", justify="right")
    table.add_column("Composite", justify="right")
    for s in summary["slices"]:
        ax = s["axes"]
        gate_str = "[green]PASS[/green]" if s["hard_gate"]["passed"] else "[red]FAIL[/red]"
        pw_str = f"{ax['pairwise']:.0f} ({s['pairwise']['outcome']})" if "pairwise" in ax else "—"
        table.add_row(
            s["slice_id"],
            gate_str,
            f"{ax['gemba_mqm']:.1f}",
            pw_str,
            f"{ax['litransproqa']:.1f}",
            f"{ax['shoula_craft']:.1f}",
            f"{s['weighted_composite']:.1f}",
        )
    console.print(table)
    promo = summary["promotion"]
    verdict = promo.get("verdict", "BASELINE LOCKED")
    color = "green" if verdict in ("PROMOTE", "BASELINE LOCKED") else "red"
    w_line = " | ".join(f"{k}={v:.2f}" for k, v in EVAL_WEIGHTS.items())
    pw_rate_val = summary["pairwise_win_rate"]
    pw_rate_str = f"{pw_rate_val * 100:.0f}%" if pw_rate_val is not None else "n/a"
    console.print(
        Panel(
            f"Verdict: [{color}][bold]{verdict}[/bold][/{color}]\n"
            f"Weighted Composite: [bold]{summary['weighted_composite']:.2f}[/bold] | "
            f"Hard Gate: {'PASS' if summary['hard_gate_passed'] else 'FAIL'} | "
            f"Pairwise Win Rate: {pw_rate_str}\n"
            f"Weights: {w_line}\n"
            + "\n".join(f"• {r}" for r in promo.get("reasons", [])),
            title=f"ShoulaEval Verdict: {run_name}",
        )
    )


@app.command("drop")
def drop_cmd(
    input_file: Path = typer.Argument(..., help="Chapter, subtitle (.srt/.vtt/.ass), VN/game script, screenplay, HTML, or PDF."),
    out: Path | None = typer.Option(None, "--out", "-o", help="Optional output path (defaults to <stem>.ar<ext>)."),
    jp: Path | None = typer.Option(None, "--jp", help="Optional Japanese reference file (auto-pairs <stem>.jp.txt)."),
    project: str | None = typer.Option(None, "--project", "-p", help="Project slug (auto-detects Re:Zero if omitted)."),
    script_format: str = typer.Option("auto", "--format", "-f", help="Format: auto, novel, srt, vtt, ass, vn_script, screenplay, article."),
    batch_size: int = typer.Option(60, "--batch-size", help="Paragraphs/cues per resumable batch."),
    brief_model: str = typer.Option("agy-cli:gemini-4-neon-high", "--brief-model", help="Pass 1 orchestrator/brief model."),
    writer: str = typer.Option("claude-cli:claude-opus-5-6", "--writer", help="Pass 2 Arabic literary writer model."),
    provider_override: str | None = typer.Option(None, "--provider-override", help="Use mock for offline test."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Drop in any chapter or script and get audited Literary Arabic output (Neon + Opus)."""
    kw: dict = {
        "output_path": out,
        "jp_path": jp,
        "project_slug": project,
        "script_format": script_format,
        "batch_size": batch_size,
        "brief_model": brief_model,
        "writer_model": writer,
        "provider_override": provider_override,
    }
    if projects_dir is not None:
        kw["projects_dir"] = projects_dir
    res = translate_file(input_file, **kw)
    console.print(
        Panel(
            f"Output: [green]{res.output_path}[/green]\n"
            f"Audit: {res.audit_path}\n"
            f"Format: [bold]{res.script_format}[/bold] | Project: [bold]{res.attached_project or 'standalone'}[/bold] | "
            f"Paired JP: {'yes' if res.paired_jp_path else 'no'}\n"
            f"Grade: [bold]{res.audit_grade} ({res.audit_score}/100)[/bold] | "
            f"Anti-‘Aranjiyyah: {res.aranjiyyah_score}/100 | Craft: {res.craft_score:.1f}\n"
            f"Units: {res.translated_units}/{res.total_units} | Patched: {res.patched} | "
            f"Locked terms: {res.locked_terms_count} | Remaining flags: {res.remaining_flags}",
            title=f"Shoula Drop Complete: {input_file.name}",
        )
    )


@app.command("watch")
def watch_cmd(
    inbox: Path = typer.Option(Path("drop/inbox"), "--inbox", help="Folder to watch for dropped chapters/scripts."),
    outbox: Path = typer.Option(Path("drop/outbox"), "--outbox", help="Folder where Arabic outputs are written."),
    done: Path = typer.Option(Path("drop/done"), "--done", help="Archive folder for completed sources."),
    failed: Path = typer.Option(Path("drop/failed"), "--failed", help="Folder for failed files + error logs."),
    once: bool = typer.Option(False, "--once", help="Process current inbox files once and exit."),
    interval: float = typer.Option(3.0, "--interval", help="Polling interval in seconds."),
    project: str | None = typer.Option(None, "--project", "-p", help="Optional fixed project slug."),
    brief_model: str = typer.Option("agy-cli:gemini-4-neon-high", "--brief-model"),
    writer: str = typer.Option("claude-cli:claude-opus-5-6", "--writer"),
    provider_override: str | None = typer.Option(None, "--provider-override"),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Watch `drop/inbox/` and automatically translate every dropped file to `drop/outbox/`."""
    kw: dict = {
        "once": once,
        "interval": interval,
        "project_slug": project,
        "brief_model": brief_model,
        "writer_model": writer,
        "provider_override": provider_override,
    }
    if projects_dir is not None:
        kw["projects_dir"] = projects_dir
    if not once:
        console.print(f"[cyan]Watching {inbox} → {outbox} (Ctrl+C to stop)…[/cyan]")
    events = watch_drop_folder(inbox, outbox, done, failed, **kw)
    for ev in events:
        status = ev["status"]
        color = "green" if status == "ok" else "yellow" if status == "quota_paused" else "red"
        console.print(f"[{color}]{status.upper()}[/{color}] {ev['file']}")


@app.command("dropzone")
def dropzone_cmd(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address (local only by default)."),
    port: int = typer.Option(8787, "--port", help="Port to serve the Linear Precision Dropzone UI."),
    output_dir: Path = typer.Option(Path("drop/outbox"), "--output-dir", help="Output folder for translated files."),
    brief_model: str = typer.Option("agy-cli:gemini-4-neon-high", "--brief-model"),
    writer: str = typer.Option("claude-cli:claude-opus-5-6", "--writer"),
    provider_override: str | None = typer.Option(None, "--provider-override"),
) -> None:
    """Serve the local Linear Precision drag-and-drop Shoula Dropzone web UI."""
    srv = create_dropzone_server(
        host=host,
        port=port,
        output_dir=output_dir,
        brief_model=brief_model,
        writer_model=writer,
        provider_override=provider_override,
    )
    console.print(f"[green]Shoula Dropzone running at http://{host}:{port}/ (Ctrl+C to stop)[/green]")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        console.print("\n[yellow]Dropzone stopped.[/yellow]")
    finally:
        srv.server_close()


@app.command("learn-traps")
def learn_traps_cmd(
    slug: str = typer.Argument(..., help="Project slug."),
    eval_root: Path = typer.Option(Path("exports/evals"), "--eval-root", help="Root dir of ShoulaEval reports."),
    max_traps: int = typer.Option(20, "--max-traps", help="Maximum recurring traps to harvest."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Harvest recurring critical/major GEMBA-MQM errors into project `error_traps.yaml`."""
    pipe = _pipe(slug, projects_dir)
    traps = harvest_traps_from_reports(eval_root, max_traps=max_traps)
    out_path = save_learned_traps(pipe.project_dir, traps)
    table = Table(title=f"Harvested Error Traps → {out_path}")
    table.add_column("ID")
    table.add_column("Category")
    table.add_column("Count", justify="right")
    table.add_column("Bad Arabic Quote")
    for t in traps[:15]:
        table.add_row(str(t["id"]), str(t["category"]), str(t.get("count", 1)), str(t["bad_ar"])[:50])
    console.print(table)
    console.print(f"[green]Saved/merged {len(traps)} trap candidate(s) into {out_path}[/green]")


@app.command("eval-transept")
def eval_transept_cmd(
    slug: str = typer.Argument(..., help="Project slug."),
    run_a: Path = typer.Option(..., "--run-a", help="First run directory (containing <slice_id>/out.md)."),
    run_b: Path | None = typer.Option(None, "--run-b", help="Optional second run directory for head-to-head comparison."),
    suite: Literal["dev", "heldout"] = typer.Option("dev", "--suite", help="Slice suite: dev or heldout."),
    judge: str = typer.Option("agy-cli:gemini-4-neon-high", "--judge", help="Judge model spec (provider:model)."),
    slices: str = typer.Option("", "--slices", help="Optional comma-separated slice IDs."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Run Transept-AI source-blind reading judges + dual-run consensus meaning gate."""
    pipe = _pipe(slug, projects_dir)
    only_ids = [s.strip() for s in slices.split(",") if s.strip()] or None
    slice_objs = get_slices(suite, only_ids=only_ids)
    slices_data = []
    for sl in slice_objs:
        en_t, jp_t, _ = load_slice_sources(pipe, sl)
        slices_data.append((sl.id, en_t, jp_t))

    jp, jm = judge.split(":", 1) if ":" in judge else (judge, "")
    judge_prov = create_provider(jp.strip(), jm.strip())

    runs = [run_a] + ([run_b] if run_b else [])
    summaries = [evaluate_transept_run(rdir, slices_data, judge_prov) for rdir in runs]

    table = Table(title=f"Transept-AI Literary Evaluation ({suite})")
    table.add_column("Run")
    table.add_column("Gate")
    table.add_column("Reading", justify="right")
    table.add_column("Editor/100", justify="right")
    table.add_column("Copy/100", justify="right")
    table.add_column("Fric-D/100", justify="right")
    table.add_column("Fric-A/100", justify="right")
    table.add_column("Mirror 1-5", justify="right")
    table.add_column("HardErr/1k", justify="right")
    for s in summaries:
        gate_str = "[green]PASS[/green]" if s["gate_pass"] else "[red]FAIL[/red]"
        table.add_row(
            Path(s["run_dir"]).name,
            gate_str,
            f"{s['reading_score']:+.2f}",
            f"{s['editor_style_per_100']:.2f}",
            f"{s['copyedit_per_100']:.2f}",
            f"{s['friction_demanding_per_100']:.2f}",
            f"{s['friction_avid_per_100']:.2f}",
            f"{s['reader_mirror_mean']:.2f}",
            f"{s['hard_errors_per_1k']:.2f}",
        )
    console.print(table)
    if len(summaries) == 2:
        a_s, b_s = summaries[0], summaries[1]
        by_id_a = {r["slice_id"]: r["reading_score"] for r in a_s["slices"]}
        by_id_b = {r["slice_id"]: r["reading_score"] for r in b_s["slices"]}
        common = sorted(set(by_id_a) & set(by_id_b))
        wins_b = sum(1 for k in common if by_id_b[k] > by_id_a[k])
        delta = b_s["reading_score"] - a_s["reading_score"]
        console.print(
            Panel(
                f"{Path(b_s['run_dir']).name} − {Path(a_s['run_dir']).name}: "
                f"[bold]{delta:+.2f}[/bold] Reading Score "
                f"(ahead in {wins_b}/{len(common)} slices)",
                title="Transept Paired Comparison",
            )
        )


@app.command("studio")
def studio_cmd(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID to open."),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address (local only by default)."),
    port: int = typer.Option(8788, "--port", help="Port for the 3-pane RTL Studio UI."),
    copilot_model: str = typer.Option("", "--copilot-model", help="Optional provider:model for Balāgha rewrites."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Launch the interactive 3-pane EN | JP | RTL Arabic CAT Studio."""
    prov = None
    if copilot_model.strip():
        cp, cm = copilot_model.split(":", 1) if ":" in copilot_model else (copilot_model, "")
        prov = create_provider(cp.strip(), cm.strip())
    srv = create_studio_server(
        slug,
        chapter,
        host=host,
        port=port,
        projects_dir=projects_dir or DEFAULT_PROJECTS_DIR,
        copilot_provider=prov,
    )
    console.print(f"[green]Shoula Studio running at http://{host}:{port}/ (Ctrl+C to stop)[/green]")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        console.print("\n[yellow]Studio stopped.[/yellow]")
    finally:
        srv.server_close()


@app.command("export-xliff")
def export_xliff_cmd(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID."),
    out: Path = typer.Option(..., "--out", "-o", help="Output .xliff file path."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Export aligned EN→AR chapter units to standard XLIFF 1.2."""
    pipe = _pipe(slug, projects_dir)
    data = load_studio_chapter(pipe, chapter)
    units = [{"id": r["id"], "source": r["en"], "target": r["ar"]} for r in data["rows"]]
    export_xliff(units, out, original=f"{slug}/{chapter}")
    console.print(f"[green]Exported {len(units)} XLIFF unit(s) → {out}[/green]")


@app.command("import-xliff")
def import_xliff_cmd(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: str = typer.Option(..., "--chapter", "-c", help="Chapter ID."),
    src: Path = typer.Option(..., "--in", help="Input .xliff file path."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Import translated targets from XLIFF 1.2 back into a chapter's `final.md`."""
    pipe = _pipe(slug, projects_dir)
    units = import_xliff(src)
    targets = [u["target"].strip() for u in units if u["target"].strip()]
    out_md = pipe.chapter_dir(chapter) / "final.md"
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n\n".join(targets).strip() + "\n", encoding="utf-8")
    console.print(f"[green]Imported {len(targets)} target unit(s) → {out_md}[/green]")


@app.command("rerank")
def rerank_cmd(
    files: list[Path] = typer.Argument(..., help="Two or more candidate Arabic draft files."),
    en_source: Path | None = typer.Option(None, "--en-source", help="Optional English source file."),
    judge: str = typer.Option("", "--judge", help="Optional provider:model for reader-mirror tiebreak."),
) -> None:
    """Rank candidate Arabic drafts with MBR Jaccard consensus + QA (zero BLEU / zero chrF++)."""
    texts = [p.read_text(encoding="utf-8") for p in files]
    en_text = en_source.read_text(encoding="utf-8") if en_source else ""
    j_prov = None
    if judge.strip():
        jp, jm = judge.split(":", 1) if ":" in judge else (judge, "")
        j_prov = create_provider(jp.strip(), jm.strip())
    res = rerank_candidates_mbr(texts, en_source=en_text, judge_provider=j_prov)
    table = Table(title="Shoula MBR Reranking (No BLEU / No chrF++)")
    table.add_column("Rank", justify="right")
    table.add_column("File")
    table.add_column("Total", justify="right")
    table.add_column("Aranjiyyah", justify="right")
    table.add_column("Craft", justify="right")
    table.add_column("Morpho", justify="right")
    table.add_column("Jaccard", justify="right")
    for rank_i, row in enumerate(res["ranking"], start=1):
        table.add_row(
            str(rank_i),
            files[row["index"]].name,
            f"{row['total_score']:.2f}",
            str(row["aranjiyyah_score"]),
            f"{row['craft_score']:.1f}",
            str(row["morpho_errors"]),
            f"{row['jaccard_consensus']:.3f}",
        )
    console.print(table)
    winner = files[res["best_index"]]
    console.print(f"[green]Winner: {winner}[/green]")


@app.command("graph")
def graph_cmd(
    slug: str = typer.Argument(..., help="Project slug."),
    chapter: int = typer.Option(1, "--chapter", "-c", help="Chapter number to query/stamp."),
    set_state: str = typer.Option("", "--set-state", help="Format: 'Entity=Status'."),
    set_edge: str = typer.Option("", "--set-edge", help="Format: 'Source|relation|Target'."),
    projects_dir: Path | None = typer.Option(None, "--projects-dir", hidden=True),
) -> None:
    """Inspect or update a project's whole-book temporal knowledge graph (`book_graph.json`)."""
    pipe = _pipe(slug, projects_dir)
    kg = BookKnowledgeGraph(pipe.project_dir / "book_graph.json")
    changed = False
    if set_state and "=" in set_state:
        name, status = set_state.split("=", 1)
        kg.set_entity_state(name.strip(), chapter, status.strip())
        changed = True
    if set_edge and set_edge.count("|") == 2:
        src_e, rel_e, tgt_e = [x.strip() for x in set_edge.split("|", 2)]
        kg.set_relationship(src_e, rel_e, tgt_e, from_chapter=chapter)
        changed = True
    if changed:
        kg.save()
    ctx = kg.format_context(chapter)
    console.print(Panel(ctx or "(empty graph for this chapter)", title=f"Book Graph: {slug} @ ch {chapter}"))


@app.command("diacritize")
def diacritize_cmd(
    input_file: Path = typer.Argument(..., help="Arabic text/Markdown file."),
    out: Path | None = typer.Option(None, "--out", "-o", help="Optional output path (defaults to stdout)."),
) -> None:
    """Apply selective functional literary diacritics (التشكيل الوظيفي الخفيف)."""
    text = input_file.read_text(encoding="utf-8")
    diac, stats = apply_functional_diacritics(text)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(diac, encoding="utf-8")
        console.print(f"[green]Diacritized ({stats['applied']} marks) → {out}[/green]")
    else:
        console.print(diac)
