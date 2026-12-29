"""Source-blind literary translation judges adapted from Transept-AI/translation-judges.

Adapted for Literary Arabic (فصحى أدبية) with proper attribution in `THIRD_PARTY_NOTICES.md`:
- Four source-blind reading judges (5 LLM calls per passage; NEVER see source EN/JP):
  1. `editor` (×2 runs): minimal print edit flagging `error` vs `taste` & separating copy-editing
  2. `friction_demanding` (×1 run): demanding reader weighted stumbles (incl. `literal`)
  3. `friction_avid` (×1 run): pleasure reader weighted stumbles (excl. `literal`)
  4. `reader_mirror` (×1 run): LAIT 1–5 ratings (`acceptability`, `smoothness`, `immersion`, `continue`)
- One source-aware dual-run consensus `meaning` judge (2 independent runs; counts ONLY
  hard misreadings agreed upon by both runs with >= 50% quote token overlap).
- Transept Gate: 0 integrity incidents AND < 3.0 consensus hard errors per 1,000 source words.
- Reading Score: `-(z(E) + z(F1) + z(F2) + z(M)) / 4` using LAIT calibration constants
  (higher reads better; 0 = average LAIT passage).
"""

from __future__ import annotations

import json
import random
import re
import statistics as st
from pathlib import Path
from typing import Any, Literal

from shoula.llm.base import LLMProvider, extract_json_object
from shoula.models import LLMMessage

# LAIT calibration constants (Ferstler et al. 2026 via Transept-AI/translation-judges v2)
TRANSEPT_CALIBRATION: dict[str, dict[str, float]] = {
    "editor_style_errors_per100_mean2": {
        "mean": 0.6453230660163045,
        "sd": 0.49619862403653986,
    },
    "friction_reading_weighted_per100": {
        "mean": 4.668408900786794,
        "sd": 1.507628259869929,
    },
    "friction2_reading_weighted_per100": {
        "mean": 2.7099739747024785,
        "sd": 1.0018759709718295,
    },
    "mirror_neg_rating": {
        "mean": -3.7419041450777204,
        "sd": 0.34146116406280996,
    },
}

_COPYEDIT_CATEGORIES = frozenset({"punctuation", "grammar"})
_READING_KINDS = frozenset(
    {"unclear", "follow", "structure", "unnatural", "literal", "register", "wordy", "flat", "interference"}
)
_WORD_RE = re.compile(r"[\w'\u0600-\u06FF]+")
_NORM_MAP = str.maketrans(
    {"’": "'", "‘": "'", "“": '"', "”": '"', "«": '"', "»": '"', "—": "-", "–": "-", "ـ": ""}
)


def _count_words(text: str) -> int:
    return max(1, len(_WORD_RE.findall(str(text).replace("’", "'"))))


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).lower().translate(_NORM_MAP)).strip()


def _quote_in_text(quote: str, text: str) -> bool:
    nq = _norm(quote).strip('"')
    return bool(nq) and nq in _norm(text)


def _tokens(text: str) -> set[str]:
    return set(_WORD_RE.findall(_norm(text)))


def _zscore(name: str, value: float) -> float:
    cal = TRANSEPT_CALIBRATION[name]
    return (value - cal["mean"]) / cal["sd"]


def _bootstrap_ci(values: list[float], n: int = 2000, seed: int = 5) -> tuple[float, float] | None:
    if len(values) < 2:
        return None
    rnd = random.Random(seed)
    draws = sorted(st.mean(rnd.choice(values) for _ in values) for _ in range(n))
    return draws[int(0.025 * n)], draws[int(0.975 * n) - 1]


def _check_integrity_arabic(ar_text: str) -> list[str]:
    incidents: list[str] = []
    if not ar_text.strip():
        incidents.append("empty-output")
    ar_chars = len(re.findall(r"[\u0600-\u06FF]", ar_text))
    if ar_chars < 20:
        incidents.append("missing-arabic")
    jp_leaks = re.findall(r"[\u3040-\u30FF\u4E00-\u9FFF]{2,}", ar_text)
    if jp_leaks:
        incidents.append(f"jp-leak:{len(jp_leaks)}")
    return incidents


