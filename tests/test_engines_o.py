"""Unit tests for Wave O engines: Error-Trap Memory and Character-State Graph."""

from __future__ import annotations

import json
from pathlib import Path

from shaula.engines.character_graph import extract_character_state_graph
from shaula.engines.error_trap_memory import (
    harvest_traps_from_reports,
    load_error_traps,
    retrieve_error_traps,
    save_learned_traps,
)
from shaula.eval.runner import run_skill_eval
from shaula.models import CharacterProfile, CharacterStore, LLMMessage, LLMResponse
from shaula.pipeline.engine import TranslationPipeline


class _JsonEchoProvider:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []

    def complete(self, messages: list[LLMMessage], *, json_mode: bool = False) -> LLMResponse:
        self.prompts.append(messages[-1].content)
        return LLMResponse(content=self.reply, provider="mock", model="echo")


def test_load_error_traps_has_16_plus_and_merges_local(tmp_path: Path) -> None:
    base = load_error_traps()
    assert len(base) >= 16

    local = tmp_path / "error_traps.yaml"
    local.write_text(
        "traps:\n"
        "  - id: local_test_trap\n"
        "    category: aranjiyyah\n"
        "    triggers: [quantum]\n"
        "    bad_ar: \"قفزة كمومية\"\n"
        "    better_ar: \"تحوّل جذري\"\n"
        "    rule: \"Avoid literal metaphor.\"\n",
        encoding="utf-8",
    )
    merged = load_error_traps(project_dir=tmp_path)
    assert len(merged) == len(base) + 1
    assert any(t["id"] == "local_test_trap" for t in merged)


def test_retrieve_error_traps_modes_and_zero_bloat() -> None:
    assert retrieve_error_traps("Unrelated sunny meadow with bluebirds singing.") == ""

    src = "He made his hardship into a whip and tried to lift his spirits, wielding a bow."
    targeted = retrieve_error_traps(src, mode="targeted")
    assert len(targeted) <= 480
    assert "جعل مشاقّه سوطًا" in targeted

    minimal = retrieve_error_traps(src, mode="minimal")
    assert len(minimal) <= 260
    assert minimal.startswith("- NO «")


def test_harvest_and_save_learned_traps(tmp_path: Path) -> None:
    eval_dir = tmp_path / "evals" / "run1"
    eval_dir.mkdir(parents=True)
    report = {
        "slices": [
            {
                "slice_id": "s1",
                "mqm": {
                    "errors": [
                        {
                            "severity": "major",
                            "category": "aranjiyyah",
                            "quote": "قام بسحب سيفه",
                            "reason": "Calque of 'drew his sword' with light verb.",
                        },
                        {
                            "severity": "minor",
                            "category": "style",
                            "quote": "صمت طويل",
                            "reason": "Minor stylistic note.",
                        },
                    ]
                },
            }
        ]
    }
    (eval_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")

    traps = harvest_traps_from_reports(tmp_path / "evals")
    assert len(traps) == 1
    assert traps[0]["bad_ar"] == "قام بسحب سيفه"
    assert "drew his sword" in traps[0]["triggers"]

    proj_dir = tmp_path / "proj"
    out_path = save_learned_traps(proj_dir, traps)
    assert out_path.exists()
    # Saving again should be idempotent
    save_learned_traps(proj_dir, traps)
    assert out_path.read_text(encoding="utf-8").count("قام بسحب سيفه") == 1


def test_character_state_graph_modes_merge_and_fallback() -> None:
    chars = CharacterStore(
        characters=[
            CharacterProfile(name_en="Subaru", name_ar="سوبارو", gender="ذكر"),
            CharacterProfile(name_en="Rem", name_ar="ريم", gender="أنثى"),
        ]
    )
    payload = json.dumps(
        {
            "present": [
                {"name": "Subaru", "gender": "مذكر", "state": "injured, determined"},
                {"name": "Rem", "gender": "مؤنث", "state": "amnesiac, guarded"},
            ],
            "edges": [
                {"from": "Subaru", "to": "Rem", "stance": "protective", "register": "حنون وحذر"},
                {"from": "Rem", "to": "Subaru", "stance": "wary", "register": "جافة ومرتابة"},
            ],
        },
        ensure_ascii=False,
    )
    prev = {
        "present": [{"name": "Patrasche", "gender": "مؤنث", "state": "quiet"}],
        "edges": [],
    }
    prov = _JsonEchoProvider(payload)
    md, state = extract_character_state_graph(
        "Subaru called out to Rem.", "", chars, prov, prev_state=prev, mode="graph"
    )
    assert len(md) <= 500
    assert "Subaru (مذكر): injured, determined" in md
    assert "Rem → Subaru [wary]: جافة ومرتابة" in md
    assert len(state["present"]) == 3  # Patrasche preserved from prev_state

    rel_md, _ = extract_character_state_graph(
        "Subaru called out to Rem.", "", chars, prov, mode="relations_only"
    )
    assert len(rel_md) <= 280
    assert "Subaru (مذكر)" not in rel_md
    assert "Subaru → Rem [protective]" in rel_md

    bad_prov = _JsonEchoProvider("not json at all {{{")
    empty_md, kept_state = extract_character_state_graph(
        "Test.", "", chars, bad_prov, prev_state=prev
    )
    assert empty_md == ""
    assert kept_state == prev


def test_eval_runner_injects_wave_o_engines_mock(tmp_path: Path) -> None:
    pipe = TranslationPipeline("rezero-arc7")
    summary = run_skill_eval(
        pipe,
        run_name="mock-wave-o",
        suite="dev",
        brief_spec="mock:mock-v1",
        engine_traps="targeted",
        engine_chargraph="graph",
        output_root=tmp_path,
        only_ids=["dev_04_psych_monologue"],
        provider_override="mock",
    )
    assert summary["engine_traps"] == "targeted"
    assert summary["engine_chargraph"] == "graph"
    ctx_path = tmp_path / "mock-wave-o" / "dev_04_psych_monologue" / "work" / "context.md"
    ctx = ctx_path.read_text(encoding="utf-8")
    assert "## Known Error Traps (Avoid)" in ctx
    assert "## Dynamic Character-State & Relationship Graph" in ctx
