"""Weighted multi-test scoring engine for ShaulaEval (NO BLEU, NO chrF++).

Combines:
- Layer 1: Deterministic Hard Gate (pass/fail)
- GEMBA-MQM Error-Span Scoring (35%): WMT24/25 severity weights (Critical -25, Major -5, Minor -1)
- Position-Swapped Blind Pairwise (30%): A/B + B/A head-to-head (neutralizes position bias)
- LiTransProQA Literary Diagnostics (20%): slice-specific voice, idiom, nuance, and gender checks
- Shaula Arabic Craft & Anti-‘Aranjiyyah v3 (15%): calques/1k + stylometric craft score
"""

from __future__ import annotations

import re
from typing import Any

from shaula.formats import PROTECTED_TOKEN_RE, check_placeholder_parity
from shaula.llm.base import LLMProvider, extract_json_object
from shaula.models import CharacterStore, GlossaryStore, LLMMessage
from shaula.pipeline.dedup import detect_chapter_duplicates
from shaula.pipeline.engine import split_paragraphs
from shaula.style.benchmark import evaluate_chapter_stylometrics
from shaula.style.linter import check_glossary_adherence
from shaula.style.voice_audit import check_gender_agreement, check_guillemet_balance

EVAL_WEIGHTS: dict[str, float] = {
    "gemba_mqm": 0.35,
    "pairwise": 0.30,
    "litransproqa": 0.20,
    "shaula_craft": 0.15,
}

_MQM_SEVERITY_WEIGHTS: dict[str, float] = {
    "critical": 25.0,
    "major": 5.0,
    "minor": 1.0,
}

_PROTECTED_RE = PROTECTED_TOKEN_RE
_JP_SCRIPT_RE = re.compile(r"[\u3040-\u30FF\u4E00-\u9FFF]+")
_LATIN_WORD_RE = re.compile(r"\b[A-Za-z]{4,}\b")


def run_hard_gate(
    ar_text: str,
    expected_ids: list[str],
    rows: dict[str, str],
    source_en: str,
    source_jp: str,
    glossary: GlossaryStore,
    characters: CharacterStore,
    *,
    source_units: list[str] | None = None,
) -> dict[str, Any]:
    """Deterministic zero-cost hard gate checked before trusting any score."""
    reasons: list[str] = []
    missing_ids = [pid for pid in expected_ids if pid not in rows or not rows[pid].strip()]
    extra_ids = sorted(set(rows) - set(expected_ids))
    if missing_ids:
        reasons.append(f"missing-ids ({len(missing_ids)}): {', '.join(missing_ids[:5])}")
    if extra_ids:
        reasons.append(f"extra-ids ({len(extra_ids)}): {', '.join(extra_ids[:5])}")

    cleaned = _PROTECTED_RE.sub("", ar_text)
    jp_leaks = sorted(set(_JP_SCRIPT_RE.findall(cleaned)))
    lat_leaks = sorted(set(_LATIN_WORD_RE.findall(cleaned)))
    if jp_leaks:
        reasons.append(f"jp-leaks ({len(jp_leaks)}): {', '.join(jp_leaks[:3])}")
    if lat_leaks:
        reasons.append(f"latin-leaks ({len(lat_leaks)}): {', '.join(lat_leaks[:3])}")

    placeholder_errors = 0
    if source_units:
        for i, pid in enumerate(expected_ids):
            if i < len(source_units) and pid in rows:
                m_toks, e_toks = check_placeholder_parity(source_units[i], rows[pid])
                if m_toks or e_toks:
                    placeholder_errors += 1
        if placeholder_errors:
            reasons.append(f"placeholder-mismatch ({placeholder_errors})")

    unbalanced = check_guillemet_balance(ar_text)
    if unbalanced:
        reasons.append(f"unbalanced-quotes ({len(unbalanced)})")

    gender_mismatches = check_gender_agreement(ar_text, characters)
    if gender_mismatches:
        reasons.append(f"gender-mismatches ({len(gender_mismatches)})")

    dups = detect_chapter_duplicates(split_paragraphs(ar_text))
    if dups:
        reasons.append(f"duplicates ({len(dups)})")

    clean_en = _PROTECTED_RE.sub("", source_en)
    en_words = len(re.findall(r"[A-Za-z]+", clean_en)) if clean_en.strip() else 0
    ar_words = len(re.findall(r"[\u0621-\u064A]+", cleaned))
    ratio: float | None = None
    if en_words >= 40:
        ratio = round(ar_words / en_words, 3)
        if ratio < 0.45 or ratio > 1.35:
            reasons.append(f"length-ratio-out-of-bounds ({ratio})")

    glossary_warnings = check_glossary_adherence(ar_text, source_en, source_jp, glossary, characters)
    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "missing_ids": len(missing_ids),
        "extra_ids": len(extra_ids),
        "script_leaks": len(jp_leaks) + len(lat_leaks),
        "placeholder_mismatches": placeholder_errors,
        "unbalanced_quotes": len(unbalanced),
        "gender_mismatches": len(gender_mismatches),
        "duplicates": len(dups),
        "ar_en_ratio": ratio,
        "glossary_warnings": glossary_warnings,
    }