def run_transept_editor(
    ar_text: str,
    judge: LLMProvider,
    *,
    runs: int = 2,
) -> dict[str, Any]:
    """Source-blind senior Arabic literary editor judge (MUST NOT receive source text)."""
    prompt = (
        "You are a senior editor at a prestigious Arabic literary publishing house. "
        "You are reading ONE passage of a novel translated into Literary Arabic (فصحى أدبية) "
        "from another language. You do NOT know who translated it or how, and you MUST NOT guess. "
        "You read Arabic only and NEVER see the original.\n\n"
        "1. Edit the passage for print. Make the smallest set of changes after which a demanding "
        "native Arabic editor would print it: fix what reads as translated (‘Aranjiyyah calques, "
        "foreign syntax, stiff structure, unidiomatic collocations, broken Arabic dialogue conventions, "
        "grammar, gender agreement, and punctuation). Leave everything else untouched.\n"
        "2. List each change as one intervention with:\n"
        '   - `kind`: "error" (must-fix before print) or "taste" (optional preference)\n'
        '   - `category`: "calque" | "word" | "grammar" | "punctuation" | "clarity" | "style"\n'
        'Reply with JSON only: {"edited": "...", "changes": [{"before": "", "after": "", "kind": "error|taste", "category": "calque|word|grammar|punctuation|clarity|style"}]}'
        f"\n\n[ARABIC PASSAGE]\n{ar_text[:5500]}"
    )
    w_count = _count_words(ar_text)
    style_rates: list[float] = []
    copy_rates: list[float] = []
    all_runs: list[dict[str, Any]] = []
    for _ in range(max(1, runs)):
        resp = judge.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
        data = extract_json_object(resp.content)
        changes = [c for c in (data.get("changes") or []) if isinstance(c, dict)]
        style_err = sum(
            1
            for c in changes
            if str(c.get("kind", "")).lower() == "error"
            and str(c.get("category", "")).lower() not in _COPYEDIT_CATEGORIES
        )
        copy_err = sum(
            1
            for c in changes
            if str(c.get("kind", "")).lower() == "error"
            and str(c.get("category", "")).lower() in _COPYEDIT_CATEGORIES
        )
        style_rates.append(100.0 * style_err / w_count)
        copy_rates.append(100.0 * copy_err / w_count)
        all_runs.append(data)
    return {
        "style_errors_per_100": round(st.mean(style_rates), 4),
        "copyedit_per_100": round(st.mean(copy_rates), 4),
        "runs": all_runs,
    }


def run_transept_friction(
    ar_text: str,
    judge: LLMProvider,
    *,
    persona: Literal["demanding", "avid"] = "demanding",
) -> dict[str, Any]:
    """Source-blind reader friction judge (verifies exact quotes exist in Arabic text)."""
    if persona == "avid":
        header = (
            "You are an avid reader of contemporary Literary Arabic novels: you read for pleasure, "
            "quickly, and notice when a book stops working for you. You NEVER see the original."
        )
        kinds_desc = (
            '- "unclear": unsure what a word/phrase means here\n'
            '- "follow": lost track of who is speaking or acting\n'
            '- "structure": choppy, run-on, or tangled sentence\n'
            '- "unnatural": phrasing no native Arabic writer would use\n'
            '- "register": wrong tone/level for narrator or character\n'
            '- "wordy": padding or over-explanation\n'
            '- "flat": bland where the scene needs life\n'
            '- "mechanics": grammar, gender, punctuation, or dialogue formatting\n'
        )
        kind_enum = "unclear|follow|structure|unnatural|register|wordy|flat|mechanics"
    else:
        header = (
            "You are a demanding but fair reader of contemporary Literary Arabic novels. "
            "You do NOT know who translated it or how, and you NEVER see the original."
        )
        kinds_desc = (
            '- "unclear": word/phrase leaves you guessing\n'
            '- "follow": lost track of who speaks or acts\n'
            '- "structure": awkward, choppy, or monotonous sentence shape\n'
            '- "unnatural": garbled idiom or wrong Arabic collocation\n'
            '- "literal": ‘Aranjiyyah / words follow the shape of a foreign language\n'
            '- "register": wrong tone (too stiff, bureaucratic, archaic, or flat)\n'
            '- "wordy": padding or redundancy\n'
            '- "flat": generic wording where the scene needs life\n'
            '- "mechanics": grammar, gender, tense, punctuation, or dialogue format\n'
        )
        kind_enum = "unclear|follow|structure|unnatural|literal|register|wordy|flat|mechanics"

    prompt = (
        f"{header}\n\n"
        "List every place where your reading was disturbed, quoting the exact Arabic words "
        "(character for character). Give its `kind` and `weight` (1=small bump, 2=slowed down, 3=pulled out of story).\n"
        f"{kinds_desc}"
        'Then list strong moments that worked well.\n'
        f'Reply with JSON only: {{"issues": [{{"quote": "", "kind": "{kind_enum}", "weight": 1}}], "strengths": [{{"quote": "", "why": ""}}]}}'
        f"\n\n[ARABIC PASSAGE]\n{ar_text[:5500]}"
    )
    resp = judge.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
    data = extract_json_object(resp.content)
    w_count = _count_words(ar_text)
    verified = [
        i
        for i in (data.get("issues") or [])
        if isinstance(i, dict)
        and _quote_in_text(str(i.get("quote", "")), ar_text)
        and str(i.get("kind", "")).lower() in _READING_KINDS
    ]
    weighted = sum(max(1.0, min(3.0, float(i.get("weight") or 1))) for i in verified)
    return {
        "persona": persona,
        "verified_issues": len(verified),
        "weighted_per_100": round(100.0 * weighted / w_count, 4),
        "raw_issues": verified,
        "strengths": list(data.get("strengths") or []),
    }


