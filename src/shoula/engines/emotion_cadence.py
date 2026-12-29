"""Engine #1: Scene-Beat Chunking + Emotion & Cadence Engine.

Deterministically splits chapter paragraphs along natural scene breaks (e.g.
`△▼△▼△▼△`, `***`, `---`, `===`) bounded by `[min_size, max_size]`, and optionally
asks the Pass 1 orchestrator model (Gemini 4 Neon) for a compact Emotion & Cadence
card so the Arabic writer (Claude Opus) matches scene pacing, tension, and sentence
rhythm without bloating the prompt.
"""

from __future__ import annotations

from typing import Literal

from shoula.llm.base import LLMProvider
from shoula.models import LLMMessage
from shoula.pipeline.align import is_scene_break

EmotionMode = Literal["card", "rhythm_only"]


def chunk_by_scene_beats(
    expected_ids: list[str],
    source_units: list[str],
    *,
    target_size: int = 60,
    min_size: int = 25,
    max_size: int = 85,
) -> list[list[str]]:
    """Group `expected_ids` into batches preferring natural scene-break boundaries.

    Rules:
    - If a scene break appears at index `i` (where the break paragraph itself is kept
      in the outgoing batch so it stays attached to the end of its scene or cleanly
      separates beats), we cut after `i` when the current batch has at least `min_size`
      items.
    - Never exceed `max_size` items in a single batch.
    - If a break hasn't occurred by `target_size` and one exists within `max_size`,
      wait for it; otherwise cut at `target_size`.
    - Merge a tiny trailing batch (< `min_size // 2`) into the previous batch if doing
      so stays within `max_size`.
    """
    n = len(expected_ids)
    if n == 0:
        return []
    if target_size <= 0:
        return [list(expected_ids)]

    effective_max = max(max_size, target_size)
    effective_min = max(1, min(min_size, target_size))

    break_indices: set[int] = set()
    for i in range(min(n, len(source_units))):
        if is_scene_break(source_units[i]):
            break_indices.add(i)

    batches: list[list[str]] = []
    start = 0
    while start < n:
        remaining = n - start
        if remaining <= target_size:
            batches.append(expected_ids[start:n])
            break

        end_min = min(n, start + effective_min)
        end_target = min(n, start + target_size)
        end_max = min(n, start + effective_max)

        # Look for a break in [end_min - 1, end_max - 1], preferring the one closest to end_target
        chosen_cut: int | None = None
        candidates = [
            i + 1
            for i in range(end_min - 1, end_max)
            if i in break_indices and (i + 1) <= end_max
        ]
        if candidates:
            # Cut right after the scene break marker (or right before if marker is better
            # at the start; putting the marker alone at the end keeps scene rhythm intact).
            chosen_cut = min(candidates, key=lambda c: abs(c - end_target))
        else:
            chosen_cut = min(n, end_target)

        batches.append(expected_ids[start:chosen_cut])
        start = chosen_cut

    # Merge tiny trailing tail if it fits within effective_max
    if (
        len(batches) >= 2
        and len(batches[-1]) < max(1, effective_min // 2)
        and len(batches[-2]) + len(batches[-1]) <= effective_max
    ):
        batches[-2] = batches[-2] + batches[-1]
        batches.pop()

    return batches


def analyze_scene_emotion_cadence(
    en_text: str,
    jp_text: str,
    provider: LLMProvider,
    *,
    mode: EmotionMode = "card",
) -> str:
    """Produce a compact Emotion & Cadence cue block (< 550 chars) for a scene.

    - `mode="card"`: arc (opening→turn→peak), emotional temperature, Arabic sentence
      length/rhythm cue, and dialogue pacing cue.
    - `mode="rhythm_only"`: ultra-lean 2–3 line pacing & sentence-cadence cue only
      (no plot summary or abstract adjectives).
    """
    jp_block = f"\n\n[JAPANESE]\n{jp_text[:2200]}" if jp_text.strip() else ""
    if mode == "rhythm_only":
        prompt = (
            "In AT MOST 3 short bullet lines (under 300 characters total), give concrete "
            "Arabic prose **cadence & pacing** instructions for this scene ONLY:\n"
            "- Where to use clipped, staccato Arabic clauses vs flowing periodic sentences.\n"
            "- Where paragraph/dialogue pauses should sharpen tension or softness.\n"
            "Do NOT summarize the plot, do NOT translate sentences, and do NOT give grammar rules.\n"
            f"\n[ENGLISH]\n{en_text[:3400]}{jp_block}"
        )
        max_chars = 360
    else:
        prompt = (
            "You are a literary pacing director. Write a compact Emotion & Cadence Card "
            "(AT MOST 4 short bullets, under 500 characters total) for translating this scene into Literary Arabic:\n"
            "- Emotional Arc: starting mood → shift → ending mood.\n"
            "- Prose Cadence: match clause length and rhythm (short punchy verbs for dread/action, "
            "layered flowing syntax for introspection/grief).\n"
            "- Silence & Pauses: preserve beat drops, hesitation, and elliptical weight.\n"
            "- Voice Energy: tempo contrast between characters' lines.\n"
            "Do NOT translate the scene and do NOT list generic translation rules.\n"
            f"\n[ENGLISH]\n{en_text[:3600]}{jp_block}"
        )
        max_chars = 560

    resp = provider.complete([LLMMessage(role="user", content=prompt)])
    return resp.content.strip()[:max_chars].strip()
