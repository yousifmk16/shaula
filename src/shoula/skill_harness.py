"""Minimal AMS-inspired deterministic skill harness for Shoula (`prepare` → `check` → `finish`).

Designed around strict rule minimalism: only high-precision structural and semantic
guards live here. Stylistic rules enter SKILL.md only after winning a controlled blind ablation.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from shoula.engines.balagha import extract_balagha_anchors
from shoula.engines.emotion_cadence import chunk_by_scene_beats
from shoula.engines.error_trap_memory import retrieve_error_traps
from shoula.formats import (
    PROTECTED_TOKEN_RE,
    ParsedScript,
    check_placeholder_parity,
    format_guidance_note,
    parse_script,
    reassemble_script,
)
from shoula.llm.base import LLMProvider, extract_json_object
from shoula.models import LLMMessage, ProjectConfig
from shoula.pipeline.align import align_jp_for_en_range
from shoula.pipeline.context_filter import filter_context_for_chunk
from shoula.pipeline.engine import TranslationPipeline, split_paragraphs
from shoula.style.linter import check_glossary_adherence, lint_arabic_text
from shoula.style.morpho_syntax import check_morpho_syntax
from shoula.style.typography import normalize_arabic_typography
from shoula.style.voice_audit import check_gender_agreement

_ROW_RE = re.compile(r"^(P\d{3,})\s*\|\s*(.*)$")
_PROTECTED_RE = PROTECTED_TOKEN_RE
_JP_SCRIPT_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF]+")
_LATIN_WORD_RE = re.compile(r"\b[A-Za-z]{4,}\b")
_COLLOQUIAL_SLANG_RE = re.compile(
    r"(?<!\w)(?:خلّونا|خلونا|ما\s+راح|سوّينا|سوينا|هالشي|إيش|ليش|عشان|علشان|كده|برضو)(?!\w)"
)
_FAN_TL_SPEAKER_RE = re.compile(r"^[A-Za-z0-9?.\s'-]{2,25}:\s*[“\"«]")
_AR_STRAY_SPEAKER_PREFIX_RE = re.compile(r"^([\u0621-\u064A\u064B-\u0652\s]{2,24}):\s*«")
_AR_DIACRITICS_RE = re.compile(r"[\u064B-\u0652\u0670\u0640]")
_AR_DIALOGUE_LEAD_VERBS: frozenset[str] = frozenset(
    {
        "قال", "قالت", "أجاب", "أجابت", "سأل", "سألت", "همس", "همست",
        "تمتم", "تمتمت", "صرخ", "صرخت", "هتف", "هتفت", "رد", "ردت",
        "أردف", "أردفت", "أضاف", "أضافت", "تابع", "تابعت", "صاح", "صاحت",
        "علق", "علقت", "نادى", "نادت", "غمغم", "غمغمت", "يهمس", "تهمس",
        "يقول", "تقول", "قاطع", "قاطعت", "استدرك", "استدركت", "ابتسم", "ابتسمت",
        "ضحك", "ضحكت", "تنهد", "تنهدت", "أكمل", "أكملت", "واصل", "واصلت",
        "تحدث", "تحدثت", "نطق", "نطقت", "أوضح", "أوضحت", "حذر", "حذرت",
    }
)


def _has_fan_tl_speaker_prefixes(units: list[str]) -> bool:
    """Return True when source units use fan-TL screenplay prefixes like `Subaru: \"...\"`."""
    if not units:
        return False
    prefixed = sum(1 for u in units if _FAN_TL_SPEAKER_RE.match(u.strip()))
    return prefixed >= 2 or (prefixed / max(len(units), 1)) >= 0.15


def _is_stray_arabic_speaker_prefix(ar_line: str) -> bool:
    """Return True ONLY for bare screenplay prefixes (`سوبارو: «...»`), NOT novel beats (`قالت رام: «...»`)."""
    m = _AR_STRAY_SPEAKER_PREFIX_RE.match(ar_line.strip())
    if not m:
        return False
    prefix = _AR_DIACRITICS_RE.sub("", m.group(1)).strip()
    words = prefix.split()
    if not words or len(words) > 3:
        return False
    first = words[0]
    if first in _AR_DIALOGUE_LEAD_VERBS:
        return False
    return not (first[:1] in ("و", "ف") and first[1:] in _AR_DIALOGUE_LEAD_VERBS)


def _build_style_policy_lines(
    config: ProjectConfig,
    units: list[str],
    detected_fmt: str,
    *,
    is_jp_novel: bool = True,
) -> list[str]:
    """Emit crisp project honorific & novel-dialogue-format lines for `context.md`."""
    lines: list[str] = []
    if is_jp_novel and config.honorifics_policy == "localize":
        lines.append(
            "- Honorifics (localize): adapt Japanese suffixes naturally into Arabic "
            "(-san → السيد/يا, -sama → مولاتي/سيدي, -chan → عزيزتي NOT الصغيرة, -bro/兄ィ → أخي) "
            "with ZERO raw hyphenated suffixes like «ناتسوكي-سان»."
        )
    if detected_fmt == "novel" and _has_fan_tl_speaker_prefixes(units):
        lines.append(
            "- Novel dialogue style: write authentic Arabic novel prose with «...» WITHOUT "
            "screenplay `الاسم:` prefixes (drop the prefix when the speaker is clear from context, "
            "or weave a brief natural Arabic beat like «قال أوتو: «...»» on speaker shifts)."
        )
    return lines


def extract_batch_terms(
    batch_en: str,
    batch_ar: str,
    existing_terms: dict[str, str],
    brief_provider: LLMProvider,
) -> dict[str, str]:
    """Extract up to 8 newly introduced proper nouns/world terms for cross-batch consistency."""
    known = ", ".join(list(existing_terms.keys())[:30]) or "(none)"
    prompt = (
        "Extract AT MOST 8 newly introduced proper nouns, character names, places, or world terms "
        "from this English-Arabic batch pair that are NOT already in Known Terms.\n"
        f"Known Terms: {known}\n"
        'Return ONLY raw JSON: {"terms": {"English Term": "Arabic Equivalent"}}\n'
        f"\n[ENGLISH]\n{batch_en[:2800]}\n\n[ARABIC]\n{batch_ar[:3200]}"
    )
    try:
        resp = brief_provider.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
        data = extract_json_object(resp.content)
        raw_terms = data.get("terms") or {}
    except Exception:
        return dict(existing_terms)

    merged = dict(existing_terms)
    if isinstance(raw_terms, dict):
        for k, v in raw_terms.items():
            en_k = str(k).strip()
            ar_v = str(v).strip()
            if en_k and ar_v and en_k not in merged and len(merged) < 30:
                merged[en_k] = ar_v
    return merged


def generate_literary_brief(
    en_text: str,
    jp_text: str,
    context_md: str,
    brief_provider: LLMProvider,
) -> str:
    """Produce a concise Pass 1 literary trap brief (< 1,350 chars, NO full translation)."""
    jp_block = f"\n\n[JAPANESE SOURCE]\n{jp_text[:5500]}" if jp_text.strip() else ""
    prompt = (
        "You are a senior Arabic literary translation director preparing a compact Pass 1 brief "
        "for a literary translator (do NOT translate the full passage).\n"
        "Output AT MOST 8 concise bullet points (under 1,350 characters total) flagging ONLY concrete "
        "traps actually present in this excerpt:\n"
        "1. Grammatical gender / species-title agreement traps (e.g., female characters/creatures).\n"
        "2. Non-literal English/JP idioms or morphological pitfalls, with brief Literary Arabic equivalents.\n"
        "3. Character voice & register cues inside cohesive Literary MSA (adapt verbal tics idiomatically; NO regional slang).\n"
        "4. Subtle English-syntax calque warnings present in the source phrasing.\n"
        "5. Distinct character voice & flow: keep casual/blunt speakers brisk in Literary MSA "
        "(avoid bookish/medieval clichés like فلم يُتَح لي، أصبتَ كبد الحقيقة، أتجاذب أطراف الحديث), "
        "vary English tag questions instead of repeating «أليس كذلك؟», and avoid repeating the same noun 3× in one sentence.\n"
        "Never suggest banned ‘Aranjiyyah calques (e.g., حرفيًا، كان يُفترض أن، أخذ على محمل الجد، بحق السماء/الجحيم) in your Arabic examples.\n"
        f"\n[CONTEXT]\n{context_md[:1500]}\n\n[ENGLISH SOURCE]\n{en_text[:9000]}{jp_block}"
    )
    resp = brief_provider.complete([LLMMessage(role="user", content=prompt)])
    brief_lines = [ln.rstrip() for ln in resp.content.strip().splitlines() if ln.strip()]
    chosen: list[str] = []
    cur = 0
    for ln in brief_lines:
        extra = len(ln) + (1 if chosen else 0)
        if chosen and cur + extra > 1350:
            break
        if not chosen and len(ln) > 1350:
            cut = ln[:1350].rsplit(" ", 1)[0].rstrip("،؛:,(")
            chosen.append(cut if cut else ln[:1350])
            break
        chosen.append(ln)
        cur += extra
    return "\n".join(chosen).strip()


def diagnose_scene_defects(
    input_txt: str,
    rows: dict[str, str],
    context_md: str,
    critic_provider: LLMProvider,
) -> str:
    """Read the full scene and return <= 6 objective defect bullets, or exact `CLEAN`."""
    ar_lines = "\n".join(f"{pid} | {rows[pid]}" for pid in rows if rows[pid].strip())
    prompt = (
        "You are a strict senior Arabic literary editor reviewing a COMPLETE translated scene.\n"
        "Output AT MOST 6 crisp, objective defect bullet points naming the paragraph ID (`P00X`) for each concrete error ONLY:\n"
        "- Arabic morphology/derivation mistakes (e.g., `فكّه المندوب`, `إصبع عجولة`)\n"
        "- Verb/number/gender agreement slips (e.g., singular verb for dual/compound antecedent, wrong pronoun gender)\n"
        "- Classical syntax errors (e.g., `لولا... لربما`, `أيضًا`/`كذلك` after negation)\n"
        "- Transitive/preposition errors (e.g., `نادى اسمها` → `نادى باسمها`)\n"
        "- Blatant ‘Aranjiyyah/bureaucratic calques (e.g., `تشكيل الكلمات`, `إنجاز أي شيء`, `تكمن مواطن`, `يمكن أن ينتظر`, `ترك انطباع`)\n"
        "- Omitted meaning or modal (e.g., dropped obligation like 'had to')\n"
        "If there are NO concrete objective defects, output ONLY the single word: CLEAN\n"
        "Do NOT rewrite the scene and do NOT list subjective stylistic preferences.\n"
        f"\n[CONTEXT]\n{context_md[:1800]}\n\n[SOURCE]\n{input_txt[:4500]}\n\n[ARABIC SCENE]\n{ar_lines[:5500]}"
    )
    resp = critic_provider.complete([LLMMessage(role="user", content=prompt)])
    return resp.content.strip()


def polish_scene_with_notes(
    input_txt: str,
    rows: dict[str, str],
    expected_ids: list[str],
    context_md: str,
    defect_notes: str,
    skill_text: str,
    writer_provider: LLMProvider,
) -> dict[str, str]:
    """Revise the full scene cohesively to fix listed objective defects while keeping 1:1 IDs."""
    ar_lines = "\n".join(
        f"{pid} | {rows.get(pid, '')}" for pid in expected_ids if rows.get(pid, "").strip()
    )
    user_prompt = (
        "Revise the indexed Arabic scene below to fix ONLY the objective defects listed in the editor notes.\n"
        "Keep every clean paragraph verbatim, preserve whole-scene literary rhythm and character voice contrast, "
        "and return ALL paragraph IDs in exact order as `P001 | Arabic` lines with no commentary.\n\n"
        f"[EDITOR NOTES]\n{defect_notes}\n\n"
        f"[SOURCE]\n{input_txt}\n\n"
        f"[ARABIC DRAFT]\n{ar_lines}"
    )
    resp = writer_provider.complete(
        [
            LLMMessage(role="system", content=f"{skill_text}\n\n{context_md}"),
            LLMMessage(role="user", content=user_prompt),
        ]
    )
    parsed = _parse_rows_text(resp.content)
    merged: dict[str, str] = {}
    for pid in expected_ids:
        cand = parsed.get(pid, "").strip()
        merged[pid] = cand if cand else rows.get(pid, "")
    return merged


def row_hash(text: str) -> str:
    """Return a stable 6-char SHA-256 fingerprint for a paragraph string."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:6]