def run_transept_reader_mirror(ar_text: str, judge: LLMProvider) -> dict[str, Any]:
    """Source-blind LAIT Reader Mirror questionnaire (1–5 ratings)."""
    prompt = (
        "You are an avid reader of novels in Literary Arabic. You get ONE passage and NEVER see the original.\n"
        "Highlight wording you dislike (`poor`) and wording you love (`good`), quoting exact Arabic phrases.\n"
        "Then rate from 1 to 5:\n"
        "- `acceptability` (1 unacceptable, 5 acceptable)\n"
        "- `smoothness` (1 unsmooth, 5 smooth)\n"
        "- `immersion` (1 text interfered, 5 supported immersion)\n"
        "- `continue` (1 would stop, 5 would keep reading)\n"
        'Reply with JSON only: {"poor": [{"quote": "", "why": ""}], "good": [{"quote": "", "why": ""}], '
        '"ratings": {"acceptability": 0, "smoothness": 0, "immersion": 0, "continue": 0}}'
        f"\n\n[ARABIC PASSAGE]\n{ar_text[:5500]}"
    )
    resp = judge.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
    data = extract_json_object(resp.content)
    rt = data.get("ratings") or {}
    vals = []
    for k in ("acceptability", "smoothness", "immersion", "continue"):
        try:
            v = float(rt.get(k, 3.0))
        except (TypeError, ValueError):
            v = 3.0
        vals.append(max(1.0, min(5.0, v)))
    mean_rating = st.mean(vals)
    return {
        "mean_rating": round(mean_rating, 4),
        "neg_rating": round(-mean_rating, 4),
        "ratings": dict(zip(("acceptability", "smoothness", "immersion", "continue"), vals, strict=True)),
        "poor": list(data.get("poor") or []),
        "good": list(data.get("good") or []),
    }


def _numbered_paras(text: str) -> str:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    return "\n\n".join(f"[{i}] {p}" for i, p in enumerate(paras, start=1))


def run_transept_meaning(
    en_text: str,
    jp_text: str,
    ar_text: str,
    judge: LLMProvider,
    *,
    runs: int = 2,
) -> dict[str, Any]:
    """Dual-run consensus meaning judge (counts ONLY hard errors confirmed by BOTH runs)."""
    jp_block = f"\n\n[JAPANESE REFERENCE]\n{jp_text[:2800]}" if jp_text.strip() else ""
    prompt = (
        "You are a bilingual literary editor (English/Japanese into Literary Arabic). "
        "List ONLY hard errors where an Arabic reader would come away believing something the original does NOT say:\n"
        '- "reversed": polarity/logic reversed or wrongly negated\n'
        '- "referent": wrong person/object/speaker or wrong gender/pronoun pointing elsewhere\n'
        '- "omission": essential story fact missing\n'
        '- "addition": states something the original does not\n'
        '- "fact": wrong number, name, time, tense, or sequence\n'
        '- "idiom": figure rendered so it means something else\n'
        '- "sense": word sense ruled out by context\n'
        "Deliberate literary adaptations (idiomatic Arabic images, localized honorifics, reordered clauses) "
        "are NOT errors. Most paragraphs have none.\n"
        'Reply with JSON only: {"errors": [{"n": 1, "quote": "", "kind": "reversed|referent|omission|addition|fact|idiom|sense", "wrong": "", "severity": 1}]}'
        f"\n\n[SOURCE]\n{_numbered_paras(en_text[:4000])}{jp_block}\n\n[ARABIC TRANSLATION]\n{_numbered_paras(ar_text[:4500])}"
    )
    run_errors: list[list[dict[str, Any]]] = []
    for _ in range(max(2, runs)):
        resp = judge.complete([LLMMessage(role="user", content=prompt)], json_mode=True)
        data = extract_json_object(resp.content)
        errs = [e for e in (data.get("errors") or []) if isinstance(e, dict)]
        run_errors.append(errs)

    e1, e2 = run_errors[0], run_errors[1]
    consensus: list[dict[str, Any]] = []
    for a in e1:
        ta = _tokens(str(a.get("quote", "")))
        for b in e2:
            if a.get("n") != b.get("n"):
                continue
            tb = _tokens(str(b.get("quote", "")))
            if ta and tb and (len(ta & tb) / max(1, min(len(ta), len(tb)))) >= 0.5:
                consensus.append(a)
                break
    src_words = _count_words(en_text)
    return {
        "consensus_count": len(consensus),
        "hard_errors_per_1k": round(1000.0 * len(consensus) / src_words, 4),
        "consensus_errors": consensus,
        "run_counts": [len(e1), len(e2)],
    }


