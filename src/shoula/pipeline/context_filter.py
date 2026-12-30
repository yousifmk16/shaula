"""Dynamic context-aware glossary and character filter for chunk prompts."""

from __future__ import annotations

import re

from shoula.models import CharacterStore, GlossaryStore, SceneBrief
from shoula.style.linter import _GENERIC_EN_NAME_WORDS


def _contains_en_term(en_lower: str, term: str) -> bool:
    """Match an English term/name using strict word boundaries to avoid substring leaks."""
    t = term.strip().lower()
    if not t:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", en_lower))


def filter_context_for_chunk(
    chunk_en: str,
    chunk_jp: str,
    relevant_scenes: list[SceneBrief],
    glossary: GlossaryStore,
    characters: CharacterStore,
) -> tuple[GlossaryStore, CharacterStore]:
    """Select only glossary terms and characters relevant to the current chunk.

    Prevents prompt bloat as long novels accumulate hundreds of terms and
    character profiles, while guaranteeing active-scene characters and matched
    glossary entries are always injected.
    """
    en_lower = chunk_en.lower()
    active_names = {
        name.strip().lower()
        for scene in relevant_scenes
        for name in scene.active_characters
        if name.strip()
    }

    approved_terms = [e for e in glossary.entries if e.status == "approved"]
    matched_terms = []
    for entry in approved_terms:
        hit_en = bool(entry.en and _contains_en_term(en_lower, entry.en))
        hit_jp = bool(entry.jp and chunk_jp and entry.jp in chunk_jp)
        is_core = entry.category.lower() == "core"
        if hit_en or hit_jp or is_core:
            matched_terms.append(entry)

    # Safety fallback for small glossaries when few direct matches appear
    if len(matched_terms) < 5 and len(approved_terms) <= 25:
        seen = {e.en.lower() for e in matched_terms}
        for entry in approved_terms:
            if entry.en.lower() not in seen:
                matched_terms.append(entry)
                seen.add(entry.en.lower())
            if len(matched_terms) >= 8:
                break

    approved_chars = [c for c in characters.characters if c.status == "approved"]
    matched_chars = []
    for char in approved_chars:
        en_clean = re.sub(r"\(.*?\)", "", char.name_en).strip().lower()
        in_scene = en_clean in active_names or any(
            part in active_names for part in en_clean.split() if len(part) >= 3
        )
        parts = [p for p in re.findall(r"[a-z][a-z'-]*", en_clean) if len(p) >= 3]
        proper_parts = [p for p in parts if p not in _GENERIC_EN_NAME_WORDS]
        if proper_parts:
            hit_en = _contains_en_term(en_lower, en_clean) or any(
                _contains_en_term(en_lower, p) for p in proper_parts
            )
        else:
            hit_en = bool(en_clean) and _contains_en_term(en_lower, en_clean)
        jp_clean = re.sub(r"（.*?）", "", char.name_jp).strip() if char.name_jp else ""
        hit_jp = bool(jp_clean and chunk_jp and jp_clean in chunk_jp)
        if in_scene or hit_en or hit_jp:
            matched_chars.append(char)

    # Keep all approved characters if nothing matched and the roster is small
    if not matched_chars and len(approved_chars) <= 20:
        matched_chars = approved_chars

    return (
        GlossaryStore(entries=matched_terms),
        CharacterStore(characters=matched_chars),
    )
