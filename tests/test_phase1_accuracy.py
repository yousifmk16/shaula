"""Unit tests for Phase 1 accuracy modules: morpho-syntax, comprehension, and meaning gate."""

from __future__ import annotations

import json
from pathlib import Path

from shoula.engines.comprehension import extract_comprehension_anchors
from shoula.engines.meaning_gate import run_consensus_meaning_polish
from shoula.eval.runner import run_skill_eval
from shoula.models import LLMMessage, LLMResponse
from shoula.pipeline.engine import TranslationPipeline
from shoula.style.benchmark import CLEAN_PASSAGES, FALSE_FRIEND_TRAPS
from shoula.style.morpho_syntax import check_morpho_syntax


class _SeqProvider:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []
        self._i = 0

    def complete(self, messages: list[LLMMessage], *, json_mode: bool = False) -> LLMResponse:
        self.prompts.append(messages[-1].content)
        r = self.replies[min(self._i, len(self.replies) - 1)]
        self._i += 1
        return LLMResponse(content=r, provider="mock", model="seq")


def test_morpho_syntax_catches_objective_errors_and_has_zero_fp() -> None:
    samples = {
        "ms_lawla_larubbama": "ولولا أن أوقفتها إميليا، لربما سقطت.",
        "ms_laysa_qatt": "وليس هذا هزلًا قطّ!",
        "ms_neg_aydan": "وليست هذه مزحةً أيضًا.",
        "ms_sarra_ala_adras": "صرّ سوبارو على أضراسه بقوة.",
        "ms_kana_abadan": "كان يُكبِر أهل العناد أبدًا.",
        "ms_law_fas": "ولو واصلتُ ملاحقة ريم، فستدرك.",
        "ms_mandoub_face": "مسح فكّه المندوب في صمت.",
        "ms_fem_sumuww": "هذه الكلمات التي تلقيها سموّ الصغيرة.",
    }
    for expected_id, sentence in samples.items():
        hits = check_morpho_syntax(sentence)
        assert any(h["id"] == expected_id for h in hits), f"Missed {expected_id} in {sentence!r}"

    # Clean sentences must produce 0 findings
    clean = (
        "لولا رحمة الله لكانت سقطت. وليس هذا هزلًا البتّة. "
        "صرّ بأضراسه ثم نهض. مهما واصلتُ السير فسأصل."
    )
    assert check_morpho_syntax(clean) == []

    # Zero false positives across all 20 clean + trap benchmark passages
    for item_id, item_text in (*CLEAN_PASSAGES, *FALSE_FRIEND_TRAPS):
        assert check_morpho_syntax(item_text) == [], f"FP on {item_id}"


def test_comprehension_anchors_modes_and_none() -> None:
    none_p = _SeqProvider(["  NONE  "])
    assert extract_comprehension_anchors("Simple scene.", "単純な場面", none_p) == ""

    full_p = _SeqProvider(['- EN dropped "literally" (文字通り).\n- P004: "she" → Rem, NOT Louis.'])
    out_full = extract_comprehension_anchors("She watched her.", "文字通り", full_p, mode="full")
    assert "文字通り" in out_full
    assert "Rem" in out_full
    assert "JAPANESE RAW" in full_p.prompts[0]

    ref_p = _SeqProvider(['- P002: "he" → Otto, NOT Subaru.'])
    out_ref = extract_comprehension_anchors("He sighed.", "", ref_p, mode="referents_only")
    assert len(out_ref) <= 280
    assert "Otto" in out_ref


def test_consensus_meaning_polish_triggers_only_on_agreement() -> None:
    rows = {"P001": "خرجت مبكرةً."}
    judge_disagree = _SeqProvider(
        [
            json.dumps({"errors": [{"n": 1, "quote": "مبكرةً", "kind": "reversed", "wrong": "wrong", "severity": 2}]}),
            json.dumps({"errors": []}),
        ]
    )
    writer_unused = _SeqProvider(["SHOULD NOT BE CALLED"])
    out_rows, info = run_consensus_meaning_polish(
        "P001 | She left late.",
        "She left late.",
        "",
        rows,
        ["P001"],
        "",
        "",
        judge_disagree,
        writer_unused,
    )
    assert info["triggered"] is False
    assert out_rows == rows
    assert writer_unused.prompts == []

    judge_agree = _SeqProvider(
        [
            json.dumps({"errors": [{"n": 1, "quote": "خرجت مبكرةً", "kind": "reversed", "wrong": "should be late", "severity": 3}]}),
            json.dumps({"errors": [{"n": 1, "quote": "خرجت مبكرةً", "kind": "reversed", "wrong": "left late not early", "severity": 3}]}),
        ]
    )
    writer_fix = _SeqProvider(["P001 | خرجت متأخرةً."])
    fixed_rows, info2 = run_consensus_meaning_polish(
        "P001 | She left late.",
        "She left late.",
        "",
        rows,
        ["P001"],
        "",
        "",
        judge_agree,
        writer_fix,
    )
    assert info2["triggered"] is True
    assert info2["consensus_count"] == 1
    assert fixed_rows["P001"] == "خرجت متأخرةً."


def test_eval_runner_injects_phase1_flags_mock(tmp_path: Path) -> None:
    pipe = TranslationPipeline("rezero-arc7")
    summary = run_skill_eval(
        pipe,
        run_name="mock-phase1",
        suite="dev",
        brief_spec="mock:mock-v1",
        engine_comprehension="full",
        meaning_gate_polish=True,
        output_root=tmp_path,
        only_ids=["dev_01_opening_gender"],
        provider_override="mock",
    )
    assert summary["engine_comprehension"] == "full"
    assert summary["meaning_gate_polish"] is True
    ctx = (tmp_path / "mock-phase1" / "dev_01_opening_gender" / "work" / "context.md").read_text(encoding="utf-8")
    assert "## Comprehension & JP-Anchor Alerts" in ctx