def compute_mqm_score(errors: list[dict[str, Any]], word_count: int) -> float:
    """Compute normalized GEMBA-MQM score in [0, 100] from tagged error spans."""
    penalty = 0.0
    for err in errors:
        sev = str(err.get("severity", "minor")).strip().lower()
        penalty += _MQM_SEVERITY_WEIGHTS.get(sev, 1.0)
    per_100 = penalty / max(word_count / 100.0, 1.0)
    return round(max(0.0, min(100.0, 100.0 - per_100)), 2)


def evaluate_gemba_mqm(
    en_text: str,
    jp_text: str,
    ar_text: str,
    judge_provider: LLMProvider,
) -> dict[str, Any]:
    """Reference-free GEMBA-MQM error-span evaluation tailored for Arabic literary fiction."""
    jp_block = f"\n\n[JAPANESE REFERENCE]\n{jp_text[:2500]}" if jp_text.strip() else ""
    prompt = (
        "You are a strict WMT GEMBA-MQM annotator specializing in Literary Arabic and Ahmad Al-Ghamdi's Anti-‘Aranjiyyah.\n"
        "Inspect the Arabic translation against the source and list EVERY concrete error span.\n"
        "Severity definitions:\n"
        "- critical (-25): omitted sentence/fact, serious mistranslation, wrong character gender, hallucination.\n"
        "- major (-5): blatant ‘Aranjiyyah/dubbed calque (e.g., بحق السماء, كان يُفترض أن, شعرت بإحساس, حتى for 'even'), "
        "grammar/morphology error, jarring register/slang clash.\n"
        "- minor (-1): stiff phrasing, minor word repetition, slightly flat voice, punctuation flaw.\n"
        "Return ONLY raw JSON:\n"
        '{"errors": [{"severity": "critical|major|minor", "category": "accuracy|omission|aranjiyyah|grammar_gender|voice|style", '
        '"quote": "...", "reason": "..."}], "summary": "..."}'
        f"\n\n[ENGLISH SOURCE]\n{en_text[:4000]}{jp_block}\n\n[ARABIC TRANSLATION]\n{ar_text[:5000]}"
    )
    resp = judge_provider.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
    data = extract_json_object(resp.content)
    errors = list(data.get("errors") or [])
    ar_words = len(re.findall(r"[\u0621-\u064A]+", ar_text))
    score = compute_mqm_score(errors, ar_words)
    counts = {"critical": 0, "major": 0, "minor": 0}
    for e in errors:
        s = str(e.get("severity", "minor")).strip().lower()
        if s in counts:
            counts[s] += 1
    return {
        "score": score,
        "error_counts": counts,
        "errors": errors[:15],
        "summary": str(data.get("summary", "")),
    }


def evaluate_litransproqa(
    en_text: str,
    jp_text: str,
    ar_text: str,
    questions: list[str],
    judge_provider: LLMProvider,
) -> dict[str, Any]:
    """LiTransProQA-style diagnostic literary QA checklist (0-10 per question -> 0-100)."""
    q_list = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, start=1))
    jp_block = f"\n\n[JAPANESE REFERENCE]\n{jp_text[:2000]}" if jp_text.strip() else ""
    prompt = (
        "You are a strict Arabic literary translation evaluator (LiTransProQA protocol).\n"
        "Answer each diagnostic question strictly from 0 to 10 (10 = indistinguishable from top human Arabic novelist; "
        "7 = good AI; <=5 = flawed) with brief concrete Arabic quote evidence.\n"
        "Return ONLY raw JSON:\n"
        '{"answers": [{"index": 1, "score": int, "evidence": "..."}]}'
        f"\n\n[QUESTIONS]\n{q_list}\n\n[ENGLISH SOURCE]\n{en_text[:3500]}{jp_block}\n\n[ARABIC TRANSLATION]\n{ar_text[:4500]}"
    )
    resp = judge_provider.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
    data = extract_json_object(resp.content)
    answers = list(data.get("answers") or [])
    raw_scores = [max(0.0, min(10.0, float(a.get("score", 0)))) for a in answers]
    avg_100 = round((sum(raw_scores) / max(len(raw_scores), 1)) * 10.0, 2) if raw_scores else 0.0
    return {"score": avg_100, "answers": answers}


