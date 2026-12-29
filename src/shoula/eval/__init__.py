"""Weighted multi-test evaluation suite (`ShoulaEval`) for scientific translation R&D."""

from shoula.eval.metrics import (
    EVAL_WEIGHTS,
    compute_mqm_score,
    compute_weighted_composite,
    decide_promotion,
    evaluate_gemba_mqm,
    evaluate_litransproqa,
    evaluate_pairwise_swapped,
    run_hard_gate,
)
from shoula.eval.runner import run_skill_eval
from shoula.eval.slices import (
    DEV_SLICES,
    HELDOUT_SLICES,
    SCRIPT_SLICES,
    EvalSlice,
    get_slices,
    load_slice_sources,
)

__all__ = [
    "DEV_SLICES",
    "EVAL_WEIGHTS",
    "HELDOUT_SLICES",
    "SCRIPT_SLICES",
    "EvalSlice",
    "compute_mqm_score",
    "compute_weighted_composite",
    "decide_promotion",
    "evaluate_gemba_mqm",
    "evaluate_litransproqa",
    "evaluate_pairwise_swapped",
    "get_slices",
    "load_slice_sources",
    "run_hard_gate",
    "run_skill_eval",
]
