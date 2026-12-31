"""Unified automated dual-model drop-in translation engine (`shoula drop`, `shoula watch`, `shoula dropzone`).

Automatically orchestrates:
- Format detection (`novel`, `.srt`, `.vtt`, `.ass`, `vn_script`, `screenplay`, `article`, `.pdf`, `.html`)
- Auto-attaching the Re:Zero character bible & glossary when Re:Zero text is detected (or zero-setup standalone mode)
- Auto-pairing sibling Japanese reference files (`<stem>.jp.txt` / `<stem>_jp.txt`)
- Gemini 4 Neon Pass 1 Pre-Translation Brief + cross-batch `running_terms.json` consistency lock
- Claude Opus Literary Arabic Writer (`SKILL.md v0.2`)
- Deterministic hard + high-severity Anti-‘Aranjiyyah v3.1 surgical patching, lossless reassembly & audit JSON
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from shoula.formats import detect_script_format
from shoula.io.ingest import load_text_source
from shoula.io.roundtrip import parse_docx_units, reassemble_docx
from shoula.llm.base import ClaudeQuotaLimitError
from shoula.llm.factory import create_provider
from shoula.models import ProjectConfig
from shoula.pipeline.engine import DEFAULT_PROJECTS_DIR, TranslationPipeline
from shoula.skill_harness import run_skill_chapter
from shoula.style.auditor import audit_translation_text
from shoula.style.benchmark import evaluate_chapter_stylometrics

SUPPORTED_DROP_EXTS: frozenset[str] = frozenset(
    {".txt", ".md", ".srt", ".vtt", ".ass", ".fountain", ".html", ".htm", ".pdf", ".docx"}
)

_REZERO_MARKERS: tuple[str, ...] = (
    "subaru",
    "emilia",
    "rem",
    "ram",
    "beatrice",
    "vollachia",
    "lugunica",
    "patrasche",
    "otto",
    "garfiel",
    "todd",
    "vincent",
    "スバル",
    "エミリア",
    "レム",
    "ラム",
    "ベアトリス",
)

_JP_SCRIPT_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF]")


@dataclass
class DropResult:
    """Structured summary of an automated drop-in translation run."""

    input_path: str
    output_path: str
    audit_path: str
    script_format: str
    attached_project: str | None
    paired_jp_path: str | None
    batches: int
    total_units: int
    translated_units: int
    patched: int
    remaining_flags: int
    typography_fixes: int
    locked_terms_count: int
    audit_grade: str
    audit_score: int
    aranjiyyah_score: int
    craft_score: float
    calques_per_1k: float
    glossary_warnings: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _split_spec(spec: str) -> tuple[str, str]:
    if ":" in spec:
        p, m = spec.split(":", 1)
        return p.strip(), m.strip()
    return spec.strip(), ""


def auto_detect_project(
    text: str,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
) -> str | None:
    """Auto-attach `rezero-arc7` when >= 2 distinct Re:Zero markers appear in source text."""
    candidate = projects_dir / "rezero-arc7" / "project.yaml"
    if not candidate.exists():
        return None
    low = text.lower()
    hits = 0
    for marker in _REZERO_MARKERS:
        if any(ord(ch) > 127 for ch in marker):
            if marker in text:
                hits += 1
        elif re.search(rf"\b{re.escape(marker)}\b", low):
            hits += 1
        if hits >= 2:
            return "rezero-arc7"
    return None


def find_sibling_jp_file(input_path: Path) -> Path | None:
    """Locate `<stem>.jp.txt` or `<stem>_jp.txt` alongside `input_path` if present."""
    for candidate in (
        input_path.with_name(f"{input_path.stem}.jp.txt"),
        input_path.with_name(f"{input_path.stem}_jp.txt"),
    ):
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def _is_jp_helper_file(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith((".jp.txt", "_jp.txt"))


def load_drop_input(input_path: Path) -> str:
    """Load any supported text, script, subtitle, HTML, or PDF file as UTF-8 text."""
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")
    ext = input_path.suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(str(input_path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n\n".join(p.strip() for p in pages if p.strip()).strip() + "\n"
    if ext == ".docx":
        units = parse_docx_units(input_path)
        return "\n\n".join(units).strip() + "\n"
    if ext in {".html", ".htm"}:
        return load_text_source(str(input_path))
    return input_path.read_text(encoding="utf-8").lstrip("\ufeff").replace("\r\n", "\n")


def default_output_path(input_path: Path, outbox_dir: Path | None = None) -> Path:
    """Choose `<stem>.ar<ext>` preserving subtitle/script extensions (`.pdf`/`.html` → `.md`)."""
    ext = input_path.suffix.lower()
    out_ext = ".md" if ext in {".pdf", ".html", ".htm"} else (ext or ".txt")
    target_dir = outbox_dir or input_path.parent
    return target_dir / f"{input_path.stem}.ar{out_ext}"


def translate_file(
    input_path: Path,
    output_path: Path | None = None,
    *,
    jp_path: Path | None = None,
    project_slug: str | None = None,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    batch_size: int = 60,
    skill_path: Path = Path(".agents/skills/shoula-translate/SKILL.md"),
    brief_model: str = "agy-cli:gemini-4-neon-high",
    writer_model: str = "claude-cli:claude-opus-5-6",
    script_format: str = "auto",
    workdir: Path | None = None,
    provider_override: str | None = None,
) -> DropResult:
    """Translate any dropped file end-to-end with the dual-model champion pipeline."""
    source_text = load_drop_input(input_path)
    out_path = output_path or default_output_path(input_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wd = workdir or (out_path.parent / ".shoula_work" / input_path.stem)
    wd.mkdir(parents=True, exist_ok=True)

    detected_fmt = (
        detect_script_format(source_text, filename=input_path.name)
        if script_format == "auto"
        else script_format
    )
    resolved_jp = jp_path or find_sibling_jp_file(input_path)
    jp_text = load_drop_input(resolved_jp) if resolved_jp else ""

    attached = project_slug
    if attached is None:
        attached = auto_detect_project(source_text + ("\n" + jp_text if jp_text else ""), projects_dir)

    if attached:
        pipe = TranslationPipeline(attached, projects_dir=projects_dir)
    else:
        eph_root = wd / "_ephemeral_project"
        pipe = TranslationPipeline("standalone", projects_dir=eph_root)
        has_jp = bool(_JP_SCRIPT_RE.search(source_text) or jp_text)
        pipe.save_config(
            ProjectConfig(
                slug="standalone",
                title=input_path.stem,
                honorifics_policy="localize" if has_jp else "keep",
            )
        )

    drop_cid = f"_drop_{re.sub(r'[^A-Za-z0-9_-]+', '_', input_path.stem)[:40]}"
    stage_dir = wd / "_stage" / drop_cid
    if attached:
        # Stage sources in an ephemeral project dir while inheriting the attached project's bible!
        stage_root = wd / "_attached_stage"
        stage_pipe = TranslationPipeline(attached, projects_dir=stage_root)
        stage_pipe.save_config(pipe.load_config())
        stage_pipe.save_glossary(pipe.load_glossary())
        stage_pipe.save_characters(pipe.load_characters())
        for extra_yaml in ("error_traps.yaml", "style_memory.yaml"):
            src_extra = pipe.project_dir / extra_yaml
            if src_extra.exists():
                shutil.copy2(src_extra, stage_pipe.project_dir / extra_yaml)
        stage_dir = stage_pipe.chapter_dir(drop_cid)
        run_pipe = stage_pipe
    else:
        stage_dir = pipe.chapter_dir(drop_cid)
        run_pipe = pipe

    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "source_en.txt").write_text(source_text, encoding="utf-8")
    if jp_text.strip():
        (stage_dir / "source_jp.txt").write_text(jp_text, encoding="utf-8")

    is_mock = provider_override == "mock"
    if is_mock:
        writer_provider = create_provider("mock", "mock-v1")
        brief_provider = create_provider("mock", "mock-v1")
    else:
        wp, wm = _split_spec(writer_model)
        writer_provider = create_provider(wp, wm)
        brief_provider = None
        if brief_model and brief_model.lower() != "none":
            bp, bm = _split_spec(brief_model)
            brief_provider = create_provider(bp, bm)

    is_docx = input_path.suffix.lower() == ".docx"
    run_out_path = (wd / f"{input_path.stem}.ar.md") if is_docx else out_path

    res = run_skill_chapter(
        run_pipe,
        drop_cid,
        wd / "run",
        run_out_path,
        skill_path=skill_path,
        writer_provider=writer_provider,
        brief_provider=brief_provider,
        batch_size=batch_size,
        script_format=detected_fmt,
    )

    ar_text = run_out_path.read_text(encoding="utf-8")
    if is_docx:
        ar_paragraphs = [p.strip() for p in re.split(r"\n{2,}", ar_text.strip()) if p.strip()]
        reassemble_docx(input_path, ar_paragraphs, out_path)
    audit = audit_translation_text(
        input_path.name,
        ar_text,
        source_en=source_text,
        source_jp=jp_text,
        glossary=run_pipe.load_glossary(),
        characters=run_pipe.load_characters(),
    )
    stylo = evaluate_chapter_stylometrics(ar_text)
    terms_path = wd / "run" / "running_terms.json"
    locked_terms = (
        len(json.loads(terms_path.read_text(encoding="utf-8"))) if terms_path.exists() else 0
    )

    audit_path = Path(f"{out_path}.audit.json")
    result = DropResult(
        input_path=str(input_path),
        output_path=str(out_path),
        audit_path=str(audit_path),
        script_format=detected_fmt,
        attached_project=attached,
        paired_jp_path=str(resolved_jp) if resolved_jp else None,
        batches=int(res["batches"]),
        total_units=int(res["total_expected"]),
        translated_units=int(res["total_translated"]),
        patched=int(res["patched"]),
        remaining_flags=int(res["remaining_flags"]),
        typography_fixes=int(res["typography_fixes"]),
        locked_terms_count=locked_terms,
        audit_grade=audit.grade,
        audit_score=audit.score,
        aranjiyyah_score=audit.aranjiyyah_score,
        craft_score=float(stylo["craft_score"]),
        calques_per_1k=float(stylo["calques_per_1k"]),
        glossary_warnings=len(res["glossary_warnings"]),
    )
    audit_path.write_text(
        json.dumps(
            {
                **result.to_dict(),
                "audit_issues": audit.issues,
                "stylometrics": stylo,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return result


def translate_raw_text(
    text: str,
    *,
    filename: str = "pasted.txt",
    output_dir: Path = Path("drop/outbox"),
    **kwargs: Any,
) -> DropResult:
    """Persist pasted raw text/script and run it through `translate_file()`."""
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "pasted.txt"
    if Path(safe_name).suffix.lower() not in SUPPORTED_DROP_EXTS:
        safe_name += ".txt"
    output_dir.mkdir(parents=True, exist_ok=True)
    tmp_in = output_dir / ".shoula_work" / "uploads" / safe_name
    tmp_in.parent.mkdir(parents=True, exist_ok=True)
    tmp_in.write_text(text.replace("\r\n", "\n"), encoding="utf-8")
    out_path = default_output_path(tmp_in, outbox_dir=output_dir)
    return translate_file(tmp_in, out_path, **kwargs)


def watch_drop_folder(
    inbox_dir: Path,
    outbox_dir: Path,
    done_dir: Path,
    failed_dir: Path,
    *,
    once: bool = False,
    interval: float = 3.0,
    **translate_kwargs: Any,
) -> list[dict[str, Any]]:
    """Watch `inbox_dir`, auto-translate dropped files to `outbox_dir`, and archive to `done_dir`."""
    for d in (inbox_dir, outbox_dir, done_dir, failed_dir):
        d.mkdir(parents=True, exist_ok=True)

    events: list[dict[str, Any]] = []
    while True:
        candidates = sorted(
            p
            for p in inbox_dir.iterdir()
            if p.is_file()
            and not p.name.startswith(".")
            and p.suffix.lower() in SUPPORTED_DROP_EXTS
            and not _is_jp_helper_file(p)
        )
        quota_paused = False
        for src in candidates:
            out_path = default_output_path(src, outbox_dir=outbox_dir)
            try:
                res = translate_file(src, out_path, **translate_kwargs)
                dst = done_dir / src.name
                shutil.move(str(src), str(dst))
                if res.paired_jp_path:
                    jp_src = Path(res.paired_jp_path)
                    if jp_src.exists() and jp_src.parent == inbox_dir:
                        shutil.move(str(jp_src), str(done_dir / jp_src.name))
                events.append({"status": "ok", "file": src.name, "result": res.to_dict()})
            except ClaudeQuotaLimitError as exc:
                events.append({"status": "quota_paused", "file": src.name, "error": str(exc)})
                quota_paused = True
                break
            except Exception as exc:
                shutil.move(str(src), str(failed_dir / src.name))
                (failed_dir / f"{src.name}.error.txt").write_text(str(exc), encoding="utf-8")
                events.append({"status": "failed", "file": src.name, "error": str(exc)})

        if once or (quota_paused and once):
            break
        time.sleep(max(interval, 0.2))
    return events
