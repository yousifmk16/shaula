"""Unit tests for Transept-AI source-blind reading judges & dual-run meaning gate."""

from __future__ import annotations

import json
from pathlib import Path

from shoula.eval.transept import (
    evaluate_transept_passage,
    evaluate_transept_run,
    run_transept_editor,
    run_transept_friction,
    run_transept_meaning,
    run_transept_reader_mirror,
)
from shoula.models import LLMMessage, LLMResponse


class _SequenceJudge:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []
        self._idx = 0

    def complete(self, messages: list[LLMMessage], *, json_mode: bool = False) -> LLMResponse:
        self.prompts.append(messages[-1].content)
        reply = self.responses[min(self._idx, len(self.responses) - 1)]
        self._idx += 1
        return LLMResponse(content=reply, provider="mock", model="seq")


def test_source_blind_judges_never_receive_english_source() -> None:
    en_secret = "UNIQUE_ENGLISH_SECRET_SENTINEL_12345"
    ar_text = "نهض سوبارو متثاقلاً وتفحّص ما حوله بحذرٍ في صمتٍ عميق عبر الغابة المظلمة."
    judge = _SequenceJudge(
        [
            json.dumps({"edited": ar_text, "changes": []}),
            json.dumps({"edited": ar_text, "changes": []}),
            json.dumps({"issues": [{"quote": "بحذرٍ في صمتٍ", "kind": "literal", "weight": 2}], "strengths": []}),
            json.dumps({"issues": [{"quote": "nonexistent quote", "kind": "flat", "weight": 3}], "strengths": []}),
            json.dumps({"poor": [], "good": [], "ratings": {"acceptability": 5, "smoothness": 4, "immersion": 5, "continue": 4}}),
            json.dumps({"errors": [{"n": 1, "quote": "متثاقلاً", "kind": "sense", "wrong": "wrong", "severity": 2}]}),
            json.dumps({"errors": []}),
        ]
    )
    res = evaluate_transept_passage(en_secret, "", ar_text, judge)
    # First 5 calls (editor×2, friction×2, mirror) MUST be strictly source-blind
    assert len(judge.prompts) == 7
    for blind_prompt in judge.prompts[:5]:
        assert en_secret not in blind_prompt
    # Last 2 calls (meaning×2) MUST include source
    for src_prompt in judge.prompts[5:]:
        assert en_secret in src_prompt

    # Verified quote counted for demanding reader; hallucinated quote ignored for avid
    assert res["friction_demanding"]["verified_issues"] == 1
    assert res["friction_avid"]["verified_issues"] == 0
    # Dual-run meaning consensus: error present in only 1 run -> 0 consensus errors -> PASS
    assert res["meaning"]["consensus_count"] == 0
    assert res["gate_pass"] is True
    assert res["reader_mirror"]["mean_rating"] == 4.5


def test_meaning_consensus_counts_overlapping_errors_and_fails_gate() -> None:
    en_text = "She left early."
    ar_text = "عادت متأخرةً إلى الدار."
    judge = _SequenceJudge(
        [
            json.dumps({"errors": [{"n": 1, "quote": "عادت متأخرةً", "kind": "reversed", "wrong": "arrived late", "severity": 3}]}),
            json.dumps({"errors": [{"n": 1, "quote": "عادت متأخرةً إلى", "kind": "reversed", "wrong": "came back late", "severity": 3}]}),
        ]
    )
    mn = run_transept_meaning(en_text, "", ar_text, judge, runs=2)
    assert mn["consensus_count"] == 1
    assert mn["hard_errors_per_1k"] > 3.0


def test_editor_separates_copyedit_from_style_errors() -> None:
    ar_text = " ".join(["كلمة"] * 100)
    judge = _SequenceJudge(
        [
            json.dumps(
                {
                    "edited": ar_text,
                    "changes": [
                        {"before": "a", "after": "b", "kind": "error", "category": "calque"},
                        {"before": "c", "after": "d", "kind": "error", "category": "punctuation"},
                        {"before": "e", "after": "f", "kind": "taste", "category": "style"},
                    ],
                }
            )
        ]
    )
    ed = run_transept_editor(ar_text, judge, runs=2)
    assert ed["style_errors_per_100"] == 1.0
    assert ed["copyedit_per_100"] == 1.0


def test_evaluate_transept_run_persists_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_a"
    sdir = run_dir / "s1"
    sdir.mkdir(parents=True)
    (sdir / "out.md").write_text("نهض سوبارو متثاقلاً وتفحّص ما حوله بحذرٍ في صمتٍ عميق.", encoding="utf-8")
    judge = _SequenceJudge(
        [
            json.dumps({"edited": "", "changes": []}),
            json.dumps({"edited": "", "changes": []}),
            json.dumps({"issues": [], "strengths": []}),
            json.dumps({"issues": [], "strengths": []}),
            json.dumps({"poor": [], "good": [], "ratings": {"acceptability": 5, "smoothness": 5, "immersion": 5, "continue": 5}}),
            json.dumps({"errors": []}),
            json.dumps({"errors": []}),
        ]
    )
    summary = evaluate_transept_run(run_dir, [("s1", "Subaru stood up carefully.", "")], judge)
    assert summary["gate_pass"] is True
    assert summary["n_slices"] == 1
    assert summary["reading_score"] > 1.0
    assert (run_dir / "transept_report.json").exists()
    # Keep linter happy for unused import check
    assert run_transept_friction is not None and run_transept_reader_mirror is not None
