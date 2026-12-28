"""Unit tests for Wave M engines: Emotion & Cadence and Arabic Balagha."""

from __future__ import annotations

from pathlib import Path

from shaula.engines.balagha import extract_balagha_anchors
from shaula.engines.emotion_cadence import (
    analyze_scene_emotion_cadence,
    chunk_by_scene_beats,
)
from shaula.eval.runner import run_skill_eval
from shaula.models import LLMMessage, LLMResponse
from shaula.pipeline.engine import TranslationPipeline


class _EchoProvider:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []

    def complete(self, messages: list[LLMMessage], *, json_mode: bool = False) -> LLMResponse:
        self.prompts.append(messages[-1].content)
        return LLMResponse(content=self.reply, provider="mock", model="echo")


def test_chunk_by_scene_beats_prefers_break_near_target() -> None:
    n = 110
    ids = [f"P{i:03d}" for i in range(1, n + 1)]
    units = [f"Paragraph {i}" for i in range(1, n + 1)]
    # Place a scene break at index 52 (53rd paragraph)
    units[52] = "△▼△▼△▼△"

    batches = chunk_by_scene_beats(ids, units, target_size=60, min_size=25, max_size=85)
    assert len(batches) == 2
    assert len(batches[0]) == 53
    assert batches[0][-1] == "P053"
    assert batches[1][0] == "P054"
    assert batches[1][-1] == "P110"


def test_chunk_by_scene_beats_respects_max_size_without_breaks() -> None:
    ids = [f"P{i:03d}" for i in range(1, 141)]
    units = [f"Line {i}" for i in range(1, 141)]
    batches = chunk_by_scene_beats(ids, units, target_size=60, min_size=25, max_size=85)
    assert [len(b) for b in batches] == [60, 60, 20]
    assert all(len(b) <= 85 for b in batches)
    flattened = [x for b in batches for x in b]
    assert flattened == ids


def test_chunk_by_scene_beats_merges_tiny_trailing_batch() -> None:
    ids = [f"P{i:03d}" for i in range(1, 66)]
    units = [f"Line {i}" for i in range(1, 66)]
    batches = chunk_by_scene_beats(ids, units, target_size=60, min_size=25, max_size=85)
    assert len(batches) == 1
    assert len(batches[0]) == 65


def test_chunk_by_scene_beats_empty() -> None:
    assert chunk_by_scene_beats([], []) == []


def test_emotion_cadence_card_and_rhythm_modes() -> None:
    long_reply = "A" * 800
    prov = _EchoProvider(long_reply)
    card = analyze_scene_emotion_cadence("EN scene", "JP scene", prov, mode="card")
    assert len(card) <= 560
    assert "Emotional Arc" in prov.prompts[0]

    rhythm = analyze_scene_emotion_cadence("EN scene", "", prov, mode="rhythm_only")
    assert len(rhythm) <= 360
    assert "cadence & pacing" in prov.prompts[1]


def test_balagha_anchors_and_none_handling() -> None:
    prov_none = _EchoProvider("  NONE  ")
    assert extract_balagha_anchors("Simple text.", "", prov_none, mode="anchors") == ""

    prov_val = _EchoProvider('- "spill the beans" → أفشى السرّ')
    out = extract_balagha_anchors("He spilled the beans.", "", prov_val, mode="minimal")
    assert "أفشى السرّ" in out
    assert "Balagha" not in prov_val.prompts[0]  # minimal prompt stays ultra-lean


def test_eval_runner_injects_wave_m_engines_mock(tmp_path: Path) -> None:
    pipe = TranslationPipeline("rezero-arc7")
    summary = run_skill_eval(
        pipe,
        run_name="mock-wave-m",
        suite="dev",
        brief_spec="mock:mock-v1",
        engine_emotion="card",
        engine_balagha="anchors",
        output_root=tmp_path,
        only_ids=["dev_01_opening_gender"],
        provider_override="mock",
    )
    assert summary["engine_emotion"] == "card"
    assert summary["engine_balagha"] == "anchors"
    ctx_path = tmp_path / "mock-wave-m" / "dev_01_opening_gender" / "work" / "context.md"
    ctx = ctx_path.read_text(encoding="utf-8")
    assert "## Scene Emotion & Cadence" in ctx
    assert "## Balagha & Figurative Anchors" in ctx