def critic_flag_paragraphs(
    input_txt: str,
    rows: dict[str, str],
    context_md: str,
    critic_provider: LLMProvider,
    *,
    max_flags: int = 4,
) -> list[dict[str, str]]:
    """Ask a critic model to flag <= max_flags paragraph IDs with objective critical/major defects only."""
    ar_lines = "\n".join(f"{pid} | {rows[pid]}" for pid in rows if rows[pid].strip())
    prompt = (
        "You are a surgical Arabic literary translation QA critic.\n"
        f"Compare the indexed source and Arabic draft and flag AT MOST {max_flags} paragraph IDs "
        "that contain OBJECTIVE critical or major defects ONLY:\n"
        "- (a) grammatical gender or morphology error (e.g., wrong participle or masc/fem clash)\n"
        "- (b) mistranslated idiom, wrong referent, or factual omission\n"
        "- (c) blatant ‘Aranjiyyah calque (e.g., كان يُفترض أن، أخذ على محمل الجد، بحق السماء، حتى لو...فـ)\n"
        "- (d) jarring colloquial slang leak in Literary MSA\n"
        'Return {"flags": []} if all paragraphs are clean. NEVER flag stylistic preferences.\n'
        'Return ONLY raw JSON: {"flags": [{"id": "P001", "code": "critic-major", "detail": "..."}]}'
        f"\n\n[CONTEXT]\n{context_md[:1800]}\n\n[SOURCE]\n{input_txt[:4200]}\n\n[ARABIC DRAFT]\n{ar_lines[:4800]}"
    )
    resp = critic_provider.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
    data = extract_json_object(resp.content)
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in list(data.get("flags") or []):
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id", "")).strip()
        if pid not in rows or pid in seen:
            continue
        seen.add(pid)
        detail = str(item.get("detail", "")).strip() or "Objective major defect flagged by critic."
        out.append(
            {
                "id": pid,
                "token": f"{pid}@{row_hash(rows[pid])}",
                "code": str(item.get("code", "critic-major")).strip() or "critic-major",
                "detail": detail,
            }
        )
        if len(out) >= max_flags:
            break
    return out


