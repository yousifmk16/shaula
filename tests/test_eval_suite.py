"""Tests for the weighted multi-test `QalamEval` suite (zero BLEU / zero chrF++)."""

from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from qalam.cli import app
from qalam.eval import (
    DEV_SLICES,
    EVAL_WEIGHTS,
    HELDOUT_SLICES,
    compute_mqm_score,
    decide_promotion,
    evaluate_pairwise_swapped,
    run_skill_eval,
)
from qalam.models import LLMResponse, ProjectConfig
from qalam.pipeline.engine import TranslationPipeline

runner = CliRunner()


def test_eval_pack_and_weights_exclude_bleu_and_chrf() -> None:
    assert len(DEV_SLICES) == 5
    assert any(s.id == "dev_05_out_of_domain" for s in DEV_SLICES)
    assert len(HELDOUT_SLICES) == 2
    assert abs(sum(EVAL_WEIGHTS.values()) - 1.0) < 1e-6
    lower_keys = {k.lower() for k in EVAL_WEIGHTS}
    assert "bleu" not in lower_keys
    assert "chrf" not in lower_keys
    assert "chrf++" not in lower_keys


def test_compute_mqm_score_weights() -> None:
    errs = [
        {"severity": "critical"},
        {"severity": "major"},
        {"severity": "minor"},
    ]
    # total penalty = 31 over 200 words -> 15.5 per 100 words -> 84.5
    assert compute_mqm_score(errs, word_count=200) == 84.5
    assert compute_mqm_score([], word_count=150) == 100.0


def test_evaluate_pairwise_swapped_neutralizes_position_bias() -> None:
    class _FakeJudge:
        def __init__(self, winners: list[str]) -> None:
            self._it = iter(winners)

        def complete(self, *args, **kwargs) -> LLMResponse:
            w = next(self._it)
            return LLMResponse(content=f'{{"winner": "{w}", "reason": "ok"}}', provider="m", model="m")

    # Cand is Y in order 1, X in order 2
    assert evaluate_pairwise_swapped("en", "", "base", "cand", _FakeJudge(["Y", "X"]))["outcome"] == "win"
    assert evaluate_pairwise_swapped("en", "", "base", "cand", _FakeJudge(["X", "Y"]))["outcome"] == "loss"
    # Position-biased judge always picks X -> 1-1 tie!
    res_flip = evaluate_pairwise_swapped("en", "", "base", "cand", _FakeJudge(["X", "X"]))
    assert res_flip["outcome"] == "tie"
    assert res_flip["score"] == 50.0


def test_decide_promotion_gates() -> None:
    base = {
        "hard_gate_passed": True,
        "weighted_composite": 75.0,
        "axes": {"gemba_mqm": 80.0, "litransproqa": 75.0, "qalam_craft": 70.0},
    }
    good = {
        "hard_gate_passed": True,
        "weighted_composite": 80.0,
        "pairwise_win_rate": 0.75,
        "axes": {"gemba_mqm": 84.0, "litransproqa": 77.0, "qalam_craft": 71.0},
    }
    assert decide_promotion(base, good)["promote"] is True

    regressed_axis = {
        "hard_gate_passed": True,
        "weighted_composite": 80.0,
        "pairwise_win_rate": 0.75,
        "axes": {"gemba_mqm": 76.0, "litransproqa": 85.0, "qalam_craft": 75.0},
    }
    assert decide_promotion(base, regressed_axis)["promote"] is False

    failed_gate = {**good, "hard_gate_passed": False}
    assert decide_promotion(base, failed_gate)["promote"] is False

    low_winrate = {**good, "pairwise_win_rate": 0.40}
    assert decide_promotion(base, low_winrate)["promote"] is False


def test_decide_promotion_pairwise_symmetry() -> None:
    from qalam.eval.metrics import compute_weighted_composite

    base_axes = {"gemba_mqm": 90.0, "litransproqa": 80.0, "qalam_craft": 60.0}
    base = {
        "hard_gate_passed": True,
        "weighted_composite": compute_weighted_composite(base_axes),
        "axes": base_axes,
    }
    cand_axes = {**base_axes, "pairwise": 50.0}
    cand_tie = {
        "hard_gate_passed": True,
        "weighted_composite": compute_weighted_composite(cand_axes),
        "pairwise_win_rate": 0.0,
        "axes": cand_axes,
    }
    decision = decide_promotion(base, cand_tie)
    assert decision["composite_delta"] == 0.0
    assert decision["promote"] is False


def test_decide_promotion_chained_baseline_symmetry() -> None:
    from qalam.eval.metrics import compute_weighted_composite

    base_axes = {"gemba_mqm": 83.34, "litransproqa": 67.83, "qalam_craft": 80.72, "pairwise": 90.0}
    base = {
        "hard_gate_passed": True,
        "weighted_composite": compute_weighted_composite(base_axes),
        "axes": base_axes,
    }
    cand_axes = {"gemba_mqm": 83.34, "litransproqa": 67.83, "qalam_craft": 80.72, "pairwise": 50.0}
    cand_tie = {
        "hard_gate_passed": True,
        "weighted_composite": compute_weighted_composite(cand_axes),
        "pairwise_win_rate": 0.0,
        "axes": cand_axes,
    }
    decision = decide_promotion(base, cand_tie)
    assert decision["composite_delta"] == 0.0
    assert decision["promote"] is False


def test_run_skill_eval_and_cli_mock(tmp_path: Path) -> None:
    pipe = TranslationPipeline("ev-demo", projects_dir=tmp_path)
    pipe.save_config(ProjectConfig(slug="ev-demo", title="Eval Demo"))

    with patch("qalam.eval.runner.run_hard_gate", return_value={"passed": True, "reasons": [], "glossary_warnings": []}):
        res = run_skill_eval(
            pipe,
            run_name="mock-base",
            suite="dev",
            only_ids=["dev_05_out_of_domain"],
            output_root=tmp_path / "evals",
            provider_override="mock",
        )
    assert res["hard_gate_passed"] is True
    assert res["promotion"]["verdict"] == "BASELINE LOCKED"
    assert (tmp_path / "evals" / "mock-base" / "report.json").exists()

    with patch("qalam.eval.runner.run_hard_gate", return_value={"passed": True, "reasons": [], "glossary_warnings": []}):
        r_cli = runner.invoke(
            app,
            [
                "eval-skill",
                "ev-demo",
                "--run-name",
                "mock-cli",
                "--slices",
                "dev_05_out_of_domain",
                "--output-root",
                str(tmp_path / "evals"),
                "--provider-override",
                "mock",
                "--projects-dir",
                str(tmp_path),
            ],
        )
    assert r_cli.exit_code == 0, r_cli.output
    assert "QalamEval Summary" in r_cli.output