def evaluate_transept_passage(
    en_text: str,
    jp_text: str,
    ar_text: str,
    judge: LLMProvider,
) -> dict[str, Any]:
    """Run all 4 source-blind reading judges + dual-run consensus meaning judge on one passage."""
    incidents = _check_integrity_arabic(ar_text)
    ed = run_transept_editor(ar_text, judge, runs=2)
    f1 = run_transept_friction(ar_text, judge, persona="demanding")
    f2 = run_transept_friction(ar_text, judge, persona="avid")
    mm = run_transept_reader_mirror(ar_text, judge)
    mn = run_transept_meaning(en_text, jp_text, ar_text, judge, runs=2)

    reading_score = -(
        _zscore("editor_style_errors_per100_mean2", ed["style_errors_per_100"])
        + _zscore("friction_reading_weighted_per100", f1["weighted_per_100"])
        + _zscore("friction2_reading_weighted_per100", f2["weighted_per_100"])
        + _zscore("mirror_neg_rating", mm["neg_rating"])
    ) / 4.0

    gate_pass = (not incidents) and (mn["hard_errors_per_1k"] < 3.0)
    return {
        "reading_score": round(reading_score, 4),
        "gate_pass": gate_pass,
        "integrity_incidents": incidents,
        "editor": ed,
        "friction_demanding": f1,
        "friction_avid": f2,
        "reader_mirror": mm,
        "meaning": mn,
    }


def evaluate_transept_run(
    run_dir: Path,
    slices_data: list[tuple[str, str, str]],
    judge: LLMProvider,
) -> dict[str, Any]:
    """Evaluate every `(slice_id, en_text, jp_text)` in `run_dir/<slice_id>/out.md`."""
    results: list[dict[str, Any]] = []
    for sid, en_text, jp_text in slices_data:
        md_path = run_dir / sid / "out.md"
        if not md_path.exists():
            continue
        ar_text = md_path.read_text(encoding="utf-8")
        res = evaluate_transept_passage(en_text, jp_text, ar_text, judge)
        res["slice_id"] = sid
        results.append(res)

    scores = [r["reading_score"] for r in results]
    ci = _bootstrap_ci(scores)
    summary = {
        "run_dir": str(run_dir),
        "n_slices": len(results),
        "reading_score": round(st.mean(scores), 4) if scores else 0.0,
        "reading_ci95": [round(ci[0], 4), round(ci[1], 4)] if ci else None,
        "editor_style_per_100": round(st.mean(r["editor"]["style_errors_per_100"] for r in results), 4) if results else 0.0,
        "copyedit_per_100": round(st.mean(r["editor"]["copyedit_per_100"] for r in results), 4) if results else 0.0,
        "friction_demanding_per_100": round(st.mean(r["friction_demanding"]["weighted_per_100"] for r in results), 4) if results else 0.0,
        "friction_avid_per_100": round(st.mean(r["friction_avid"]["weighted_per_100"] for r in results), 4) if results else 0.0,
        "reader_mirror_mean": round(st.mean(r["reader_mirror"]["mean_rating"] for r in results), 4) if results else 0.0,
        "hard_errors_per_1k": round(st.mean(r["meaning"]["hard_errors_per_1k"] for r in results), 4) if results else 0.0,
        "integrity_count": sum(len(r["integrity_incidents"]) for r in results),
        "gate_pass": all(r["gate_pass"] for r in results) if results else False,
        "slices": results,
    }
    (run_dir / "transept_report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary
