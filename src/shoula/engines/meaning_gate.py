"""Phase 1 Engine: Dual-Run Consensus Meaning Gate → Whole-Scene Cohesive Polish.

Combines *Transept-AI*'s dual-run consensus meaning check (only hard errors confirmed by
two independent runs with >= 50% quote token overlap) with Shoula's proven whole-scene
cohesive polish (Exp #10: +5.81, 60% WR, unlike isolated line patching).
"""

from __future__ import annotations

from typing import Any

from shoula.llm.base import LLMProvider


def run_consensus_meaning_polish(
    input_txt: str,
    en_text: str,
    jp_text: str,
    rows: dict[str, str],
    expected_ids: list[str],
    context_md: str,
    skill_text: str,
    judge_provider: LLMProvider,
    writer_provider: LLMProvider,
) -> tuple[dict[str, str], dict[str, Any]]:
    """Run dual-run consensus meaning check; polish whole scene ONLY if hard errors are agreed."""
    from shoula.eval.transept import run_transept_meaning
    from shoula.skill_harness import polish_scene_with_notes

    ar_joined = "\n\n".join(rows[pid] for pid in expected_ids if rows.get(pid, "").strip())
    meaning = run_transept_meaning(en_text, jp_text, ar_joined, judge_provider, runs=2)
    consensus_errors = list(meaning.get("consensus_errors") or [])
    if not consensus_errors:
        return rows, {
            "triggered": False,
            "consensus_count": 0,
            "hard_errors_per_1k": float(meaning.get("hard_errors_per_1k", 0.0)),
            "consensus_errors": [],
        }

    notes_lines = []
    for err in consensus_errors[:6]:
        pnum = err.get("n", "?")
        kind = str(err.get("kind", "meaning")).strip()
        quote = str(err.get("quote", "")).strip()
        wrong = str(err.get("wrong", "")).strip()
        notes_lines.append(f"- [P{pnum} | {kind}]: «{quote}» — {wrong}")
    defect_notes = "\n".join(notes_lines)

    polished = polish_scene_with_notes(
        input_txt,
        rows,
        expected_ids,
        context_md,
        defect_notes,
        skill_text,
        writer_provider,
    )
    return polished, {
        "triggered": True,
        "consensus_count": len(consensus_errors),
        "hard_errors_per_1k": float(meaning.get("hard_errors_per_1k", 0.0)),
        "consensus_errors": consensus_errors,
        "defect_notes": defect_notes,
    }
