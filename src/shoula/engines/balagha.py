"""Engine #2: Arabic Balagha & Cultural/Figurative Engine.

Inspired by Arabic *Balagha* (البلاغة — علم المعاني، البيان، البديع) and Kinayat /
BALAGHA Score research, this engine extracts ONLY concrete non-literal metaphors,
idioms, rhetorical pivots, and imagery actually present in the scene, proposing
idiomatic Literary Arabic equivalents (never ‘Aranjiyyah calques).
"""

from __future__ import annotations

from typing import Literal

from shoula.llm.base import LLMProvider
from shoula.models import LLMMessage

BalaghaMode = Literal["anchors", "minimal"]


def _trim_lines_to_budget(text: str, max_chars: int) -> str:
    """Keep whole lines within `max_chars` without cutting a bullet mid-sentence."""
    lines = [ln.rstrip() for ln in text.strip().splitlines() if ln.strip()]
    chosen: list[str] = []
    cur = 0
    for ln in lines:
        extra = len(ln) + (1 if chosen else 0)
        if chosen and cur + extra > max_chars:
            break
        if not chosen and len(ln) > max_chars:
            cut = ln[:max_chars].rsplit(" ", 1)[0].rstrip("،؛:,(")
            chosen.append(cut if cut else ln[:max_chars])
            break
        chosen.append(ln)
        cur += extra
    return "\n".join(chosen).strip()


def extract_balagha_anchors(
    en_text: str,
    jp_text: str,
    provider: LLMProvider,
    *,
    mode: BalaghaMode = "anchors",
) -> str:
    """Return concrete Arabic *Balagha* & figurative anchors (< 650 chars) or `NONE`.

    - `mode="anchors"`: up to 5 concrete figurative/idiomatic anchors with natural
      *bayan*/*majaz*/*kinaya* Arabic renderings (plus one word on why literal fails).
    - `mode="minimal"`: ultra-lean `source phrase -> Arabic equivalent` pairs only
      (up to 4 lines, <= 380 chars).
    """
    jp_block = f"\n\n[JAPANESE]\n{jp_text[:5500]}" if jp_text.strip() else ""
    if mode == "minimal":
        prompt = (
            "Find AT MOST 4 non-literal idioms, metaphors, or imagery phrases in this excerpt "
            "that sound unnatural or flat if translated literally into Arabic.\n"
            "Output ONLY concise lines in the exact format:\n"
            '- "source phrase" → idiomatic Literary Arabic equivalent\n'
            "If none need adaptation, output ONLY: NONE\n"
            "Never suggest ‘Aranjiyyah calques (حرفيًا، أخذ على محمل الجد، كان يُفترض أن، بحق السماء).\n"
            f"\n[ENGLISH]\n{en_text[:9000]}{jp_block}"
        )
        max_chars = 380
    else:
        prompt = (
            "You are a master of Arabic *Balagha* (علم المعاني والبيان) advising a literary translator.\n"
            "Identify AT MOST 5 concrete metaphors, idioms, ironic turns, or cultural images in this excerpt "
            "that would lose force or sound calqued if translated literally.\n"
            "For each, give 1 compact bullet: source phrase → natural Arabic figurative equivalent (*kinaya*, "
            "*tashbih*, *isti'ara*, or crisp verbal phrasing).\n"
            "Keep total output under 600 characters. If none, output ONLY: NONE\n"
            "Never use ‘Aranjiyyah calques (حرفيًا، أخذ على محمل الجد، كان يُفترض أن، بحق السماء/الجحيم).\n"
            f"\n[ENGLISH]\n{en_text[:9000]}{jp_block}"
        )
        max_chars = 650

    resp = provider.complete([LLMMessage(role="user", content=prompt)])
    text = resp.content.strip()
    if text.upper() == "NONE":
        return ""
    return _trim_lines_to_budget(text, max_chars)