def _single_pairwise_order(
    en_text: str,
    jp_text: str,
    tx_ar: str,
    ty_ar: str,
    judge_provider: LLMProvider,
) -> str:
    jp_block = f"\n\n[JAPANESE REFERENCE]\n{jp_text[:1800]}" if jp_text.strip() else ""
    prompt = (
        "You are a strict senior Arabic literary editor comparing two anonymous translations (X and Y) "
        "against the source. Weigh fidelity, Anti-‘Aranjiyyah purity, literary elegance, character voice, and gender accuracy.\n"
        'Return ONLY raw JSON: {"winner": "X"|"Y"|"TIE", "reason": "..."}'
        f"\n\n[ENGLISH SOURCE]\n{en_text[:3500]}{jp_block}\n\n[TRANSLATION X]\n{tx_ar[:4200]}\n\n[TRANSLATION Y]\n{ty_ar[:4200]}"
    )
    resp = judge_provider.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
    data = extract_json_object(resp.content)
    w = str(data.get("winner", "TIE")).strip().upper()
    return w if w in ("X", "Y", "TIE") else "TIE"


def evaluate_pairwise_swapped(
    en_text: str,
    jp_text: str,
    base_ar: str,
    cand_ar: str,
    judge_provider: LLMProvider,
) -> dict[str, Any]:
    """Position-swapped blind pairwise judge: candidate wins ONLY with 2-0 agreement."""
    # Order 1: X=base, Y=cand -> cand wins if winner == "Y"
    w1 = _single_pairwise_order(en_text, jp_text, base_ar, cand_ar, judge_provider)
    c1 = "cand" if w1 == "Y" else "base" if w1 == "X" else "tie"
    # Order 2: X=cand, Y=base -> cand wins if winner == "X"
    w2 = _single_pairwise_order(en_text, jp_text, cand_ar, base_ar, judge_provider)
    c2 = "cand" if w2 == "X" else "base" if w2 == "Y" else "tie"

    if c1 == "cand" and c2 == "cand":
        outcome, score = "win", 100.0
    elif c1 == "base" and c2 == "base":
        outcome, score = "loss", 0.0
    else:
        outcome, score = "tie", 50.0
    return {
        "outcome": outcome,
        "score": score,
        "order_1": c1,
        "order_2": c2,
    }


def compute_weighted_composite(scores: dict[str, float]) -> float:
    """Compute weighted composite in [0, 100] using `EVAL_WEIGHTS` (re-normalizing if pairwise omitted)."""
    active = {k: w for k, w in EVAL_WEIGHTS.items() if k in scores and scores[k] is not None}
    total_w = sum(active.values())
    if total_w <= 0:
        return 0.0
    return round(sum(scores[k] * w for k, w in active.items()) / total_w, 2)


def decide_promotion(
    base_summary: dict[str, Any],
    cand_summary: dict[str, Any],
    *,
    min_composite_delta: float = 1.5,
    min_win_rate: float = 0.60,
    max_axis_regression: float = 3.0,
) -> dict[str, Any]:
    """Apply the strict 4-part scientific promotion gate (Promote vs Scrap/Revert)."""
    reasons: list[str] = []
    passed = True

    if not cand_summary.get("hard_gate_passed", False):
        passed = False
        reasons.append("Candidate failed Layer 1 Hard Gate on one or more slices.")

    cand_axes = cand_summary.get("axes") or {}
    base_axes = base_summary.get("axes") or {}
    if "pairwise" in cand_axes:
        base_comp = compute_weighted_composite({**base_axes, "pairwise": 50.0})
    else:
        base_comp = float(base_summary.get("weighted_composite", 0.0))
    cand_comp = float(cand_summary.get("weighted_composite", 0.0))
    delta = round(cand_comp - base_comp, 2)
    if delta < min_composite_delta:
        passed = False
        reasons.append(f"Composite delta {delta:+.2f} < required +{min_composite_delta:.1f}.")

    win_rate = cand_summary.get("pairwise_win_rate")
    if win_rate is not None and float(win_rate) < min_win_rate:
        passed = False
        reasons.append(f"Pairwise win rate {float(win_rate) * 100:.0f}% < required {min_win_rate * 100:.0f}%.")

    for axis in ("gemba_mqm", "litransproqa", "shaula_craft"):
        b_val = base_summary.get("axes", {}).get(axis)
        c_val = cand_summary.get("axes", {}).get(axis)
        if b_val is not None and c_val is not None:
            ax_delta = round(float(c_val) - float(b_val), 2)
            if ax_delta < -max_axis_regression:
                passed = False
                reasons.append(
                    f"Axis regression on {axis}: {ax_delta:+.2f} (limit -{max_axis_regression:.1f})."
                )

    return {
        "promote": passed,
        "verdict": "PROMOTE" if passed else "SCRAP",
        "composite_delta": delta,
        "reasons": reasons or ["All 4 promotion gates passed!"],
    }


def evaluate_craft_axis(ar_text: str) -> dict[str, Any]:
    """Wrapper around Shaula's custom Anti-‘Aranjiyyah v3 + stylometric craft score."""
    return evaluate_chapter_stylometrics(ar_text)
