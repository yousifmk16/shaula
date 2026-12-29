"""Engine #3: Global Genre & Skopos Profiler.

Detects the genre, narrative perspective, target Arabic register, and one concrete
register-mismatch trap so the writer (Claude Opus) locks onto the right stylistic
ceiling whether translating dark fantasy, hardboiled noir, drama, or technical prose.
"""

from __future__ import annotations

from typing import Literal

from shoula.llm.base import LLMProvider
from shoula.models import LLMMessage

SkoposMode = Literal["profile", "register_only"]


def profile_genre_skopos(
    en_text: str,
    jp_text: str,
    provider: LLMProvider,
    *,
    mode: SkoposMode = "profile",
) -> str:
    """Produce a compact Genre & Skopos profile for a scene.

    - `mode="profile"` (`<= 450 chars`, 3 crisp bullets): genre/POV/tense, target
      Arabic register & lexical ceiling, and 1 concrete register-mismatch guard.
    - `mode="register_only"` (`<= 240 chars`, max 2 lines): ultra-lean target
      register & voice ceiling only.
    """
    jp_block = f"\n\n[JAPANESE]\n{jp_text[:1800]}" if jp_text.strip() else ""
    if mode == "register_only":
        prompt = (
            "In AT MOST 2 short lines (under 220 characters total), state ONLY the target "
            "Literary Arabic register and lexical ceiling for this excerpt (no summary, no generic rules).\n"
            f"\n[ENGLISH]\n{en_text[:3200]}{jp_block}"
        )
        max_chars = 240
    else:
        prompt = (
            "You are a translation *skopos* profiler. Write EXACTLY 3 ultra-crisp bullets "
            "(under 420 characters total) for translating this excerpt into Arabic:\n"
            "- Genre & POV: genre/sub-genre + narrative POV and tense.\n"
            "- Target Register: Arabic register & lexical ceiling (e.g., kinetic dark fantasy, "
            "terse noir, crisp non-fiction).\n"
            "- Register Guard: 1 concrete stylistic mismatch to avoid for this genre.\n"
            "Do NOT summarize the plot and do NOT list generic translation rules.\n"
            f"\n[ENGLISH]\n{en_text[:3400]}{jp_block}"
        )
        max_chars = 450

    resp = provider.complete([LLMMessage(role="user", content=prompt)])
    return resp.content.strip()[:max_chars].strip()
