"""Structural EN↔JP scene-break and character-weight paragraph aligner."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_SCENE_BREAK_RE = re.compile(
    r"^[△▼▲▽★☆◆◇•*~\-–—※＝=\s]{2,}$"
)


@dataclass
class AlignmentReport:
    """Summary of structural alignment between EN and JP source paragraphs."""

    en_paragraphs: int
    jp_paragraphs: int
    en_scenes: int
    jp_scenes: int
    strategy: str
    warnings: list[str] = field(default_factory=list)


def is_scene_break(para: str) -> bool:
    """Return True if a paragraph is a visual scene-break marker (e.g. △▼△▼△▼△, ***, ※ ※ ※)."""
    stripped = para.strip()
    if not stripped or len(stripped) > 40:
        return False
    # Exclude pure ellipses or short punctuation that can appear as silent dialogue
    if set(stripped.replace(" ", "").replace("　", "")) <= {".", "…", "―", "—"}:
        return False
    return bool(_SCENE_BREAK_RE.fullmatch(stripped))


def split_into_scenes(paragraphs: list[str]) -> list[tuple[int, int]]:
    """Return inclusive-exclusive (start, end) paragraph index ranges for each scene.

    Scene-break marker paragraphs themselves are excluded from scene ranges.
    """
    if not paragraphs:
        return []
    scenes: list[tuple[int, int]] = []
    start = 0
    for idx, para in enumerate(paragraphs):
        if is_scene_break(para):
            if idx > start:
                scenes.append((start, idx))
            start = idx + 1
    if start < len(paragraphs):
        scenes.append((start, len(paragraphs)))
    return scenes or [(0, len(paragraphs))]


def _cumulative_weights(paragraphs: list[str]) -> list[float]:
    """Return normalized cumulative character weights for paragraphs (len == n + 1)."""
    n = len(paragraphs)
    if n == 0:
        return [0.0]
    raw = [max(1, len(p.strip())) for p in paragraphs]
    total = float(sum(raw))
    cum = [0.0]
    acc = 0.0
    for w in raw:
        acc += w
        cum.append(acc / total)
    return cum


def _map_range_by_weight(
    src_paras: list[str],
    tgt_paras: list[str],
    start_idx: int,
    end_idx: int,
) -> list[str]:
    """Map [start_idx, end_idx) of src_paras into tgt_paras via cumulative char-weight."""
    if not src_paras or not tgt_paras or start_idx >= end_idx:
        return []
    s = max(0, min(start_idx, len(src_paras)))
    e = max(s, min(end_idx, len(src_paras)))

    src_cum = _cumulative_weights(src_paras)
    tgt_cum = _cumulative_weights(tgt_paras)
    s_frac = src_cum[s]
    e_frac = src_cum[e]

    n_tgt = len(tgt_paras)
    t_start = 0
    for i in range(n_tgt):
        if tgt_cum[i + 1] > s_frac:
            t_start = i
            break
    else:
        t_start = max(0, n_tgt - 1)

    t_end = n_tgt
    for i in range(t_start, n_tgt):
        if tgt_cum[i + 1] >= e_frac - 1e-9:
            t_end = i + 1
            break
    t_end = max(t_start + 1, min(n_tgt, t_end))
    return tgt_paras[t_start:t_end]


def analyze_alignment(en_paras: list[str], jp_paras: list[str]) -> AlignmentReport:
    """Inspect EN and JP paragraph lists and determine the best alignment strategy."""
    en_scenes = split_into_scenes(en_paras)
    jp_scenes = split_into_scenes(jp_paras)
    warnings: list[str] = []

    if not en_paras or not jp_paras:
        strategy = "single-source"
    elif len(en_scenes) == len(jp_scenes) and len(en_scenes) > 1:
        strategy = "scene-exact-weight"
    else:
        strategy = "chapter-weight"
        if len(en_scenes) != len(jp_scenes):
            warnings.append(
                f"Scene-break count mismatch (EN: {len(en_scenes)}, JP: {len(jp_scenes)}); "
                "using cumulative character-weight fallback."
            )

    return AlignmentReport(
        en_paragraphs=len(en_paras),
        jp_paragraphs=len(jp_paras),
        en_scenes=len(en_scenes),
        jp_scenes=len(jp_scenes),
        strategy=strategy,
        warnings=warnings,
    )


def align_jp_for_en_range(
    en_paras: list[str],
    jp_paras: list[str],
    start_idx: int,
    end_idx: int,
) -> list[str]:
    """Return the JP paragraphs aligned with EN paragraphs [start_idx, end_idx)."""
    if not en_paras or not jp_paras or start_idx >= end_idx:
        return []

    en_scenes = split_into_scenes(en_paras)
    jp_scenes = split_into_scenes(jp_paras)

    if len(en_scenes) == len(jp_scenes) and len(en_scenes) > 1:
        aligned: list[str] = []
        for (es, ee), (js, je) in zip(en_scenes, jp_scenes, strict=True):
            ov_start = max(start_idx, es)
            ov_end = min(end_idx, ee)
            if ov_start >= ov_end:
                continue
            scene_en = en_paras[es:ee]
            scene_jp = jp_paras[js:je]
            # Preserve scene break marker between aligned scenes if more than one overlaps
            if aligned and js > 0 and is_scene_break(jp_paras[js - 1]):
                aligned.append(jp_paras[js - 1])
            aligned.extend(
                _map_range_by_weight(scene_en, scene_jp, ov_start - es, ov_end - es)
            )
        if aligned:
            return aligned

    return _map_range_by_weight(en_paras, jp_paras, start_idx, end_idx)
