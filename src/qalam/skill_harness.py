"""Minimal AMS-inspired deterministic skill harness for Qalam (`prepare` → `check` → `finish`).

Designed around strict rule minimalism: only high-precision structural and semantic
guards live here. Stylistic rules enter SKILL.md only after winning a controlled blind ablation.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from qalam.pipeline.align import align_jp_for_en_range
from qalam.pipeline.context_filter import filter_context_for_chunk
from qalam.pipeline.engine import TranslationPipeline, split_paragraphs
from qalam.style.linter import check_glossary_adherence
from qalam.style.typography import normalize_arabic_typography
from qalam.style.voice_audit import check_gender_agreement

_ROW_RE = re.compile(r"^(P\d{3,})\s*\|\s*(.*)$")
_PROTECTED_RE = re.compile(r"(`[^`]+`|https?://\S+)")
_JP_SCRIPT_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF]+")
_LATIN_WORD_RE = re.compile(r"\b[A-Za-z]{4,}\b")


def row_hash(text: str) -> str:
    """Return a stable 6-char SHA-256 fingerprint for a paragraph string."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:6]


def prepare_skill_workspace(
    pipeline: TranslationPipeline,
    chapter_id: str,
    workdir: Path,
    *,
    max_paragraphs: int | None = None,
    batch_size: int = 120,
) -> dict[str, Any]:
    """Prepare compact `context.md`, indexed `input.txt`, and `meta.json` for skill-driven translation."""
    source_en, source_jp = pipeline._load_sources(chapter_id)
    glossary = pipeline.load_glossary()
    characters = pipeline.load_characters()

    en_paras = split_paragraphs(source_en) if source_en.strip() else []
    jp_paras = split_paragraphs(source_jp) if source_jp.strip() else []

    if en_paras:
        selected_en = en_paras[:max_paragraphs] if max_paragraphs else en_paras
        if jp_paras:
            selected_jp = align_jp_for_en_range(en_paras, jp_paras, 0, len(selected_en))
        else:
            selected_jp = []
        primary = selected_en
    else:
        selected_en = []
        selected_jp = jp_paras[:max_paragraphs] if max_paragraphs else jp_paras
        primary = selected_jp

    slice_en = "\n\n".join(selected_en)
    slice_jp = "\n\n".join(selected_jp)
    f_glossary, f_chars = filter_context_for_chunk(slice_en, slice_jp, [], glossary, characters)

    workdir.mkdir(parents=True, exist_ok=True)

    # Compact context.md (only terms/characters appearing in this slice)
    ctx_lines = [f"# Qalam Context — {chapter_id}", ""]
    if f_chars.characters:
        ctx_lines.append("## Characters")
        for c in f_chars.characters:
            voice = f" — {c.voice_notes}" if c.voice_notes else ""
            ctx_lines.append(f"- {c.name_en} → **{c.name_ar}** ({c.gender}){voice}")
        ctx_lines.append("")
    if f_glossary.entries:
        ctx_lines.append("## Glossary")
        for e in f_glossary.entries:
            jp_part = f" | {e.jp}" if e.jp else ""
            ctx_lines.append(f"- {e.en}{jp_part} → **{e.ar}**")
        ctx_lines.append("")
    (workdir / "context.md").write_text("\n".join(ctx_lines).strip() + "\n", encoding="utf-8")

    # Indexed input.txt: P001 | <source> (plus aligned JP reference when concise & matched)
    use_inline_jp = bool(selected_en and selected_jp and len(selected_jp) == len(selected_en))
    input_lines: list[str] = []
    expected_ids: list[str] = []
    for idx, text in enumerate(primary, start=1):
        pid = f"P{idx:03d}"
        expected_ids.append(pid)
        line = f"{pid} | {text.replace(chr(10), ' ')}"
        if use_inline_jp:
            jp_line = selected_jp[idx - 1].replace("\n", " ")
            if len(jp_line) <= 260:
                line += f" || JP: {jp_line}"
        input_lines.append(line)
    (workdir / "input.txt").write_text("\n".join(input_lines) + "\n", encoding="utf-8")

    meta = {
        "chapter_id": chapter_id,
        "total_paragraphs": len(expected_ids),
        "expected_ids": expected_ids,
        "batch_size": batch_size,
        "source_en": slice_en,
        "source_jp": slice_jp,
    }
    (workdir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    batches = (len(expected_ids) + batch_size - 1) // batch_size if expected_ids else 0
    return {
        "workdir": str(workdir),
        "total_paragraphs": len(expected_ids),
        "batches": batches,
        "glossary_count": len(f_glossary.entries),
        "character_count": len(f_chars.characters),
    }


def parse_batch_files(workdir: Path) -> dict[str, str]:
    """Parse all `batch_*.txt` files in `workdir` into an ordered `{ID: Arabic}` mapping."""
    rows: dict[str, str] = {}
    for path in sorted(workdir.glob("batch_*.txt")):
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            m = _ROW_RE.match(line)
            if m:
                rows[m.group(1)] = m.group(2).strip()
    return rows


def apply_ndjson_patch(rows: dict[str, str], patch_path: Path | None) -> int:
    """Apply surgical NDJSON line patches (`[\"P001\", \"Arabic\"]` or `{\"id\":..., \"text\":...}`)."""
    if not patch_path or not patch_path.exists():
        return 0
    applied = 0
    for raw_line in patch_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        obj = json.loads(line)
        if isinstance(obj, list) and len(obj) >= 2:
            pid, text = str(obj[0]).strip(), str(obj[1]).strip()
        elif isinstance(obj, dict) and "id" in obj and "text" in obj:
            pid, text = str(obj["id"]).strip(), str(obj["text"]).strip()
        else:
            continue
        rows[pid] = text
        applied += 1
    return applied


def check_skill_workspace(
    pipeline: TranslationPipeline,
    workdir: Path,
    *,
    patch_path: Path | None = None,
    keep_tokens: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Run minimal, high-precision deterministic guards on indexed `batch_*.txt` rows."""
    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    expected_ids: list[str] = list(meta["expected_ids"])
    expected_set = set(expected_ids)
    kept = set(keep_tokens)

    rows = parse_batch_files(workdir)
    patched = apply_ndjson_patch(rows, patch_path)

    glossary = pipeline.load_glossary()
    characters = pipeline.load_characters()
    flags: list[dict[str, str]] = []

    for pid in expected_ids:
        if pid not in rows or not rows[pid].strip():
            flags.append(
                {
                    "id": pid,
                    "token": f"{pid}@missing",
                    "code": "missing-id",
                    "detail": "Paragraph ID missing or empty.",
                }
            )
            continue

        ar = rows[pid]
        tok = f"{pid}@{row_hash(ar)}"
        if tok in kept:
            continue

        cleaned = _PROTECTED_RE.sub("", ar)
        jp_hits = _JP_SCRIPT_RE.findall(cleaned)
        if jp_hits:
            flags.append(
                {
                    "id": pid,
                    "token": tok,
                    "code": "script-leak",
                    "detail": f"Untranslated Japanese: {', '.join(sorted(set(jp_hits))[:3])}",
                }
            )
        lat_hits = _LATIN_WORD_RE.findall(cleaned)
        if lat_hits:
            flags.append(
                {
                    "id": pid,
                    "token": tok,
                    "code": "script-leak",
                    "detail": f"Untranslated Latin: {', '.join(sorted(set(lat_hits))[:3])}",
                }
            )
        if ar.count("«") != ar.count("»"):
            flags.append(
                {
                    "id": pid,
                    "token": tok,
                    "code": "unbalanced-quotes",
                    "detail": f"Unbalanced guillemets («={ar.count('«')}, »={ar.count('»')}).",
                }
            )
        for gm in check_gender_agreement(ar, characters):
            flags.append(
                {
                    "id": pid,
                    "token": tok,
                    "code": "gender-mismatch",
                    "detail": f"«{gm['verb']} {gm['character']}» (expected {gm['expected_gender']})",
                }
            )

    for pid in sorted(set(rows) - expected_set):
        flags.append(
            {
                "id": pid,
                "token": f"{pid}@extra",
                "code": "extra-id",
                "detail": "Unexpected paragraph ID not in input.txt.",
            }
        )

    joined_ar = "\n\n".join(rows[pid] for pid in expected_ids if pid in rows and rows[pid].strip())
    glossary_warnings = check_glossary_adherence(
        joined_ar, meta.get("source_en", ""), meta.get("source_jp", ""), glossary, characters
    )
    return {
        "ok": len(flags) == 0,
        "total_expected": len(expected_ids),
        "total_translated": sum(1 for pid in expected_ids if pid in rows and rows[pid].strip()),
        "patched": patched,
        "flags": flags,
        "glossary_warnings": glossary_warnings,
    }


def finish_skill_workspace(
    pipeline: TranslationPipeline,
    workdir: Path,
    out_path: Path,
    *,
    patch_path: Path | None = None,
    keep_tokens: tuple[str, ...] = (),
    allow_flags: bool = False,
) -> dict[str, Any]:
    """Assemble verified `P001..PNNN` paragraphs into normalized Arabic Markdown."""
    report = check_skill_workspace(
        pipeline, workdir, patch_path=patch_path, keep_tokens=keep_tokens
    )
    if not report["ok"] and not allow_flags:
        return {**report, "written": False, "output": str(out_path)}

    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    rows = parse_batch_files(workdir)
    apply_ndjson_patch(rows, patch_path)

    assembled = "\n\n".join(rows[pid] for pid in meta["expected_ids"] if pid in rows and rows[pid].strip())
    normalized, typo_fixes = normalize_arabic_typography(assembled.strip() + "\n")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(normalized, encoding="utf-8")
    return {
        **report,
        "written": True,
        "output": str(out_path),
        "typography_fixes": typo_fixes,
    }
