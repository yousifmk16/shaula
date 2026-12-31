"""Adaptive Translator Memory: learns directly from human edits and glossary updates.

Diffs a machine Arabic draft against a human-edited Arabic paragraph using
`difflib.SequenceMatcher`, then appends:
- high-signal phrase replacements to `project_dir/error_traps.yaml`
- optional EN→AR exemplar pairs to `project_dir/style_memory.yaml`
- locked terminology additions to `project_dir/glossary.yaml`
"""

from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import Path
from typing import Any

import yaml

from shoula.models import GlossaryEntry, GlossaryStore

_STOP_WORDS_EN: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "were", "was",
        "are", "but", "not", "you", "your", "she", "her", "his", "him",
        "they", "their", "them", "had", "has", "have", "into", "over",
        "out", "off", "all", "just", "only", "until", "while", "what",
        "when", "where", "which", "who", "whom", "been", "being",
    }
)
_EN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'-]{2,}")
_AR_EDGE_PUNCT = " \t\r\n.,!?;:،؛؟«»\"'()[]"


def _extract_en_triggers(en_context: str, max_triggers: int = 4) -> list[str]:
    if not en_context.strip():
        return []
    seen: set[str] = set()
    triggers: list[str] = []
    for match in _EN_WORD_RE.findall(en_context):
        tok = match.lower()
        if tok in _STOP_WORDS_EN or tok in seen:
            continue
        seen.add(tok)
        triggers.append(tok)
        if len(triggers) >= max_triggers:
            break
    return triggers


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:8]
    return f"{prefix}_{digest}"


def _extract_word_diffs(before_ar: str, after_ar: str) -> list[tuple[str, str]]:
    """Extract compact non-empty `(before_span, after_span)` token replacements."""
    before_tokens = before_ar.split()
    after_tokens = after_ar.split()
    matcher = difflib.SequenceMatcher(a=before_tokens, b=after_tokens, autojunk=False)
    diffs: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        old_span = " ".join(before_tokens[i1:i2]).strip(_AR_EDGE_PUNCT)
        new_span = " ".join(after_tokens[j1:j2]).strip(_AR_EDGE_PUNCT)
        if not old_span or not new_span or old_span == new_span:
            continue
        # Skip huge full-paragraph rewrites as atomic traps (exemplar captures those)
        if (i2 - i1) > 10 or (j2 - j1) > 10:
            continue
        diffs.append((old_span, new_span))
    return diffs


def record_human_edit(
    project_dir: Path,
    before_ar: str,
    after_ar: str,
    *,
    en_context: str = "",
    category: str = "human_edit",
) -> dict[str, Any]:
    """Learn error traps and optional style exemplars from a single human edit."""
    before_clean = re.sub(r"\s+", " ", before_ar).strip()
    after_clean = re.sub(r"\s+", " ", after_ar).strip()
    traps_path = project_dir / "error_traps.yaml"
    style_path = project_dir / "style_memory.yaml"

    if not before_clean or not after_clean or before_clean == after_clean:
        return {
            "traps_added": 0,
            "exemplars_added": 0,
            "diffs": [],
            "traps_path": str(traps_path),
            "style_path": str(style_path),
        }

    project_dir.mkdir(parents=True, exist_ok=True)
    diffs = _extract_word_diffs(before_clean, after_clean)
    triggers = _extract_en_triggers(en_context)

    traps_added = 0
    if diffs:
        existing_traps: list[dict[str, Any]] = []
        if traps_path.exists():
            raw = yaml.safe_load(traps_path.read_text(encoding="utf-8")) or {}
            existing_traps = list(raw.get("traps") or [])
        seen_ids = {str(t.get("id", "")).strip() for t in existing_traps if isinstance(t, dict)}
        seen_bad = {str(t.get("bad_ar", "")).strip() for t in existing_traps if isinstance(t, dict)}

        for old_span, new_span in diffs:
            if old_span in seen_bad:
                continue
            tid = _stable_id("human", old_span, new_span)
            if tid in seen_ids:
                continue
            existing_traps.append(
                {
                    "id": tid,
                    "category": category,
                    "triggers": triggers,
                    "bad_ar": old_span,
                    "better_ar": new_span,
                    "rule": "Learned from human translator edit",
                }
            )
            seen_ids.add(tid)
            seen_bad.add(old_span)
            traps_added += 1

        if traps_added > 0 or not traps_path.exists():
            traps_path.write_text(
                yaml.safe_dump({"traps": existing_traps}, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )

    exemplars_added = 0
    if en_context.strip() and len(after_clean) <= 600:
        existing_ex: list[dict[str, Any]] = []
        if style_path.exists():
            raw_s = yaml.safe_load(style_path.read_text(encoding="utf-8")) or {}
            existing_ex = list(raw_s.get("exemplars") or [])
        seen_ar = {str(e.get("ar", "")).strip() for e in existing_ex if isinstance(e, dict)}
        if after_clean not in seen_ar:
            existing_ex.append(
                {
                    "id": _stable_id("hx", en_context[:80], after_clean[:80]),
                    "motif": category,
                    "tags": triggers[:4],
                    "en": re.sub(r"\s+", " ", en_context).strip()[:400],
                    "ar": after_clean,
                }
            )
            style_path.write_text(
                yaml.safe_dump({"exemplars": existing_ex}, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            exemplars_added = 1

    return {
        "traps_added": traps_added,
        "exemplars_added": exemplars_added,
        "diffs": [{"before": old_s, "after": new_s} for old_s, new_s in diffs],
        "traps_path": str(traps_path),
        "style_path": str(style_path),
    }


def add_glossary_term_interactive(
    project_dir: Path,
    en_term: str,
    ar_term: str,
    *,
    jp_term: str = "",
    category: str = "term",
    note: str = "",
) -> dict[str, Any]:
    """Add or update a locked glossary term directly inside `project_dir/glossary.yaml`."""
    en_clean = en_term.strip()
    ar_clean = ar_term.strip()
    if not en_clean or not ar_clean:
        raise ValueError("Both English and Arabic terms are required.")

    project_dir.mkdir(parents=True, exist_ok=True)
    glossary_path = project_dir / "glossary.yaml"
    if glossary_path.exists():
        raw = yaml.safe_load(glossary_path.read_text(encoding="utf-8")) or {}
        store = GlossaryStore.model_validate(raw)
    else:
        store = GlossaryStore()

    action = "added"
    low_en = en_clean.lower()
    updated = False
    for entry in store.entries:
        if entry.en.strip().lower() == low_en:
            entry.ar = ar_clean
            entry.status = "approved"
            if jp_term.strip():
                entry.jp = jp_term.strip()
            if category.strip():
                entry.category = category.strip()
            if note.strip():
                entry.notes = note.strip()
            action = "updated"
            updated = True
            break

    if not updated:
        store.entries.append(
            GlossaryEntry(
                en=en_clean,
                ar=ar_clean,
                jp=jp_term.strip(),
                category=category.strip() or "general",
                status="approved",
                notes=note.strip(),
            )
        )

    glossary_path.write_text(
        yaml.safe_dump(
            store.model_dump(mode="json"),
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return {
        "action": action,
        "en": en_clean,
        "ar": ar_clean,
        "total_terms": len(store.entries),
        "glossary_path": str(glossary_path),
    }
