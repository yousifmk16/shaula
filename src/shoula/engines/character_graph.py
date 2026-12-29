"""Engine #6: Dynamic Character-State & Relationship Graph.

Tracks present characters' evolving physical/mental states (injury, amnesia,
panic, resolve) and directional relationship/address edges (`A → B [stance]: cue`)
across scenes so dialogue pronouns, honorifics, and emotional registers never drift.
"""

from __future__ import annotations

from typing import Any, Literal

from shoula.llm.base import LLMProvider, extract_json_object
from shoula.models import CharacterStore, LLMMessage

CharGraphMode = Literal["graph", "relations_only"]


def _merge_state(prev_state: dict[str, Any] | None, current: dict[str, Any]) -> dict[str, Any]:
    prev_present = {
        str(p.get("name", "")).strip(): p
        for p in ((prev_state or {}).get("present") or [])
        if isinstance(p, dict) and str(p.get("name", "")).strip()
    }
    for p in current.get("present") or []:
        if isinstance(p, dict) and str(p.get("name", "")).strip():
            prev_present[str(p["name"]).strip()] = p

    prev_edges = {
        (str(e.get("from", "")).strip(), str(e.get("to", "")).strip()): e
        for e in ((prev_state or {}).get("edges") or [])
        if isinstance(e, dict) and e.get("from") and e.get("to")
    }
    for e in current.get("edges") or []:
        if isinstance(e, dict) and e.get("from") and e.get("to"):
            prev_edges[(str(e["from"]).strip(), str(e["to"]).strip())] = e

    return {
        "present": list(prev_present.values()),
        "edges": list(prev_edges.values()),
    }


def extract_character_state_graph(
    en_text: str,
    jp_text: str,
    characters: CharacterStore,
    provider: LLMProvider,
    *,
    prev_state: dict[str, Any] | None = None,
    mode: CharGraphMode = "graph",
) -> tuple[str, dict[str, Any]]:
    """Extract a compact dynamic character-state & relationship graph as Markdown + state dict."""
    known_chars = ", ".join(
        f"{c.name_en} ({c.name_ar}, {c.gender})" for c in characters.characters[:18]
    ) or "(infer from scene)"
    prev_hint = ""
    if prev_state and (prev_state.get("present") or prev_state.get("edges")):
        prev_names = ", ".join(
            f"{p.get('name')}: {p.get('state')}"
            for p in (prev_state.get("present") or [])[:6]
            if isinstance(p, dict)
        )
        if prev_names:
            prev_hint = f"\n[PRIOR SCENE STATES]\n{prev_names}\n"

    jp_block = f"\n\n[JAPANESE]\n{jp_text[:1800]}" if jp_text.strip() else ""
    prompt = (
        "Extract ONLY characters actually present/interacting in this scene and their dynamic "
        "state + directional relationship/Arabic address register.\n"
        "Never emit raw Japanese suffixes (-ساما/-تشان/-سان); use localized Arabic forms (مولاتي/سيدي/عزيزتي).\n"
        f"Known Characters: {known_chars}\n{prev_hint}"
        "Return ONLY raw JSON matching this exact schema (no commentary):\n"
        '{"present": [{"name": "...", "gender": "مذكر|مؤنث", "state": "2-5 words"}], '
        '"edges": [{"from": "A", "to": "B", "stance": "1-2 words", "register": "Arabic address cue"}]}\n'
        f"\n[ENGLISH]\n{en_text[:3400]}{jp_block}"
    )
    try:
        resp = provider.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
        parsed = extract_json_object(resp.content)
        if not isinstance(parsed, dict):
            return "", dict(prev_state or {})
    except Exception:
        return "", dict(prev_state or {})

    cur_present = [p for p in (parsed.get("present") or []) if isinstance(p, dict) and p.get("name")]
    cur_edges = [
        e for e in (parsed.get("edges") or []) if isinstance(e, dict) and e.get("from") and e.get("to")
    ]
    next_state = _merge_state(prev_state, {"present": cur_present, "edges": cur_edges})

    lines: list[str] = []
    if mode == "relations_only":
        for e in cur_edges[:4]:
            stance = str(e.get("stance", "")).strip()
            reg = str(e.get("register", "")).strip()
            lines.append(f"- {e['from']} → {e['to']} [{stance}]: {reg}")
        max_chars = 280
    else:
        for p in cur_present[:5]:
            gender = str(p.get("gender", "")).strip()
            state = str(p.get("state", "")).strip()
            g_part = f" ({gender})" if gender else ""
            lines.append(f"- {p['name']}{g_part}: {state}")
        for e in cur_edges[:5]:
            stance = str(e.get("stance", "")).strip()
            reg = str(e.get("register", "")).strip()
            lines.append(f"- {e['from']} → {e['to']} [{stance}]: {reg}")
        max_chars = 500

    formatted = "\n".join(lines).strip()
    return formatted[:max_chars].strip(), next_state