def prepare_skill_workspace(
    pipeline: TranslationPipeline,
    chapter_id: str,
    workdir: Path,
    *,
    max_paragraphs: int | None = None,
    batch_size: int = 120,
    brief_provider: LLMProvider | None = None,
    script_format: str = "auto",
) -> dict[str, Any]:
    """Prepare compact `context.md`, indexed `input.txt`, and `meta.json` for skill-driven translation."""
    source_en, source_jp = pipeline._load_sources(chapter_id)
    glossary = pipeline.load_glossary()
    characters = pipeline.load_characters()

    parsed_en = parse_script(source_en, fmt=script_format) if source_en.strip() else None
    en_paras = parsed_en.units if parsed_en else []
    jp_paras = split_paragraphs(source_jp) if source_jp.strip() else []
    detected_fmt = parsed_en.format if parsed_en else "novel"

    if en_paras:
        selected_en = en_paras[:max_paragraphs] if max_paragraphs else en_paras
        if jp_paras and detected_fmt == "novel":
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
    ctx_lines = [f"# Shoula Context — {chapter_id}", ""]
    fmt_note = format_guidance_note(detected_fmt)
    policy_lines = _build_style_policy_lines(
        pipeline.load_config(), list(primary), detected_fmt
    )
    if fmt_note or policy_lines:
        ctx_lines.append("## Format & Style Policy")
        if fmt_note:
            ctx_lines.append(f"- {fmt_note}")
        ctx_lines.extend(policy_lines)
        ctx_lines.append("")
    if f_chars.characters:
        ctx_lines.append("## Characters")
        for c in f_chars.characters:
            voice = f" — {c.voice_notes}" if c.voice_notes else ""
            ctx_lines.append(f"- {c.name_en} → **{c.name_ar}** ({c.gender}){voice}")
            if c.address_map:
                addr_str = "; ".join(f"{k}: {v}" for k, v in list(c.address_map.items())[:6])
                ctx_lines.append(f"  - Address map: {addr_str}")
        ctx_lines.append("")
    if f_glossary.entries:
        ctx_lines.append("## Glossary")
        for e in f_glossary.entries:
            jp_part = f" | {e.jp}" if e.jp else ""
            ctx_lines.append(f"- {e.en}{jp_part} → **{e.ar}**")
        ctx_lines.append("")
    context_md = "\n".join(ctx_lines).strip() + "\n"
    if brief_provider is not None:
        brief = generate_literary_brief(slice_en, slice_jp, context_md, brief_provider)
        (workdir / "brief.md").write_text(brief + "\n", encoding="utf-8")
        context_md = context_md.rstrip() + f"\n\n## Pre-Translation Literary Brief\n{brief}\n"
        balagha = extract_balagha_anchors(slice_en, slice_jp, brief_provider, mode="minimal")
        if balagha:
            (workdir / "balagha.md").write_text(balagha + "\n", encoding="utf-8")
            context_md = context_md.rstrip() + f"\n\n## Balagha & Figurative Anchors\n{balagha}\n"
    traps = retrieve_error_traps(slice_en, project_dir=pipeline.project_dir, mode="targeted")
    if traps:
        (workdir / "error_traps.md").write_text(traps + "\n", encoding="utf-8")
        context_md = context_md.rstrip() + f"\n\n## Known Error Traps (Avoid)\n{traps}\n"
    (workdir / "context.md").write_text(context_md, encoding="utf-8")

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
        "script_format": detected_fmt,
        "total_paragraphs": len(expected_ids),
        "expected_ids": expected_ids,
        "source_units": list(primary),
        "skeleton": parsed_en.skeleton if (parsed_en and detected_fmt != "novel" and not max_paragraphs) else {},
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
        if not line or line.startswith("```"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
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
    strict_style_guards: bool = False,
) -> dict[str, Any]:
    """Run minimal, high-precision deterministic guards on indexed `batch_*.txt` rows."""
    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    expected_ids: list[str] = list(meta["expected_ids"])
    expected_set = set(expected_ids)
    source_units: list[str] = list(meta.get("source_units") or [])
    src_by_id = {
        pid: source_units[i] for i, pid in enumerate(expected_ids) if i < len(source_units)
    }
    kept = set(keep_tokens)

    rows = parse_batch_files(workdir)
    patched = apply_ndjson_patch(rows, patch_path)

    glossary = pipeline.load_glossary()
    characters = pipeline.load_characters()
    flags: list[dict[str, str]] = []
    check_stray_speaker = (
        strict_style_guards
        and meta.get("script_format", "novel") == "novel"
        and _has_fan_tl_speaker_prefixes(source_units)
    )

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
        if pid in src_by_id:
            missing_toks, extra_toks = check_placeholder_parity(src_by_id[pid], ar)
            if missing_toks or extra_toks:
                parts = []
                if missing_toks:
                    parts.append(f"missing {', '.join(missing_toks[:4])}")
                if extra_toks:
                    parts.append(f"extra {', '.join(extra_toks[:4])}")
                flags.append(
                    {
                        "id": pid,
                        "token": tok,
                        "code": "placeholder-mismatch",
                        "detail": "; ".join(parts),
                    }
                )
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
        if strict_style_guards:
            lint_res = lint_arabic_text(ar)
            for f in lint_res.findings:
                if f.severity == "high":
                    flags.append(
                        {
                            "id": pid,
                            "token": tok,
                            "code": "aranjiyyah-high",
                            "detail": f"«{f.matched_text}» — {f.suggestion}",
                        }
                    )
            slang_hits = sorted(set(_COLLOQUIAL_SLANG_RE.findall(cleaned)))
            if slang_hits:
                flags.append(
                    {
                        "id": pid,
                        "token": tok,
                        "code": "colloquial-slang",
                        "detail": f"Regional slang in MSA prose: {', '.join(slang_hits[:3])}",
                    }
                )
            if check_stray_speaker and _is_stray_arabic_speaker_prefix(ar):
                flags.append(
                    {
                        "id": pid,
                        "token": tok,
                        "code": "stray-speaker-prefix",
                        "detail": "Leftover screenplay speaker prefix in novel prose; weave naturally or drop when clear.",
                    }
                )
            for ms in check_morpho_syntax(ar):
                flags.append(
                    {
                        "id": pid,
                        "token": tok,
                        "code": f"morpho-{ms['id']}",
                        "detail": f"«{ms['matched']}» — {ms['suggestion']}",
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
    strict_style_guards: bool = False,
) -> dict[str, Any]:
    """Assemble verified `P001..PNNN` paragraphs into normalized Arabic Markdown."""
    report = check_skill_workspace(
        pipeline,
        workdir,
        patch_path=patch_path,
        keep_tokens=keep_tokens,
        strict_style_guards=strict_style_guards,
    )
    if not report["ok"] and not allow_flags:
        return {**report, "written": False, "output": str(out_path)}

    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    rows = parse_batch_files(workdir)
    apply_ndjson_patch(rows, patch_path)

    fmt = meta.get("script_format", "novel")
    skeleton = meta.get("skeleton") or {}
    if fmt != "novel" and skeleton:
        parsed = ParsedScript(
            format=fmt,
            units=list(meta.get("source_units") or []),
            skeleton=skeleton,
        )
        assembled = reassemble_script(parsed, rows, meta["expected_ids"])
    else:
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


def _parse_rows_text(text: str) -> dict[str, str]:
    rows: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = _ROW_RE.match(line)
        if m:
            rows[m.group(1)] = m.group(2).strip()
    return rows


def run_skill_chapter(
    pipeline: TranslationPipeline,
    chapter_id: str,
    workdir: Path,
    out_path: Path,
    *,
    skill_path: Path = Path(".agents/skills/shoula-translate/SKILL.md"),
    writer_provider: LLMProvider,
    brief_provider: LLMProvider | None = None,
    batch_size: int = 60,
    script_format: str = "auto",
) -> dict[str, Any]:
    """Run the proven champion skill stack across a full chapter in resumable batches."""
    prepare_skill_workspace(
        pipeline,
        chapter_id,
        workdir,
        batch_size=batch_size,
        script_format=script_format,
    )
    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    expected_ids: list[str] = list(meta["expected_ids"])
    source_units: list[str] = list(meta.get("source_units") or [])
    detected_fmt = meta.get("script_format", "novel")
    source_jp_full = str(meta.get("source_jp") or "")
    jp_all = split_paragraphs(source_jp_full) if source_jp_full.strip() else []
    input_lines = (workdir / "input.txt").read_text(encoding="utf-8").splitlines()
    input_by_id = {
        ln.split("|", 1)[0].strip(): ln for ln in input_lines if "|" in ln
    }
    skill_text = skill_path.read_text(encoding="utf-8") if skill_path.exists() else ""
    glossary = pipeline.load_glossary()
    characters = pipeline.load_characters()
    config = pipeline.load_config()

    terms_path = workdir / "running_terms.json"
    running_terms: dict[str, str] = (
        json.loads(terms_path.read_text(encoding="utf-8")) if terms_path.exists() else {}
    )
    prev_tail_ar: list[str] = []
    id_to_idx = {pid: i for i, pid in enumerate(expected_ids)}
    batches = chunk_by_scene_beats(
        expected_ids,
        source_units,
        target_size=max(batch_size, 1),
    )
    for b_idx, batch_ids in enumerate(batches, start=1):
        batch_file = workdir / f"batch_{b_idx:03d}.txt"
        start_i = id_to_idx[batch_ids[0]]
        end_i = min(len(source_units), id_to_idx[batch_ids[-1]] + 1)
        batch_en_units = source_units[start_i:end_i]
        batch_en = "\n\n".join(batch_en_units)
        if batch_file.exists():
            existing = _parse_rows_text(batch_file.read_text(encoding="utf-8"))
            if all(pid in existing and existing[pid].strip() for pid in batch_ids):
                tail = [existing[pid] for pid in batch_ids if pid in existing and existing[pid].strip()]
                prev_tail_ar = tail[-3:]
                continue

        batch_jp_units = (
            align_jp_for_en_range(source_units, jp_all, start_i, end_i)
            if (jp_all and detected_fmt == "novel" and source_units)
            else []
        )
        batch_jp = "\n\n".join(batch_jp_units)

        f_glossary, f_chars = filter_context_for_chunk(
            batch_en, batch_jp, [], glossary, characters
        )
        ctx_lines = [f"# Shoula Context — {chapter_id} (batch {b_idx}/{len(batches)})", ""]
        fmt_note = format_guidance_note(detected_fmt)
        policy_lines = _build_style_policy_lines(config, source_units, detected_fmt)
        if fmt_note or policy_lines:
            ctx_lines.append("## Format & Style Policy")
            if fmt_note:
                ctx_lines.append(f"- {fmt_note}")
            ctx_lines.extend(policy_lines)
            ctx_lines.append("")
        if running_terms:
            ctx_lines.append("## Chapter Consistency Lock (Prior Batches)")
            for en_t, ar_t in list(running_terms.items())[:30]:
                ctx_lines.append(f"- {en_t} → **{ar_t}**")
            ctx_lines.append("")
        if f_chars.characters:
            ctx_lines.append("## Characters")
            for c in f_chars.characters:
                voice = f" — {c.voice_notes}" if c.voice_notes else ""
                ctx_lines.append(f"- {c.name_en} → **{c.name_ar}** ({c.gender}){voice}")
                if c.address_map:
                    addr_str = "; ".join(f"{k}: {v}" for k, v in list(c.address_map.items())[:6])
                    ctx_lines.append(f"  - Address map: {addr_str}")
            ctx_lines.append("")
        if f_glossary.entries:
            ctx_lines.append("## Glossary")
            for e in f_glossary.entries:
                jp_part = f" | {e.jp}" if e.jp else ""
                ctx_lines.append(f"- {e.en}{jp_part} → **{e.ar}**")
            ctx_lines.append("")
        batch_ctx = "\n".join(ctx_lines).strip() + "\n"

        if brief_provider is not None:
            brief = generate_literary_brief(batch_en, batch_jp, batch_ctx, brief_provider)
            (workdir / f"brief_{b_idx:03d}.md").write_text(brief + "\n", encoding="utf-8")
            batch_ctx = batch_ctx.rstrip() + f"\n\n## Pre-Translation Literary Brief\n{brief}\n"
            balagha = extract_balagha_anchors(batch_en, batch_jp, brief_provider, mode="minimal")
            if balagha:
                (workdir / f"balagha_{b_idx:03d}.md").write_text(balagha + "\n", encoding="utf-8")
                batch_ctx = batch_ctx.rstrip() + f"\n\n## Balagha & Figurative Anchors\n{balagha}\n"
        traps = retrieve_error_traps(batch_en, project_dir=pipeline.project_dir, mode="targeted")
        if traps:
            (workdir / f"error_traps_{b_idx:03d}.md").write_text(traps + "\n", encoding="utf-8")
            batch_ctx = batch_ctx.rstrip() + f"\n\n## Known Error Traps (Avoid)\n{traps}\n"

        batch_input_lines = [input_by_id[pid] for pid in batch_ids if pid in input_by_id]
        tail_block = ""
        if prev_tail_ar:
            tail_joined = "\n".join(prev_tail_ar)
            tail_block = (
                "<previous_tail_do_not_translate>\n"
                f"{tail_joined}\n"
                "</previous_tail_do_not_translate>\n\n"
            )
        user_prompt = (
            f"{tail_block}"
            "Translate every indexed paragraph below into `P001 | Arabic` lines "
            "(exact IDs in exact order, one line per ID, no commentary, "
            "do NOT re-translate `<previous_tail_do_not_translate>`):\n\n"
            + "\n".join(batch_input_lines)
        )
        resp = writer_provider.complete(
            [
                LLMMessage(role="system", content=f"{skill_text}\n\n{batch_ctx}"),
                LLMMessage(role="user", content=user_prompt),
            ]
        )
        batch_file.write_text(resp.content.strip() + "\n", encoding="utf-8")
        parsed_rows = _parse_rows_text(resp.content)
        tail = [parsed_rows[pid] for pid in batch_ids if pid in parsed_rows and parsed_rows[pid].strip()]
        if tail:
            prev_tail_ar = tail[-3:]
        if brief_provider is not None and b_idx < len(batches):
            batch_ar = "\n".join(parsed_rows[pid] for pid in batch_ids if pid in parsed_rows)
            running_terms = extract_batch_terms(batch_en, batch_ar, running_terms, brief_provider)
            terms_path.write_text(
                json.dumps(running_terms, ensure_ascii=False, indent=2), encoding="utf-8"
            )

    chk = check_skill_workspace(pipeline, workdir, strict_style_guards=True)
    patch_file: Path | None = None
    if chk["flags"]:
        cur_rows = parse_batch_files(workdir)
        flagged = "\n".join(f"- {f['id']} [{f['code']}]: {f['detail']}" for f in chk["flags"])
        flagged_src = "\n".join(input_by_id.get(f["id"], f["id"]) for f in chk["flags"])
        flagged_ar = "\n".join(f"{f['id']} | {cur_rows.get(f['id'], '')}" for f in chk["flags"])
        full_ctx = (workdir / "context.md").read_text(encoding="utf-8")
        presp = writer_provider.complete(
            [
                LLMMessage(
                    role="user",
                    content=(
                        'Fix ONLY these flagged paragraph IDs. Return NDJSON lines: ["P001", "Arabic"] '
                        "with no commentary or fences.\n\n"
                        f"Flags:\n{flagged}\n\nSources:\n{flagged_src}\n\n"
                        f"Current Arabic Draft:\n{flagged_ar}\n\nContext:\n{full_ctx}"
                    ),
                )
            ]
        )
        patch_lines = [
            ln for ln in presp.content.splitlines() if ln.strip() and not ln.strip().startswith("```")
        ]
        patch_file = workdir / "fixes.ndjson"
        patch_file.write_text("\n".join(patch_lines).strip() + "\n", encoding="utf-8")

    fin = finish_skill_workspace(
        pipeline,
        workdir,
        out_path,
        patch_path=patch_file,
        allow_flags=True,
        strict_style_guards=True,
    )
    return {
        "out_path": str(out_path),
        "batches": len(batches),
        "total_expected": fin["total_expected"],
        "total_translated": fin["total_translated"],
        "patched": fin["patched"],
        "remaining_flags": len(fin["flags"]),
        "typography_fixes": fin["typography_fixes"],
        "glossary_warnings": fin["glossary_warnings"],
    }
